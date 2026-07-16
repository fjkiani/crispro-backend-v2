"""
⚔️ TRIAL MATCH-PATIENT ROUTER  —  POST /api/v1/trials/match_patient ⚔️

Composes the mechanism-based trial-matching pipeline into a single endpoint:

    1. translate_profile(mutations, biomarkers)      → patient 8D mechanism vector
    2. load_registry() + match_patient_to_trials(..) → PATH-A (signed) fit-ranked Top-K
    3. Synthetic-Lethality enrichment (DDR/TSG LOF-only trigger scope)
    4. DDR-centric per-trial cross-reference: tag each returned trial as
       "SL-corroborated" when its MoA is nonzero on an axis that the patient's SL
       analysis independently flagged as a vulnerability.

PATH A (SIGNED) is the production ranker formula and is enforced by
mechanism_matcher.path_a_fit — clip((p·t)/||t||, 0, 1). PATH B (cosine) is prohibited.

The SL engine depends on DepMap data (DataStore). If that data is not hydrated in
the running environment, SL enrichment degrades GRACEFULLY: the endpoint still
returns PATH-A matches, and the `synthetic_lethality` provenance block explains why
enrichment was skipped. This keeps the primary trial-matching contract available
even without the DepMap cache.

Research Use Only — Not for Clinical Enrollment.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(tags=["trials"])


# ═══════════════════════════════════════════════════════════════════════════════
# SL TRIGGER SCOPE  —  DDR / TSG, LOF-only  (per resolved design directive)
# ═══════════════════════════════════════════════════════════════════════════════
# We only run the (expensive) SL analysis for genes whose loss plausibly creates a
# synthetic-lethal vulnerability: DNA-damage-response / HR genes and canonical tumor
# suppressors. Oncogene hotspots (KRAS/BRAF/PIK3CA GOF) are intentionally EXCLUDED —
# their actionability is driver-blockade, not synthetic lethality, and running SL on
# them wastes compute and dilutes the cross-ref signal.

_DDR_GENES = {
    "BRCA1", "BRCA2", "ATM", "ATR", "PALB2", "RAD51", "RAD51B", "RAD51C", "RAD51D",
    "CHEK1", "CHEK2", "BARD1", "BRIP1", "MRE11", "MRE11A", "NBN", "RAD50",
    "FANCA", "FANCC", "FANCD2", "FANCM", "CDK12", "ARID1A", "MBD4",
}
_TSG_GENES = {
    "TP53", "RB1", "PTEN", "NF1", "STK11", "VHL", "APC", "SMAD4", "CDKN2A",
    "POLE", "POLD1",
}
_SL_TRIGGER_GENES = _DDR_GENES | _TSG_GENES


# ═══════════════════════════════════════════════════════════════════════════════
# SL VULNERABILITY  →  TRIAL MoA AXIS  (DDR-centric cross-ref map)
# ═══════════════════════════════════════════════════════════════════════════════
# Maps an SL partner gene (a dependency the patient's tumor has acquired) onto the
# trial mechanism axis whose drugs exploit that dependency. Axis namespace is the
# trials 8D space: ddr, mapk, pi3k, vegf, her2, io, efflux, rss.
#
#   - WRN, PARP-family, RPA, POLQ, FEN1, replication/HR effectors → ddr
#     (PARP inhibitors, WRN inhibitors, and platinum all live on the trial `ddr` axis)
#   - ATR / WEE1 / CHK1 checkpoint dependencies                    → ddr
#     (ATRi/WEE1i are DDR-axis drugs in the trial registry)
#   - PKMYT1                                                        → rss
#     (PKMYT1 is a replication-stress/G2-M dependency; trial registry routes it to rss)
#   - Cytidine-analog / nucleotide-metabolism dependencies         → ddr
#   - Immune / antigen-presentation dependencies                   → io
#
# A trial is "SL-corroborated" iff it has NONZERO MoA weight on an axis that at least
# one positive SL partner maps to. This is the mechanistic bridge between the
# patient's acquired vulnerability and the trial's drug mechanism.
_SL_PARTNER_AXIS: Dict[str, str] = {
    # Classic HR / replication-fork SL partners → ddr
    "WRN": "ddr", "RPA1": "ddr", "RPA2": "ddr", "POLQ": "ddr", "FEN1": "ddr",
    "PARP1": "ddr", "PARP2": "ddr", "PARG": "ddr", "RAD51": "ddr", "BLM": "ddr",
    "RECQL": "ddr", "RECQL5": "ddr", "FANCM": "ddr", "MUS81": "ddr", "SLX4": "ddr",
    # Checkpoint / replication-stress kinases → ddr (ATRi/WEE1i/CHK1i are ddr-axis drugs)
    "ATR": "ddr", "WEE1": "ddr", "CHEK1": "ddr", "CDK12": "ddr",
    # Replication-stress / G2-M dependency routed to rss
    "PKMYT1": "rss",
    # Immune / antigen presentation → io
    "STAT1": "io", "B2M": "io", "TAP1": "io", "JAK1": "io", "JAK2": "io",
}

# Fallback: SL partners not in the explicit map still route to `ddr` when the query
# gene was a DDR gene (DDR-centric default). Non-DDR query genes with unmapped
# partners contribute no axis (conservative — no unsupported cross-ref).


class MatchPatientRequest(BaseModel):
    """Request payload for POST /api/v1/trials/match_patient."""
    mutations: List[str] = Field(
        default_factory=list,
        description='Variant tokens, e.g. ["BRCA1 c.68_69del", "TP53 R175H"].',
    )
    biomarkers: Dict[str, str] = Field(
        default_factory=dict,
        description='Biomarker → value, e.g. {"MSI": "MSI-H", "PD_L1": ">=50%"}.',
    )
    cancer_type: Optional[str] = Field(
        None, description="Lineage / subtype hint for SL cohort selection (optional)."
    )
    top_k: int = Field(3, ge=1, le=25, description="Number of top trial matches to return.")
    enable_sl: bool = Field(
        True, description="Run SL enrichment for DDR/TSG LOF genes (default true)."
    )
    top_n_partners: int = Field(
        10, ge=1, le=50, description="Max SL partners to consider per gene."
    )


def _classify_token_consequence(gene: str, token: str) -> str:
    """Classify a raw variant token into an SL mutation_type WITHOUT constructing a
    full SyntheticLethalityRequest.

    Mirrors the precedence in request_parse.derive_mutation_type + the flag rules in
    EssentialityScorer._get_variant_flags, applied to the HGVS suffix of the token:

        truncating / frameshift / splice / nonsense  -> loss_of_function
        known hotspot (activating)                    -> any_mutation
        missense-only (VUS-like)                      -> any_mutation
        no variant detail                             -> loss_of_function

    We deliberately reuse the engine's own hotspot table so the LOF-vs-hotspot call is
    identical to the SL engine's, rather than a parallel heuristic.
    """
    # Strip the leading gene symbol to isolate the variant descriptor.
    rest = token.strip()
    if rest.upper().startswith(gene.upper()):
        rest = rest[len(gene):].strip()
    rest = rest.lstrip(":").strip()
    if not rest:
        return "loss_of_function"  # bare gene symbol → LOF default (matches engine)

    lc = rest.lower()

    # Frameshift / nonsense / truncating / splice indicators → LOF
    if ("fs" in lc) or ("frameshift" in lc):
        return "loss_of_function"
    if ("*" in rest) or ("ter" in lc) or ("stop" in lc):
        return "loss_of_function"
    if ("splice" in lc):
        return "loss_of_function"
    # HGVS-c indels that are frameshifting (del/ins/dup without explicit inframe) → LOF
    if lc.startswith("c.") and any(k in lc for k in ("del", "ins", "dup")) and "inframe" not in lc:
        return "loss_of_function"

    # Known activating hotspot → any_mutation (EXCLUDED from LOF-only scope).
    try:
        from api.services.synthetic_lethality.essentiality_scorer import HOTSPOT_MUTATIONS
        for h in HOTSPOT_MUTATIONS.get(gene.upper(), []):
            if h in rest:
                return "any_mutation"
    except Exception:
        pass

    # Anything else that looks like a protein missense (e.g. "R175H", "p.H1047R") → any_mutation
    # (VUS-like; not LOF).
    return "any_mutation"


def _derive_lof_genes(mutations: List[str]) -> List[Dict[str, str]]:
    """Identify which parsed genes qualify for SL analysis (DDR/TSG + LOF-consequence).

    Trigger scope (per resolved design): DDR/TSG genes with a loss-of-function (or
    homozygous-deletion) consequence ONLY. Hotspot/missense (any_mutation) and
    oncogene GOF are excluded — SL is a loss-of-function relationship and querying
    ALL mutations dilutes the signal.
    """
    from api.services.trials.patient_vector_translator import _parse_gene

    qualifying: List[Dict[str, str]] = []
    seen = set()
    for tok in mutations:
        gene = _parse_gene(tok)
        if not gene or gene in seen:
            continue
        seen.add(gene)
        if gene not in _SL_TRIGGER_GENES:
            continue
        mut_type = _classify_token_consequence(gene, tok)
        # DDR/TSG scope is LOF-only.
        if mut_type in ("loss_of_function", "homozygous_deletion"):
            qualifying.append({"gene": gene, "token": tok, "mutation_type": mut_type})
    return qualifying


def _run_sl_for_gene(gene: str, mutation_type: str, cancer_type: Optional[str],
                     top_n_partners: int) -> Dict[str, Any]:
    """Run the SL engine for one gene; return positive partners + provenance.

    Returns a dict:
        {gene, positive_partners: [{gene, delta_dependency, fdr, axis}], scope,
         fell_back, error?}
    "Positive" partner = mutant-more-dependent (delta_dependency < 0) AND fdr within
    the engine's reported cutoff. Tier is DERIVED from the engine's own thresholds,
    not invented here.
    """
    from api.services.synthetic_lethality.v3.core.models import SLQueryInput, MutationType
    from api.services.synthetic_lethality.v3.core.orchestrator import run_sl_analysis
    from api.services.synthetic_lethality.v3.core.config import get_settings

    cfg = get_settings()

    mt = MutationType.LOF if mutation_type == "loss_of_function" else MutationType.HOMDEL
    query = SLQueryInput(
        gene=gene,
        mutation_type=mt,
        cancer_type=cancer_type,
        top_n_partners=top_n_partners,
    )
    result = run_sl_analysis(query)

    fdr_cut = float(getattr(cfg, "fdr_threshold", 0.25))
    delta_cut = float(getattr(cfg, "delta_dep_threshold", 0.15))

    positives: List[Dict[str, Any]] = []
    for p in result.sl_partners:
        # Vulnerability = mutant cells MORE dependent on the partner (negative delta),
        # passing the engine's report thresholds.
        if p.delta_dependency < 0 and abs(p.delta_dependency) >= delta_cut and p.fdr <= fdr_cut:
            axis = _SL_PARTNER_AXIS.get(p.gene.upper())
            if axis is None and gene in _DDR_GENES:
                axis = "ddr"  # DDR-centric default for unmapped partners of DDR queries
            positives.append({
                "gene": p.gene,
                "delta_dependency": round(p.delta_dependency, 4),
                "fdr": round(p.fdr, 4),
                "n_mut": p.n_mut,
                "n_wt": p.n_wt,
                "axis": axis,
            })
    ctx = result.input_context
    return {
        "gene": gene,
        "positive_partners": positives,
        "scope": getattr(ctx.scope, "value", str(ctx.scope)),
        "fell_back_to_pan_cancer": bool(ctx.fell_back_to_pan_cancer),
        "disease_n_mut_lines": ctx.disease_n_mut_lines,
        "n_mut_lines": ctx.n_mut_lines,
        "n_wt_lines": ctx.n_wt_lines,
        "tier_rule": f"delta_dependency<0 AND |delta|>={delta_cut} AND fdr<={fdr_cut}",
    }


@router.post("/api/v1/trials/match_patient")
async def match_patient(request: MatchPatientRequest) -> Dict[str, Any]:
    """
    Match a patient's molecular profile to the Elite Registry by mechanistic fit
    (PATH A, signed) and cross-reference the matches against an independent
    synthetic-lethality analysis of the patient's DDR/TSG loss-of-function genes.

    Response envelope:
        patient_vector, matches[], synthetic_lethality{}, provenance{}
    """
    t0 = time.perf_counter()

    # ── 1. Translate profile → 8D patient mechanism vector ──────────────────
    from api.services.trials.patient_vector_translator import translate_profile

    tr = translate_profile(mutations=request.mutations, biomarkers=request.biomarkers)
    if tr.is_zero:
        raise HTTPException(
            status_code=422,
            detail=(
                "Patient profile translated to an all-zero mechanism vector "
                "(no recognized driver genes or actionable biomarkers). "
                f"Unmapped tokens: {tr.unmapped_tokens}"
            ),
        )

    # ── 2. Load registry + PATH-A fit ranking ───────────────────────────────
    from api.services.trials.elite_registry_loader import load_registry, registry_info
    from api.services.trials.mechanism_matcher import match_patient_to_trials

    try:
        registry = load_registry()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Elite Registry unavailable: {e}")

    matches = match_patient_to_trials(tr.vector, registry, top_k=request.top_k)

    # ── 3. SL enrichment (DDR/TSG LOF-only) ──────────────────────────────────
    sl_block: Dict[str, Any] = {
        "enabled": bool(request.enable_sl),
        "trigger_scope": "DDR/TSG loss-of-function only",
        "genes_analyzed": [],
        "per_gene": [],
        "vulnerability_axes": {},   # axis -> [partner genes], the SL-flagged axes
        "status": "not_run",
    }
    sl_axes: Dict[str, List[str]] = {}

    if request.enable_sl:
        qualifying = _derive_lof_genes(request.mutations)
        sl_block["genes_analyzed"] = [q["gene"] for q in qualifying]
        if not qualifying:
            sl_block["status"] = "no_qualifying_genes"
        else:
            per_gene = []
            any_ok = False
            for q in qualifying:
                try:
                    r = _run_sl_for_gene(
                        q["gene"], q["mutation_type"], request.cancer_type,
                        request.top_n_partners,
                    )
                    per_gene.append(r)
                    any_ok = True
                    for p in r["positive_partners"]:
                        ax = p.get("axis")
                        if ax:
                            sl_axes.setdefault(ax, [])
                            if p["gene"] not in sl_axes[ax]:
                                sl_axes[ax].append(p["gene"])
                except Exception as e:
                    logger.warning(f"SL analysis failed for {q['gene']}: {e}")
                    per_gene.append({"gene": q["gene"], "error": str(e)})
            sl_block["per_gene"] = per_gene
            sl_block["vulnerability_axes"] = sl_axes
            sl_block["status"] = "ok" if any_ok else "engine_unavailable"
            if not any_ok:
                # Most common cause: DepMap data not hydrated in this environment.
                sl_block["note"] = (
                    "SL engine could not complete for any gene (commonly: DepMap "
                    "data not hydrated). PATH-A matches are unaffected; SL cross-ref "
                    "was skipped."
                )

    # ── 4. DDR-centric per-trial cross-reference ─────────────────────────────
    # Tag each returned trial as SL-corroborated when its MoA is nonzero on an axis
    # the patient's SL analysis flagged as a vulnerability.
    match_out: List[Dict[str, Any]] = []
    for m in matches:
        corroborating_axes = []
        for ax, partners in sl_axes.items():
            tv = float(m.trial_vector.get(ax, 0.0) or 0.0)
            if tv > 0.0:
                corroborating_axes.append({
                    "axis": ax,
                    "trial_weight": tv,
                    "sl_partners": partners,
                })
        match_out.append({
            "trial_id": m.trial_id,
            "fit_score": m.fit_score,
            "primary_moa": m.primary_moa,
            "disease": m.disease,
            "title": m.title,
            "mechanism_rationale": m.mechanism_rationale,
            "overlapping_axes": m.overlapping_axes,
            "trial_vector": m.trial_vector,
            "sl_corroborated": len(corroborating_axes) > 0,
            "sl_corroboration": corroborating_axes,
        })

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    return {
        "status": "success",
        "patient_vector": tr.vector,
        "parsed_genes": tr.parsed_genes,
        "unmapped_tokens": tr.unmapped_tokens,
        "matches": match_out,
        "synthetic_lethality": sl_block,
        "provenance": {
            "ranker_formula": "PATH A (signed): clip((patient·trial)/||trial||, 0, 1)",
            "path_b_prohibited": True,
            "axis_space": ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"],
            "sl_trigger_genes": {"ddr": sorted(_DDR_GENES), "tsg": sorted(_TSG_GENES)},
            "sl_cross_ref_map": _SL_PARTNER_AXIS,
            "registry": registry_info(),
            "processing_time_ms": elapsed_ms,
            "research_use_only": True,
        },
    }
