
import pytest
import asyncio
from datetime import date
from collections import namedtuple

# Service under test
from api.services.resistance_prophet_service import get_resistance_prophet_service
from api.services.resistance_prophet.contracts import (
    PatientRegimenFeatureTable, RegimenFeatureRow, 
    TimingFeatures, ChemosensitivityFeatures, KelimCa125,
    TimingContextProvenance, TimingContextInputsUsed, TimingDataQuality
)
from api.services.resistance_prophet.schemas import ResistanceSignal

@pytest.mark.asyncio
async def test_prophet_consumes_timing_engine_context():
    """
    Verify that Resistance Prophet prioritizes Timing Engine features 
    when provided via the 'timing_context' argument.
    """
    
    # 1. Construct Mock Timing Context (The Truth)
    # Scenario: PFI = 5.0 months (Resistant), KELIM = Unfavorable
    
    mock_timing_context = PatientRegimenFeatureTable(
        patient_id="TEST_BRIDGE_PATIENT",
        disease_type="ovarian_cancer",
        schema_version="patient_regimen_feature_table.v1",
        provenance=TimingContextProvenance(
            computed_at=date.today(),
            engine="timing_chemosensitivity_engine",
            ruo_disclaimer="UNIT_TEST",
            inputs_used=TimingContextInputsUsed(
                source="precomputed_ca125_features"
            )
        ),
        regimens=[
            RegimenFeatureRow(
                regimen_id="REGIMEN_1",
                regimen_name="Carboplatin + Paclitaxel",
                start_date=date(2025, 1, 1),
                timing_features=TimingFeatures(
                    pfi_months=5.0, # < 6m => Platinum Resistant
                    platinum_sensitivity_category="platinum_resistant"
                ),
                chemosensitivity_features=ChemosensitivityFeatures(
                    kelim_ca125=KelimCa125(
                        k=0.05,
                        category="Unfavorable",
                        kelim=0.2
                    ),
                    ca125_measurements_used=5
                ),
                data_quality=TimingDataQuality(
                    has_regimen_history=True,
                    has_ca125_data=True
                )
            )
        ]
    )
    
    # 2. Call Service with BRIDGE
    service = get_resistance_prophet_service()
    
    # We pass empty history/features to ensure it relies on the injected context
    result = await service.predict_resistance(
        patient_id="TEST_BRIDGE_PATIENT",
        disease_type="ovarian_cancer",
        current_sae_features={}, 
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="platinum",
        timing_context=mock_timing_context.dict(), # Pass as dict, service validates
        return_object=True
    )
    
    # 3. Assertions
    print("\n--- Bridge Verification Result ---")
    print(f"Risk Level: {result.risk_level}")
    
    found_pfi_signal = False
    found_kelim_signal = False
    
    for signal in result.signals_detected:
        print(f"Signal: {signal.signal_type} | Detected: {signal.detected} | Rationale: {signal.rationale}")
        
        if signal.signal_type == "DRUG_CLASS_RESISTANCE" and signal.detected:
            # Check provenance/rationale for Engine source
            if "timing_engine_v1" in str(signal.provenance) or "Platinum Resistant: PFI 5.0 months" in signal.rationale:
                found_pfi_signal = True
                
        if signal.signal_type == "CA125_KINETICS" and signal.detected:
            if "Engine-Verified KELIM: Unfavorable" in signal.rationale:
                found_kelim_signal = True
                
    assert found_pfi_signal, "FAILED: Prophet did not detect PFI < 6m from Timing Engine context."
    assert found_kelim_signal, "FAILED: Prophet did not detect KELIM Unfavorable from Timing Engine context."
    
    print("\nSUCCESS: Prophet correctly consumed Timing Engine contract!")

if __name__ == "__main__":
    # Allow running directly or via pytest
    loop = asyncio.new_event_loop()
    loop.run_until_complete(test_prophet_consumes_timing_engine_context())
