
import pytest
import asyncio
from api.services.resistance_prophet_service import get_resistance_prophet_service
from api.services.resistance.biomarkers.therapeutic.timing_chemo_features import build_timing_chemo_features
from datetime import date, timedelta

@pytest.mark.asyncio
async def test_dashboard_vs_lab_consistency():
    """
    Q3: Does It Match?
    Run E2E consistency test showing:
    Dashboard Tab 2 says: PFI = X months
    Resistance Lab says: PFI = X months (same value)
    Both cite the same source (timing_engine_v1)
    """
    patient_id = "CONSISTENCY_CHECK_PATIENT"
    
    # 1. Setup Mock Data (The Truth)
    regimen_table = [{
        "patient_id": patient_id,
        "regimen_id": "R1",
        "regimen_start_date": "2025-01-01",
        "regimen_end_date": "2025-02-01",
        "regimen_type": "Carboplatin + Paclitaxel",
        "last_platinum_dose_date": "2025-02-01",
        "progression_date": None # Ongoing response/PF
    }, {
        "patient_id": patient_id,
        "regimen_id": "R2", # Next line starts today
        "regimen_start_date": "2025-08-01", # > 6 months later
        "regimen_type": "Doxil"
    }]
    
    survival_table = [{"patient_id": patient_id, "last_followup_date": "2025-08-01"}]
    clinical_table = [{"patient_id": patient_id}]
    
    # 2. Emulate Dashboard Call (Timing Engine)
    # Expected PFI: 2025-08-01 - 2025-02-01 = ~6 months
    dashboard_output = build_timing_chemo_features(
        regimen_table=regimen_table,
        survival_table=survival_table,
        clinical_table=clinical_table
    )
    
    # Extract Dashboard Truth
    last_regimen = dashboard_output[-1] # R2
    dashboard_pfi = last_regimen.get("PFI_days") / 30.4375 if last_regimen.get("PFI_days") else None
    
    print(f"\n[Dashboard Tab 2] PFI: {dashboard_pfi:.2f} months")
    
    # 3. Emulate Frontend Transformation (Bridge)
    # Mimic transformToContract logic
    from api.services.resistance_prophet_service import ResistanceProphetService
    service = get_resistance_prophet_service()
    
    timing_context_payload = {
        "schema_version": "patient_regimen_feature_table.v1",
        "patient_id": patient_id,
        "disease_type": "ovarian_cancer",
        "provenance": {
            "computed_at": "2026-01-31T12:00:00Z",
            "engine": "timing_chemosensitivity_engine",
            "ruo_disclaimer": "E2E_TEST",
            "inputs_used": {"source": "none"}
        },
        "regimens": [{
            "regimen_id": "R2",
            "timing_features": {
                "pfi_months": dashboard_pfi,
                "platinum_sensitivity_category": last_regimen.get("PFI_category")
            },
            "chemosensitivity_features": {"kelim_ca125": None, "ca125_measurements_used": 0},
            "data_quality": {"has_regimen_history": True, "has_ca125_data": False, "warnings": []}
        }]
    }
    
    # 4. Emulate Resistance Lab Call (Prophet)
    lab_output = await service.predict_resistance(
        patient_id=patient_id,
        disease_type="ovarian_cancer",
        current_sae_features={}, 
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="platinum",
        timing_context=timing_context_payload,
        return_object=True
    )
    
    # 5. Verify Consistency
    lab_pfi = None
    lab_source = None
    
    for sig in lab_output.signals_detected:
        if sig.signal_type == "DRUG_CLASS_RESISTANCE" and sig.detected:
             lab_pfi = sig.provenance.get("pfi_months")
             lab_source = sig.provenance.get("source")
             print(f"[Resistance Lab] Signal Detected: {sig.rationale}")
             print(f"[Resistance Lab] PFI: {lab_pfi:.2f} months")
             print(f"[Resistance Lab] Source: {lab_source}")

    # Assertions
    assert abs(dashboard_pfi - lab_pfi) < 0.1, "Mismatch: Dashboard PFI != Lab PFI"
    assert lab_source == "timing_engine_v1", "Source mismatch: Prophet not citing Engine"
    
    print("\n✅ CONSISTENCY VERIFIED: Dashboard and Lab are effectively entangled.")

if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    loop.run_until_complete(test_dashboard_vs_lab_consistency())
