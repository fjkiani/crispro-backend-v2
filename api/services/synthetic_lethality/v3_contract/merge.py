"""Prefix essentiality_scores with patient-mutation Evo2 scores."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Set

from ..models import GeneEssentialityScore, SyntheticLethalityRequest, SyntheticLethalityResult, SLOptions

logger = logging.getLogger(__name__)


async def merge_patient_variant_essentiality(
    result: SyntheticLethalityResult,
    request: SyntheticLethalityRequest,
    api_base: str,
) -> None:
    """Prefix essentiality_scores with patient-mutation Evo2 scores when coords are complete."""
    from ..essentiality_scorer import EssentialityScorer

    opts = request.options or SLOptions()
    scorer = EssentialityScorer(api_base=api_base)
    try:
        scorer.timeout = float(os.getenv("SL_EVO_ESSENTIALITY_TIMEOUT_SECONDS", "60.0"))
    except Exception:
        scorer.timeout = 60.0
    disease = (request.disease or "").strip() or "ovarian_cancer"

    # Upstream HGVS -> GRCh38 coordinate normalization (shared with EfficacyOrchestrator)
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
    prov = result.provenance or {}
    evo = dict(prov.get("evo2") or {})
    if request.mutations:
        if coord_resolution_receipt is not None:
            evo["coordinate_resolution"] = coord_resolution_receipt
        evo["patient_variant_scoring_attempts"] = attempts
        evo["evo2_used"] = bool(any_evo)
        evo["v2_style_evo2_receipt"] = "serialized_per_attempt_in_patient_variant_scoring_attempts"
        if any_evo:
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
    if any_evo:
        result.evo2_used = True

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
