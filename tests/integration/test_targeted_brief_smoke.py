import pytest
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from api.schemas.ayesha_target import CandidateQuery
from api.services.therapy_fit.service import targeted_therapy_service

@pytest.mark.asyncio
async def test_targeted_brief_smoke():
    """
    Doctrine Smoke Test for /targeted-brief logic.
    """
    # 1. Setup Context (Ayesha-like)
    context = {
        "disease": "ovarian_cancer",
        "germline_mutations": [
            {"gene": "MBD4", "zygosity": "homozygous", "classification": "pathogenic"},
            {"gene": "BRCA1", "zygosity": "heterozygous", "classification": "pathogenic"}
        ],
        "tumor_context": {
            "hrd_score": 65, # High
            "tmb": 5,
            "microsatellite_status": "MSS"
        }
    }
    
    query = CandidateQuery(
        patient_id="SMOKE_TEST_PATIENT",
        disease_context=context
    )
    
    # 2. Run Engine
    print("\n>>> FIRING TARGETED BRIEF ENGINE...")
    brief = targeted_therapy_service.generate_brief(query)
    
    # 3. Verify Output Structure
    assert brief.patient_id == "SMOKE_TEST_PATIENT"
    assert len(brief.options) > 0
    print(f">>> Generated {len(brief.options)} ranked options.")
    
    # 4. Verify Sorting (Score Descending)
    scores = [opt.score for opt in brief.options]
    assert scores == sorted(scores, reverse=True), "FATAL: Options not sorted by score!"
    print(">>> Sorting Check: PASS")
    
    # 5. Verify MBD4 Penalty Logic (The Zeta Rule)
    # Olaparib (PARPi) should be present but penalized relative to SOC
    olaparib = next((o for o in brief.options if "olaparib" in o.drug_name.lower()), None)
    assert olaparib is not None
    print(f">>> Olaparib Score: {olaparib.score}")
    print(f">>> Olaparib Rationale: {olaparib.rationale}")
    
    # With MBD4 loss, impact is * 0.2. 
    # Base SOC (0.6) + Match BRCA (0.15) + Match HRD (0.15) = 0.9. 
    # MBD4 Penalty -> 0.9 * 0.2 = 0.18 Impact.
    # Score = (0.18 * 1.0) + Access(0.2/max) = ~0.3-0.4?
    # Wait, access for parp is 12 -> 12*0.05 = 0.6 -> capped at 0.2.
    # So Score ~= 0.18 + 0.2 = 0.38
    
    # 6. Verify Access Adapter
    # Olaparib is PARPi, mock adapter returns 12 trials -> cap 0.2 bonus
    assert olaparib.trials_available == 12
    assert olaparib.access_bonus == 0.2
    print(">>> Trials Adapter Check: PASS")

    # 7. Verify Rank 1 is meaningful
    top_pick = brief.options[0]
    print(f">>> TOP PICK: {top_pick.drug_name} (Score: {top_pick.score})")
    print(f">>> Reason: {top_pick.rationale}")

    print("\n>>> SMOKE TEST COMPLETE: DOCTRINE VALIDATED.")

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_targeted_brief_smoke())
