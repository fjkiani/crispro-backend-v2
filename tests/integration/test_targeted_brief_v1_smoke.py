import pytest
import sys
import os

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from api.schemas.ayesha_target import CandidateQuery
from api.services.therapy_fit.service import targeted_therapy_service

@pytest.mark.asyncio
async def test_targeted_brief_v1_smoke():
    """
    Manager-Grade Smoke Test for V1 Contract.
    Verifies:
    1. Schema Compliance (provenance, gates)
    2. Logic Determinism (MBD4 penalty via GateEvent)
    3. Completeness Metadata
    """
    # 1. Setup Context (Ayesha-like: MBD4 Loss + High HRD)
    context = {
        "disease": "ovarian_cancer",
        "germline_mutations": [
            {"gene": "MBD4", "zygosity": "homozygous", "classification": "pathogenic"},
            {"gene": "BRCA1", "zygosity": "heterozygous", "classification": "pathogenic"}
        ],
        "tumor_context": {
            "somatic_mutations": [], # Triggers L2 completeness
            "hrd_score": 65, 
            "tmb": 5,
            "microsatellite_status": "MSS"
        }
    }
    
    query = CandidateQuery(
        patient_id="SMOKE_TEST_V1",
        disease_context=context
    )
    
    # 2. Fire Engine
    print("\n>>> FIRING V1 HARDENED ENGINE...")
    brief = targeted_therapy_service.generate_brief(query)
    
    # 3. Verify V1 Metadata
    print(f">>> Completeness: {brief.completeness_level}")
    assert brief.completeness_level == "L2", "Should be L2 due to tumor_context intent"
    assert brief.metadata["engine_version"] == "ZETA_V1_HARDENED"
    
    # 4. Verify MBD4 Gate Ledger
    # Olaparib should be penalized
    olaparib = next((o for o in brief.options if "olaparib" in o.drug_name.lower()), None)
    assert olaparib is not None
    
    print(f">>> Olaparib Final Score: {olaparib.final_score}")
    
    # Validate Provenance Objects
    assert olaparib.impact_score.source == "Heuristic"
    assert olaparib.impact_score.value < 0.3 # Should be low due to penalty
    
    # Validate Gate Events
    mbd4_gate = next((g for g in olaparib.gates_fired if g.gate_name == "MBD4_PARP_PENALTY"), None)
    assert mbd4_gate is not None
    assert mbd4_gate.verdict == "PENALTY"
    assert mbd4_gate.impact_factor == 0.2
    print(f">>> MBD4 Gate Found: {mbd4_gate.description}")

    # 5. Verify Safety Ledger
    # Olaparib default safety is SAFE
    assert olaparib.safety_flag == "SAFE"
    assert olaparib.safety_mult.value == 1.0
    assert olaparib.safety_mult.source == "Default" # Mock adapter
    
    # 6. Verify Sorting
    scores = [opt.final_score for opt in brief.options]
    assert scores == sorted(scores, reverse=True)
    
    print(f">>> V1 SMOKE TEST PASSED. LEDGER AUDITABLE.")

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_targeted_brief_v1_smoke())
