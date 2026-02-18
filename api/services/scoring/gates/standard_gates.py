from typing import Dict, Any, List
from .base import AbstractGate, GateResult, GateStatus, GateSeverity

class RecruitingGate(AbstractGate):
    """Checks if trial is recruiting."""
    
    @property
    def name(self) -> str:
        return "Recruiting"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        status = (trial.get("overall_status") or trial.get("status") or "").upper()
        if "RECRUITING" in status or "ACTIVE" in status:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.PASS,
                severity=GateSeverity.HARD,
                score=1.0,
                message="Recruiting/Active"
            )
        else:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.FAIL,
                severity=GateSeverity.HARD,
                score=0.0,
                message="Not recruiting"
            )

class AgeGate(AbstractGate):
    """Checks if patient meets age criteria."""
    
    @property
    def name(self) -> str:
        return "Age"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        patient_age = patient.get("age")
        if not patient_age:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN,
                severity=GateSeverity.INFO,
                score=0.7,
                message="Patient age not provided"
            )

        min_age_str = trial.get("minimum_age", "")
        max_age_str = trial.get("maximum_age", "")
        
        try:
            min_age = int(min_age_str.replace("Years", "").replace("years", "").strip()) if min_age_str else 0
            max_age = int(max_age_str.replace("Years", "").replace("years", "").strip()) if max_age_str else 120
            
            if min_age <= patient_age <= max_age:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.PASS,
                    severity=GateSeverity.HARD,
                    score=1.0,
                    message=f"Age eligible ({patient_age} in {min_age}-{max_age})"
                )
            else:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.FAIL,
                    severity=GateSeverity.HARD,
                    score=0.0,
                    message=f"Age ineligible ({patient_age} not in {min_age}-{max_age})"
                )
        except (ValueError, TypeError):
             return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN,
                severity=GateSeverity.INFO,
                score=0.7,
                message="Age criteria unclear"
            )

class DiseaseGate(AbstractGate):
    """Checks if patient disease matches trial conditions."""
    
    @property
    def name(self) -> str:
        return "Disease"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        patient_disease = str(patient.get("disease") or "").lower()
        raw_conditions = trial.get("conditions") or []
        if isinstance(raw_conditions, str):
            raw_conditions = [raw_conditions] if raw_conditions else []
        trial_conditions = [str(c).lower() for c in raw_conditions if c]
        
        if any(patient_disease in c or c in patient_disease for c in trial_conditions):
            return GateResult(
                gate_name=self.name,
                status=GateStatus.PASS,
                severity=GateSeverity.HARD, # Maintained finding: if pass, is hard pass
                score=1.0,
                message="Disease match"
            )
        elif trial_conditions:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN, # Re-mapped UNKNOWN -> WARN
                severity=GateSeverity.SOFT,
                score=0.5,
                message="Disease match uncertain"
            )
        else:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN,
                severity=GateSeverity.INFO,
                score=0.7,
                message="No conditions listed"
            )

class LocationGate(AbstractGate):
    """Checks if patient location matches trial sites."""
    
    @property
    def name(self) -> str:
        return "Location"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        patient_location = patient.get("location", {})
        trial_locations = trial.get("locations", [])
        
        if patient_location and trial_locations:
            patient_state = (patient_location.get("state") or "").upper()
            trial_states = [(loc.get("state") or "").upper() for loc in trial_locations if isinstance(loc, dict)]
            
            if patient_state in trial_states:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.PASS,
                    severity=GateSeverity.SOFT,
                    score=1.0,
                    message=f"Location match ({patient_state})"
                )
            else:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.FAIL,
                    severity=GateSeverity.SOFT,
                    score=0.5,
                    message=f"Location distant (patient: {patient_state})"
                )
        
        return GateResult(
            gate_name=self.name,
            status=GateStatus.SKIP,
            severity=GateSeverity.INFO,
            score=1.0, # Neutral if no location data
            message="Location check skipped"
        )
