import sys
import os
import asyncio
from typing import Dict, Any

# Add project root to path
sys.path.append(os.getcwd())

from api.services.holistic_score_service import get_holistic_score_service

async def verify_gates():
    service = get_holistic_score_service()
    
    print("⚖️ VERIFY: Phase 4 Real Eligibility Gates\n")
    
    # Mock Trials
    mirvetuximab_trial = {
        "nct_id": "NCT_MIRV",
        "title": "Mirvetuximab Trial",
        "overall_status": "Recruiting",
        "eligibility_requirements": {"requires_folr1": True},
        "conditions": ["Ovarian Cancer"],
        "moa_vector": {"folr1": 1.0} # Dummy vector
    }
    
    platinum_res_trial = {
        "nct_id": "NCT_PLAT_RES",
        "title": "Platinum Resistant Trial",
        "overall_status": "Recruiting",
        "eligibility_requirements": {"requires_platinum_resistant": True},
        "conditions": ["Ovarian Cancer"],
    }

    # Test Case A: FOLR1 Logic
    print("--- Test A: FOLR1 Logic ---")
    
    # A1. FOLR1 Positive Patient
    p_folr1_pos = {
        "disease": "Ovarian Cancer",
        "biomarkers": {"folr1": "POSITIVE"}
    }
    res_pos = await service.compute_holistic_score(p_folr1_pos, mirvetuximab_trial)
    print(f"Patient FOLR1+: Score={res_pos.eligibility_score} (Expected 1.0) -> {res_pos.eligibility_breakdown}")
    
    # A2. FOLR1 Negative Patient
    p_folr1_neg = {
        "disease": "Ovarian Cancer",
        "biomarkers": {"folr1": "NEGATIVE"}
    }
    res_neg = await service.compute_holistic_score(p_folr1_neg, mirvetuximab_trial)
    print(f"Patient FOLR1-: Score={res_neg.eligibility_score} (Expected 0.0) -> {res_neg.eligibility_breakdown}")

    # Test Case B: Platinum Status Logic
    print("\n--- Test B: Platinum Status Logic ---")
    
    # B1. Platinum Resistant Patient
    p_plat_res = {
        "disease": "Ovarian Cancer",
        "biomarkers": {"platinum": "RESISTANT"}
    }
    res_pres = await service.compute_holistic_score(p_plat_res, platinum_res_trial)
    print(f"Patient Plat-Res: Score={res_pres.eligibility_score} (Expected 1.0) -> {res_pres.eligibility_breakdown}")
    
    # B2. Platinum Sensitive Patient
    p_plat_sen = {
        "disease": "Ovarian Cancer",
        "biomarkers": {"platinum": "SENSITIVE"}
    }
    res_psen = await service.compute_holistic_score(p_plat_sen, platinum_res_trial)
    print(f"Patient Plat-Sen: Score={res_psen.eligibility_score} (Expected 0.0) -> {res_psen.eligibility_breakdown}")

if __name__ == "__main__":
    asyncio.run(verify_gates())
