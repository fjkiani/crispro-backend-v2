import pytest
from api.services.kill_chain.policy import KillChainPolicy, KillChainState
from api.services.kill_chain.models import (
    ResistanceClass, 
    SIGNAL_NRF2_ACTIVATION, 
    SIGNAL_SLC31A1_LOSS,
    RESISTANCE_RISK_SEVERE
)

def test_nrf2_activation_trigger():
    """Test that NRF2_ACTIVATION + CA-125 rising triggers resistance detection."""
    kc = KillChainPolicy(patient_id="test_nrf2")
    
    # 1. Add CA-125 rising (Signal 1)
    kc.add_ca125(value=100.0, date="2025-01-01")
    kc.add_ca125(value=150.0, date="2025-01-15")
    kc.add_ca125(value=200.0, date="2025-02-01")
    assert kc._active_signals["CA125_RISING"] is True
    
    # 2. Add NRF2 trigger (Signal 2)
    result = kc.add_nrf2_signal(triggered=True)
    
    assert kc.state == KillChainState.RESISTANCE_DETECTED
    assert SIGNAL_NRF2_ACTIVATION in result["active_signals"]
    assert result["confidence"] == "HIGH"
    assert result["resistance_risk_score"] == RESISTANCE_RISK_SEVERE

def test_slc31a1_loss_trigger():
    """Test that SLC31A1 loss (log2fc < -1.5) + ctDNA triggers resistance detection."""
    kc = KillChainPolicy(patient_id="test_slc31a1")
    
    # 1. Add ctDNA signal (Signal 1)
    kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
    assert kc._active_signals["CTDNA_MRD"] is True
    
    # 2. Add SLC31A1 loss (Signal 2)
    result = kc.add_slc31a1_signal(log2fc=-2.0)
    
    assert kc.state == KillChainState.RESISTANCE_DETECTED
    assert result["slc31a1_flagged"] is True
    assert SIGNAL_SLC31A1_LOSS in result["active_signals"]
    assert result["confidence"] == "HIGH"

def test_new_vectors_and_mappings():
    """Verify that new genes map to correct resistance classes and vectors."""
    kc = KillChainPolicy(patient_id="test_vectors")
    
    # Test NRF2 complex mapping
    assert kc.get_resistance_class([{"gene": "RBX1"}]) == "NRF2_ACTIVATION"
    assert kc.get_resistance_class([{"gene": "KEAP1"}]) == "NRF2_ACTIVATION"
    
    # Test SLC31A1 mapping
    assert kc.get_resistance_class([{"gene": "SLC31A1"}]) == "DRUG_UPTAKE_LOSS"
    
    # Test NRF2 vector contents
    vector_data = kc.get_next_strike_vector("NRF2_ACTIVATION")
    vec = vector_data["sae_mechanism_vector"]
    assert vec["ddr"] == 0.1
    assert vec["mapk"] == 0.4
    
    # Test CDK12 refined vector (HGSOC)
    vector_data_cdk12 = kc.get_next_strike_vector("CDK12_TDP")
    vec_cdk12 = vector_data_cdk12["sae_mechanism_vector"]
    assert vec_cdk12["io"] == 0.5  # Refined from 0.8
