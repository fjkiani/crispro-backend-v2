"""
Unit tests for CSI v0 Service

Tests mechanism fit (M) and baseline risk (P_contrib) components.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock

from .service import compute_csi_v0, CSIService
from .models import CSIv0Result
from .mechanism_fit import compute_csi_mechanism_fit
from .baseline_risk import compute_csi_baseline_risk


# ============================================================================
# Mechanism Fit Component Tests
# ============================================================================

def test_mechanism_fit_perfect_alignment():
    """Test mechanism fit with perfect alignment"""
    patient_vector = [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]  # DDR-high
    regimen_vector = [0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]  # DDR-high
    
    score, alignment = compute_csi_mechanism_fit(
        patient_mechanism_vector=patient_vector,
        regimen_moa_vector=regimen_vector
    )
    
    assert 0.0 <= score <= 1.0
    assert score > 0.8  # Should be high alignment
    assert "DDR" in alignment or len(alignment) > 0


def test_mechanism_fit_poor_alignment():
    """Test mechanism fit with poor alignment"""
    patient_vector = [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]  # DDR-high
    regimen_vector = [0.1, 0.9, 0.1, 0.1, 0.1, 0.1, 0.0]  # MAPK-high
    
    score, alignment = compute_csi_mechanism_fit(
        patient_mechanism_vector=patient_vector,
        regimen_moa_vector=regimen_vector
    )
    
    assert 0.0 <= score <= 1.0
    assert score < 0.5  # Should be low alignment


def test_mechanism_fit_missing_vectors():
    """Test mechanism fit with missing vectors"""
    score, alignment = compute_csi_mechanism_fit(
        patient_mechanism_vector=None,
        regimen_moa_vector=[0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0]
    )
    
    assert score == 0.5  # Should use default
    assert alignment == {}


# ============================================================================
# Baseline Risk Component Tests
# ============================================================================

def test_baseline_risk_sensitive_pfi():
    """Test baseline risk with sensitive PFI"""
    score = compute_csi_baseline_risk(
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 1},
        disease_site="ovary",
        regimen_class="PARPi",
        clinical_features={"stage": "III", "performance_status": 0}
    )
    
    assert score > 0.5  # Should be favorable


def test_baseline_risk_resistant_pfi():
    """Test baseline risk with resistant PFI"""
    score = compute_csi_baseline_risk(
        timing_features={"PFI_category": "resistant", "line_of_therapy": 3},
        disease_site="ovary",
        regimen_class="PARPi",
        clinical_features={"stage": "IV", "performance_status": 2}
    )
    
    assert score < 0.5  # Should be unfavorable


def test_baseline_risk_no_data():
    """Test baseline risk with no data"""
    score = compute_csi_baseline_risk(
        timing_features=None,
        disease_site=None,
        regimen_class=None,
        clinical_features=None
    )
    
    assert score == 0.5  # Should use neutral default


# ============================================================================
# Main Service Integration Tests
# ============================================================================

@pytest.mark.asyncio
async def test_compute_csi_v0_complete():
    """Test complete CSI v0 computation"""
    result = await compute_csi_v0(
        patient_id="test_patient",
        regimen_id="test_regimen",
        patient_mechanism_vector=[0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0],
        regimen_moa_vector=[0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0],
        timing_features={"PFI_category": "sensitive", "line_of_therapy": 1},
        clinical_features={"disease_site": "ovary", "stage": "III"}
    )
    
    assert isinstance(result, CSIv0Result)
    assert 0.0 <= result.mechanism_fit <= 1.0
    assert 0.0 <= result.baseline_risk <= 1.0
    assert isinstance(result.mechanism_alignment, dict)
    assert "provenance" in result.provenance


@pytest.mark.asyncio
async def test_compute_csi_v0_minimal():
    """Test CSI v0 with minimal inputs"""
    result = await compute_csi_v0(
        patient_id="test_patient",
        regimen_id="test_regimen",
        patient_mechanism_vector=[0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0],
        regimen_moa_vector=[0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]
    )
    
    assert isinstance(result, CSIv0Result)
    assert 0.0 <= result.mechanism_fit <= 1.0
    assert result.baseline_risk == 0.5  # Should use default


@pytest.mark.asyncio
async def test_csi_to_holistic_score_input():
    """Test CSI result conversion to Holistic Score input format"""
    result = await compute_csi_v0(
        patient_id="test_patient",
        regimen_id="test_regimen",
        patient_mechanism_vector=[0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.0],
        regimen_moa_vector=[0.95, 0.05, 0.05, 0.05, 0.05, 0.05, 0.0]
    )
    
    holistic_input = result.to_holistic_score_input()
    
    assert "mechanism_fit" in holistic_input
    assert "baseline_risk" in holistic_input
    assert "mechanism_alignment" in holistic_input
    assert holistic_input["mechanism_fit"] == result.mechanism_fit
    assert holistic_input["baseline_risk"] == result.baseline_risk


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
