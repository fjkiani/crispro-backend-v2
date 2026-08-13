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


# ---------------------------------------------------------------------------
# Non-ovarian Therapy-Fit axes (pan-tumor expansion).
#
# These axes extend the SPE / Therapy-Fit contract beyond the ovarian program
# into tumor types where authorized comparator-arm data (Project Data Sphere)
# supplies a usable serum-marker kinetics substrate. They follow the SAME
# honest-absence discipline as NOT_IMPLEMENTED_AXES: a first-class, machine-
# readable key is ALWAYS emitted; a numeric score is NEVER fabricated.
#
# Two distinct maturity states are represented:
#
#   NOT_YET_CALIBRATED — a metric IS defined and a single-trial RUO prototype
#       has been computed on real comparator-arm data (directionally coherent,
#       computable), but there is NO multi-trial calibration and NO pre-
#       registered external holdout. `score` stays None: a single-trial
#       internal-consistency AUROC is NOT a calibrated, deployable score, and
#       emitting one as the axis value would misrepresent maturity. The
#       prototype evidence is carried in a `prototype` sub-block for provenance
#       only.
#
#   NOT_IMPLEMENTED — the tumor type/marker is data-feasible in the authorized
#       source (marker present as real lab values) but NO metric prototype has
#       been built yet; `data_needed` names exactly what would unlock it.
#
# DO NOT promote any of these to a numeric `score` without a defined metric +
# multi-trial calibration + a frozen pre-registered holdout clearing the gate.
# ---------------------------------------------------------------------------
_THERAPY_FIT_AXES_V3: Dict[str, Dict[str, Any]] = {
    "CRC_CEA_KINETICS": {
        "status": "NOT_YET_CALIBRATED",
        "label": "Colorectal CEA Kinetics Therapy-Fit",
        "tumor": "colorectal",
        "biomarker": "CEA",
        "score": None,
        "reason": (
            "A CEA elimination-rate metric is defined and a single-trial RUO "
            "prototype has been computed on authorized comparator-arm data. It "
            "is directionally coherent (faster on-treatment CEA clearance tracks "
            "RECIST response, mirroring the CA-125/KELIM elimination-rate "
            "paradigm) but is NOT calibrated across trials and has NO pre-"
            "registered external holdout, so no deployable score is emitted."
        ),
        "definition_needed": (
            "Lock a pre-registered landmark design (e.g. week-8 CEA elimination "
            "rate -> subsequent PFS/OS) with explicit decision thresholds, so "
            "the axis is anchored to pre-treatment / early-treatment information "
            "rather than to on-treatment tumor-burden dynamics measured over the "
            "same window as the endpoint."
        ),
        "data_needed": (
            "Pool >=2-3 independent colorectal comparator-arm trials for multi-"
            "trial calibration and a frozen holdout; the prototype used a single "
            "trial only. See spe_production_evidence_wall/pan_tumor_therapy_fit/."
        ),
        "prototype": {
            "axis_id": "pds_cea_kinetics_crc_v0_ruo",
            "spec_sha256": "db7449a71adaa13ef2c5cd5262635dc45f1a6fe37c99b75dc00c974e11a60413",
            "metric": "cea_elim_rate (-slope of ln(CEA) vs week over <=25wk early window)",
            "n": 857,
            "single_trial_auroc_oof": 0.747,
            "single_trial_auroc_ci95": [0.715, 0.779],
            "evidence_class": (
                "single-trial internal-consistency check on RUO comparator-arm "
                "data; NOT a validation, NOT a calibrated score"
            ),
            "source": "Project Data Sphere colorectal comparator arm (no ovarian, no AOCS/TCGA)",
        },
        "ruo": True,
    },
    "PROSTATE_PSA_KINETICS": {
        "status": "NOT_IMPLEMENTED",
        "label": "Prostate PSA Kinetics Therapy-Fit",
        "tumor": "prostate",
        "biomarker": "PSA",
        "score": None,
        "reason": (
            "PSA is confirmed present as real serum lab values in authorized "
            "prostate comparator-arm data, so the axis is data-feasible, but no "
            "PSA-kinetics metric or prototype has been built in this codebase yet."
        ),
        "definition_needed": (
            "A pre-registered PSA-kinetics metric (e.g. PSA decline slope / PSA "
            "response by consensus criteria, or a PSA doubling-time band) with "
            "explicit thresholds and a landmark anchor."
        ),
        "data_needed": (
            "Longitudinal PSA + response/PFS/OS from prostate comparator-arm "
            "trials (feasible in the authorized source); build and freeze a "
            "prototype before any predictive language."
        ),
        "ruo": True,
    },
    "LUNG_LDH_KINETICS": {
        "status": "NOT_IMPLEMENTED",
        "label": "Lung LDH Kinetics Therapy-Fit",
        "tumor": "lung",
        "biomarker": "LDH",
        "score": None,
        "reason": (
            "LDH is present as a generic serum lab value across authorized lung "
            "comparator-arm data (NSCLC and SCLC), making a generic burden-"
            "kinetics axis data-feasible, but no metric or prototype exists yet. "
            "LDH is a non-specific prognostic marker, not a lung-specific tumor "
            "antigen; any PSA co-listed under a lung lab panel is a false-positive "
            "and is explicitly excluded."
        ),
        "definition_needed": (
            "A pre-registered LDH-kinetics metric with explicit thresholds, "
            "scoped as a generic tumor-burden proxy rather than a lineage-specific "
            "marker."
        ),
        "data_needed": (
            "Longitudinal LDH + response/PFS/OS from lung comparator-arm trials; "
            "build and freeze a prototype before any predictive language."
        ),
        "ruo": True,
    },
    "BREAST_MARKER_KINETICS": {
        "status": "NOT_IMPLEMENTED",
        "label": "Breast Serum-Marker Kinetics Therapy-Fit",
        "tumor": "breast",
        "biomarker": None,
        "score": None,
        "reason": (
            "Breast comparator-arm data supplies endpoints and generic labs but "
            "no canonical serum tumor marker (CA 15-3 / CA 27-29) was auto-"
            "confirmed as a real lab value in the authorized source, so a marker-"
            "specific kinetics axis is deferred rather than prototyped."
        ),
        "definition_needed": (
            "First confirm a canonical breast serum marker (CA 15-3 / CA 27-29) "
            "as longitudinal lab values, then define a pre-registered kinetics "
            "metric with thresholds."
        ),
        "data_needed": (
            "Breast comparator-arm trials carrying longitudinal CA 15-3 / CA 27-29 "
            "with matched response/PFS/OS; marker presence must be confirmed "
            "before an axis is built."
        ),
        "ruo": True,
    },
}


