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

async def test_diamond_detection():
    service = get_resistance_prophet_service()
    
    # Mock Treatment History (Not Naive)
    tx_history = [{"drug": "cisplatin", "date": "2024-01-01"}]
    
    # Scenario 1: Feature 27607 Active (High Val)
    print("\n--- Test 1: Feature 27607 Active (Should be DETECTED) ---")
    features_active = {
        "dna_repair_capacity": 0.5, # Stable
        "features": {
            "27607": 1.5, # High activation
            "99999": 0.0
        }
    }
    
    pred1 = await service.predict_resistance(
        patient_id="test_patient_001",
        disease_type="ovarian",
        current_sae_features=features_active,
        treatment_history=tx_history,
        return_object=True
    )
    
    print(f"Risk Level: {pred1.risk_level}")
    print(f"Signal Count: {pred1.signal_count}")
    diamond_signal = next((s for s in pred1.signals_detected if "Diamond" in s.rationale), None)
    
    if diamond_signal and diamond_signal.detected:
        print("✅ Diamond Signal Detected!")
        print(f"Rationale: {diamond_signal.rationale}")
        print(f"Probability: {diamond_signal.probability}")
    else:
        print("❌ FAILED: Diamond Signal NOT detected.")
        
    # Scenario 2: Feature 27607 Inactive (Low Val)
    print("\n--- Test 2: Feature 27607 Inactive (Should be NOT DETECTED) ---")
    features_inactive = {
        "dna_repair_capacity": 0.5,
        "features": {
            "27607": 0.05, # Below 0.1 threshold
            "99999": 0.0
        }
    }
    
    pred2 = await service.predict_resistance(
        patient_id="test_patient_001",
        disease_type="ovarian",
        current_sae_features=features_inactive,
        treatment_history=tx_history,
        return_object=True
    )

    diamond_signal_2 = next((s for s in pred2.signals_detected if "Diamond" in s.rationale), None)
    if not diamond_signal_2 or not diamond_signal_2.detected:
         print("✅ Passed: No Diamond Signal detected (as expected).")
    else:
         print(f"❌ FAILED: Signal detected unexpectedly: {diamond_signal_2.rationale}")


if __name__ == "__main__":
    asyncio.run(test_diamond_detection())
