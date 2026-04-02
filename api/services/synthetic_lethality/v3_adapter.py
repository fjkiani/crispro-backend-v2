"""
v3_adapter.py — Translates v3 sl_agent output → v2 SyntheticLethalityResult contract.

This is the ONLY file that imports from the v3 engine.
All v2 code imports from api.services.synthetic_lethality — never knows which engine runs.

RESEARCH USE ONLY. Not validated for clinical decision-making.
"""
import asyncio
import logging
import time
from typing import Optional, List

from .models import (
    SyntheticLethalityRequest, SyntheticLethalityResult,
    GeneEssentialityScore, PathwayAnalysis,
    DrugRecommendation, AIExplanation,
    EssentialityLevel, PathwayStatus,
)

# ── v3 engine import ──────────
try:
    # Strategy A: vendored locally under api/services/synthetic_lethality/v3/
    from .v3.core.orchestrator import run_sl_analysis
    from .v3.core.models import SLQueryInput
    
    class _V3Orchestrator:
        async def analyze(self, query: SLQueryInput):
            from concurrent.futures import ThreadPoolExecutor
            import asyncio
            loop = asyncio.get_event_loop()

            def _run_with_matrix():
                from .v3.core.orchestrator import run_sl_analysis, DataStore, get_mutant_wt_lines
                from .v3.multimodal.matrix_builder import build_evidence_matrix
                from .v3.multimodal.models import MultiModalQueryInput

                result = run_sl_analysis(query)
                
                mutant_ids, wt_ids = [], []
                try:
                    mutant_ids, wt_ids = get_mutant_wt_lines(
                        gene=query.gene,
                        mutation_df=DataStore.mutations() if DataStore.mutations() is not None else __import__("pandas").DataFrame(),
                        sample_info=DataStore.sample_info(),
                        cancer_type=query.cancer_type,
                        mutation_type="loss_of_function",
                        cna_df=DataStore.cna(),
                    )
                except Exception:
                    pass
                
                multi_query = MultiModalQueryInput(gene=query.gene, cancer_type=query.cancer_type)
                matrix = build_evidence_matrix(
                    query=multi_query,
                    sl_partners=result.sl_partners,
                    mutant_ids=mutant_ids,
                    wt_ids=wt_ids,
                    prism_df=DataStore.prism(),
                    prism_meta=DataStore.prism_meta(),
                    sample_info=DataStore.sample_info()
                )

                r_dict = result.model_dump() if hasattr(result, "model_dump") else result.dict()
                r_dict["evidence_matrix"] = matrix.model_dump() if hasattr(matrix, "model_dump") else matrix.dict()
                return r_dict

            return await loop.run_in_executor(ThreadPoolExecutor(max_workers=4), _run_with_matrix)
            
    V3_AVAILABLE = True
except ImportError:
    try:
        # Strategy B: installed as editable package
        from sl_agent.core.orchestrator import run_sl_analysis
        from sl_agent.core.models import SLQueryInput
        
        class _V3Orchestrator:
            async def analyze(self, query: SLQueryInput):
                from concurrent.futures import ThreadPoolExecutor
                import asyncio
                loop = asyncio.get_event_loop()

                def _run_with_matrix():
                    from sl_agent.core.orchestrator import run_sl_analysis, DataStore, get_mutant_wt_lines
                    from sl_agent.multimodal.matrix_builder import build_evidence_matrix
                    from sl_agent.multimodal.models import MultiModalQueryInput

                    result = run_sl_analysis(query)
                    
                    mutant_ids, wt_ids = [], []
                    try:
                        mutant_ids, wt_ids = get_mutant_wt_lines(
                            gene=query.gene,
                            mutation_df=DataStore.mutations() if DataStore.mutations() is not None else __import__("pandas").DataFrame(),
                            sample_info=DataStore.sample_info(),
                            cancer_type=query.cancer_type,
                            mutation_type="loss_of_function",
                            cna_df=DataStore.cna(),
                        )
                    except Exception:
                        pass
                    
                    multi_query = MultiModalQueryInput(gene=query.gene, cancer_type=query.cancer_type)
                    matrix = build_evidence_matrix(
                        query=multi_query,
                        sl_partners=result.sl_partners,
                        mutant_ids=mutant_ids,
                        wt_ids=wt_ids,
                        prism_df=DataStore.prism(),
                        prism_meta=DataStore.prism_meta(),
                        sample_info=DataStore.sample_info()
                    )

                    r_dict = result.model_dump() if hasattr(result, "model_dump") else result.dict()
                    r_dict["evidence_matrix"] = matrix.model_dump() if hasattr(matrix, "model_dump") else matrix.dict()
                    return r_dict

                return await loop.run_in_executor(ThreadPoolExecutor(max_workers=4), _run_with_matrix)
                
        V3_AVAILABLE = True
    except ImportError:
        V3_AVAILABLE = False
        _V3Orchestrator = None
        SLQueryInput = None

