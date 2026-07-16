
import asyncio
import logging
import sys
import os
from typing import Dict, Any

# Ensure we can import from api
sys.path.append(os.getcwd())

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from api.routers.ayesha_trials.routes import search_ayesha_trials
from api.routers.ayesha_trials.schemas import AyeshaTrialSearchRequest

async def main():
    print("\n⚔️ RUNNING AYESHA TRIAL SEARCH (MODULAR REAL LOGIC) ⚔️\n")
    
    # Ayesha's Profile (Stage IVB HGSOC, MBD4-deficient, TP53-mutant)
    # SAE Vector derived from MBD4 deficiency (High DDR, High IO)
    request = AyeshaTrialSearchRequest(
        ca125_value=2842.0,
        stage="IVB",
        treatment_line="first-line",
        germline_status="MBD4-MANS syndrome",
        location_state="NY",
        max_results=10,
        tumor_context={
            "pd_l1": {"status": "POSITIVE", "cps": 10},
            "p53_status": "MUTANT",
            "histology": "High Grade Serous"
        },
        # High DDR (MBD4), High IO (MBD4/PD-L1), Moderate VEGF (Standard)
        sae_mechanism_vector={
            "ddr": 0.90,  
            "mapk": 0.10,
            "pi3k": 0.15,
            "vegf": 0.60,
            "her2": 0.05,
            "io": 0.85,
            "efflux": 0.10
        }
    )
    
    try:
        response = await search_ayesha_trials(request)
        
        print(f"\n✅ Found {len(response.trials)} trials in top list (Total candidates: {response.summary['total_candidates']})")
        print(f"✅ Provenance: {response.provenance['search_method']} | {response.provenance['tagging_method']}")
        print("\n🏆 TOP 20 TRIALS FOR AYESHA:\n")
        
        for i, trial in enumerate(response.trials, 1):
            score = trial.get('holistic_score', 0.0)
            breakdown = trial.get('scoring_breakdown', {})
            reasoning = trial.get('reasoning', {})
            moa = trial.get('moa_vector', {})
            
            # Identify primary mechanism
            primary_mechs = [k.upper() for k, v in moa.items() if v > 0.5]
            
            print(f"{i}. [{trial['nct_id']}] {trial['title'][:80]}...")
            print(f"   SCORE: {score:.3f} (Mech: {breakdown.get('mechanism_fit_score', 0):.2f}, Elig: {breakdown.get('eligibility_score', 0):.2f}, PGx: {breakdown.get('pgx_safety_score', 0):.2f})")
            print(f"   MECHANISMS: {', '.join(primary_mechs)} | Source: {trial.get('moa_source')}")
            print(f"   WHY: {reasoning.get('why_good_fit', ['matches profile'])[0]}")
            print("-" * 80)
            
    except Exception as e:
        logger.error(f"Search failed: {e}", exc_info=True)

if __name__ == "__main__":
    asyncio.run(main())
