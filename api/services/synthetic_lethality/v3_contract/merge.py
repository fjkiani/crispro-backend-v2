"""Prefix essentiality_scores with patient-mutation Evo2 scores."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Set

from ..models import (
    GeneEssentialityScore,
    MutationInput,
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    SLOptions,
)

logger = logging.getLogger(__name__)

ANCHOR_GATE_SUPPRESSED = "EVO2_SUBTHRESHOLD_BENIGN_SUPPRESSED"
ANCHOR_GATE_NOT_ASSESSABLE = "EVO2_NOT_ASSESSABLE"
ANCHOR_GATE_PASS = "EVO2_ANCHOR_GATE_PASS"
ANCHOR_GATE_BA1_SUPPRESSED = "ACMG_BA1_COMMON_BENIGN_SUPPRESSED"
ANCHOR_GATE_CLINVAR_SUPPRESSED = "CLINVAR_BENIGN_REVIEWED_SUPPRESSED"
ANCHOR_GATE_SYNONYMOUS_SUPPRESSED = "SYNONYMOUS_NON_SPLICE_SUPPRESSED"
ACMG_BA1_AF = 0.01

_CANONICAL_SPLICE = (
    "splice_acceptor",
    "splice_donor",
    "canonical_splice",
    "splice_site",
)
_PREFILTER_REASONS = {
    ANCHOR_GATE_BA1_SUPPRESSED,
    ANCHOR_GATE_CLINVAR_SUPPRESSED,
    ANCHOR_GATE_SYNONYMOUS_SUPPRESSED,
}
_FAIL_CLOSED_GATE_REASONS = _PREFILTER_REASONS | {
    ANCHOR_GATE_SUPPRESSED,
    ANCHOR_GATE_NOT_ASSESSABLE,
}
_UNSCORABLE_FALLBACKS = {
    "no_signal",
    "indel_unscorable",
    "http_status_error",
}


def _score_flags(score: Optional[GeneEssentialityScore]) -> Dict[str, Any]:
    return dict((score.flags or {}) if score is not None else {})


def variant_is_truncating_lof(
    mutation: Optional[MutationInput],
    score: Optional[GeneEssentialityScore] = None,
) -> bool:
    flags = _score_flags(score)
    if flags.get("truncation") or flags.get("frameshift") or flags.get("splice"):
        return True
    consequence = str(getattr(mutation, "consequence", None) or "").lower()
    hgvs_p = str(getattr(mutation, "hgvs_p", None) or "").lower()
    if any(tok in consequence for tok in ("frameshift", "stop_gained", "nonsense", "truncat")):
        return True
    if any(tok in consequence for tok in _CANONICAL_SPLICE):
        return True
    if "fs" in hgvs_p or "*" in hgvs_p or "ter" in hgvs_p:
        return True
    return False


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _mutation_or_flag(mutation: Optional[MutationInput], score: Optional[GeneEssentialityScore], name: str) -> Any:
    if mutation is not None and hasattr(mutation, name):
        value = getattr(mutation, name)
        if value is not None and value != "":
            return value
    return _score_flags(score).get(name)


def _clinvar_significance_token(value: Any) -> str:
    token = str(value or "").strip().replace(" ", "_")
    lowered = token.lower()
    if lowered == "benign":
        return "Benign"
    if lowered == "likely_benign":
        return "Likely_benign"
    return token


def _has_splice_donor_or_acceptor(consequence: str) -> bool:
    return any(tok in consequence for tok in ("splice_donor", "splice_acceptor", "canonical_splice", "splice_site"))


def variant_benign_prefilter_reason(
    mutation: Optional[MutationInput],
    score: Optional[GeneEssentialityScore] = None,
) -> Optional[str]:
    """Fail-closed benign/common/synonymous suppressors. Missing AF/ClinVar fails open.

    Truncating LOF is handled by the caller before this pre-filter so frameshift,
    nonsense, and canonical splice alleles still rescue.
    """
    af = _optional_float(_mutation_or_flag(mutation, score, "gnomad_af"))
    if af is not None and af >= ACMG_BA1_AF:
        return ANCHOR_GATE_BA1_SUPPRESSED

    significance = _clinvar_significance_token(
        _mutation_or_flag(mutation, score, "clinvar_significance")
    )
    stars = _optional_int(_mutation_or_flag(mutation, score, "clinvar_review_stars"))
    if significance in {"Benign", "Likely_benign"} and stars is not None and stars >= 2:
        return ANCHOR_GATE_CLINVAR_SUPPRESSED

    consequence = str(getattr(mutation, "consequence", None) or "").lower()
    if "synonymous" in consequence and not _has_splice_donor_or_acceptor(consequence):
        return ANCHOR_GATE_SYNONYMOUS_SUPPRESSED
    return None


def variant_evo2_not_assessable(
    score: Optional[GeneEssentialityScore],
    *,
    evo2_disabled: bool,
) -> bool:
    """True when Evo2 produced no usable numeric score for this allele.

    Missing/null min_delta, DISABLE_EVO2, no_signal, and indel_unscorable are
    unassessable. A real numeric score below 7.0 nats is assessable-and-benign.
    """
    if evo2_disabled or score is None:
        return True
    flags = _score_flags(score)
    if flags.get("evo2_disabled"):
        return True
    if not flags.get("evo2_called"):
        return True
    nats = flags.get("evo2_delta_nats")
    if nats is None:
        return True
    try:
        float(nats)
    except (TypeError, ValueError):
        return True
    receipt = flags.get("evo2_receipt")
    if isinstance(receipt, dict):
        resp = receipt.get("response") if isinstance(receipt.get("response"), dict) else receipt
        if isinstance(resp, dict):
            if "min_delta" in resp and resp.get("min_delta") is None:
                return True
            prov = resp.get("provenance") if isinstance(resp.get("provenance"), dict) else {}
            fallback = str(prov.get("fallback") or resp.get("fallback") or "")
            if fallback in _UNSCORABLE_FALLBACKS:
                return True
    return False


def _suppress_reason_for_failed_variant(
    mutation: Optional[MutationInput],
    gene_scores: List[Optional[GeneEssentialityScore]],
    prefilter_reasons: List[Optional[str]],
    *,
    evo2_disabled: bool,
) -> str:
    pre = next((r for r in prefilter_reasons if r), None)
    if pre:
        return pre
    assessed_numeric = False
    any_unassessable = False
    for sc in gene_scores:
        if variant_evo2_not_assessable(sc, evo2_disabled=evo2_disabled):
            any_unassessable = True
        else:
            assessed_numeric = True
    if assessed_numeric:
        return ANCHOR_GATE_SUPPRESSED
    if any_unassessable:
        return ANCHOR_GATE_NOT_ASSESSABLE
    return ANCHOR_GATE_SUPPRESSED


def variant_passes_anchor_gate(
    mutation: Optional[MutationInput],
    score: Optional[GeneEssentialityScore],
    *,
    evo2_disabled: bool,
) -> bool:
    """Gate 1: allele may act as an SL anchor only with sequence disruption or LOF."""
    if variant_is_truncating_lof(mutation, score):
        return True
    if variant_benign_prefilter_reason(mutation, score):
        return False
    if evo2_disabled or score is None:
        return False
    flags = _score_flags(score)
    if not flags.get("evo2_called"):
        return False
    band = str(flags.get("evo2_disruption_band") or "")
    nats = flags.get("evo2_delta_nats")
    try:
        nats_f = float(nats) if nats is not None else 0.0
    except (TypeError, ValueError):
        nats_f = 0.0
    if band in {"HIGH_CONFIDENCE", "MODERATE_PROVISIONAL"}:
        return True
    if nats_f >= 7.0:
        return True
    return False


def evaluate_anchor_gate(
    request: SyntheticLethalityRequest,
    patient_scores: List[GeneEssentialityScore],
    *,
    evo2_disabled: bool,
) -> Dict[str, Any]:
    scores_by_gene: Dict[str, List[GeneEssentialityScore]] = {}
    for s in patient_scores:
        scores_by_gene.setdefault(str(s.gene or "").upper(), []).append(s)

    passing: List[str] = []
    suppressed: List[str] = []
    details: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for m in request.mutations or []:
        gene = str(m.gene or "").strip()
        if not gene:
            continue
        key = gene.upper()
        gene_scores = scores_by_gene.get(key) or [None]
        lof = any(variant_is_truncating_lof(m, sc) for sc in gene_scores)
        prefilter_reasons = [
            None if variant_is_truncating_lof(m, sc) else variant_benign_prefilter_reason(m, sc)
            for sc in gene_scores
        ]
        passed = any(
            variant_passes_anchor_gate(m, sc, evo2_disabled=evo2_disabled)
            for sc in gene_scores
        )
        suppress_reason = None
        if not passed:
            suppress_reason = _suppress_reason_for_failed_variant(
                m,
                gene_scores,
                prefilter_reasons,
                evo2_disabled=evo2_disabled,
            )
        details.append(
            {
                "gene": gene,
                "passed": passed,
                "lof": lof,
                "suppress_reason": suppress_reason,
                "bands": [
                    (_score_flags(sc).get("evo2_disruption_band") if sc is not None else None)
                    for sc in gene_scores
                ],
                "nats": [
                    (_score_flags(sc).get("evo2_delta_nats") if sc is not None else None)
                    for sc in gene_scores
                ],
            }
        )
        if key in seen:
            continue
        seen.add(key)
        if passed:
            passing.append(gene)
        else:
            suppressed.append(gene)

    if passing:
        gate = ANCHOR_GATE_PASS
    else:
        failed_reasons = [d.get("suppress_reason") for d in details if not d.get("passed")]
        if (
            failed_reasons
            and all(r == failed_reasons[0] for r in failed_reasons)
            and failed_reasons[0] in _FAIL_CLOSED_GATE_REASONS
        ):
            gate = str(failed_reasons[0])
        elif any(r == ANCHOR_GATE_NOT_ASSESSABLE for r in failed_reasons):
            # Mixed failures that include an unassessable allele must not be
            # flattened into a benign-passenger label.
            gate = ANCHOR_GATE_NOT_ASSESSABLE
        else:
            gate = ANCHOR_GATE_SUPPRESSED
    return {
        "anchor_gate": gate,
        "passing_genes": passing,
        "suppressed_genes": suppressed,
        "details": details,
        "evo2_disabled": bool(evo2_disabled),
    }


async def score_patient_mutations(
    request: SyntheticLethalityRequest,
    api_base: str,
) -> Dict[str, Any]:
    """Score every patient mutation once (Evo2 unless DISABLE_EVO2)."""
    from ..essentiality_scorer import EssentialityScorer, evo2_scoring_disabled

    opts = request.options or SLOptions()
    scorer = EssentialityScorer(api_base=api_base)
    try:
        scorer.timeout = float(os.getenv("SL_EVO_ESSENTIALITY_TIMEOUT_SECONDS", "60.0"))
    except Exception:
        scorer.timeout = 60.0
    disease = (request.disease or "").strip() or "ovarian_cancer"
    disabled = evo2_scoring_disabled()

    coord_resolution_receipt: Any = None
    mutations_for_scoring = list(request.mutations or [])
    if getattr(opts, "resolve_hgvs_to_grch38", True) and mutations_for_scoring:
        try:
            from api.services.variant_resolution import resolve_mutations as _resolve_mutations
            raw_dicts = [
                {
                    "gene": m.gene,
                    "hgvs_p": m.hgvs_p,
                    "hgvs_c": m.hgvs_c,
                    "consequence": m.consequence,
                    "chrom": m.chrom,
                    "pos": m.pos,
                    "ref": m.ref,
                    "alt": m.alt,
                }
                for m in mutations_for_scoring
            ]
            resolved_dicts, coord_resolution_receipt = await _resolve_mutations(raw_dicts, assembly="GRCh38")
            for m_obj, r_dict in zip(mutations_for_scoring, resolved_dicts):
                if isinstance(r_dict, dict):
                    if r_dict.get("chrom") and not m_obj.chrom:
                        m_obj.chrom = str(r_dict["chrom"])
                    if r_dict.get("pos") and not m_obj.pos:
                        m_obj.pos = int(r_dict["pos"])
                    if r_dict.get("ref") and not m_obj.ref:
                        m_obj.ref = str(r_dict["ref"])
                    if r_dict.get("alt") is not None and m_obj.alt is None:
                        m_obj.alt = str(r_dict["alt"])
                    if r_dict.get("consequence") and not m_obj.consequence:
                        m_obj.consequence = str(r_dict["consequence"])
        except Exception as exc:
            logger.warning("SL v3 upstream HGVS resolution failed (non-fatal): %s", exc)
            coord_resolution_receipt = {"error": str(exc)}

    patient_scores: List[GeneEssentialityScore] = []
    any_evo = False
    attempts: List[Dict[str, Any]] = []
    for m in mutations_for_scoring:
        if not m.gene:
            attempts.append(
                {
                    "gene": None,
                    "ok": False,
                    "reason": "missing_gene_on_mutation",
                    "evo2_receipt": None,
                }
            )
            continue
        try:
            s = await scorer.score(m, disease, model_id=opts.model_id)
        except Exception as exc:
            logger.warning("Evo2 essentiality merge skipped for %s: %s", m.gene, exc)
            attempts.append(
                {
                    "gene": m.gene,
                    "ok": False,
                    "error": str(exc),
                    "evo2_receipt": None,
                }
            )
            continue
        if disabled:
            s.flags = dict(s.flags or {})
            s.flags["evo2_called"] = False
            s.flags["evo2_disabled"] = True
        patient_scores.append(s)
        rec = (s.flags or {}).get("evo2_receipt") or {}
        attempts.append(
            {
                "gene": m.gene,
                "ok": bool(rec.get("ok")),
                "http_status": rec.get("http_status"),
                "reason": (rec.get("reason") or rec.get("error")),
                "evo2_receipt": rec if isinstance(rec, dict) else None,
            }
        )
        if s.flags.get("evo2_called"):
            any_evo = True

    return {
        "patient_scores": patient_scores,
        "attempts": attempts,
        "any_evo": bool(any_evo) and not disabled,
        "coord_resolution_receipt": coord_resolution_receipt,
        "mutations_for_scoring": mutations_for_scoring,
        "evo2_disabled": disabled,
    }


def apply_scored_patient_essentiality(
    result: SyntheticLethalityResult,
    request: SyntheticLethalityRequest,
    scored: Dict[str, Any],
) -> None:
    """Attach precomputed patient scores, pathway remap, and HeuristicController."""
    from ..essentiality_scorer import evo2_scoring_disabled

    patient_scores: List[GeneEssentialityScore] = list(scored.get("patient_scores") or [])
    attempts: List[Dict[str, Any]] = list(scored.get("attempts") or [])
    any_evo = bool(scored.get("any_evo"))
    disabled = bool(scored.get("evo2_disabled") or evo2_scoring_disabled())
    coord_resolution_receipt = scored.get("coord_resolution_receipt")

    prov = result.provenance or {}
    evo = dict(prov.get("evo2") or {})
    if request.mutations:
        if coord_resolution_receipt is not None:
            evo["coordinate_resolution"] = coord_resolution_receipt
        evo["patient_variant_scoring_attempts"] = attempts
        evo["evo2_used"] = bool(any_evo)
        evo["v2_style_evo2_receipt"] = "serialized_per_attempt_in_patient_variant_scoring_attempts"
        if disabled:
            evo["reason"] = "evo2_disabled"
            evo["note"] = "DISABLE_EVO2=true; SL skipped _score_variant_multi_core and Modal."
            evo["evo2_used"] = False
        elif any_evo:
            evo["reason"] = "patient_mutations_scored_via_evo_proxy"
            evo["note"] = (
                "essentiality_scores prefixed with patient-variant Evo2 where allele-complete coords exist"
            )
        else:
            evo["reason"] = "patient_variant_merge_no_successful_evo_delta"
            evo["note"] = (
                "Merge ran; see patient_variant_scoring_attempts (missing coords, non-200, or null min_delta)."
            )
        prov["evo2"] = evo
        result.provenance = prov
    else:
        evo.setdefault("evo2_used", False)
        evo.setdefault("reason", "no_patient_mutations_in_request")
        evo.setdefault("v2_style_evo2_receipt", "merge_skipped_no_mutations")
        evo.setdefault(
            "note",
            "No mutations in request; patient-variant Evo2 merge skipped; matrix/DepMap path only.",
        )
        prov["evo2"] = evo
        result.provenance = prov

    if not patient_scores:
        if request.mutations:
            result.evo2_used = bool(any_evo)
        return

    seen: Set[str] = set()
    merged: List[GeneEssentialityScore] = []
    for s in patient_scores:
        g = s.gene.upper()
        if g not in seen:
            merged.append(s)
            seen.add(g)
    for s in result.essentiality_scores:
        g = s.gene.upper()
        if g not in seen:
            merged.append(s)
            seen.add(g)
    result.essentiality_scores = merged[:10]
    result.evo2_used = bool(any_evo)

    try:
        from ..heuristic_controller import HeuristicController
        from ..pathway_mapper import PathwayMapper

        mapper = PathwayMapper()
        broken = mapper.map_broken_pathways(result.essentiality_scores)
        result.broken_pathways = broken
        hc = HeuristicController()
        result = hc.apply(
            result=result,
            essentiality_scores=result.essentiality_scores,
            broken_pathways=broken,
            essential_pathways=result.essential_pathways or [],
            recommended_drugs=result.recommended_drugs or [],
        )
    except Exception as exc:
        logger.warning("SL v3 merge pathway/HC step skipped (non-fatal): %s", exc)

    if disabled:
        result.evo2_used = False
        result.provenance = result.provenance or {}
        result.provenance["detection_method"] = "evo2_disabled"
        evo = dict((result.provenance.get("evo2") or {}))
        evo["evo2_used"] = False
        evo["reason"] = "evo2_disabled"
        result.provenance["evo2"] = evo


async def merge_patient_variant_essentiality(
    result: SyntheticLethalityResult,
    request: SyntheticLethalityRequest,
    api_base: str,
    scored: Optional[Dict[str, Any]] = None,
) -> None:
    """Prefix essentiality_scores with patient-mutation Evo2 scores when coords are complete."""
    bundle = scored if scored is not None else await score_patient_mutations(request, api_base)
    apply_scored_patient_essentiality(result, request, bundle)