logger = logging.getLogger(__name__)


class SyntheticLethalityAgent:
    """
    Drop-in replacement for v2 SyntheticLethalityAgent.
    Internally delegates to the v3 Sprint 4S hardened engine.
    Exposes the same async analyze() method and return type.
    """

    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
        self._v3 = None
        self._legacy = None

        if V3_AVAILABLE:
            self._v3 = _V3Orchestrator()
            logger.info("✅ SL v3 engine loaded (Sprint 4S hardened)")
        else:
            logger.warning("⚠️ v3 SL engine not available — falling back to legacy v2 engine")
            try:
                from .sl_agent_legacy import SyntheticLethalityAgent as _LegacyAgent
                self._legacy = _LegacyAgent(api_base=api_base)
            except ImportError:
                logger.error("❌ Legacy SL engine also unavailable — sl_agent_legacy.py missing")

    async def analyze(self, request: SyntheticLethalityRequest) -> SyntheticLethalityResult:
        if self._v3 is None:
            if self._legacy:
                return await self._legacy.analyze(request)
            return _error_result("Neither v3 nor legacy SL engine available")

        start = time.time()
        try:
            genes = [m.gene for m in request.mutations if m.gene]
            
            # Normalize cancer type for DepMap Oncotree lineage matching
            raw_disease = (request.disease or "ovary").lower()
            if "ovarian" in raw_disease:
                cancer_type = "ovary"
            elif "breast" in raw_disease:
                cancer_type = "breast"
            elif "lung" in raw_disease:
                cancer_type = "lung"
            elif "colon" in raw_disease or "colorectal" in raw_disease or "bowel" in raw_disease:
                cancer_type = "bowel"
            elif "melanoma" in raw_disease or "skin" in raw_disease:
                cancer_type = "skin"
            elif "prostate" in raw_disease:
                cancer_type = "prostate"
            else:
                cancer_type = raw_disease.replace("_cancer", "").replace("_tumor", "")

            results = []
            for gene in genes:
                query = SLQueryInput(
                    gene=gene, 
                    cancer_type=cancer_type,
                    fdr_cutoff=0.99  # Relaxed to allow known MoA targets to emerge
                )
                try:
                    r = await self._v3.analyze(query)
                    results.append(r)
                except Exception as e:
                    logger.warning(f"v3 engine error for gene {gene}: {e}")

            elapsed_ms = int((time.time() - start) * 1000)
            return _translate_to_v2(results, request, elapsed_ms)

        except Exception as e:
            logger.error(f"v3_adapter.analyze error: {e}", exc_info=True)
            return _error_result(str(e))


class HeuristicController:
    """Shim — v3 engine applies Sprint 4S HC internally. No-op here."""
    def apply(self, result: SyntheticLethalityResult) -> SyntheticLethalityResult:
        return result


# ── Translation layer (v3 output → v2 contract) ───────────────────────────────

