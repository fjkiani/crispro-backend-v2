
from typing import Optional, List
from datetime import date, datetime
from api.services.resistance_prophet.spine import ResistanceDataSpine, SpineRegimenEntry
from api.services.resistance_prophet.contracts import (
    PatientRegimenFeatureTable, RegimenFeatureRow, TimingFeatures, 
    ChemosensitivityFeatures, TimingDataQuality, TimingContextProvenance,
    TimingContextInputsUsed, TimingContextSource
)

class TimingChemosensitivityEngine:
    """
    V1 Shim Engine.
    Computes required timing features (PFI, etc.) from the Verified Data Spine.
    """
    
    def process(self, spine: ResistanceDataSpine) -> PatientRegimenFeatureTable:
        """
        Main entry point: Converts Spine -> Engine Contract.
        """
        regimen_rows = []
        sorted_regimens = sorted(spine.regimen_history, key=lambda x: x.start_date)
        
        for i, reg in enumerate(sorted_regimens):
            # 1. Identify Platinum Status
            is_platinum = any("carboplatin" in d.lower() or "cisplatin" in d.lower() for d in reg.drug_names)
            
            # 2. Calculate PFI (if platinum)
            pfi_months = None
            if is_platinum:
                pfi_months = self._calculate_pfi(reg, sorted_regimens[i+1:] if i+1 < len(sorted_regimens) else [], spine.last_updated)
            
            # 3. Features
            tf = TimingFeatures(
                pfi_months=pfi_months,
                platinum_sensitivity_category=self._categorize_pfi(pfi_months) if pfi_months is not None else "unknown"
            )
            
            # Shim other features
            dq = TimingDataQuality(
                has_regimen_history=True,
                has_ca125_data=len(spine.ca125_series) > 0,
                warnings=[]
            )
            
            row = RegimenFeatureRow(
                regimen_id=f"reg_{i}", # improved generation later
                start_date=reg.start_date,
                end_date=reg.end_date,
                is_ongoing=reg.end_date is None,
                timing_features=tf,
                chemosensitivity_features=ChemosensitivityFeatures(), # Placeholder KELIM
                data_quality=dq
            )
            regimen_rows.append(row)
            
        return PatientRegimenFeatureTable(
            patient_id=spine.patient_id,
            disease_type="ovarian_cancer", # inferred or passed
            regimens=regimen_rows,
            provenance=TimingContextProvenance(
                computed_at=datetime.now(),
                ruo_disclaimer="V1 Shim - Computed from Resistance Data Spine",
                inputs_used=TimingContextInputsUsed(source=TimingContextSource.RAW_MEASUREMENTS)
            )
        )

    def _calculate_pfi(self, current_regimen: SpineRegimenEntry, future_regimens: List[SpineRegimenEntry], reference_date: datetime) -> float:
        """
        PFI = Time from END of platinum to START of next platinum (or death/progression).
        Simplification for Shim: Time from END of this platinum to START of *any* next regimen (TFI) or Now.
        """
        if not current_regimen.end_date:
            return 0.0 # Ongoing treatments have PFI 0
            
        start_date = current_regimen.end_date
        end_date = reference_date.date() # Default to 'now' (censored)
        
        # Look for next regimen start
        if future_regimens:
            end_date = future_regimens[0].start_date
            
        days = (end_date - start_date).days
        return max(0.0, days / 30.44)

    def _categorize_pfi(self, pfi: float) -> str:
        if pfi < 1: return "platinum_refractory"
        if pfi < 6: return "platinum_resistant"
        return "platinum_sensitive"
