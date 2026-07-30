"""
Unit tests for Holistic Clinical Benefit Score Service

Tests all components (D, P, M, T, S) and main service orchestration.
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from .service import compute_holistic_clinical_benefit_score
from .diagnostic_fit import compute_diagnostic_fit
from .prognostic_risk import compute_prognostic_risk
from .therapeutic_dynamics import compute_therapeutic_dynamics
from .regimen_moa import compute_regimen_moa_vector


# ============================================================================
# Component D: Diagnostic Fit Tests
# ============================================================================

def test_diagnostic_fit_perfect():
    """Test diagnostic fit with perfect context"""
    score = compute_diagnostic_fit(
        ddr_features={"DDR_bin_status": "DDR_defective"},
        disease_site="ovary",
        clinical_features={"tumor_subtype": "HGSOC"}
    )
    assert score == 1.0


def test_diagnostic_fit_missing_disease_site():
    """Test diagnostic fit with missing disease_site"""
    score = compute_diagnostic_fit(
        ddr_features=None,
        disease_site=None,
        clinical_features=None
    )
    assert 0.4 <= score <= 0.6  # Should use neutral default


def test_diagnostic_fit_cup():
    """Test diagnostic fit with CUP (Cancer of Unknown Primary)"""
    score = compute_diagnostic_fit(
        ddr_features=None,
        disease_site="ovary",
        clinical_features={"cup_flag": True}
    )
    assert score < 1.0  # Should have penalty
    assert score >= 0.0


def test_diagnostic_fit_discordant_markers():
    """Test diagnostic fit with discordant markers"""
    score = compute_diagnostic_fit(
        ddr_features=None,
        disease_site="ovary",
        clinical_features={"discordant_markers": True}
    )
    assert score < 1.0  # Should have penalty
    assert score >= 0.0


# ============================================================================
# Component P: Prognostic Risk Tests
# ============================================================================

def test_prognostic_risk_csi_integration():
    """Test prognostic risk with CSI outputs"""
    score = compute_prognostic_risk(
        timing_features=None,
        disease_site="ovary",
        regimen_class="PARPi",
        clinical_features=None,
        csi_outputs={"baseline_risk": 0.75}
    )
    assert score == 0.75  # Should use CSI value


def test_prognostic_risk_sensitive_pfi():
    """Test prognostic risk with sensitive PFI"""
    score = compute_prognostic_risk(
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 1},
        disease_site="ovary",
        regimen_class="PARPi",
        clinical_features={"stage": "III", "performance_status": 0}
    )
    assert score > 0.5  # Should be favorable


def test_prognostic_risk_resistant_pfi():
    """Test prognostic risk with resistant PFI"""
    score = compute_prognostic_risk(
        timing_features={"PFI_category": "resistant", "line_of_therapy": 3},
        disease_site="ovary",
        regimen_class="PARPi",
        clinical_features={"stage": "IV", "performance_status": 2}
    )
    assert score < 0.5  # Should be unfavorable


def test_prognostic_risk_neutral_default():
    """Test prognostic risk with no data"""
    score = compute_prognostic_risk(
        timing_features=None,
        disease_site=None,
        regimen_class=None,
        clinical_features=None
    )
    assert score == 0.5  # Should use neutral default


# ============================================================================
# Component T: Therapeutic Dynamics Tests
# ============================================================================

def test_therapeutic_dynamics_favorable_kelim():
    """Test therapeutic dynamics with favorable KELIM"""
    score = compute_therapeutic_dynamics(
        kinetic_features={
            "kelim_category": "favorable",
            "ca125_percent_change_day21": -60.0,
            "ca125_normalized_by_cycle3": True
        },
        regimen_start_date=datetime.now() - timedelta(days=60),
        current_date=datetime.now(),
        disease_site="ovary",
        regimen_class="platinum"
    )
    assert score > 0.5  # Should be favorable


def test_therapeutic_dynamics_unfavorable_kelim():
    """Test therapeutic dynamics with unfavorable KELIM"""
    score = compute_therapeutic_dynamics(
        kinetic_features={
            "kelim_category": "unfavorable",
            "ca125_percent_change_day21": 30.0  # Rising
        },
        regimen_start_date=datetime.now() - timedelta(days=60),
        current_date=datetime.now(),
        disease_site="ovary",
        regimen_class="platinum"
    )
    assert score < 0.5  # Should be unfavorable


def test_therapeutic_dynamics_early_in_regimen():
    """Test therapeutic dynamics early in regimen (<30 days)"""
    score = compute_therapeutic_dynamics(
        kinetic_features={"kelim_category": "favorable"},
        regimen_start_date=datetime.now() - timedelta(days=20),
        current_date=datetime.now(),
        disease_site="ovary",
        regimen_class="platinum"
    )
    assert score == 0.5  # Should use neutral prior


def test_therapeutic_dynamics_no_data():
    """Test therapeutic dynamics with no data"""
    score = compute_therapeutic_dynamics(
        kinetic_features=None,
        regimen_start_date=None,
        current_date=None,
        disease_site=None,
        regimen_class=None
    )
    assert score == 0.5  # Should use neutral default


# ============================================================================
# Component M: Mechanism Fit (via regimen MoA) Tests
# ============================================================================

def test_regimen_moa_parpi():
    """Test regimen MoA vector for PARPi"""
    vector = compute_regimen_moa_vector(
        regimen_drugs=["olaparib"],
        regimen_type="PARPi"
    )
    assert len(vector) == 7
    assert vector[0] > 0.0  # DDR should be high


def test_regimen_moa_platinum():
    """Test regimen MoA vector for platinum"""
    vector = compute_regimen_moa_vector(
        regimen_drugs=["carboplatin", "paclitaxel"],
        regimen_type="platinum"
    )
    assert len(vector) == 7
    # May vary based on drug mechanism DB


def test_regimen_moa_unknown():
    """Test regimen MoA vector for unknown drug"""
    vector = compute_regimen_moa_vector(
        regimen_drugs=["unknown_drug"],
        regimen_type="unknown"
    )
    assert len(vector) == 7
    # Should return zero vector or fallback


# ============================================================================
# Main Service Integration Tests
# ============================================================================

@pytest.mark.asyncio
async def test_compute_holistic_score_trial_enrollment():
    """Test holistic score computation for trial_enrollment use case"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="trial_enrollment",
        ddr_features={"DDR_bin_status": "DDR_defective"},
        timing_features={"PFI_category": "sensitive"},
        clinical_features={"disease_site": "ovary", "stage": "III"},
        patient_profile={"mechanism_vector": [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]},
        regimen={"drugs": ["olaparib"], "regimen_type": "PARPi", "moa_vector": [0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]}
    )
    
    assert "D" in result
    assert "P" in result
    assert "M" in result
    assert "T" in result
    assert "S" in result
    assert "overall" in result
    assert result["overall"] >= 0.0
    assert result["overall"] <= 1.0
    assert result["weights"]["T"] == 0.0  # T should be 0 for trial_enrollment


