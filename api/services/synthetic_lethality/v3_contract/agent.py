"""SyntheticLethalityAgent (v3) + HeuristicController shim."""

from __future__ import annotations

import logging
import os
import time

from ..models import SyntheticLethalityRequest, SyntheticLethalityResult, SLOptions

from .engine_bootstrap import SLQueryInput, V3_AVAILABLE, _V3Orchestrator
from .constants import BRIDGE_ENGINE_ID
from .merge import (
    apply_scored_patient_essentiality,
    evaluate_anchor_gate,
    merge_patient_variant_essentiality,
    score_patient_mutations,
)
from .request_parse import normalize_cancer_type, resolve_primary_gene
from .wire_finalize import finalize_synthetic_lethality_wire
from .rs_features import parse_rs_features_for_multimodal
from .translate import translate_to_v2_single
from .errors import error_result

logger = logging.getLogger(__name__)

DEPMAP_CURATED_FALLBACK_STATUS = "cache_missing_evo2_and_curated_receipts_active"


def _build_curated_receipts_r_dict(
    primary_gene: str,
    cancer_type: str,
    rs_parsed,
) -> dict:
    """Literature/clinical matrix with DepMap CRISPR/PRISM/GDSC left unloaded."""
    from ..v3.multimodal.matrix_builder import build_evidence_matrix
    from ..v3.multimodal.models import MultiModalQueryInput

    query = MultiModalQueryInput(
        gene=primary_gene,
        cancer_type=cancer_type,
        rs_features=rs_parsed,
    )
    matrix = build_evidence_matrix(
        query=query,
        sl_partners=[],
        mutant_ids=[],
        wt_ids=[],
        prism_df=None,
        prism_meta=None,
        gdsc_df=None,
        sample_info=None,
        depmap_release="unavailable",
    )
    em = matrix.model_dump() if hasattr(matrix, "model_dump") else matrix.dict()
    return {
        "sl_partners": [],
        "gene_drug_pairs": [],
        "evidence_matrix": em,
        "core_sl_empty": True,
        "multimodal_fallback_reason": "depmap_cache_missing_curated_receipts",
        "multimodal_entrypoint": "build_evidence_matrix",
    }


