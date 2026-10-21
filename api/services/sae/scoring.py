"""
SAE Scoring — Pure Computation Functions
=========================================
Stateless functions extracted from SAEFeatureService for:
  - Essentiality computation (C3)
  - Exon disruption scoring (C4)
  - DNA Repair Capacity formula (C5)
  - Cross-resistance risk (C8)
  - Resistance detection / 2-of-3 rule (C7)
  - SAE diagnostics from 32K true-SAE vector
  - Pathway interpretation (Serial SAE — US-SAE-01)

All functions are pure (no side-effects), receive explicit logger as argument
where needed, and import constants from .constants.

Adding a new scoring rule: implement it here, wire it in service.py.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import (
    BURDEN_TO_ZSCORE_SCALE,
    CORE_HRD_GENES,
    DNA_REPAIR_CAPACITY_WEIGHTS,
    EXON_DISRUPTION_THRESHOLD,
    HRR_GENES,
    NON_CORE_HRR_WEIGHT,
    PATHWAY_THRESHOLD_MODERATE,
    RESISTANCE_DNA_REPAIR_DROP_THRESHOLD,
    RESISTANCE_HRD_DROP_THRESHOLD,
    classify_zscore,
)

logger = logging.getLogger(__name__)


# ── C3: Essentiality for HRR Genes ─────────────────────────────────────────────

def compute_essentiality_hrr(
    insights_bundle: Dict[str, Any],
    genes: List[str],
) -> float:
    """C3: Average essentiality across HRR genes present in the patient's profile.

    AOCS Strike 1: prefer CORE_HRD_GENES (BRCA1/2, PALB2, RAD51C/D). Peripheral
    HRR genes (ATM, Fanconi, …) contribute at NON_CORE_HRR_WEIGHT so passenger
    VUSs cannot dominate the essentiality term.

    Manager Policy weight: 0.15 (modest lift).
    Returns 0.0 when no HRR gene is found.
    """
    genes_u = [str(g or "").strip().upper() for g in genes if g]
    core = [g for g in genes_u if g in CORE_HRD_GENES]
    peripheral = [g for g in genes_u if g in HRR_GENES and g not in CORE_HRD_GENES]
    if not core and not peripheral:
        return 0.0

    ess_value = float(insights_bundle.get("essentiality", 0.0) or 0.0)
    weighted_sum = ess_value * len(core) + ess_value * NON_CORE_HRR_WEIGHT * len(peripheral)
    weight_total = float(len(core) + NON_CORE_HRR_WEIGHT * len(peripheral))
    result = weighted_sum / weight_total if weight_total > 0 else 0.0
    logger.info(
        f"[SAE:C3] essentiality_hrr={result:.3f} "
        f"(core={core}, peripheral={peripheral}, raw={ess_value:.3f}, "
        f"non_core_w={NON_CORE_HRR_WEIGHT})"
    )
    return result


# ── C4: Exon Disruption Score ──────────────────────────────────────────────────

def compute_exon_disruption_score(
    insights_bundle: Dict[str, Any],
    genes: List[str],
    essentiality_hrr: float,
) -> float:
    """C4: Exon disruption scoring via regulatory insight proxy.

    Manager Policy: Only apply when essentiality_hrr > EXON_DISRUPTION_THRESHOLD (0.65).
    Uses regulatory insight as proxy for Evo2 multi-window exon-context scoring.
    """
    if essentiality_hrr < EXON_DISRUPTION_THRESHOLD:
        return 0.0
    return float(insights_bundle.get("regulatory", 0.0))


# ── C5: DNA Repair Capacity ─────────────────────────────────────────────────────

def compute_dna_repair_capacity(
    pathway_burden_ddr: float,
    essentiality_hrr: float,
    exon_disruption: float,
) -> float:
    """C5: DNA Repair Capacity — Manager's approved formula.

    ⚔️ MANAGER APPROVED (Jan 13, 2025):
        (0.6 × pathway_DDR) + (0.2 × essentiality_HRR_genes) + (0.2 × exon_disruption_score)

    Do not modify weights without Manager authorization.
    """
    return (
        DNA_REPAIR_CAPACITY_WEIGHTS["pathway_ddr"]      * pathway_burden_ddr +
        DNA_REPAIR_CAPACITY_WEIGHTS["essentiality_hrr"] * essentiality_hrr   +
        DNA_REPAIR_CAPACITY_WEIGHTS["exon_disruption"]  * exon_disruption
    )


# ── C8: Cross-Resistance Risk ───────────────────────────────────────────────────

def compute_cross_resistance_risk(treatment_history: Optional[List[Dict]]) -> float:
    """Compute cross-resistance risk from treatment history depth.

    Simplified Phase 2 heuristic:
      0 treatments → 0.0
      1 treatment  → 0.3
      2 treatments → 0.6
      3+           → 0.9

    Future: integrate ABCB1 efflux markers and drug-class overlap maps.
    """
    if not treatment_history:
        return 0.0
    n = len(treatment_history)
    if n == 1:
        return 0.3
    if n == 2:
        return 0.6
    return 0.9


# ── C7: Resistance Detection — 2-of-3 Trigger Rule ────────────────────────────

def detect_resistance(
    current_hrd: float,
    previous_hrd: Optional[float],
    current_dna_repair: float,
    previous_dna_repair: Optional[float],
    ca125_intelligence: Optional[Dict],
    current_pathway_burden_ddr: Optional[float] = None,
) -> Dict[str, Any]:
    """C7: Resistance detection — fires when 2 of 3 signals are present.

    Triggers:
      1. HRD drop >= 15 points
      2. DNA repair signal: capacity drop >= 0.20  OR  DDR suppressed (< 0.40)
         → Squad 1+2 alignment (Feb 2026): both measure declining HRR activity;
           unified to avoid competing UI alerts.
      3. CA-125 inadequate response (from ca125_intelligence service)

    Returns dict with trigger list, reasons, and boolean resistance_detected flag.
    """
    triggers: List[str] = []
    reasons:  List[str] = []

    # Trigger 1: HRD drop
    if previous_hrd is not None:
        hrd_drop = previous_hrd - current_hrd
        if hrd_drop >= RESISTANCE_HRD_DROP_THRESHOLD:
            triggers.append("hrd_drop")
            reasons.append(
                f"HRD dropped {hrd_drop:.0f} points "
                f"(threshold: {RESISTANCE_HRD_DROP_THRESHOLD})"
            )

    # Trigger 2: DNA repair signal (capacity drop OR DDR pathway suppression)
    ddr_suppressed = (
        current_pathway_burden_ddr is not None
        and current_pathway_burden_ddr < PATHWAY_THRESHOLD_MODERATE
    )
    dna_repair_dropped = (
        previous_dna_repair is not None
        and (previous_dna_repair - current_dna_repair) >= RESISTANCE_DNA_REPAIR_DROP_THRESHOLD
    )
    if ddr_suppressed or dna_repair_dropped:
        triggers.append("dna_repair_signal")
        if ddr_suppressed and dna_repair_dropped:
            reasons.append(
                f"DDR pathway suppressed ({current_pathway_burden_ddr:.2f} < "
                f"{PATHWAY_THRESHOLD_MODERATE}) AND DNA repair capacity dropped "
                f"≥{RESISTANCE_DNA_REPAIR_DROP_THRESHOLD}. "
                "External validation: AUC=0.787, n=36 (GSE160626+GSE214302)."
            )
        elif ddr_suppressed:
            reasons.append(
                f"DDR pathway suppressed ({current_pathway_burden_ddr:.2f} < "
                f"{PATHWAY_THRESHOLD_MODERATE}). "
                "Pattern validated in 79% of platinum-resistant tumors "
                "(AUC=0.787, n=36, p=0.0035)."
            )
        else:
            drop_val = (previous_dna_repair or 0.0) - current_dna_repair
            reasons.append(
                f"DNA repair capacity dropped {drop_val:.2f} "
                f"(threshold: {RESISTANCE_DNA_REPAIR_DROP_THRESHOLD})"
            )

    # Trigger 3: CA-125 inadequate response
    if ca125_intelligence:
        if ca125_intelligence.get("resistance_rule", {}).get("triggered"):
            triggers.append("ca125_inadequate")
            reasons.append("CA-125 inadequate response or on-therapy rise")

    return {
        "resistance_detected": len(triggers) >= 2,
        "triggers": triggers,
        "reasons": reasons,
        "policy": (
            "2-of-3 trigger rule "
            "(MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md C7 + Serial SAE Feb 2026)"
        ),
    }


# ── Pathway Interpretation (Serial SAE — US-SAE-01) ────────────────────────────

def build_pathway_interpretation(
    pathway_burden_ddr: Optional[float],
    pathway_burden_pi3k: Optional[float],
    e2f_burden: Optional[float],
) -> Dict[str, Any]:
    """Build pathway interpretation dict from burden scores.

    Converts burden values (0-1) to approximate z-scores and classifies each
    as 'suppressed' | 'normal' | 'elevated' | 'unknown'.

    Thresholds validated on GSE160626+GSE214302 (n=36, Feb 2026).
    """
    def _burden_to_zscore(burden: Optional[float]) -> Optional[float]:
        if burden is None:
            return None
        return round((burden - 0.5) * BURDEN_TO_ZSCORE_SCALE, 2)

    ddr_z  = _burden_to_zscore(pathway_burden_ddr)
    e2f_z  = _burden_to_zscore(e2f_burden)
    pi3k_z = _burden_to_zscore(pathway_burden_pi3k)

    return {
        "DDR":  classify_zscore(ddr_z),
        "E2F":  classify_zscore(e2f_z),
        "PI3K": classify_zscore(pi3k_z),
        "evidence_note": "GSE160626+GSE214302, n=36, AUC=0.787 (DDR), 0.700 (E2F)",
        # Kill Chain cross-reference
        "related_to_kill_chain": classify_zscore(ddr_z) == "suppressed",
        # ── Modality documentation (RNA-seq vs NGS gap) ─────────────────────
        "data_modality": "NGS_proxy",  # "NGS_proxy" | "RNA_seq_direct"
        "modality_note": (
            "Estimated from genomic mutation profile (NGS). "
            "External validation used RNA-seq transcriptional data (AUC=0.787, n=36). "
            "If RNA-seq is available, direct pathway scoring provides higher confidence."
        ),
    }


# ── SAE Diagnostics from 32K True-SAE Vector ──────────────────────────────────

def _load_sae_feature_mapping() -> Dict[str, Any]:
    """Load SAE feature→pathway mapping JSON from resources directory."""
    import json

    mapping_file = (
        Path(__file__).parent.parent.parent  # api/
        / "resources"
        / "sae_feature_mapping.json"
    )
    if not mapping_file.exists():
        logger.warning(f"[SAE] Mapping file not found: {mapping_file}. Using empty mapping.")
        return {}
    try:
        with open(mapping_file) as f:
            return json.load(f)
    except Exception as exc:
        logger.warning(f"[SAE] Failed to load mapping: {exc}. Using empty mapping.")
        return {}


def compute_sae_diagnostics(sae_features: Dict[str, Any]) -> Dict[str, Any]:
    """Compute pathway scores from a 32K true-SAE feature vector (diagnostics only).

    Does NOT modify proxy SAE scoring — adds transparency about what true SAE
    features suggest vs the NGS-derived proxy scores.

    Args:
        sae_features: output of /api/sae/extract_features
            {"features": List[float] (32K), "top_features": [...], "stats": {...}}

    Returns:
        Dict with per-pathway _sae_score fields, ddr_bin_score, sparsity,
        mapping_version, and a diagnostics-only note.
    """
    top_features     = sae_features.get("top_features", [])
    top_feature_idx  = [f["index"] for f in top_features[:10]]
    stats            = sae_features.get("stats", {})
    sparsity         = stats.get("sparsity", 0.0)

    mapping          = _load_sae_feature_mapping()
    pathways         = mapping.get("pathways", {})
    mapping_version  = mapping.get("metadata", {}).get("version", "unknown")

    diagnostics: Dict[str, Any] = {
        "top_feature_indices": top_feature_idx,
        "sparsity":            sparsity,
        "mapping_version":     mapping_version,
        "note":                "Diagnostics only - not used for scoring in Phase 1",
    }

    full_features = sae_features.get("features", [])

    # ── Per-pathway pathway score ───────────────────────────────────────────────
    for pathway_name, pathway_data in pathways.items():
        feature_indices     = pathway_data.get("feature_indices", [])
        if not feature_indices:
            diagnostics[f"{pathway_name}_sae_score"] = None
            continue

        feature_indices_set = set(feature_indices)
        activation = 0.0
        count      = 0

        for tf in top_features:
            idx = tf.get("index")
            if idx in feature_indices_set:
                activation += abs(tf.get("value", 0.0))
                count      += 1

        if full_features and len(full_features) == 32768:
            for idx in feature_indices:
                if idx < len(full_features):
                    activation += abs(full_features[idx])
                    count      += 1

        diagnostics[f"{pathway_name}_sae_score"] = (
            float(min(1.0, activation / (count * 2.0))) if count > 0 else 0.0
        )

    # Ensure standard pathway keys exist
    for key in ("ddr_sae_score", "io_sae_score", "mapk_sae_score"):
        diagnostics.setdefault(key, 0.0)

    # ── DDR_bin score (diamond features) ───────────────────────────────────────
    diamond_features = [
        f.get("feature_index")
        for f in mapping.get("features", [])
        if f.get("mapping", {}).get("hypothesis") == "DDR_bin"
    ]

    if diamond_features:
        diamond_set = set(diamond_features)
        db_act, db_count = 0.0, 0

        for tf in top_features:
            if tf.get("index") in diamond_set:
                db_act   += abs(tf.get("value", 0.0))
                db_count += 1

        if full_features and len(full_features) == 32768:
            for idx in diamond_features:
                if idx < len(full_features):
                    db_act   += abs(full_features[idx])
                    db_count += 1

        diagnostics["ddr_bin_score"] = (
            float(min(1.0, db_act / (len(diamond_features) * 2.0)))
            if db_count > 0 else 0.0
        )
    else:
        diagnostics["ddr_bin_score"] = 0.0

    return diagnostics
