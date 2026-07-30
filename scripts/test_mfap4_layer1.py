import asyncio
import sys
import os
import logging

# Ensure project root is in python path
sys.path.append(os.path.join(os.getcwd(), 'oncology-coPilot', 'oncology-backend-minimal'))

# Import Service and Dependencies
from api.services.resistance_prophet_service import get_resistance_prophet_service

# Mock Logger
logging.basicConfig(level=logging.INFO)

async def test_mfap4_detection():
    service = get_resistance_prophet_service()
    
    # Mock Treatment History
    tx_history = [{"drug": "cisplatin", "date": "2024-01-01"}]
    
    # Scenario 1: MFAP4 High (Should DETECT for Layer 1)
    print("\n--- Test 1: MFAP4 High Expression (Layer 1 Intrinsic) ---")
    features_active = {
        "dna_repair_capacity": 0.5,
        "features": {}, # Empty SAE
        "expression": {
            "MFAP4": 2.0, # > 1.5 Threshold
            "VIM": 0.5
        }
    }
    
    pred1 = await service.predict_resistance(
        patient_id="test_patient_mfap4",
        disease_type="ovarian",
        current_sae_features=features_active,
        treatment_history=tx_history,
        return_object=True
    )
    
    print(f"Risk Level: {pred1.risk_level}")
    mfap_signal = next((s for s in pred1.signals_detected if "Intrinsic Resistance" in s.rationale), None)
    
    if mfap_signal and mfap_signal.detected:
        print("✅ MFAP4 Signal Detected!")
        print(f"Rationale: {mfap_signal.rationale}")
        print(f"Probability: {mfap_signal.probability}")
    else:
        print("❌ FAILED: MFAP4 Signal NOT detected.")
        
    # Scenario 2: MFAP4 Low (Should NOT DETECT)
    print("\n--- Test 2: MFAP4 Low Expression ---")
    features_inactive = {
        "dna_repair_capacity": 0.5,
        "features": {},
        "expression": {
            "MFAP4": 0.5 # < 1.5 Threshold
        }
    }
    
    pred2 = await service.predict_resistance(
        patient_id="test_patient_mfap4",
        disease_type="ovarian",
        current_sae_features=features_inactive,
        treatment_history=tx_history,
        return_object=True
    )

    mfap_signal_2 = next((s for s in pred2.signals_detected if "Intrinsic Resistance" in s.rationale), None)
    if not mfap_signal_2 or not mfap_signal_2.detected:
         print("✅ Passed: No MFAP4 Signal detected (Low Expression).")
    else:
         print(f"❌ FAILED: Signal detected unexpectedly: {mfap_signal_2.rationale}")

if __name__ == "__main__":
    asyncio.run(test_mfap4_detection())
