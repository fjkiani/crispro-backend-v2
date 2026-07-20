"""v3 orchestrator dict → v2 SyntheticLethalityResult (matrix-gated drugs)."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Set

logger = logging.getLogger(__name__)

from ..models import (
    AIExplanation,
    DrugRecommendation,
    GeneEssentialityScore,
    PathwayAnalysis,
    PathwayStatus,
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    EssentialityLevel,
    SLOptions,
)

from .constants import BRIDGE_ENGINE_ID, MATRIX_POSITIVE_TIERS, NEGATIVE_TIER
from .matrix import (
    all_evidence_matrix_rows_negative,
    combinatorial_override,
    format_matrix_verdict_lines,
    matrix_axis_tiers,
    matrix_negative_blocks_drug,
    matrix_rows_by_axis,
    multimodal_tier_to_v2,
    normalize_axis_key,
    pair_candidate_axis,
    pair_matrix_tier,
    rationale_from_matrix_row,
    row_axis_key,
    tier_allows_drug_recommendation,
)
from .request_parse import disease_from_cancer_type
from .serialization import extract_evidence_matrix_dict


# ---------------------------------------------------------------------------
# First-class contract axes that are declared but NOT yet backed by any engine.
#
# These two axes were requested as mandatory Tumor Board output fields
# (IMMUNE_ACCESS = "TME Access Index", PLATINUM_WINDOW = "Platinum Window").
# As of this contract version there is NO engine, definition, or validated
# cohort computing either score anywhere in the codebase. Rather than (a)
# silently omitting the keys — which the UI cannot distinguish from a transient
# bug — or (b) fabricating a numeric score with no scientific basis, the
# contract emits them as first-class keys with an explicit, machine-readable
# NOT_IMPLEMENTED status. This guarantees the Tumor Board UI always receives a
# definite "axis absent, and here is exactly what it would take to build it"
# signal instead of a missing field.
#
# DO NOT populate these with a heuristic/placeholder number. Promotion to a
# real value requires a defined metric + a validated cohort clearing frozen
# thresholds (see docs/audits/TARGET_TO_CLINICAL_ROADMAP.md).
# ---------------------------------------------------------------------------
NOT_IMPLEMENTED_AXES: Dict[str, Dict[str, Any]] = {
    "IMMUNE_ACCESS": {
        "status": "NOT_IMPLEMENTED",
        "label": "TME Access Index",
        "score": None,
        "reason": (
            "No engine computes a TME Access Index. No metric definition and "
            "no validated cohort exist in this codebase for this axis."
        ),
        "definition_needed": (
            "A quantitative, pre-registered TME accessibility metric (e.g., "
            "deconvolved CD8+ T-cell infiltration / exclusion score) with an "
            "explicit numeric range and decision thresholds."
        ),
        "data_needed": (
            "Bulk or single-cell RNA-seq (or multiplex IF) from a platinum-"
            "treated HGSOC cohort with matched outcomes; see "
            "docs/audits/VALIDATION_DEFICIT_REPORTS.md (DEFICIT-03/04)."
        ),
        "ruo": True,
    },
    "PLATINUM_WINDOW": {
        "status": "NOT_IMPLEMENTED",
        "label": "Platinum Window",
        "score": None,
        "reason": (
            "No engine computes a Platinum Window. No metric definition and "
            "no validated cohort exist in this codebase for this axis."
        ),
        "definition_needed": (
            "A defined platinum-sensitivity-window metric (e.g., predicted "
            "platinum-free interval band) with explicit thresholds; must be "
            "distinct from the quarantined AOCS max-Evo2 S candidate."
        ),
        "data_needed": (
            "An independent platinum-treated HGSOC cohort with platinum-free "
            "interval / PFI labels; see docs/audits/VALIDATION_DEFICIT_REPORTS.md "
            "(DEFICIT-01/02) and the exact n-counts required to clear the gate."
        ),
        "ruo": True,
    },
}


def _not_implemented_axes() -> Dict[str, Dict[str, Any]]:
    """Return a deep-ish copy so per-response mutation never leaks into the module constant."""
    return {k: dict(v) for k, v in NOT_IMPLEMENTED_AXES.items()}


def translate_to_v2_single(
    r_dict: Dict[str, Any],
    request: SyntheticLethalityRequest,
    primary_gene: str,
    cancer_type: str,
    elapsed_ms: int,
) -> SyntheticLethalityResult:
    opts = request.options or SLOptions()
    core_sl_empty = bool(r_dict.get("core_sl_empty"))
    mm_fallback = r_dict.get("multimodal_fallback_reason")
    mm_entry = r_dict.get("multimodal_entrypoint")

    provenance: Dict[str, Any] = {
        "engine": BRIDGE_ENGINE_ID,
        "source": "multimodal" if core_sl_empty else "core",
        "ruo": True,
        "disclaimer": "Research use only. Not validated for clinical decision-making.",
        "status": "success",
        "primary_sl_gene": primary_gene,
        "cancer_type": cancer_type,
        "evo2": {
            "evo2_used": False,
            "reason": "pending_patient_variant_merge",
            "v2_style_evo2_receipt": "pending_merge",
            "note": (
                "v3 matrix + DepMap partners; patient-variant Evo2 receipts merge step runs after translate"
            ),
        },
        # First-class contract axes. Always present. Currently unbacked by any
        # engine -> emitted with explicit NOT_IMPLEMENTED status (never a
        # fabricated score). See NOT_IMPLEMENTED_AXES above.
        "axes": _not_implemented_axes(),
    }
    if mm_fallback:
        provenance["fallback_reason"] = mm_fallback
    if mm_entry:
        provenance["multimodal_entrypoint"] = mm_entry

    em = extract_evidence_matrix_dict(r_dict)
    if em:
        em["query_gene"] = primary_gene
        provenance["evidence_matrix"] = em

    axis_tiers = matrix_axis_tiers(em)
    rows_by_axis = matrix_rows_by_axis(em)
    combo_vulns = list(em.get("combination_vulnerabilities") or [])

    essentiality_scores: List[GeneEssentialityScore] = []
    essential_pathways_dict: Dict[str, PathwayAnalysis] = {}
    for partner in r_dict.get("sl_partners") or []:
        gene = partner.get("gene", "")
        score = abs(float(partner.get("delta_dependency", 0.0)))
        pathway = " / ".join(partner.get("pathway", [])) if partner.get("pathway") else ""
        if pathway:
            if pathway not in essential_pathways_dict:
                essential_pathways_dict[pathway] = PathwayAnalysis(
                    pathway_name=pathway,
                    pathway_id=pathway.upper().replace(" ", "_"),
                    status=PathwayStatus.FUNCTIONAL,
                    genes_affected=[],
                    disruption_score=0.8,
                    description="Identified as synthetic lethal dependency (v3 partner).",
                )
            if gene and gene not in essential_pathways_dict[pathway].genes_affected:
                essential_pathways_dict[pathway].genes_affected.append(gene)

        essentiality_scores.append(
            GeneEssentialityScore(
                gene=gene,
                essentiality_score=min(1.0, score + 0.35),
                essentiality_level=(
                    EssentialityLevel.HIGH if score > 0.3 else EssentialityLevel.MODERATE
                ),
                sequence_disruption=0.0,
                pathway_impact=pathway,
                functional_consequence=f"Mutation-specific delta dep: {score:.2f}",
                flags={
                    "v3_engine": True,
                    "ruo": True,
                    "evo2_used": False,
                },
            )
        )

    recommended_drugs: List[DrugRecommendation] = []
    axes_from_pairs: Set[str] = set()

    for pair in r_dict.get("gene_drug_pairs") or []:
        axis_key = pair_candidate_axis(pair)
        ak = normalize_axis_key(axis_key)
        tier = pair_matrix_tier(ak, axis_tiers)
        override = combinatorial_override(ak, tier, combo_vulns, pair)

        eff_tier = tier
        override_rationale = None
        if override:
            override_rationale, eff_tier = override

        if not tier_allows_drug_recommendation(eff_tier):
            continue

        conf_mm, ev_tier_str = multimodal_tier_to_v2(eff_tier)
        if conf_mm <= 0 or not ev_tier_str:
            continue

        drug_name = pair.get("drug_name", "")
        drug_class_raw = pair.get("drug_class", "")
        drug_class = drug_class_raw.value if hasattr(drug_class_raw, "value") else str(drug_class_raw or "")
        ext = pair.get("external_evidence") or {}
        target_pathway = " / ".join(ext.get("primary_targets", []) or [])

        row = rows_by_axis.get(ak, {})
        rationale = rationale_from_matrix_row(
            row, ak, eff_tier, ev_tier_str, override_rationale
        )
        matrix_mech = (row.get("mechanism") or "").strip()

        recommended_drugs.append(
            DrugRecommendation(
                drug_name=drug_name,
                drug_class=drug_class,
                target_pathway=target_pathway,
                confidence=conf_mm,
                evidence_tier=ev_tier_str,
                fda_approved=(ext.get("max_phase", 0) == 4),
                mechanism=matrix_mech or "",
                rationale=rationale,
                clinical_context="Gated by evidence matrix (RUO)",
                approval_status="Approved" if ext.get("max_phase", 0) == 4 else "Investigational",
                matrix_axis=ak,
                override_reason=override_rationale,
            )
        )
        axes_from_pairs.add(ak)

    matrix_only_added = False
    for row in em.get("rows") or []:
        axis_key = row_axis_key(row)
        if not axis_key or axis_key in axes_from_pairs:
            continue
        tier = row.get("recommendation_tier") or "Unknown"
        if tier not in MATRIX_POSITIVE_TIERS:
            continue
        conf_mm, ev_tier_str = multimodal_tier_to_v2(tier)
        if conf_mm <= 0 or not ev_tier_str:
            continue
        label = row.get("axis_label") or axis_key
        mech = row.get("mechanism") or ""
        rationale = rationale_from_matrix_row(
            row if isinstance(row, dict) else {},
            axis_key,
            tier,
            ev_tier_str,
            None,
        )
        recommended_drugs.append(
            DrugRecommendation(
                drug_name=label,
                drug_class=axis_key,
                target_pathway=mech[:200] if mech else "",
                confidence=conf_mm,
                evidence_tier=ev_tier_str,
                fda_approved=False,
                mechanism=mech,
                rationale=rationale,
                clinical_context="Evidence matrix axis supplement (RUO); core pairs did not cover this axis.",
                approval_status="Investigational",
                matrix_axis=axis_key,
                override_reason=None,
            )
        )
        matrix_only_added = True

    recommended_drugs = [d for d in recommended_drugs if not matrix_negative_blocks_drug(d, axis_tiers)]
    n_after_matrix_blocks = len(recommended_drugs)
    # Stale / alternate engines may emit drugs with no matrix_axis while every matrix row is negative.
    all_matrix_rows_negative = all_evidence_matrix_rows_negative(em)
    if all_matrix_rows_negative:
        recommended_drugs = [d for d in recommended_drugs if d.override_reason]
    if os.getenv("SL_DEBUG_WIRE", "").strip().lower() in ("1", "true", "yes"):
        logger.info(
            "SL_DEBUG_WIRE translate file=%s matrix_axis_tiers=%s n_after_matrix_negative_blocks=%s "
            "all_matrix_rows_negative=%s n_final=%s",
            __file__,
            axis_tiers,
            n_after_matrix_blocks,
            all_matrix_rows_negative,
            len(recommended_drugs),
        )

    if matrix_only_added and not core_sl_empty:
        provenance["multimodal_axis_supplement"] = True

    essentiality_scores.sort(key=lambda x: x.essentiality_score, reverse=True)
    recommended_drugs.sort(key=lambda d: d.confidence, reverse=True)

    sl_detected = len(recommended_drugs) > 0

    suggested = None
    if recommended_drugs:
        top = recommended_drugs[0]
        suggested = f"{top.drug_name} ({top.drug_class})"

    disease_out = disease_from_cancer_type(cancer_type, request.disease)

    gating: Dict[str, Any] = {
        "primary_sl_gene": primary_gene,
        "request_genes": [m.gene for m in request.mutations if m.gene],
        "matrix_axis_tiers": axis_tiers,
        "negative_tier_literal": NEGATIVE_TIER,
        "combinatorial_vulnerabilities_n": len(combo_vulns),
        "core_sl_empty": core_sl_empty,
        "multimodal_fallback_reason": mm_fallback,
        "multimodal_entrypoint": mm_entry,
    }

    matrix_block = format_matrix_verdict_lines(em)
    narrative = (
        f"Query gene {primary_gene} ({cancer_type}). Evidence matrix tiers (authority for drug gating):\n"
        f"{matrix_block}\n"
    )
    if sl_detected:
        narrative += f"Gated therapeutic hypotheses (n={len(recommended_drugs)}): aligned with non-negative matrix tiers or documented combinatorial override.\n"
    else:
        narrative += (
            "No gated drug recommendations: all mapped drug axes are "
            f"`{NEGATIVE_TIER}` without auditable combinatorial override.\n"
        )

    template_explanation = None
    if opts.include_explanations:
        template_explanation = AIExplanation(
            audience="clinician",
            summary=narrative[:500] + ("…" if len(narrative) > 500 else ""),
            full_explanation=narrative,
            key_points=[],
            provider="template",
        )

    return SyntheticLethalityResult(
        patient_id=request.patient_id,
        disease=disease_out,
        synthetic_lethality_detected=sl_detected,
        double_hit_description=(
            f"{primary_gene} + top dependency context (matrix-gated)"
            if sl_detected
            else None
        ),
        essentiality_scores=essentiality_scores[:10],
        broken_pathways=[],
        essential_pathways=list(essential_pathways_dict.values()),
        recommended_drugs=recommended_drugs[:10],
        suggested_therapy=suggested,
        explanation=template_explanation,
        calculation_time_ms=elapsed_ms,
        evo2_used=False,
        provenance=provenance,
        gating=gating,
    )


# Backward-compatible names for tests / internal callers
_translate_to_v2_single = translate_to_v2_single
