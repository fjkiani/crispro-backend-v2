"""
Ayesha Complete Care v2 Router

CLINICAL PURPOSE: Unified care plan orchestration for AK
For use by Co-Pilot conversational interface

This router uses the modular AyeshaCarePlanOrchestrator service
to coordinate all care plan components.

NOT a demo. Real decision support for Ayesha's Stage IVB ovarian cancer.

Author: Zo (Refactored to modular architecture Jan 2026)
Date: January 13-14, 2025 (Resistance Prophet integrated Jan 14, 2025)
For: AK - Stage IVB HGSOC
Manager Policy: MANAGER_ANSWERS_TO_RESISTANCE_PROPHET_QUESTIONS.md (Jan 14, 2025)
"""

from fastapi import APIRouter, HTTPException
import logging

from api.services.ayesha_care_plan.schemas import CompleteCareV2Request, CompleteCareV2Response
from api.services.ayesha_care_plan.orchestrator import get_ayesha_care_plan_orchestrator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha", tags=["ayesha"])


from typing import Dict, Any
from datetime import datetime

# --- CACHING LAYER ---
from api.services.persistent_cache import persistent_cache
# (CarePlanCache removed - using global persistent_cache)

@router.post("/complete_care_v2", response_model=CompleteCareV2Response)
async def get_complete_care_v2(request: CompleteCareV2Request):

    """
    Get complete care plan v2 for AK.
    CACHED (15m TTL).

    
    Orchestrates all care plan components:
    - Clinical trials (frontline, NYC metro, transparent reasoning)
    - SOC recommendation (NCCN-aligned)
    - CA-125 monitoring (burden, forecast, resistance)
    - Drug efficacy (WIWFM - awaiting NGS if no tumor data)
    - Food validator (optional)
    - Resistance playbook (optional)
    - RESISTANCE PROPHET (NEW - predicts resistance 3-6 months early)
    
    This is for Co-Pilot conversational interface.
    NOT a demo. Real clinical decision support.
    
    Arguments:
        request: Complete care request with Ayesha's profile
    
    Returns:
        Complete care plan with all components
    """
    # 0. Check Cache (Persistent)
    cache_key = f"care_plan_{hash(str(request.dict()))}"
    
    cached_data = persistent_cache.get(cache_key)
    if cached_data:
        logger.info("⚡️ Serving cached complete care response from PersistentCache")
        # Rehydrate Pydantic model
        return CompleteCareV2Response(**cached_data)

    try:
        orchestrator = get_ayesha_care_plan_orchestrator()
        result = await orchestrator.get_complete_care_plan(request)
        
        # Cache outcome (serialize to dict)
        persistent_cache.set(cache_key, result.dict(), ttl_seconds=900)
        
        return result
        
    except Exception as e:
        logger.error(f"Complete care v2 failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Complete care orchestration failed: {str(e)}")


@router.get("/complete_care_v2/health")
async def health_check_v2():
    """Health check for complete care v2 orchestrator"""
    return {
        "status": "operational",
        "service": "complete_care_v2_modular",
        "for_patient": "AK (Stage IVB ovarian cancer)",
        "sae_phase1_enabled": True,
        "sae_phase2_enabled": True,
        "resistance_prophet_enabled": True,
        "sae_policy": "MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (Jan 13, 2025)",
        "prophet_policy": "MANAGER_ANSWERS_TO_RESISTANCE_PROPHET_QUESTIONS.md (Jan 14, 2025)",
        "architecture": "modular_service_based",
        "capabilities": [
            "clinical_trials_frontline",
            "soc_recommendation_nccn",
            "ca125_intelligence",
            "wiwfm_evo2_powered",
            "food_validation",
            "resistance_playbook",
            # Phase 1 SAE Services
            "next_test_recommender_priority_hrd_ctdna_slfn11_abcb1",
            "hint_tiles_max4_suggestive_tone",
            "mechanism_map_6chips_color_coded",
            # Phase 2 SAE Services
            "sae_features_dna_repair_mechanism_vector",
            "resistance_alert_2of3_triggers",
            # Resistance Prophet (NEW)
            "resistance_prediction_3to6_months_early",
            "signal_fusion_dna_repair_pathway_escape",
            "risk_stratification_high_medium_low"
        ],
        "note": "Unified orchestrator for Co-Pilot conversational interface + RESISTANCE PROPHET (Modular Architecture)"
    }

from typing import Dict, Any
from api.services.ayesha_care_plan.resistance_service import get_ayesha_resistance_service
from api.services.evo2_gates_service import get_evo2_gates_service

