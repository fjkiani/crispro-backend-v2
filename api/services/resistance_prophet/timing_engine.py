
from typing import Optional, List
from datetime import date, datetime
from api.services.resistance_prophet.spine import ResistanceDataSpine, SpineRegimenEntry
from api.services.resistance_prophet.contracts import (
    PatientRegimenFeatureTable, RegimenFeatureRow, TimingFeatures, 
    ChemosensitivityFeatures, TimingDataQuality, TimingContextProvenance,
    TimingContextInputsUsed, TimingContextSource, KelimCa125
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
                chemosensitivity_features=self._compute_kelim(reg, spine.ca125_series),  # KELIM (was placeholder)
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

    def _compute_kelim(
        self,
        reg: SpineRegimenEntry,
        ca125_entries: list,
    ) -> ChemosensitivityFeatures:
        """
        Compute KELIM chemosensitivity features for a regimen window.
        Uses the ca125_kelim_ovarian log-linear engine.
        """
        try:
            from api.services.resistance.biomarkers.therapeutic.ca125_kelim_ovarian import compute_kelim_from_measurements
            from api.services.ca125_reference import normalize_category
            from datetime import date

            reg_start = reg.start_date  # date object
            reg_end = reg.end_date or date.today()

            measurements = []
            for entry in ca125_entries:
                entry_date = entry.date if hasattr(entry, "date") else None
                if entry_date is None:
                    continue
                if reg_start <= entry_date <= reg_end:
                    days = (entry_date - reg_start).days
                    measurements.append({
                        "days_from_start": float(days),
                        "value": float(entry.value)
                    })

            if len(measurements) < 2:
                return ChemosensitivityFeatures()  # insufficient data

            result = compute_kelim_from_measurements(measurements)
            if not result:
                return ChemosensitivityFeatures()

            time_window = 0
            if len(measurements) > 1:
                # Assuming measurements are roughly sorted chronologically
                time_window = int(max(m["days_from_start"] for m in measurements) - min(m["days_from_start"] for m in measurements))

            # RES-OV-P0-005 / RES-OV-P0-010:
            # k     = raw decay constant, day^-1 (log-linear regression)
            # kelim = STANDARDISED KELIM score, K / K_ref (dimensionless).
            #         Now computed locally by ca125_reference.categorize_kelim;
            #         previously None, which left `category` derived from an
            #         unstandardised comparison of raw k against 1.0.
            # category is emitted in the canonical lowercase vocabulary.
            return ChemosensitivityFeatures(
                kelim_ca125=KelimCa125(
                    k=result.get("kelim_k_value"),
                    kelim=result.get("kelim_std_score"),
                    category=normalize_category(result.get("kelim_category")),
                    modeling_approach=result.get(
                        "modeling_approach", "local_log_linear_blq_censored"),
                    time_window_days=time_window,
                ),
                ca125_measurements_used=result.get("num_measurements", len(measurements)),
            )

        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(
                f"_compute_kelim failed for regimen starting {reg.start_date}: {e}",
                exc_info=True
            )
            return ChemosensitivityFeatures()  # safe fallback — never crash the timing engine
