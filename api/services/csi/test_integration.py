"""
Integration tests for CSI v0 with Holistic Clinical Benefit Score

Tests that CSI v0 outputs integrate correctly with Holistic Score.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock

from .service import compute_csi_v0
from api.services.holistic_clinical_benefit import compute_holistic_clinical_benefit_score


@pytest.mark.asyncio
async def test_csi_integration_with_holistic_score():
    """
    Test that CSI v0 outputs are correctly used by Holistic Score.
    
    This verifies the integration between CSI v0 and Holistic Score.
    """
    # 1. Compute CSI v0 outputs
    csi_result = await compute_csi_v0(
        patient_id="test_patient",
        regimen_id="test_regimen",
        patient_mechanism_vector=[0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0],
        regimen_moa_vector=[0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0],
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 1},
        clinical_features={"disease_site": "ovary", "stage": "III"}
    )
    
    # 2. Convert to Holistic Score input format
    csi_outputs = csi_result.to_holistic_score_input()
    
    # 3. Compute Holistic Score with CSI outputs
    holistic_result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="next_line",
        csi_outputs=csi_outputs,
        clinical_features={"disease_site": "ovary"}
    )
    
    # 4. Verify CSI values were used
    assert holistic_result["M"] == csi_result.mechanism_fit  # Should use CSI M
    assert holistic_result["P"] == csi_result.baseline_risk  # Should use CSI P_contrib
    assert holistic_result["provenance"]["csi_source"] == "yes"
    
    print(f"✅ CSI integration test passed: M={holistic_result['M']}, P={holistic_result['P']}")


@pytest.mark.asyncio
async def test_csi_vs_direct_computation():
    """
    Test that CSI provides same or better results than direct computation.
    
    Compares CSI outputs with direct Holistic Score computation (without CSI).
    """
    patient_vector = [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]
    regimen_vector = [0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]
    
    # Compute with CSI
    csi_result = await compute_csi_v0(
        patient_id="test_patient",
        regimen_id="test_regimen",
        patient_mechanism_vector=patient_vector,
        regimen_moa_vector=regimen_vector,
        timing_features={"PFI_category": "sensitive"},
        clinical_features={"disease_site": "ovary"}
    )
    
    # Compute without CSI (direct)
    holistic_direct = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="next_line",
        patient_profile={"mechanism_vector": patient_vector},
        regimen={"moa_vector": regimen_vector},
        timing_features={"PFI_category": "sensitive"},
        clinical_features={"disease_site": "ovary"}
    )
    
    # CSI should provide same or better mechanism fit
    assert csi_result.mechanism_fit == holistic_direct["M"]  # Should match (same computation)
    
    # CSI baseline risk should match direct P computation
    assert csi_result.baseline_risk == holistic_direct["P"]  # Should match (same computation)
    
    print(f"✅ CSI vs direct comparison: M match={csi_result.mechanism_fit == holistic_direct['M']}, "
          f"P match={csi_result.baseline_risk == holistic_direct['P']}")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
