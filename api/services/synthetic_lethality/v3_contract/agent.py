"""SyntheticLethalityAgent (v3) + HeuristicController shim."""

from __future__ import annotations

import logging
import os
import time

from ..models import SyntheticLethalityRequest, SyntheticLethalityResult, SLOptions

from .engine_bootstrap import SLQueryInput, V3_AVAILABLE, _V3Orchestrator
from .constants import BRIDGE_ENGINE_ID
from .merge import merge_patient_variant_essentiality
from .request_parse import normalize_cancer_type, resolve_primary_gene
from .wire_finalize import finalize_synthetic_lethality_wire
from .rs_features import parse_rs_features_for_multimodal
from .translate import translate_to_v2_single
from .errors import error_result

logger = logging.getLogger(__name__)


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
        try:
            primary_gene = resolve_primary_gene(request)
            if not primary_gene:
                return error_result("No gene symbols in mutations[]")

            cancer_type = normalize_cancer_type(request.disease)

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
            await merge_patient_variant_essentiality(result, request, self.api_base)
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
            # A cold parquet cache with runtime download disabled is an expected,
            # fast-failing degradation (<10ms) rather than a crash: surface it as a
            # named status so the caller can tell "DepMap not hydrated" apart from a
            # genuine DepMap corruption, which still propagates.
            from ..v3.data.depmap_loader import DEPMAP_CACHE_MISSING_CODE

            if getattr(dep_err, "code", None) != DEPMAP_CACHE_MISSING_CODE:
                raise
            logger.warning("SL v3: %s", dep_err)
            req_genes = [m.gene for m in (request.mutations or []) if m.gene]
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
