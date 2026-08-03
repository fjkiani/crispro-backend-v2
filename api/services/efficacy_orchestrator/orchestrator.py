"""
Efficacy Orchestrator: Main composition logic for efficacy prediction.
"""
import os
import uuid
import asyncio
import sys
import logging
from typing import Dict, Any, List, Optional

from .models import EfficacyRequest, EfficacyResponse
from .sequence_processor import SequenceProcessor
from .drug_scorer import DrugScorer
from .cohort_signals import compute_cohort_signals
from .calibration_snapshot import compute_calibration_snapshot
from .config import MIN_CONFIDENCE_THRESHOLD
from ..confidence import create_confidence_config
from api.config import get_feature_flags

# Import helper modules
from .helpers import (
    load_drug_panel,
    score_sequences_and_pathways,
    gather_evidence,
    bundle_insights_for_mutations,
    score_drugs_in_panel,
    assemble_response
)

logger = logging.getLogger(__name__)

# Phase 3: Treatment Line Integration
# Import treatment line services from Ayesha's treatment_lines module
ayesha_path = os.path.join(os.path.dirname(__file__), "../../../../.cursor/ayesha/treatment_lines")
if os.path.exists(ayesha_path) and ayesha_path not in sys.path:
    sys.path.insert(0, ayesha_path)

try:
    from backend.services.treatment_line_integration import (
        compute_treatment_line_features,
        modulate_confidence_with_treatment_line
    )
    from backend.schemas.treatment_history import TreatmentHistory
    TREATMENT_LINE_AVAILABLE = True
except ImportError:
    TREATMENT_LINE_AVAILABLE = False
    print("⚠️  Treatment line integration not available - skipping treatment line features")


