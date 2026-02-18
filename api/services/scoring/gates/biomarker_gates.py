from typing import Dict, Any
from .base import AbstractGate, GateResult, GateStatus, GateSeverity

class FOLR1Gate(AbstractGate):
    """Checks FOLR1 biomarker status against trial requirements."""
    
    @property
    def name(self) -> str:
        return "FOLR1"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        gates = trial.get("eligibility_requirements", {})
        if not gates.get("requires_folr1"):
             return GateResult(
                gate_name=self.name,
                status=GateStatus.SKIP,
                severity=GateSeverity.INFO,
                score=0.0, # Not used in average if SKIP
                message="FOLR1 not required"
            )

        biomarkers = patient.get("biomarkers", {})
        folr1_status = (biomarkers.get("folr1") or "UNKNOWN").upper()
        
        if "POSITIVE" in folr1_status or "HIGH" in folr1_status:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.PASS,
                severity=GateSeverity.HARD,
                score=1.0,
                message="FOLR1+ Match"
            )
        elif "NEGATIVE" in folr1_status or "LOW" in folr1_status:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.FAIL,
                severity=GateSeverity.HARD,
                score=0.0,
                message="FOLR1+ Required but Patient is Negative"
            )
        else:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN,
                severity=GateSeverity.SOFT,
                score=0.5,
                message="FOLR1+ Required (Status Unknown)"
            )

class PlatinumGate(AbstractGate):
    """Checks Platinum sensitivity status."""
    
    @property
    def name(self) -> str:
        return "Platinum"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        gates = trial.get("eligibility_requirements", {})
        requires_resistant = gates.get("requires_platinum_resistant")
        requires_sensitive = gates.get("requires_platinum_sensitive")
        
        if not requires_resistant and not requires_sensitive:
             return GateResult(
                gate_name=self.name,
                status=GateStatus.SKIP,
                severity=GateSeverity.INFO,
                score=0.0,
                message="Platinum status N/A"
            )
            
        biomarkers = patient.get("biomarkers", {})
        pt_status = (biomarkers.get("platinum") or "UNKNOWN").upper()
        
        if requires_resistant:
            if "SENSITIVE" in pt_status:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.FAIL,
                    severity=GateSeverity.HARD,
                    score=0.0,
                    message="Platinum Resistant Trial (Patient is Sensitive)"
                )
            elif "RESISTANT" in pt_status or "REFRACTORY" in pt_status:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.PASS,
                    severity=GateSeverity.HARD,
                    score=1.0,
                    message="Platinum Resistant Match"
                )
            else:
                 return GateResult(
                    gate_name=self.name,
                    status=GateStatus.WARN,
                    severity=GateSeverity.SOFT,
                    score=0.5,
                    message="Platinum Resistant Req (Status Unknown)"
                )
                
        if requires_sensitive:
            if "RESISTANT" in pt_status or "REFRACTORY" in pt_status:
                return GateResult(
                    gate_name=self.name,
                    status=GateStatus.FAIL,
                    severity=GateSeverity.HARD,
                    score=0.0,
                    message="Platinum Sensitive Trial (Patient is Resistant)"
                )
            elif "SENSITIVE" in pt_status:
                 return GateResult(
                    gate_name=self.name,
                    status=GateStatus.PASS,
                    severity=GateSeverity.HARD,
                    score=1.0,
                    message="Platinum Sensitive Match"
                )
            else:
                 return GateResult(
                    gate_name=self.name,
                    status=GateStatus.WARN,
                    severity=GateSeverity.SOFT,
                    score=0.5,
                    message="Platinum Sensitive Req (Status Unknown)"
                )
                
        # Should not reach here
        return GateResult(self.name, GateStatus.SKIP, GateSeverity.INFO, 0.0, "Logic Error")

class HRDGate(AbstractGate):
    """Checks HRD status."""
    
    @property
    def name(self) -> str:
        return "HRD"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        gates = trial.get("eligibility_requirements", {})
        if not gates.get("requires_hrd"):
             return GateResult(
                gate_name=self.name,
                status=GateStatus.SKIP,
                severity=GateSeverity.INFO,
                score=0.0,
                message="HRD not required"
            )
            
        biomarkers = patient.get("biomarkers", {})
        hrd_status = (biomarkers.get("hrd") or "UNKNOWN").upper()
        
        if hrd_status == "POSITIVE":
             return GateResult(
                gate_name=self.name,
                status=GateStatus.PASS,
                severity=GateSeverity.HARD,
                score=1.0,
                message="HRD+ Required & Met"
            )
        elif hrd_status == "NEGATIVE":
             return GateResult(
                gate_name=self.name,
                status=GateStatus.FAIL,
                severity=GateSeverity.HARD,
                score=0.0,
                message="HRD+ Required but Patient is Negative"
            )
        else:
             return GateResult(
                gate_name=self.name,
                status=GateStatus.WARN,
                severity=GateSeverity.SOFT,
                score=0.5,
                message="HRD+ Required (Status Unknown)"
            )

class MMRGate(AbstractGate):
    """Checks MMR/MSI status."""
    
    @property
    def name(self) -> str:
        return "MMR"

    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        gates = trial.get("eligibility_requirements", {})
        requires_mmrd = gates.get("requires_mmr_deficient") or gates.get("requires_msi_high")
        
        if not requires_mmrd:
             return GateResult(
                gate_name=self.name,
                status=GateStatus.SKIP,
                severity=GateSeverity.INFO,
                score=0.0,
                message="MMRd/MSI-H not required"
            )
            
        biomarkers = patient.get("biomarkers", {})
        # Check both MMR and MSI fields
        mmr_status = (biomarkers.get("mmr_status") or "UNKNOWN").upper()
        msi_status = (biomarkers.get("msi_status") or "UNKNOWN").upper()
        
        # Logic: If patient is PRESERVED or MSS -> HARD FAIL for MMRd trials
        is_preserved = "PRESERVED" in mmr_status or "PROFICIENT" in mmr_status or "PMMR" in mmr_status
        is_mss = "MSS" in msi_status or "STABLE" in msi_status
        
        if is_preserved or is_mss:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.FAIL,
                severity=GateSeverity.HARD,
                score=0.0,
                message="MMRd/MSI-H Required (Patient is pMMR/MSS)"
            )
            
        # If patient is DEFICIENT or HIGH -> PASS
        is_deficient = "DEFICIENT" in mmr_status or "DMMR" in mmr_status
        is_msi_h = "HIGH" in msi_status or "MSI-H" in msi_status
        
        if is_deficient or is_msi_h:
            return GateResult(
                gate_name=self.name,
                status=GateStatus.PASS,
                severity=GateSeverity.HARD, # Good match
                score=1.0,
                message="MMRd/MSI-H Match"
            )
            
        # Otherwise UNKNOWN
        return GateResult(
            gate_name=self.name,
            status=GateStatus.WARN,
            severity=GateSeverity.SOFT,
            score=0.5,
            message="MMRd/MSI-H Required (Status Unknown)"
        )
