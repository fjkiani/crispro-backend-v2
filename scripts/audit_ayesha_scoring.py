
import asyncio
import os
import sys
import json
from pprint import pprint

# Ensure project root is in path
sys.path.append(os.getcwd())

from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE
from api.services.therapy_fit.service import TargetedTherapyService, scorer
from api.schemas.ayesha_target import CandidateQuery

async def audit_scoring():
    print("running Audit: Ayesha Therapy Fit Scoring (L1)\n")
    
    # 1. Print Profile Highlights
    print(f"Patient ID: {AYESHA_BASE_PROFILE['patient_id']}")
    print(f"Disease: {AYESHA_BASE_PROFILE['disease']}")
    germline = [m['gene'] for m in AYESHA_BASE_PROFILE['germline_mutations']]
    print(f"Germline Mutations: {germline}")
    print(f"Tumor Context: {json.dumps(AYESHA_BASE_PROFILE['tumor_context'], indent=2)}")
    
    # 2. Extract Biomarkers (simulating service logic)
    # Fix for NoneType error in _extract_biomarkers
    profile_copy = AYESHA_BASE_PROFILE.copy()
    if profile_copy['tumor_context'].get('hrd_score') is None:
        profile_copy['tumor_context']['hrd_score'] = 0
    if profile_copy['tumor_context'].get('tmb') is None:
        profile_copy['tumor_context']['tmb'] = 0
        
    biomarkers = scorer._extract_biomarkers(profile_copy)
    print(f"\nExtracted Biomarkers: {biomarkers}\n")
    
    # 3. Initialize Service
    service = TargetedTherapyService()
    
    # 4. Load Candidates manually to inspect specific drugs
    candidates = service._load_candidates()
    
    target_drugs = ["Olaparib", "Letrozole", "Niraparib", "Rucaparib"]
    
    print("--- Detailed Scoring Audit ---\n")
    
    results = []
    
    for cand in candidates:
        name = cand.get("name")
        if name in target_drugs:
            # Score using the actual scorer
            # Note: _get_impact might fail if engines aren't running, but we expect it to return default/mock if so?
            # actually _get_impact calls self.efficacy_orch... which might need a running service or mock.
            # But wait, scorer handles exceptions in _get_impact and returns 0.5 default.
            
            score_result = await scorer.score(cand, profile_copy)
            results.append(score_result)
            
            print(f"Drug: {name}")
            print(f"  Final Score: {score_result.final_score}")
            print(f"  Impact (WIWFM): {score_result.impact_score.value}")
            print(f"  Safety Mult: {score_result.safety_mult.value}")
            print(f"  Access Bonus: {score_result.access_bonus.value}")
            print(f"  Rank: {score_result.rank}")
            print(f"  Rationale: {score_result.rationale}")
            print("  Gates Fired:")
            for g in score_result.gates_fired:
                 print(f"    - {g.gate_name}: {g.verdict} (Impact: {g.impact_factor}) -> {g.description}")
            print("-" * 40)

    # Sort to see final ranking among these
    results.sort(key=lambda x: x.final_score, reverse=True)
    print("\n--- Final Ranking (Audit Subset) ---")
    for i, res in enumerate(results):
        print(f"{i+1}. {res.drug_name} (Score: {res.final_score})")

if __name__ == "__main__":
    asyncio.run(audit_scoring())