class EfficacyOrchestrator:
    """Main orchestrator for efficacy prediction."""
    
    def __init__(self, sequence_processor: SequenceProcessor = None,
                 drug_scorer: DrugScorer = None):
        self.sequence_processor = sequence_processor or SequenceProcessor()
        self.drug_scorer = drug_scorer or DrugScorer()
    
    async def predict(self, request: EfficacyRequest) -> EfficacyResponse:
        """
        Predict drug efficacy for given mutations.
        
        Args:
            request: Efficacy prediction request
            
        Returns:
            Efficacy prediction response
        """
        run_id = str(uuid.uuid4())
        feature_flags = get_feature_flags()
        
        # Initialize response
        response = EfficacyResponse(
            drugs=[],
            run_signature=run_id,
            scoring_strategy={},
            evidence_tier="insufficient",
            schema_version="v1",  # Add schema version
            provenance={
                "run_id": run_id,
                "profile": "baseline",
                "cache": "miss",
                "flags": {  # Add feature flags to provenance
                    "fusion_active": bool(os.getenv("FUSION_AM_URL")),
                    "evo_use_delta_only": bool(os.getenv("EVO_USE_DELTA_ONLY", "1")),
                    "evidence_enabled": bool(os.getenv("EVIDENCE_ENABLED", "1")),
                    "confidence_v2": bool(os.getenv("CONFIDENCE_V2", "0") == "1")
                }
            }
        )
        
        try:
            # Load drug panel
            panel_disease, panel = load_drug_panel(request)
            
            # Score sequences and aggregate pathways
            seq_scores, pathway_scores, seq_provenance = await score_sequences_and_pathways(
                self.sequence_processor,
                self.drug_scorer,
                request,
                feature_flags
            )
            response.provenance.update(seq_provenance)
            
            if not seq_scores:
                return response

            # Extract primary gene and variant
            primary_gene = seq_scores[0].variant.get("gene", "")
            primary_variant = seq_scores[0].variant
            hgvs_p = primary_variant.get("hgvs_p", "")
            
            # Gather evidence
            fast_mode = bool((request.options or {}).get("fast", False))
            evidence_enabled_flag = bool(feature_flags.get("evidence_enabled", True))
            evidence_results, clinvar_result, evidence_provenance = await gather_evidence(
                request, panel, primary_gene, primary_variant, fast_mode, evidence_enabled_flag
            )
            response.provenance.update(evidence_provenance)
            
            # Bundle insights
            insights, insights_provenance = await bundle_insights_for_mutations(
                request, request.mutations, fast_mode
            )
            response.provenance.update(insights_provenance)
            
            # Cohort signals and calibration snapshot — skip in fast mode unless explicitly requested
            cohort_signals = None
            calibration_snapshot = None
            if not fast_mode and request.include_cohort_overlays:
                cohort_signals = compute_cohort_signals(
                    request.mutations,
                    request.disease or "",
                    request.include_cohort_overlays
                )
            if not fast_mode and request.include_calibration_snapshot:
                calibration_snapshot = compute_calibration_snapshot(
                    [self.drug_scorer.seq_score_to_dict(score) for score in seq_scores],
                    pathway_scores,
                    request.include_calibration_snapshot
                )
            
            # Synthetic Lethality Analysis (Dynamic, Evo2-based)
            sl_result = None
            if not fast_mode and (request.options or {}).get("include_synthetic_lethality", True):
                try:
                    sl_result = await self._run_synthetic_lethality_analysis(request)
                    if sl_result:
                        sl_prov = {
                            "detected": sl_result.get("synthetic_lethality_detected", False),
                            "double_hit": sl_result.get("double_hit_description"),
                            "essential_pathways": [p.get("pathway_id") for p in sl_result.get("essential_pathways", [])],
                            "recommended_drugs": [d.get("drug_name") for d in sl_result.get("recommended_drugs", [])],
                            "calculation_time_ms": sl_result.get("calculation_time_ms", 0),
                        }
                        inner = sl_result.get("provenance") or {}
                        if inner.get("status") == "data_not_hydrated":
                            sl_prov["status"] = "data_not_hydrated"
                            sl_prov["code"] = inner.get("code", "data_not_hydrated")
                            sl_prov["message"] = inner.get("message")
                        response.provenance["synthetic_lethality"] = sl_prov
                except Exception as e:
                    logger.warning(f"Synthetic lethality analysis failed: {e}")
                    sl_result = None
                    response.provenance["synthetic_lethality"] = {"error": str(e)}
            
            # Score drugs in panel
            allow_insuff_eff = bool((request.options or {}).get("allow_insufficient_efficacy", False)) or bool(
                (request.options or {}).get("include_low_confidence", False)
            )
            confidence_config = create_confidence_config(
                fusion_active=bool(os.getenv("FUSION_AM_URL")),
                allow_insufficient_efficacy=allow_insuff_eff,
            )
            
            drugs_out = await score_drugs_in_panel(
                self.drug_scorer,
                panel,
                seq_scores,
                pathway_scores,
                evidence_results,
                clinvar_result,
                insights,
                confidence_config,
                panel_disease,
                request,
                sl_result,
                cohort_signals,
                fast_mode
            )
            
            # Assemble final response
            response = assemble_response(
                response,
                drugs_out,
                seq_scores,
                pathway_scores,
                cohort_signals,
                calibration_snapshot,
                request,
                sl_result,
                insights,
                clinvar_result
            )
            
        except Exception as e:
            response.provenance["error"] = str(e)
            # Return empty response with error in provenance
        
        return response
    
    async def _run_synthetic_lethality_analysis(self, request: EfficacyRequest) -> Optional[Dict[str, Any]]:
        """
        Run synthetic lethality analysis on patient mutations.
        
        Extracts mutations from request (germline + somatic) and runs SL analysis
        to identify pathway dependencies and drug opportunities.
        
        Returns:
            SL result dict or None if analysis fails
        """
        try:
            from ..synthetic_lethality import (
                DepMapDataUnavailableError,
                SyntheticLethalityAgent,
            )
            from ..synthetic_lethality.models import SyntheticLethalityRequest, MutationInput, SLOptions
            
            # Extract mutations from request (germline + somatic)
            # request.mutations should already contain both germline and somatic
            # But also check nested structures (germline.mutations, tumor_context.somatic_mutations)
            mutations = []
            
            # First, use request.mutations (already extracted by build_mutations_for_api)
            mutation_list = request.mutations or []
            
            # Also check nested structures if mutations list is empty
            if not mutation_list and request.tumor_context:
                # Try to extract from nested structures
                # Check tumor_context.somatic_mutations
                somatic_muts = request.tumor_context.get("somatic_mutations", [])
                mutation_list.extend(somatic_muts)
            
            # Build MutationInput list
            for mut in mutation_list:
                # Infer consequence if not provided
                consequence = mut.get("consequence")
                if not consequence:
                    hgvs_p = mut.get("hgvs_p", "")
                    if "fs" in hgvs_p.lower() or "frameshift" in hgvs_p.lower():
                        consequence = "frameshift_variant"
                    elif "*" in hgvs_p or "Ter" in hgvs_p or "stop" in hgvs_p.lower():
                        consequence = "stop_gained"
                    elif "splice" in hgvs_p.lower():
                        consequence = "splice_donor_variant"
                    else:
                        consequence = "missense_variant"  # Default
                
                sl_mutation = MutationInput(
                    gene=mut.get("gene", ""),
                    hgvs_p=mut.get("hgvs_p"),
                    hgvs_c=mut.get("hgvs_c"),
                    consequence=consequence,
                    chrom=mut.get("chrom"),
                    pos=mut.get("pos"),
                    ref=mut.get("ref"),
                    alt=mut.get("alt")
                )
                mutations.append(sl_mutation)
            
            if not mutations:
                logger.info("No mutations available for SL analysis")
                return None
            
            # Build SL request
            sl_request = SyntheticLethalityRequest(
                disease=request.disease or "ovarian_cancer",
                mutations=mutations,
                patient_id=getattr(request, "patient_id", None),
                options=SLOptions(
                    model_id=request.model_id or "evo2_1b",
                    include_explanations=False,  # Skip LLM for speed
                    explanation_audience="clinician"
                ),
                rs_features=(request.options or {}).get("rs_features") or None,
            )
            
            # Run SL agent
            agent = SyntheticLethalityAgent(api_base=request.api_base)
            sl_result = await agent.analyze(sl_request)
            
            # Convert to dict for passing to drug scorer
            return self._convert_sl_result_to_dict(sl_result)

        except DepMapDataUnavailableError as e:
            logger.error("Synthetic lethality: DepMap data not hydrated: %s", e)
            return {
                "patient_id": getattr(request, "patient_id", None),
                "disease": request.disease or "ovarian_cancer",
                "gating": {},
                "evidence_matrix": None,
                "synthetic_lethality_detected": False,
                "double_hit_description": None,
                "essentiality_scores": [],
                "broken_pathways": [],
                "essential_pathways": [],
                "recommended_drugs": [],
                "suggested_therapy": None,
                "calculation_time_ms": 0,
                "evo2_used": False,
                "provenance": {
                    "status": "data_not_hydrated",
                    "code": getattr(e, "code", "data_not_hydrated"),
                    "message": str(e),
                },
            }

        except Exception as e:
            logger.error(f"Synthetic lethality analysis failed: {e}", exc_info=True)
            return None
    
    def _convert_sl_result_to_dict(self, sl_result) -> Dict[str, Any]:
        """Convert SyntheticLethalityResult dataclass to dict."""
        prov = sl_result.provenance or {}
        return {
            "patient_id": sl_result.patient_id,
            "disease": sl_result.disease,
            "gating": getattr(sl_result, "gating", None) or {},
            "evidence_matrix": prov.get("evidence_matrix"),
            "synthetic_lethality_detected": sl_result.synthetic_lethality_detected,
            "double_hit_description": sl_result.double_hit_description,
            "essentiality_scores": [
                {
                    "gene": s.gene,
                    "essentiality_score": s.essentiality_score,
                    "essentiality_level": s.essentiality_level.value,
                    "pathway_impact": s.pathway_impact,
                    "functional_consequence": s.functional_consequence,
                    "flags": s.flags,
                    "confidence": s.confidence
                }
                for s in sl_result.essentiality_scores
            ],
            "broken_pathways": [
                {
                    "pathway_name": p.pathway_name,
                    "pathway_id": p.pathway_id,
                    "status": p.status.value,
                    "genes_affected": p.genes_affected,
                    "disruption_score": p.disruption_score,
                    "description": p.description
                }
                for p in sl_result.broken_pathways
            ],
            "essential_pathways": [
                {
                    "pathway_name": p.pathway_name,
                    "pathway_id": p.pathway_id,
                    "status": p.status.value,
                    "disruption_score": p.disruption_score,
                    "description": p.description
                }
                for p in sl_result.essential_pathways
            ],
            "recommended_drugs": [
                {
                    "drug_name": d.drug_name,
                    "drug_class": d.drug_class,
                    "target_pathway": d.target_pathway,
                    "confidence": d.confidence,
                    "mechanism": d.mechanism,
                    "fda_approved": d.fda_approved,
                    "evidence_tier": d.evidence_tier,
                    "rationale": d.rationale,
                    "matrix_axis": getattr(d, "matrix_axis", None),
                    "override_reason": getattr(d, "override_reason", None),
                }
                for d in sl_result.recommended_drugs
            ],
            "suggested_therapy": sl_result.suggested_therapy,
            "calculation_time_ms": sl_result.calculation_time_ms,
            "evo2_used": sl_result.evo2_used,
            "provenance": sl_result.provenance
        }
    
    async def explain(self, request: EfficacyRequest) -> Dict[str, Any]:
        """
        Explain efficacy prediction (simplified version).
        
        Args:
            request: Efficacy prediction request
            
        Returns:
            Explanation dictionary
        """
        # For now, return basic explanation
        # This can be expanded with more detailed explanations
        return {
            "explanation": "Efficacy prediction based on sequence disruption, pathway alignment, and evidence strength",
            "method": "Multi-modal scoring with confidence modulation",
            "run_signature": str(uuid.uuid4())
        }

    def get_adjuvant_reference_strata(self) -> Dict[str, Any]:
        """
        Surface labeled ADJUVANT reference strata (e.g. N0147 / Alliance-161).

        This is a *reference-only* accessor. It is intentionally NOT called by
        ``predict()`` and its output is NEVER merged into a metastatic efficacy
        prediction. Adjuvant anti-EGFR effects reverse sign relative to the
        metastatic setting, so the engine treats a non-metastatic setting as
        out-of-scope (Gate-1 fail) for metastatic prediction. This method lets a
        caller read the adjuvant evidence on its own, with explicit
        ``setting="ADJUVANT"`` and ``pooled_into_metastatic=False`` labels.

        Returns:
            The labeled, non-pooled adjuvant reference strata payload.
        """
        from .adjuvant_strata import load_adjuvant_reference_strata
        return load_adjuvant_reference_strata()


# Factory function for creating orchestrator
def create_efficacy_orchestrator(api_base: str = "http://127.0.0.1:8000") -> EfficacyOrchestrator:
    """
    Create efficacy orchestrator with default components.
    
    Args:
        api_base: Base API URL
        
    Returns:
        Configured EfficacyOrchestrator
    """
    from ..sequence_scorers import FusionAMScorer, Evo2Scorer, MassiveOracleScorer
    
    fusion_scorer = FusionAMScorer()
    evo_scorer = Evo2Scorer(api_base)
    massive_scorer = MassiveOracleScorer()
    
    sequence_processor = SequenceProcessor(fusion_scorer, evo_scorer, massive_scorer)
    drug_scorer = DrugScorer()
    
    return EfficacyOrchestrator(sequence_processor, drug_scorer)