class SyntheticLethalityAgent:
    """
    Drop-in replacement for v2 SyntheticLethalityAgent.
    Delegates to v3; one primary gene per request; matrix-gated drugs.
    """

    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
        self._v3 = None
        self._legacy = None

        if V3_AVAILABLE:
            self._v3 = _V3Orchestrator()
            logger.info("✅ SL v3 engine loaded (Sprint 4S hardened)")
            logger.info(
                "SL wire implementation agent_file=%s bridge_engine=%s translate=%s merge=%s",
                __file__,
                BRIDGE_ENGINE_ID,
                translate_to_v2_single.__module__,
                merge_patient_variant_essentiality.__module__,
            )
        else:
            logger.warning("⚠️ v3 SL engine not available — falling back to legacy v2 engine")
            try:
                from ..sl_agent_legacy import SyntheticLethalityAgent as _LegacyAgent

                self._legacy = _LegacyAgent(api_base=api_base)
            except ImportError:
                logger.error("❌ Legacy SL engine also unavailable — sl_agent_legacy.py missing")

    async def analyze(self, request: SyntheticLethalityRequest) -> SyntheticLethalityResult:
        if self._v3 is None:
            if self._legacy:
                return await self._legacy.analyze(request)
            return error_result("Neither v3 nor legacy SL engine available")

        from ..v3.data.depmap_loader import DepMapDataUnavailableError

        start = time.time()
        scored = None
        gate = None
        try:
            if not any(m.gene for m in (request.mutations or [])):
                return error_result("No gene symbols in mutations[]")

            scored = await score_patient_mutations(request, self.api_base)
            gate = evaluate_anchor_gate(
                request,
                scored.get("patient_scores") or [],
                evo2_disabled=bool(scored.get("evo2_disabled")),
            )
            cancer_type = normalize_cancer_type(request.disease)

            if not gate.get("passing_genes"):
                elapsed_ms = int((time.time() - start) * 1000)
                result = SyntheticLethalityResult(
                    patient_id=request.patient_id,
                    disease=request.disease or cancer_type,
                    synthetic_lethality_detected=False,
                    essentiality_scores=list(scored.get("patient_scores") or []),
                    broken_pathways=[],
                    essential_pathways=[],
                    recommended_drugs=[],
                    suggested_therapy=None,
                    explanation=None,
                    calculation_time_ms=elapsed_ms,
                    evo2_used=bool(scored.get("any_evo")),
                    provenance={
                        "engine": BRIDGE_ENGINE_ID,
                        "status": "success",
                        "ruo": True,
                        "anchor_gate": gate.get("anchor_gate"),
                        "suppressed_genes": list(gate.get("suppressed_genes") or []),
                        "not_assessable_genes": list(gate.get("not_assessable_genes") or []),
                        "passing_genes": [],
                        "anchor_gate_details": gate.get("details") or [],
                    },
                    gating={
                        "primary_sl_gene": None,
                        "request_genes": [m.gene for m in (request.mutations or []) if m.gene],
                        "anchor_gate": gate.get("anchor_gate"),
                        "suppressed_genes": list(gate.get("suppressed_genes") or []),
                        "not_assessable_genes": list(gate.get("not_assessable_genes") or []),
                    },
                )
                apply_scored_patient_essentiality(result, request, scored)
                result.recommended_drugs = []
                result.synthetic_lethality_detected = False
                result.suggested_therapy = None
                finalize_synthetic_lethality_wire(result)
                result.provenance = result.provenance or {}
                result.provenance.setdefault("depmap_status", "skipped_anchor_gate")
                return result

            primary_gene = resolve_primary_gene(request, allowed_genes=gate.get("passing_genes"))
            if not primary_gene:
                return error_result("No gene symbols in mutations[]")

            query = SLQueryInput(
                gene=primary_gene,
                cancer_type=cancer_type,
                fdr_cutoff=0.99,
            )
            rs_parsed = parse_rs_features_for_multimodal(request.rs_features)
            r = await self._v3.analyze(query, rs_features=rs_parsed)
            r_dict = r if isinstance(r, dict) else (r.dict() if hasattr(r, "dict") else {})

            elapsed_ms = int((time.time() - start) * 1000)
            result = translate_to_v2_single(r_dict, request, primary_gene, cancer_type, elapsed_ms)
            await merge_patient_variant_essentiality(result, request, self.api_base, scored=scored)
            result.provenance = result.provenance or {}
            result.provenance["anchor_gate"] = gate.get("anchor_gate")
            result.provenance["passing_genes"] = list(gate.get("passing_genes") or [])
            result.provenance["suppressed_genes"] = list(gate.get("suppressed_genes") or [])
            result.provenance["not_assessable_genes"] = list(
                gate.get("not_assessable_genes") or []
            )
            result.provenance["anchor_gate_details"] = gate.get("details") or []
            result.gating = result.gating or {}
            result.gating["anchor_gate"] = gate.get("anchor_gate")
            result.gating["passing_genes"] = list(gate.get("passing_genes") or [])
            result.gating["suppressed_genes"] = list(gate.get("suppressed_genes") or [])
            result.gating["not_assessable_genes"] = list(gate.get("not_assessable_genes") or [])
            finalize_synthetic_lethality_wire(result)
            if os.getenv("SL_DEBUG_WIRE", "").strip().lower() in ("1", "true", "yes"):
                evo = (result.provenance or {}).get("evo2") or {}
                logger.info(
                    "SL_DEBUG_WIRE agent file=%s translate=%s merge=%s recommended_drugs=%s "
                    "provenance.evo2 keys=%s result.evo2_used=%s",
                    __file__,
                    translate_to_v2_single.__module__,
                    merge_patient_variant_essentiality.__module__,
                    len(result.recommended_drugs or []),
                    list(evo.keys()),
                    result.evo2_used,
                )

            opts = request.options or SLOptions()
            if opts.include_explanations:
                from ..explanation_generator import ExplanationGenerator

                from .matrix import format_matrix_verdict_lines

                em = (result.provenance or {}).get("evidence_matrix") or {}
                matrix_summary = format_matrix_verdict_lines(em)
                gen = ExplanationGenerator(self.api_base)
                try:
                    llm_expl = await gen.generate(
                        essentiality_scores=result.essentiality_scores,
                        broken_pathways=result.broken_pathways,
                        essential_pathways=result.essential_pathways,
                        recommended_drugs=result.recommended_drugs,
                        audience=opts.explanation_audience,
                        provider=opts.explanation_provider,
                        matrix_verdict_summary=matrix_summary,
                        evo2_used_on_wire=result.evo2_used,
                    )
                    if llm_expl is not None:
                        result.explanation = llm_expl
                except Exception as exc:
                    logger.warning("SL v3 explanation LLM overlay failed: %s", exc)
            result.provenance = result.provenance or {}
            result.provenance.setdefault("depmap_status", "cache_hit")
            return result

        except DepMapDataUnavailableError as dep_err:
            # Cold parquet + runtime download disabled must not starve Gate-1-passing
            # alleles. Keep Evo2 Gate 1, suppress benign, and fall back to curated
            # literature/clinical receipts. Genuine DepMap corruption still propagates.
            from ..v3.data.depmap_loader import DEPMAP_CACHE_MISSING_CODE

            if getattr(dep_err, "code", None) != DEPMAP_CACHE_MISSING_CODE:
                raise
            logger.warning("SL v3: %s", dep_err)
            req_genes = [m.gene for m in (request.mutations or []) if m.gene]
            try:
                if scored is None:
                    scored = await score_patient_mutations(request, self.api_base)
                if gate is None:
                    gate = evaluate_anchor_gate(
                        request,
                        (scored or {}).get("patient_scores") or [],
                        evo2_disabled=bool((scored or {}).get("evo2_disabled")),
                    )
                cancer_type = normalize_cancer_type(request.disease)
                if not (gate or {}).get("passing_genes"):
                    elapsed_ms = int((time.time() - start) * 1000)
                    result = SyntheticLethalityResult(
                        patient_id=request.patient_id,
                        disease=request.disease or cancer_type,
                        synthetic_lethality_detected=False,
                        essentiality_scores=list((scored or {}).get("patient_scores") or []),
                        broken_pathways=[],
                        essential_pathways=[],
                        recommended_drugs=[],
                        suggested_therapy=None,
                        explanation=None,
                        calculation_time_ms=elapsed_ms,
                        evo2_used=bool((scored or {}).get("any_evo")),
                        provenance={
                            "engine": BRIDGE_ENGINE_ID,
                            "status": "success",
                            "ruo": True,
                            "anchor_gate": (gate or {}).get("anchor_gate"),
                            "suppressed_genes": list((gate or {}).get("suppressed_genes") or []),
                            "not_assessable_genes": list(
                                (gate or {}).get("not_assessable_genes") or []
                            ),
                            "passing_genes": [],
                            "anchor_gate_details": (gate or {}).get("details") or [],
                            "depmap_status": DEPMAP_CURATED_FALLBACK_STATUS,
                        },
                        gating={
                            "primary_sl_gene": None,
                            "request_genes": req_genes,
                            "anchor_gate": (gate or {}).get("anchor_gate"),
                            "suppressed_genes": list((gate or {}).get("suppressed_genes") or []),
                            "not_assessable_genes": list(
                                (gate or {}).get("not_assessable_genes") or []
                            ),
                        },
                    )
                    apply_scored_patient_essentiality(result, request, scored or {})
                    result.recommended_drugs = []
                    result.synthetic_lethality_detected = False
                    result.suggested_therapy = None
                    finalize_synthetic_lethality_wire(result)
                    result.provenance = result.provenance or {}
                    result.provenance["depmap_status"] = DEPMAP_CURATED_FALLBACK_STATUS
                    return result

                primary_gene = resolve_primary_gene(
                    request, allowed_genes=(gate or {}).get("passing_genes")
                )
                if not primary_gene:
                    return error_result("No gene symbols in mutations[]")
                rs_parsed = parse_rs_features_for_multimodal(request.rs_features)
                r_dict = _build_curated_receipts_r_dict(primary_gene, cancer_type, rs_parsed)
                elapsed_ms = int((time.time() - start) * 1000)
                result = translate_to_v2_single(
                    r_dict, request, primary_gene, cancer_type, elapsed_ms
                )
                await merge_patient_variant_essentiality(
                    result, request, self.api_base, scored=scored
                )
                result.provenance = result.provenance or {}
                result.provenance["anchor_gate"] = (gate or {}).get("anchor_gate")
                result.provenance["passing_genes"] = list((gate or {}).get("passing_genes") or [])
                result.provenance["suppressed_genes"] = list(
                    (gate or {}).get("suppressed_genes") or []
                )
                result.provenance["not_assessable_genes"] = list(
                    (gate or {}).get("not_assessable_genes") or []
                )
                result.provenance["anchor_gate_details"] = (gate or {}).get("details") or []
                result.gating = result.gating or {}
                result.gating["anchor_gate"] = (gate or {}).get("anchor_gate")
                result.gating["passing_genes"] = list((gate or {}).get("passing_genes") or [])
                result.gating["suppressed_genes"] = list(
                    (gate or {}).get("suppressed_genes") or []
                )
                result.gating["not_assessable_genes"] = list(
                    (gate or {}).get("not_assessable_genes") or []
                )
                finalize_synthetic_lethality_wire(result)
                result.provenance = result.provenance or {}
                result.provenance["depmap_status"] = DEPMAP_CURATED_FALLBACK_STATUS
                result.provenance["depmap_error"] = str(dep_err)
                return result
            except Exception as fallback_exc:
                logger.error(
                    "SL v3 curated-receipts fallback failed after DepMap cache miss: %s",
                    fallback_exc,
                    exc_info=True,
                )
                try:
                    pg = resolve_primary_gene(request)
                except Exception:
                    pg = req_genes[0] if req_genes else ""
                degraded = error_result(
                    str(dep_err),
                    primary_sl_gene=pg or None,
                    request_genes=req_genes or None,
                )
                degraded.provenance = degraded.provenance or {}
                degraded.provenance["depmap_status"] = DEPMAP_CACHE_MISSING_CODE
                return degraded
        except Exception as e:
            logger.error("v3_adapter.analyze error: %s", e, exc_info=True)
            req_genes = [m.gene for m in (request.mutations or []) if m.gene]
            pg = ""
            try:
                pg = resolve_primary_gene(request)
            except Exception:
                pg = req_genes[0] if req_genes else ""
            return error_result(
                str(e),
                primary_sl_gene=pg or None,
                request_genes=req_genes or None,
            )


class HeuristicController:
    """Shim — v3 engine applies Sprint 4S HC internally. No-op here."""

    def apply(self, result: SyntheticLethalityResult) -> SyntheticLethalityResult:
        return result