# ---------------------------------------------------------------------------
# Zeta-Core v4 universal tumor-marker kinetics — ADDITIVE contract overlay.
#
# The v4 engine (api/services/tumor_marker_kinetics/) is the single source of
# truth for the four registered kinetics axes. It is merged ON TOP of the v3
# literals above rather than replacing them, so that:
#
#   * every v3 axis key that a consumer may already read stays present;
#   * the v3 CRC single-trial `prototype` block is preserved verbatim as
#     provenance, and the superseded v3 `status` is preserved as
#     `legacy_status`;
#   * `LUNG_LDH_KINETICS` and `BREAST_MARKER_KINETICS` are NOT deleted and NOT
#     aliased onto the new axes. LDH is a non-specific burden proxy, not
#     CYFRA 21-1, and the v3 breast axis never named a specific analyte. They
#     are retained with an explicit `superseded_by` pointer instead.
#
# Score stays None on every axis: the v4 serializer forces every fail-closed
# numeric key to null because `CALIBRATED_AXIS_STATUSES` is empty.
# ---------------------------------------------------------------------------
from api.services.tumor_marker_kinetics.registry import (  # noqa: E402
    LEGACY_AXIS_SUPERSESSION as _TMK_LEGACY_SUPERSESSION,
)
from api.services.tumor_marker_kinetics.serializer import (  # noqa: E402
    assert_no_prohibited_claims as _tmk_assert_no_prohibited_claims,
    serialize_axis_contract as _tmk_serialize_axis_contract,
)

TUMOR_MARKER_KINETICS_CONTRACT: Dict[str, Any] = _tmk_serialize_axis_contract()


def _merge_v4_marker_kinetics_axes(
    v3_axes: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Overlay the v4 kinetics axes on the v3 literals without dropping keys."""
    import copy

    merged: Dict[str, Dict[str, Any]] = copy.deepcopy(v3_axes)
    for axis_id, v4_entry in TUMOR_MARKER_KINETICS_CONTRACT["axes"].items():
        entry = copy.deepcopy(v4_entry)
        legacy = merged.get(axis_id)
        if legacy is not None:
            entry["legacy_status"] = legacy.get("status")
            if legacy.get("prototype"):
                # v3 single-trial prototype retained as provenance only.
                entry["prototype"] = copy.deepcopy(legacy["prototype"])
        merged[axis_id] = entry

    for legacy_id, successor in _TMK_LEGACY_SUPERSESSION.items():
        if legacy_id in merged:
            merged[legacy_id]["superseded_by"] = successor
            merged[legacy_id]["separate_marker_note"] = (
                f"{legacy_id} is retained for backward compatibility and is a "
                f"distinct analyte from {successor}; the two must not be aliased "
                "or pooled."
            )

    for entry in merged.values():
        if "score" in entry and entry["score"] is not None:
            raise RuntimeError("a Therapy-Fit axis attempted to emit a non-null score")
    _tmk_assert_no_prohibited_claims(merged)
    return merged


THERAPY_FIT_AXES: Dict[str, Dict[str, Any]] = _merge_v4_marker_kinetics_axes(
    _THERAPY_FIT_AXES_V3
)


def _not_implemented_axes() -> Dict[str, Dict[str, Any]]:
    """Return a deep-ish copy so per-response mutation never leaks into the module constant.

    Merges the two mandatory ovarian contract axes (NOT_IMPLEMENTED_AXES) with the
    pan-tumor Therapy-Fit axes (THERAPY_FIT_AXES). Nested dict/list values are
    deep-copied so per-response mutation can never corrupt the module constants.
    """
    import copy

    merged: Dict[str, Dict[str, Any]] = {}
    for src in (NOT_IMPLEMENTED_AXES, THERAPY_FIT_AXES):
        for k, v in src.items():
            merged[k] = copy.deepcopy(v)
    return merged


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
