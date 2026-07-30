"""
Integration tests for Holistic Clinical Benefit Score Service

End-to-end tests verifying the complete flow from inputs to scores.
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from .service import compute_holistic_clinical_benefit_score


@pytest.mark.asyncio
async def test_end_to_end_trial_enrollment_ovarian_parpi():
    """
    End-to-end test: Ovarian cancer patient with PARPi regimen for trial enrollment.
    
    Scenario:
    - Patient: Ovarian HGSOC, BRCA1+, platinum-sensitive
    - Regimen: Olaparib (PARPi)
    - Use case: trial_enrollment
    """
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient_001",
        regimen_id="regimen_001",
        use_case="trial_enrollment",
        ddr_features={
            "DDR_bin_status": "DDR_defective",
            "BRCA_pathogenic": True,
            "HRD_status_inferred": "HRD_positive"
        },
        timing_features={
            "PFI_category": "sensitive",
            "PFI_days": 450,
            "line_of_therapy": 2,
            "regimen_type": "PARPi"
        },
        clinical_features={
            "disease_site": "ovary",
            "tumor_subtype": "HGSOC",
            "stage": "III",
            "performance_status": 0
        },
        patient_profile={
            "mechanism_vector": [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]  # DDR-high
        },
        regimen={
            "drugs": ["olaparib"],
            "regimen_type": "PARPi",
            "moa_vector": [0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]  # DDR-high
        }
    )
    
    # Verify all components are computed
    assert "D" in result
    assert "P" in result
    assert "M" in result
    assert "T" in result
    assert "S" in result
    assert "overall" in result
    
    # Verify scores are in valid range
    assert 0.0 <= result["D"] <= 1.0
    assert 0.0 <= result["P"] <= 1.0
    assert 0.0 <= result["M"] <= 1.0
    assert 0.0 <= result["T"] <= 1.0
    assert 0.0 <= result["S"] <= 1.0
    assert 0.0 <= result["overall"] <= 1.0
    
    # For trial_enrollment, T weight should be 0
    assert result["weights"]["T"] == 0.0
    
    # Verify weights sum to 1.0
    total_weight = sum(result["weights"].values())
    assert abs(total_weight - 1.0) < 0.01
    
    # Verify interpretation exists
    assert result["interpretation"] in ["HIGH", "MEDIUM", "LOW", "VERY_LOW", "CONTRAINDICATED"]
    assert len(result["recommendation"]) > 0
    
    # Verify provenance
    assert "provenance" in result
    assert result["provenance"]["use_case"] == "trial_enrollment"
    assert result["provenance"]["service"] == "HolisticClinicalBenefitService"
    
    print(f"✅ End-to-end test passed: overall={result['overall']:.3f}, interpretation={result['interpretation']}")


@pytest.mark.asyncio
async def test_end_to_end_monitoring_with_kinetics():
    """
    End-to-end test: Monitoring use case with KELIM/CA-125 kinetics.
    
    Scenario:
    - Patient: Ovarian HGSOC, on platinum therapy
    - Regimen: Carboplatin/paclitaxel (ongoing, 60 days)
    - Use case: monitoring
    - KELIM: Favorable (K=1.2)
    """
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient_002",
        regimen_id="regimen_002",
        use_case="monitoring",
        timing_features={
            "regimen_type": "platinum",
            "regimen_start_date": (datetime.now() - timedelta(days=60)).isoformat(),
            "line_of_therapy": 1
        },
        kinetic_features={
            "kelim_category": "favorable",
            "kelim_k_value": 1.2,
            "ca125_percent_change_day21": -55.0,
            "ca125_percent_change_day42": -60.0,
            "ca125_normalized_by_cycle3": True
        },
        clinical_features={
            "disease_site": "ovary",
            "tumor_subtype": "HGSOC"
        }
    )
    
    # For monitoring, T should have highest weight
    assert result["weights"]["T"] > 0.4
    
    # T should be favorable (favorable KELIM)
    assert result["T"] > 0.5
    
    # Verify overall score
    assert 0.0 <= result["overall"] <= 1.0
    
    print(f"✅ Monitoring test passed: T={result['T']:.3f}, overall={result['overall']:.3f}")


@pytest.mark.asyncio
async def test_end_to_end_csi_integration():
    """
    End-to-end test: CSI integration for M and P components.
    
    Scenario:
    - CSI provides mechanism_fit and baseline_risk
    - Service should use CSI values instead of computing separately
    """
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient_003",
        regimen_id="regimen_003",
        use_case="next_line",
        csi_outputs={
            "mechanism_fit": 0.85,
            "baseline_risk": 0.72,
            "mechanism_alignment": {
                "DDR": 0.9,
                "MAPK": 0.1,
                "PI3K": 0.05
            }
        },
        clinical_features={
            "disease_site": "ovary"
        }
    )
    
    # Should use CSI values
    assert result["M"] == 0.85  # From CSI
    assert result["P"] == 0.72  # From CSI
    assert result["mechanism_alignment"]["DDR"] == 0.9  # From CSI
    
    print(f"✅ CSI integration test passed: M={result['M']}, P={result['P']}")


@pytest.mark.asyncio
async def test_end_to_end_minimal_inputs():
    """
    End-to-end test: Minimal inputs (missing components should use defaults).
    
    Tests that service handles missing data gracefully.
    """
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient_004",
        regimen_id="regimen_004",
        use_case="trial_enrollment",
        clinical_features={
            "disease_site": "ovary"
        }
    )
    
    # Should still compute scores with defaults
    assert 0.0 <= result["overall"] <= 1.0
    assert "interpretation" in result
    
    # Weights should be normalized
    total_weight = sum(result["weights"].values())
    assert abs(total_weight - 1.0) < 0.01
    
    # Component availability should be tracked
    assert "component_available" in result
    assert isinstance(result["component_available"], dict)
    
    print(f"✅ Minimal inputs test passed: overall={result['overall']:.3f}")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