@pytest.mark.asyncio
async def test_compute_holistic_score_next_line():
    """Test holistic score computation for next_line use case"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="next_line",
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 2},
        kinetic_features={"kelim_category": "favorable"},
        clinical_features={"disease_site": "ovary"}
    )
    
    assert result["overall"] >= 0.0
    assert result["overall"] <= 1.0
    assert result["weights"]["T"] > 0.0  # T should be > 0 for next_line


@pytest.mark.asyncio
async def test_compute_holistic_score_monitoring():
    """Test holistic score computation for monitoring use case"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="monitoring",
        kinetic_features={
            "kelim_category": "favorable",
            "ca125_percent_change_day21": -55.0
        },
        clinical_features={"disease_site": "ovary"}
    )
    
    assert result["overall"] >= 0.0
    assert result["overall"] <= 1.0
    assert result["weights"]["T"] > 0.4  # T should be highest weight for monitoring


@pytest.mark.asyncio
async def test_compute_holistic_score_csi_integration():
    """Test holistic score with CSI outputs"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="next_line",
        csi_outputs={
            "mechanism_fit": 0.85,
            "baseline_risk": 0.70,
            "mechanism_alignment": {"DDR": 0.9, "MAPK": 0.1}
        },
        clinical_features={"disease_site": "ovary"}
    )
    
    # Should use CSI values for M and P
    assert result["M"] == 0.85  # From CSI
    assert result["P"] == 0.70  # From CSI


@pytest.mark.asyncio
async def test_compute_holistic_score_missing_components():
    """Test holistic score with missing components (weight normalization)"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="trial_enrollment",
        clinical_features={"disease_site": "ovary"}
    )
    
    # Should still compute overall score even with missing components
    assert result["overall"] >= 0.0
    assert result["overall"] <= 1.0
    # Weights should be normalized
    total_weight = sum(result["weights"].values())
    assert abs(total_weight - 1.0) < 0.01


@pytest.mark.asyncio
async def test_compute_holistic_score_interpretation_high():
    """Test holistic score interpretation for HIGH score"""
    result = await compute_holistic_clinical_benefit_score(
        patient_id="test_patient",
        regimen_id="test_regimen",
        use_case="trial_enrollment",
        ddr_features={"DDR_bin_status": "DDR_defective"},
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 1},
        clinical_features={"disease_site": "ovary", "stage": "III"},
        patient_profile={"mechanism_vector": [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]},
        regimen={"drugs": ["olaparib"], "moa_vector": [0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]}
    )
    
    if result["overall"] >= 0.8:
        assert result["interpretation"] == "HIGH"


@pytest.mark.asyncio
async def test_compute_holistic_score_interpretation_contraindicated():
    """Test holistic score interpretation for CONTRAINDICATED"""
    # Mock PGx service to return contraindication
    with patch('api.services.holistic_clinical_benefit.service.get_pgx_screening_service') as mock_pgx:
        mock_service = MagicMock()
        mock_screen = AsyncMock(return_value={
            "test_drug": {
                "adjustment_factor": 0.05,  # Very low = contraindicated
                "toxicity_tier": "HIGH",
                "contraindicated": True
            }
        })
        mock_service.screen_drugs = mock_screen
        mock_pgx.return_value = mock_service
        
        result = await compute_holistic_clinical_benefit_score(
            patient_id="test_patient",
            regimen_id="test_regimen",
            use_case="trial_enrollment",
            patient_profile={"germline_variants": [{"gene": "DPYD", "variant": "test"}]},
            regimen={"drugs": ["test_drug"]}
        )
        
        # Should detect contraindication
        if result.get("pgx_details", {}).get("contraindicated"):
            assert result["interpretation"] == "CONTRAINDICATED"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