@router.post("/resistance/simulate")
async def simulate_resistance_lab(simulation_request: Dict[str, Any]):
    """
    Simulate Resistance Lab scenarios (Glass Box).
    
    Inputs:
    - simulate_germline: "positive"/"negative"
    - simulate_hrd: float (HRD Score)
    - simulate_treatment: List[str]
    - gene_toggles: Dict[str, bool] (DDR gene mutation toggles)
    
    Returns:
    - prediction: Raw Prophet output
    - evo2_prediction: Evo2+Gates PARP sensitivity score
    - recommended_tests: List of NextTestActions
    - logic_steps: Audit trail (glass box)
    - trigger_events: TriggerEngine events (Phase N+1)
    """
    try:
        # --- Existing Resistance Prophet ---
        service = get_ayesha_resistance_service()
        prophet_result = await service.simulate_resistance_scenarios(simulation_request)

        # --- Evo2+Gates PARP Sensitivity Scoring ---
        gene_toggles = simulation_request.get("gene_toggles", {}) or {}
        ddr_mutations = [gene for gene, is_mutated in gene_toggles.items() if is_mutated]

        # Germline fallback
        germline = (simulation_request.get("simulate_germline") or "").upper()
        if germline and germline != "NEGATIVE" and germline not in ddr_mutations:
            ddr_mutations.append(germline)

        hrd_sum = simulation_request.get("simulate_hrd") or 0

        evo2_service = get_evo2_gates_service()
        evo2_prediction = evo2_service.score_patient(
            ddr_mutations_found=ddr_mutations,
            hrd_sum=hrd_sum,
        )

        # --- Glass-Box Logic Steps ---
        is_brca = any(g in ddr_mutations for g in ["BRCA1", "BRCA2"])
        is_hrd_high = hrd_sum >= 42
        logic_steps = [
            {
                "step": "Mutation Profile",
                "finding": f"DDR genes: {ddr_mutations or ['None detected']}",
                "implication": "BRCA mutation present" if is_brca else "No BRCA mutation detected",
            },
            {
                "step": "HRD Score Assessment",
                "finding": f"HRD score: {hrd_sum} (cutoff: 42)",
                "implication": "HRD-high — HR deficiency confirmed" if is_hrd_high else "HRD-low — HR pathway may be intact",
            },
            # GAP-15 FIX: Only show PARP Gate Evaluation when DDR mutations are present.
            # If no DDR mutations, show a neutral "no DDR signal" step instead.
            *(
                [{
                    "step": "PARP Gate Evaluation",
                    "finding": f"Scenario: {evo2_prediction['scenario']}",
                    "implication": f"Sensitivity score: {evo2_prediction['sensitivity_score']:.2f} — {evo2_prediction['confidence']} confidence",
                }]
                if ddr_mutations
                else [{
                    "step": "DDR Mutation Status",
                    "finding": "No DDR mutations detected in submitted profile",
                    "implication": "PARP gate evaluation not applicable — no HR/DDR pathway disruption identified",
                }]
            ),
            {
                "step": "Treatment Context",
                "finding": f"Current regimen: {', '.join(simulation_request.get('simulate_treatment') or ['Not specified'])}",
                "implication": "Platinum-based therapy; resistance monitoring active",
            },
        ]

        # --- Merge ---
        # Prophet result is the base; augment with Evo2 + glass-box steps.
        # sae_mode is stamped from the service (live SAE verdict or heuristic fallback).
        if isinstance(prophet_result, dict):
            prediction = prophet_result.get("prediction") if isinstance(prophet_result.get("prediction"), dict) else {}
            provenance = prediction.get("provenance") if isinstance(prediction.get("provenance"), dict) else {}
            sae_mode = prophet_result.get("sae_mode") or provenance.get("sae_mode")
            prophet_result["sae_mode"] = sae_mode
            if prediction:
                prediction["sae_mode"] = sae_mode
                prophet_result["prediction"] = prediction
            prophet_result["evo2_prediction"] = evo2_prediction
            prophet_result["trigger_events"] = prophet_result.get("trigger_events", [])
            # Use our enriched logic_steps if prophet didn't provide any
            if not prophet_result.get("logic_steps"):
                prophet_result["logic_steps"] = logic_steps
            else:
                # Prepend Evo2 logic to existing steps
                prophet_result["logic_steps"] = logic_steps + prophet_result["logic_steps"]
            return prophet_result
        else:
            # Fallback if prophet returns a non-dict
            return {
                "prediction": {},
                "evo2_prediction": evo2_prediction,
                "trigger_events": [],
                "logic_steps": logic_steps,
                "recommended_tests": [
                    {"test": "CA-125 serum", "frequency": "Every 3 weeks (pre-cycle)"},
                    {"test": "HRD assay (if not done)", "frequency": "Once — baseline"},
                ],
            }

    except Exception as e:
        logger.error(f"Simulation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

