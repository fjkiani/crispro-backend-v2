import pytest
import asyncio
from unittest.mock import MagicMock, patch
from api.services.ayesha_care_plan.orchestrator import AyeshaCarePlanOrchestrator
from api.services.ayesha_care_plan.schemas import CompleteCareV2Request

@pytest.mark.asyncio
async def test_evo2_pivot_integration_end_to_end():
    """
    Integration test for Evo2 pivot logic:
    1. Mock Evo2 service via the orchestrator.
    2. Verify holistic scores for PARP and Platinum trials are boosted/penalized.
    """
    orchestrator = AyeshaCarePlanOrchestrator()
    
    # Setup request with tumor_context (required for Evo2)
    # Scenario D: BRCA-WT + HRD-low (10) -> Deprioritize PARP, Promote Platinum/ADC
    request = CompleteCareV2Request(
        ca125_value=2842.0,
        stage="IVB",
        germline_status="negative",
        tumor_context={
            "somatic_mutations": [{"gene": "TP53"}],
            "hrd_score": 10.0
        },
        include_trials=True,
        include_wiwfm=True
    )

    # Mock trial service to return one PARP trial and one Platinum trial
    # Using lowercase names to test the fuzzy matcher
    mock_trials = [
        {
            "nct_id": "NCT_PARP_001",
            "title": "PARP Trial",
            "interventions": [{"drug_names": ["olaparib"]}],
            "moa_vector": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        },
        {
            "nct_id": "NCT_PLAT_002",
            "title": "Platinum Trial",
            "interventions": [{"drug_names": ["carboplatin"]}],
            "moa_vector": [0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        }
    ]

    # Mock the ranker
    with patch("api.services.ayesha_trial_ranker.get_ayesha_trial_ranker") as mock_get_ranker:
        mock_ranker = MagicMock()
        mock_ranker.rank_trials_for_ayesha_with_details.return_value = mock_trials
        mock_get_ranker.return_value = mock_ranker
        
        # Mock other services called by orchestrator to avoid network calls
        with patch("api.services.holistic_score_service.HolisticScoreService._compute_pgx_safety") as mock_pgx, \
             patch("api.services.holistic_score_service.HolisticScoreService._compute_resistance_risk") as mock_res, \
             patch("api.services.ayesha_care_plan.orchestrator.get_ayesha_drug_efficacy_service") as mock_get_wiwfm:
    
            mock_pgx.return_value = (1.0, {"status": "ok", "contraindicated": False})
            mock_res.return_value = (0.5, {"risk_level": "LOW"})
            
            mock_wiwfm_service = MagicMock()
            mock_wiwfm_service.get_drug_efficacy.return_value = {"status": "success", "results": []}
            mock_get_wiwfm.return_value = mock_wiwfm_service
    
            response = await orchestrator.get_complete_care_plan(request)
            
            trials = response.trials["trials"]
            assert len(trials) == 2
            
            parp_trial = next(t for t in trials if "PARP" in t["title"])
            plat_trial = next(t for t in trials if "Platinum" in t["title"])
            
            # Scenario D deprioritizes PARP
            has_deprioritize_caveat = any("Deprioritized" in c for c in parp_trial.get("holistic_caveats", []))
            assert has_deprioritize_caveat, f"PARP trial missing deprioritize caveat. Caveats: {parp_trial.get('holistic_caveats')}"
            
            # Scenario D promotes Platinum
            has_promote_caveat = any("Promoted" in c for c in plat_trial.get("holistic_caveats", []))
            assert has_promote_caveat, f"Platinum trial missing promote caveat. Caveats: {plat_trial.get('holistic_caveats')}"
            
            print("✅ Evo2 Integration End-to-End Test Passed!")

if __name__ == "__main__":
    asyncio.run(test_evo2_pivot_integration_end_to_end())
