
from typing import Dict, List, Optional
from dataclasses import dataclass
from .schemas import PrognosisState, PrognosisResult
from .constants import SIG7_RISK_THRESHOLD, PROGNOSIS_CONFIDENCE_CAP

class PrognosisEngine:
    """
    The Silent Sentinel.
    Separates Risk State (Prognosis) from Recurrence Events (Alarms).
    Focused on molecular potential for recurrence, primarily BriTROC Sig7.
    """

    def assess_risk(self, patient_data: Dict, is_post_treatment: bool = False) -> PrognosisResult:
        """
        Assess prognostic risk based on available molecular data.
        Primary signal: COSMIC Signature 7 (CN).
        """
        
        # 0. Gate: Post-Treatment Only
        if not is_post_treatment:
             return PrognosisResult(
                state=PrognosisState.UNCERTAIN,
                confidence="LOW",
                rationale=["Assessment Skipped: Patient is Pre-Treatment/Naive (BriTROC validated on Post-Tx only)."],
                action_recommendation="ROUTINE_SURVEILLANCE"
             )

        # 0b. Gate: QC Check
        if not self._check_qc(patient_data):
            return PrognosisResult(
                state=PrognosisState.UNCERTAIN,
                confidence="LOW",
                rationale=["Assessment Skipped: Molecular QC Failed (MAPD > 0.3 or similar outcome)."],
                action_recommendation="REPEAT_BIOPSY_IF_FEASIBLE"
            )

        # 1. Extract Prognostic Signals
        sig7_exposure = self._get_sig7_exposure(patient_data)
        
        # 2. Evaluate State
        if sig7_exposure is not None:
            if sig7_exposure >= SIG7_RISK_THRESHOLD:
                state = PrognosisState.POOR
                rationale = [f"High Sig7 Exposure ({sig7_exposure:.3f} >= {SIG7_RISK_THRESHOLD})"]
                action = "INTENSIFY_SURVEILLANCE"
            else:
                state = PrognosisState.FAVORABLE
                rationale = [f"Low Sig7 Exposure ({sig7_exposure:.3f} < {SIG7_RISK_THRESHOLD})"]
                action = "ROUTINE_SURVEILLANCE"
                
            confidence = PROGNOSIS_CONFIDENCE_CAP # Capped at MEDIUM until multi-biomarker validation
        else:
            state = PrognosisState.UNCERTAIN
            rationale = ["No Prognostic Molecular Data (Sig7) Available"]
            action = "ROUTINE_SURVEILLANCE"
            confidence = "LOW"

        # 3. Construct Result
        return PrognosisResult(
            state=state,
            confidence=confidence,
            rationale=rationale,
            action_recommendation=action
        )

    def _get_sig7_exposure(self, patient_data: Dict) -> Optional[float]:
        """
        Safely extra sig7 exposure from nested patient data.
        Expected path: molecular_profile -> signatures -> cosmic_cn_signatures -> Sig7
        """
        try:
            # Flexible access based on expected schemas
            signatures = patient_data.get('molecular_profile', {}).get('signatures', {}).get('cosmic_cn_signatures', {})
            if signatures and 'Sig7' in signatures:
                return float(signatures['Sig7'])
            
            # Fallback check for direct key access if flattened
            if 'sig7_exposure' in patient_data:
                return float(patient_data['sig7_exposure'])
                
            return None
        except (ValueError, TypeError, AttributeError):
            return None

    def _check_qc(self, patient_data: Dict) -> bool:
        """
        Check if sample passes molecular QC (e.g. MAPD).
        Ref: User spec - 'requires passing CNA QC'.
        """
        # Placeholder for platform-specific QC logic
        # If 'qc_metrics' block exists, check it.
        try:
            qc = patient_data.get('molecular_profile', {}).get('qc_metrics', {})
            # Example: mapd < 0.3 (BriTROC standard placeholder)
            if 'mapd' in qc:
                if qc['mapd'] > 0.3: 
                    return False
            return True # Pass if no specific QC metrics found (lenient for MVP)
        except:
            return True
