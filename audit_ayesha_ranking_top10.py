
import asyncio
import logging
import sys
import os
from types import SimpleNamespace
from typing import List, Dict, Any

# Ensure we can import from api
sys.path.append(os.getcwd())

# Configure logging
logging.basicConfig(level=logging.ERROR) # Only show errors, cleaner output
logger = logging.getLogger(__name__)

# Mock the Request Object
class MockCompleteCareRequest:
    def __init__(self):
        self.max_trials = 1200 # Request ALL
        self.age = 40
        self.location_state = "NY"
        self.germline_status = "positive" # MBD4
        self.treatment_history = [] # Naive
        self.tumor_context = {
            "disease_type": "ovarian_cancer_hgs",
            # MBD4 Mutation -> High DDR Sensitivity
            "somatic_mutations": [
                {"gene": "TP53", "variant": "mutant"},
                {"gene": "MBD4", "variant": "loss_of_function"} 
            ],
            "biomarkers": {
                "p53_status": "MUTANT_TYPE",
                "pd_l1_status": "POSITIVE",
                "mmr_status": "PRESERVED" 
            }
        }

async def run_simulation():
    print("--- ZETA SIMULATION: AYESHA TRIAL RANKING ---")
    print("Mode: Mars Rules (Minimal Viable Proof)")
    
    try:
        from api.services.ayesha_care_plan.trial_service import get_ayesha_trial_service
        
        service = get_ayesha_trial_service()
        request = MockCompleteCareRequest()
        
        # Ayesha's Mechanism Vector (DDR High)
        # [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        mechanism_vector = [0.88, 0.12, 0.15, 0.10, 0.05, 0.2, 0.0]
        
        print(f"Profile: Age {request.age}, {request.location_state}, {request.germline_status} (MBD4+)")
        print(f"Vector: {mechanism_vector}")
        print(f"Fetching top {request.max_trials} trials...")
        
        response = await service.get_trials(request, mechanism_vector)
        
        trials = response.get("trials", [])
        print(f"Received {len(trials)} trials.")
        
        print("\n--- TOP RANKED TRIALS ---")
        for i, t in enumerate(trials[:10]):
            hs = t.get('holistic_score', 0.0)
            print(f"\n#{i+1} [Score: {hs:.3f}] {t.get('nct_id')}")
            print(f"Title: {t.get('title')[:100]}...")
            reasoning = t.get('reasoning', '')
            if not isinstance(reasoning, str):
                reasoning = str(reasoning)
            print(f"Rec: {t.get('holistic_interpretation')} - {reasoning[:100]}...")
            print(f"   Breakdown: Mech={t.get('mechanism_fit_score', 0.0):.2f} | Elig={t.get('eligibility_score', 0.0):.2f} | PGx={t.get('pgx_safety_score', 0.0):.2f} | ResistRisk={t.get('resistance_risk_score', 0.0):.2f}")
            if t.get('holistic_caveats'):
                print(f"   Caveats: {t.get('holistic_caveats')}")

    except Exception as e:
        logger.exception("Simulation failed")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(run_simulation())
