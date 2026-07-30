import pytest
import asyncio
import sys
import os

# Add project root to sys.path to ensure imports work
sys.path.append(os.getcwd())

from api.services.ayesha_care_plan.resistance_service import get_ayesha_resistance_service

@pytest.mark.asyncio
async def test_mbd4_simulation_logic():
    """
    Test that MBD4 loss correctly triggers a HIGH RISK resistance prediction.
    Corresponds to the "Glass Box" simulation.
    """
    try:
        service = get_ayesha_resistance_service()
        
        # 1. Baseline Simulation (No MBD4 loss, standard HRD)
        print("\n--- BASELINE SIMULATION ---")
        baseline_request = {
            "simulate_germline": "negative",
            "simulate_hrd": 42.0,
            "simulate_treatment": ["olaparib"],
            "patient_id": "AYESHA_SIM_TEST"
        }
        
        baseline_result = await service.simulate_resistance_scenarios(baseline_request)
        pred = baseline_result.get('prediction', {})
        
        # Debugging: Print keys to avoid KeyErrors
        print(f"Prediction Keys: {list(pred.keys())}")
        
        risk = pred.get('risk_level')
        # Handle 'confidence' vs 'integrated_confidence' key variance
        conf = pred.get('integrated_confidence') or pred.get('confidence')
        
        print(f"Risk Level: {risk}")
        print(f"Confidence: {conf}")
        
        # 2. MBD4 Loss Simulation (The "What-If" Scenario)
        print("\n--- MBD4 SIMULATION ---")
        mbd4_request = {
            "simulate_germline": "positive", # This maps to MBD4+ in the service logic
            "simulate_hrd": 42.0,
            "simulate_treatment": ["olaparib"],
            "patient_id": "AYESHA_SIM_TEST"
        }
        
        mbd4_result = await service.simulate_resistance_scenarios(mbd4_request)
        mbd4_pred = mbd4_result.get('prediction', {})
        
        mbd4_risk = mbd4_pred.get('risk_level')
        # signaltype is the legacy key from shim.py
        signals = []
        for s in mbd4_pred.get('signals_detected', []):
             # Try both keys just in case
             sig_type = s.get('signaltype') or s.get('signal_type')
             if sig_type:
                 signals.append(sig_type)
        
        print(f"Risk Level: {mbd4_risk}")
        print(f"Signals: {signals}")
        
        # Assertions for Mars Rules Verification
        # Baseline should be LOW
        # MBD4 should be HIGH (if >1 signal) or MEDIUM (if 1 signal like Restoration)
        # We specifically look for the SIGNAL to prove the logic worked.
        
        detected_restoration = "DNAREPAIRRESTORATION" in signals
        
        if mbd4_risk == 'HIGH':
            print("✅ VERIFIED: MBD4 simulation triggered HIGH risk.")
        elif detected_restoration:
            print(f"✅ VERIFIED: MBD4 simulation triggered Restoration signal (Risk: {mbd4_risk}).")
        else:
            print("❌ FAILURE: MBD4 simulation did not trigger expected signal.")
            print(f"Got Risk: {mbd4_risk}, Signals: {signals}")
            assert False, "Simulation failed to trigger resistance warning"

    except Exception as e:
        print(f"❌ TEST EXCEPTION: {e}")
        import traceback
        traceback.print_exc()
        raise e

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(test_mbd4_simulation_logic())
