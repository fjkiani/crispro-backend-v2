"""
Expected Mechanism Panel — deterministic biomarker-context → 7D axis mapper.

This module computes an "expected" mechanism vector from tumor_context and somatic
mutations WITHOUT calling the evo2 model.  It is designed to run alongside the
model-derived mechanism_panel so the Tests page can show differentiated scenario
axes while keeping the real evo2 signal intact for auditability.

Provenance: source = "scenario_expected", method = "deterministic_biomarker_mapping"
RUO: Context-derived expected mechanism.  Not model-predicted.  For Research Use Only.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.services.resistance_prophet.constants import PATHWAY_NAMES

MECHANISM_AXES = list(PATHWAY_NAMES)  # ["DDR","MAPK","PI3K","VEGF","HER2","IO","Efflux"]

# ---------------------------------------------------------------------------
# Version (bump when mapping rules change)
# ---------------------------------------------------------------------------
EXPECTED_MECHANISM_VERSION = "1.0"

# ---------------------------------------------------------------------------
# Clinical thresholds (matching scenario definitions in scenarios.py)
# ---------------------------------------------------------------------------
_HRD_HIGH = 42
_HRD_INDETERMINATE = 20
_TMB_HIGH = 20
_TMB_MODERATE = 10

# Expression z-score-like thresholds (log2 TPM scale, as stored in scenario data)
_EXPR_HIGH = 9.0
_EXPR_MODERATE = 7.0

# DDR-relevant driver genes (somatic)
_DDR_DRIVERS_POS = {"BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "BRIP1", "BARD1", "ATM"}
_DDR_DRIVERS_NEG = {"CCNE1"}  # amplification → PARP resistance

# IO-relevant expression markers
_IO_EXPR_GENES = {"CD274", "PDCD1LG2"}  # PD-L1, PD-L2

# PI3K-relevant expression/mutation markers
_PI3K_GENES = {"PIK3CA", "AKT1", "PTEN"}

# VEGF-relevant expression markers
_VEGF_EXPR_GENES = {"VEGFA", "KDR", "FLT1"}

# Efflux-relevant expression markers
_EFFLUX_EXPR_GENES = {"ABCB1", "ABCC1", "ABCG2"}

# MAPK-relevant mutation markers
_MAPK_GENES = {"KRAS", "NRAS", "BRAF", "NF1"}

# HER2-relevant markers
_HER2_GENES = {"ERBB2"}


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def _gene_set(mutations: List[Dict[str, Any]]) -> set:
    """Extract upper-cased gene names from somatic mutations list."""
    genes = set()
    for m in (mutations or []):
        if isinstance(m, dict):
            g = str(m.get("gene") or "").strip().upper()
            if g:
                genes.add(g)
    return genes


def _expression_dict(tumor_context: Dict[str, Any]) -> Dict[str, float]:
    """
    Build {GENE_UPPER: value} from tumor_context.expression / rna_expression.
    Accepts dict or list-of-dicts formats.
    """
    out: Dict[str, float] = {}
    expr = tumor_context.get("expression") or tumor_context.get("rna_expression") or {}
    if isinstance(expr, dict):
        for k, v in expr.items():
            try:
                out[str(k).strip().upper()] = float(v)
            except (TypeError, ValueError):
                pass
    elif isinstance(expr, list):
        for item in expr:
            if isinstance(item, dict):
                g = str(item.get("gene") or item.get("name") or "").strip().upper()
                try:
                    out[g] = float(item.get("value") or item.get("tpm") or 0)
                except (TypeError, ValueError):
                    pass
    return out


def compute_expected_mechanism(
    tumor_context: Dict[str, Any],
    somatic_mutations: Optional[List[Dict[str, Any]]] = None,
    scenario_version_hash: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Compute a deterministic expected-mechanism 7D vector from biomarker context.

    Returns a dict shaped like the existing mechanism_panel but under distinct keys
    so the frontend can distinguish the two sources.
    """
    tc = tumor_context or {}
    genes = _gene_set(somatic_mutations)
    expr = _expression_dict(tc)

    # Accumulate per-axis: (score, inputs_used dict)
    axis_scores: Dict[str, float] = {a: 0.0 for a in MECHANISM_AXES}
    inputs_used: Dict[str, Dict[str, Any]] = {a: {} for a in MECHANISM_AXES}

    # -----------------------------------------------------------------------
    # 1. DDR axis — HRD score + BRCA/HR-gene mutations
    # -----------------------------------------------------------------------
    hrd_raw = tc.get("hrd_score")
    if hrd_raw is not None:
        try:
            hrd = float(hrd_raw)
            if hrd >= _HRD_HIGH:
                axis_scores["DDR"] = max(axis_scores["DDR"], 0.85)
                inputs_used["DDR"]["hrd_score"] = hrd
                inputs_used["DDR"]["hrd_status"] = "HIGH"
            elif hrd >= _HRD_INDETERMINATE:
                axis_scores["DDR"] = max(axis_scores["DDR"], 0.50)
                inputs_used["DDR"]["hrd_score"] = hrd
                inputs_used["DDR"]["hrd_status"] = "INDETERMINATE"
            else:
                axis_scores["DDR"] = max(axis_scores["DDR"], 0.20)
                inputs_used["DDR"]["hrd_score"] = hrd
                inputs_used["DDR"]["hrd_status"] = "LOW"
        except (TypeError, ValueError):
            pass

    # BRCA / HR-gene somatic mutations → boost DDR
    ddr_pos_found = genes & _DDR_DRIVERS_POS
    if ddr_pos_found:
        axis_scores["DDR"] = max(axis_scores["DDR"], 0.90)
        inputs_used["DDR"]["somatic_ddr_drivers"] = sorted(ddr_pos_found)

    # REMOVED: CCNE1 amplification logic (hallucination purge)

    # -----------------------------------------------------------------------
    # 2. IO axis — TMB + PD-L1/CD274 expression
    # -----------------------------------------------------------------------
    tmb_raw = tc.get("tmb") or tc.get("tmb_score")
    if tmb_raw is not None:
        try:
            tmb = float(tmb_raw)
            if tmb >= _TMB_HIGH:
                axis_scores["IO"] = max(axis_scores["IO"], 0.80)
                inputs_used["IO"]["tmb"] = tmb
                inputs_used["IO"]["tmb_status"] = "HIGH"
            elif tmb >= _TMB_MODERATE:
                axis_scores["IO"] = max(axis_scores["IO"], 0.55)
                inputs_used["IO"]["tmb"] = tmb
                inputs_used["IO"]["tmb_status"] = "MODERATE"
            else:
                axis_scores["IO"] = max(axis_scores["IO"], 0.15)
                inputs_used["IO"]["tmb"] = tmb
                inputs_used["IO"]["tmb_status"] = "LOW"
        except (TypeError, ValueError):
            pass

    # PD-L1 expression
    for g in _IO_EXPR_GENES:
        val = expr.get(g)
        if val is not None and val >= _EXPR_HIGH:
            axis_scores["IO"] = max(axis_scores["IO"], 0.70)
            inputs_used["IO"][f"expression_{g}"] = val

    # PD-L1 CPS (IHC-based, available at L1)
    pdl1_cps = tc.get("pd_l1_cps")
    if pdl1_cps is not None:
        try:
            cps = float(pdl1_cps)
            if cps >= 10:
                axis_scores["IO"] = max(axis_scores["IO"], 0.45)
                inputs_used["IO"]["pd_l1_cps"] = cps
            elif cps >= 1:
                axis_scores["IO"] = max(axis_scores["IO"], 0.30)
                inputs_used["IO"]["pd_l1_cps"] = cps
        except (TypeError, ValueError):
            pass

    # MSI status (microsatellite instability)
    msi = str(tc.get("msi_status") or "").strip().upper()
    if msi in ("MSI-H", "MSI_H", "HIGH"):
        axis_scores["IO"] = max(axis_scores["IO"], 0.70)
        inputs_used["IO"]["msi_status"] = msi

    # -----------------------------------------------------------------------
    # 3. VEGF axis — VEGFA / KDR expression
    # -----------------------------------------------------------------------
    for g in _VEGF_EXPR_GENES:
        val = expr.get(g)
        if val is not None:
            if val >= _EXPR_HIGH:
                axis_scores["VEGF"] = max(axis_scores["VEGF"], 0.80)
                inputs_used["VEGF"][f"expression_{g}"] = val
            elif val >= _EXPR_MODERATE:
                axis_scores["VEGF"] = max(axis_scores["VEGF"], 0.50)
                inputs_used["VEGF"][f"expression_{g}"] = val

    # -----------------------------------------------------------------------
    # 4. Efflux axis — ABCB1 / MDR1 expression
    # -----------------------------------------------------------------------
    for g in _EFFLUX_EXPR_GENES:
        val = expr.get(g)
        if val is not None:
            if val >= _EXPR_HIGH:
                axis_scores["Efflux"] = max(axis_scores["Efflux"], 0.80)
                inputs_used["Efflux"][f"expression_{g}"] = val
            elif val >= _EXPR_MODERATE:
                axis_scores["Efflux"] = max(axis_scores["Efflux"], 0.50)
                inputs_used["Efflux"][f"expression_{g}"] = val

    # -----------------------------------------------------------------------
    # 5. PI3K axis — PIK3CA mutations / expression
    # -----------------------------------------------------------------------
    pi3k_found = genes & _PI3K_GENES
    if pi3k_found:
        axis_scores["PI3K"] = max(axis_scores["PI3K"], 0.70)
        inputs_used["PI3K"]["somatic_pi3k_drivers"] = sorted(pi3k_found)

    for g in _PI3K_GENES:
        val = expr.get(g)
        if val is not None and val >= _EXPR_HIGH:
            axis_scores["PI3K"] = max(axis_scores["PI3K"], 0.65)
            inputs_used["PI3K"][f"expression_{g}"] = val

    # -----------------------------------------------------------------------
    # 6. MAPK axis — KRAS/BRAF/NF1 mutations
    # -----------------------------------------------------------------------
    mapk_found = genes & _MAPK_GENES
    if mapk_found:
        axis_scores["MAPK"] = max(axis_scores["MAPK"], 0.75)
        inputs_used["MAPK"]["somatic_mapk_drivers"] = sorted(mapk_found)

    # -----------------------------------------------------------------------
    # 7. HER2 axis — ERBB2 amplification / expression
    # -----------------------------------------------------------------------
    her2_found = genes & _HER2_GENES
    if her2_found:
        axis_scores["HER2"] = max(axis_scores["HER2"], 0.75)
        inputs_used["HER2"]["somatic_her2"] = sorted(her2_found)

    val = expr.get("ERBB2")
    if val is not None and val >= _EXPR_HIGH:
        axis_scores["HER2"] = max(axis_scores["HER2"], 0.70)
        inputs_used["HER2"]["expression_ERBB2"] = val

    # -----------------------------------------------------------------------
    # Build response
    # -----------------------------------------------------------------------
    vector = [round(_clamp01(axis_scores[a]), 3) for a in MECHANISM_AXES]
    alignment = {a: round(_clamp01(axis_scores[a]), 3) for a in MECHANISM_AXES}

    # Top axes (sorted descending by value, only non-zero)
    top_axes = sorted(
        [{"axis": a, "value": v} for a, v in alignment.items() if v > 0.0],
        key=lambda x: x["value"],
        reverse=True,
    )

    # Burden flag from CA-125
    burden_flag = None
    ca125 = tc.get("ca125_value") or tc.get("ca125")
    if ca125 is not None:
        try:
            ca125_val = float(ca125)
            if ca125_val >= 1000:
                burden_flag = "high"
            elif ca125_val >= 200:
                burden_flag = "moderate"
        except (TypeError, ValueError):
            pass

    # Only include axes that had any inputs
    inputs_used_clean = {a: v for a, v in inputs_used.items() if v}

    return {
        "mechanism_axes": list(MECHANISM_AXES),
        "expected_mechanism_vector": vector,
        "mechanism_alignment": alignment,
        "top_axes": top_axes,
        "inputs_used": inputs_used_clean,
        "burden_flag": burden_flag,
        "provenance": {
            "source": "scenario_expected",
            "method": "deterministic_biomarker_mapping",
            "ruo_disclaimer": (
                "Context-derived expected mechanism. Not model-predicted. "
                "For Research Use Only."
            ),
            "version": EXPECTED_MECHANISM_VERSION,
            "scenario_version_hash": scenario_version_hash,
        },
    }
