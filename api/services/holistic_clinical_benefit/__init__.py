"""
Holistic Clinical Benefit Score Service

Orchestration layer that combines existing engines into five role-specific sub-scores:
- D: Diagnostic Fit
- P: Prognostic Risk
- M: Predictive Mechanism Fit
- T: Therapeutic Response Dynamics
- S: Safety/Tolerability

CSI-plus orchestration: CSI is the Predictive core (M+part of P), 
Holistic Score is the clinically-facing layer that exposes D/P/M/T/S explicitly.

Research Use Only - Not for Clinical Decision Making
"""

from .service import (
    compute_holistic_clinical_benefit_score,
    HolisticClinicalBenefitService
)

__all__ = [
    "compute_holistic_clinical_benefit_score",
    "HolisticClinicalBenefitService"
]