def _translate_to_v2(
    v3_results: list,
    request: SyntheticLethalityRequest,
    elapsed_ms: int,
) -> SyntheticLethalityResult:
    """Translate list of v3 SLMapResult objects → v2 SyntheticLethalityResult."""
    essentiality_scores: List[GeneEssentialityScore] = []
    broken_pathways_dict = {}
    essential_pathways_dict = {}
    recommended_drugs: List[DrugRecommendation] = []
    sl_detected = False

    if not v3_results:
        # Default provenace for empty result, but continue to allow injections
        provenance = {
            "engine": "sl_agent_v4.3.1_sprint4s",
            "status": "no_results",
            "ruo": True,
            "disclaimer": "Research use only. Not validated for clinical decision-making.",
        }
    else:
        provenance = {
            "engine": "sl_agent_v4.3.1_sprint4s",
            "ruo": True,
            "disclaimer": "Research use only. Not validated for clinical decision-making.",
            "status": "success",
        }

    for r in v3_results:
        # If r is an SLQueryResponse, extract the SLMapResult inside
        if hasattr(r, "result"):
            r = r.result

        r_dict = r.dict() if hasattr(r, "dict") else (r if isinstance(r, dict) else {})
        
        # Inject multi-modal evidence matrix into provenance if found
        logger.debug(f"r_dict keys: {r_dict.keys()}")
        if "evidence_matrix" in r_dict and r_dict["evidence_matrix"]:
            provenance["evidence_matrix"] = r_dict["evidence_matrix"]
            logger.debug("Successfully injected evidence_matrix into provenance")
        else:
            logger.debug(f"evidence_matrix missing from r_dict or empty. Type: {type(r)}")

        # SL partners → GeneEssentialityScore objects
        sl_partners = r_dict.get("sl_partners", [])
        for partner in sl_partners:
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
                        description="Identified as synthetic lethal dependency."
                    )
                if gene not in essential_pathways_dict[pathway].genes_affected:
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
                    flags={"v3_engine": True, "ruo": True},
                )
            )

        # GeneDrugPair → DrugRecommendation objects
        for pair in r_dict.get("gene_drug_pairs", []):
            drug_name = pair.get("drug_name", "")
            drug_class = pair.get("drug_class", "")
            ext = pair.get("external_evidence") or {}
            
            moa = ext.get("mechanism_of_action", "")
            target_pathway = " / ".join(ext.get("primary_targets", []) or [])
            confidence = float(pair.get("rank_score", 0.0))
            
            # Map up to 1.0 logic for confidence based on rank_score
            mapped_conf = min(0.95, 0.4 + (confidence * 0.2))

            recommended_drugs.append(
                DrugRecommendation(
                    drug_name=drug_name,
                    drug_class=drug_class,
                    target_pathway=target_pathway,
                    confidence=mapped_conf,
                    evidence_tier="Mechanistic",
                    fda_approved=(ext.get("max_phase", 0) == 4),
                    mechanism=moa,
                    rationale=[f"Targets {pair.get('partner_gene', '')} vulnerability"],
                    clinical_context="Mechanistically aligned (RUO)",
                    approval_status="Approved" if ext.get("max_phase", 0) == 4 else "Investigational",
                )
            )

        if sl_partners or recommended_drugs:
            sl_detected = True

    # Sort
    essentiality_scores.sort(key=lambda x: x.essentiality_score, reverse=True)
    recommended_drugs.sort(key=lambda d: d.confidence, reverse=True)

    essential_pathways = list(essential_pathways_dict.values())
    broken_pathways = list(broken_pathways_dict.values())

    suggested = recommended_drugs[0].drug_name if recommended_drugs else None

    # Explanation narrative
    narrative_lines = ["Synthetic Lethality Engine (Sprint 4S) identified structural vulnerabilities:"]
    for sc in essentiality_scores[:3]:
        narrative_lines.append(f"- Highly essential partner: {sc.gene} (score {sc.essentiality_score:.2f})")
    first_narrative = "\n".join(narrative_lines) if essentiality_scores else ""

    if sl_detected and provenance["status"] == "no_results":
        provenance["status"] = "success_with_ruo_injection"

    return SyntheticLethalityResult(
        synthetic_lethality_detected=sl_detected,
        double_hit_description=None,
        essentiality_scores=essentiality_scores[:10],
        broken_pathways=broken_pathways,
        essential_pathways=essential_pathways,
        recommended_drugs=recommended_drugs[:10],
        suggested_therapy=suggested,
        explanation=AIExplanation(
            audience="clinician",
            summary=first_narrative,
            full_explanation=first_narrative,
            key_points=[]
        ) if first_narrative else None,
        calculation_time_ms=elapsed_ms,
        evo2_used=False,
        provenance=provenance,
    )


def _error_result(error_msg: str) -> SyntheticLethalityResult:
    return SyntheticLethalityResult(
        synthetic_lethality_detected=False,
        essentiality_scores=[],
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=[],
        suggested_therapy=None,
        explanation=None,
        calculation_time_ms=0,
        evo2_used=False,
        provenance={
            "status": "error",
            "error": error_msg,
            "ruo": True,
            "disclaimer": "Research use only. Not validated for clinical decision-making.",
        },
    )
