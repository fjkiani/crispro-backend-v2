"""
Holistic Clinical Benefit Score Service

Orchestration layer that combines existing engines into five role-specific sub-scores:
- D: Diagnostic Fit
- P: Prognostic Risk  
- M: Predictive Mechanism Fit
- T: Therapeutic Response Dynamics
- S: Safety/Tolerability

CSI Integration: CSI is the Predictive core (M+part of P), this service exposes D/P/M/T/S explicitly.

Formula: Overall = w_D × D + w_P × P + w_M × M + w_T × T + w_S × S

Weights depend on use_case:
- trial_enrollment: D=0.20, P=0.10, M=0.45, T=0.00, S=0.25
- next_line: D=0.10, P=0.25, M=0.35, T=0.20, S=0.10
- monitoring: D=0.05, P=0.20, M=0.15, T=0.45, S=0.15

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, List, Optional, Any
from datetime import datetime
import logging

from .diagnostic_fit import compute_diagnostic_fit
from .prognostic_risk import compute_prognostic_risk
from .therapeutic_dynamics import compute_therapeutic_dynamics
from .regimen_moa import compute_regimen_moa_vector

# Reuse existing components
from api.services.holistic_score.mechanism_fit import compute_mechanism_fit
from api.services.holistic_score.pgx_safety import compute_pgx_safety

# Configuration
from api.services.resistance.config.holistic_clinical_benefit_config import (
    get_holistic_score_weights,
    normalize_weights_for_missing_components
)

logger = logging.getLogger(__name__)


async def compute_holistic_clinical_benefit_score(
    patient_id: str,
    regimen_id: str,
    use_case: str,  # "trial_enrollment" | "next_line" | "monitoring"
    # Engine outputs (auto-fetched if None)
    ddr_features: Optional[Dict[str, Any]] = None,
    timing_features: Optional[Dict[str, Any]] = None,
    kinetic_features: Optional[Dict[str, Any]] = None,
    safety_features: Optional[Dict[str, Any]] = None,
    clinical_features: Optional[Dict[str, Any]] = None,
    # CSI outputs (optional - preferred source for M and part of P)
    csi_outputs: Optional[Dict[str, Any]] = None,
    # Patient/regimen context
    patient_profile: Optional[Dict[str, Any]] = None,
    regimen: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Compute Holistic Clinical Benefit Score for patient-regimen pair.
    
    Args:
        patient_id: Patient identifier
        regimen_id: Regimen identifier
        use_case: "trial_enrollment" | "next_line" | "monitoring"
        ddr_features: DDR features from DDR_bin engine (optional, auto-fetched if None)
        timing_features: Timing features from Timing Engine (optional, auto-fetched if None)
        kinetic_features: Kinetic features from Kinetic Engine (optional, auto-fetched if None)
        safety_features: Safety features (PGx, organ function) (optional, auto-fetched if None)
        clinical_features: Clinical features (stage, PS, histology) (optional, auto-fetched if None)
        csi_outputs: CSI outputs if available (optional - preferred for M and part of P)
        patient_profile: Patient profile dict (optional - used for auto-fetching)
        regimen: Regimen dict (optional - used for auto-fetching and MoA vector)
        config: Optional configuration dict
    
    Returns:
        Dict with:
        - D, P, M, T, S: Component scores [0, 1]
        - overall: Overall score [0, 1]
        - weights: Normalized weights used
        - component_available: Which components were available
        - interpretation: "HIGH" | "MEDIUM" | "LOW"
        - recommendation: Human-readable recommendation
        - caveats: List of warnings
        - provenance: Source tracking
    """
    caveats = []
    
    # Extract disease_site and regimen_class
    disease_site = None
    regimen_class = None
    regimen_drugs = None
    regimen_type = None
    
    if clinical_features:
        disease_site = clinical_features.get("disease_site")
    
    if timing_features:
        regimen_type = timing_features.get("regimen_type")
        # Infer regimen_class from regimen_type
        if regimen_type:
            from api.services.resistance.config.timing_config import get_regimen_biomarker_class
            regimen_class = get_regimen_biomarker_class(regimen_type, disease_site)
    
    if regimen:
        regimen_drugs = regimen.get("drugs") or regimen.get("drug_names")
        if not regimen_type and regimen:
            regimen_type = regimen.get("regimen_type")
    
    # TODO: Auto-fetch engine outputs if None
    # For now, assume they're provided
    
    # 1. Compute D (Diagnostic Fit)
    D = compute_diagnostic_fit(
        ddr_features=ddr_features,
        disease_site=disease_site,
        clinical_features=clinical_features,
        config=config
    )
    D_available = (ddr_features is not None) or (disease_site is not None) or (clinical_features is not None)
    
    # 2. Compute P (Prognostic Risk)
    P = compute_prognostic_risk(
        timing_features=timing_features,
        disease_site=disease_site,
        regimen_class=regimen_class,
        clinical_features=clinical_features,
        csi_outputs=csi_outputs,
        config=config
    )
    P_available = (timing_features is not None) or (clinical_features is not None) or (csi_outputs is not None)
    
    # 3. Compute M (Predictive Mechanism Fit)
    M = None
    M_available = False
    mechanism_alignment = {}
    
    # CSI Integration: Use CSI's mechanism-fit if available
    if csi_outputs and csi_outputs.get("mechanism_fit") is not None:
        M = csi_outputs.get("mechanism_fit")
        if isinstance(M, (int, float)) and 0.0 <= M <= 1.0:
            M = float(M)
            M_available = True
            mechanism_alignment = csi_outputs.get("mechanism_alignment", {})
            logger.debug(f"Using CSI mechanism-fit: {M}")
    
    # Fallback: Compute M from patient-regimen mechanism vectors
    if M is None and patient_profile and regimen:
        # Get patient mechanism vector
        patient_mechanism_vector = patient_profile.get("mechanism_vector")
        
        # Get regimen MoA vector (compute if not provided)
        regimen_moa_vector = regimen.get("moa_vector")
        if not regimen_moa_vector:
            regimen_moa_vector = compute_regimen_moa_vector(
                regimen_drugs=regimen_drugs,
                regimen_type=regimen_type
            )
            if any(v > 0.0 for v in regimen_moa_vector):
                regimen["moa_vector"] = regimen_moa_vector
        
        if patient_mechanism_vector and regimen_moa_vector:
            # Create patient profile and trial-like dict for mechanism_fit
            patient_dict = {"mechanism_vector": patient_mechanism_vector}
            regimen_dict = {"moa_vector": regimen_moa_vector}
            
            M, mechanism_alignment = compute_mechanism_fit(
                patient_profile=patient_dict,
                trial=regimen_dict
            )
            if M is not None:
                M_available = True
            else:
                M = 0.5  # Default if computation fails
                caveats.append("Mechanism vector not available - using default 0.5")
    
    # Default M if still None
    if M is None:
        M = 0.5
        caveats.append("Mechanism fit not available - using default 0.5")
    
    M = round(float(M), 3)
    
    # 4. Compute T (Therapeutic Dynamics)
    regimen_start_date = None
    if timing_features:
        regimen_start_date_str = timing_features.get("regimen_start_date")
        if regimen_start_date_str:
            try:
                from datetime import datetime
                if isinstance(regimen_start_date_str, datetime):
                    regimen_start_date = regimen_start_date_str
                else:
                    regimen_start_date = datetime.fromisoformat(str(regimen_start_date_str).replace('Z', '+00:00'))
            except Exception as e:
                logger.debug(f"Failed to parse regimen_start_date: {e}")
    
    T = compute_therapeutic_dynamics(
        kinetic_features=kinetic_features,
        regimen_start_date=regimen_start_date,
        current_date=datetime.now(),
        disease_site=disease_site,
        regimen_class=regimen_class,
        config=config
    )
    T_available = (kinetic_features is not None) or (regimen_start_date is not None)
    
    # 5. Compute S (Safety/Tolerability)
    S = None
    S_available = False
    pgx_details = {}
    
    # Use PGx safety from holistic_score service
    if safety_features or patient_profile:
        pharmacogenes = None
        if patient_profile:
            pharmacogenes = patient_profile.get("germline_variants") or patient_profile.get("pharmacogenes")
        if not pharmacogenes and safety_features:
            pharmacogenes = safety_features.get("pharmacogenes")
        
        drug = None
        if regimen_drugs:
            drug = regimen_drugs[0] if isinstance(regimen_drugs, list) else regimen_drugs
        
        if pharmacogenes or drug:
            try:
                from api.services.pgx_screening_service import get_pgx_screening_service
                pgx_service = get_pgx_screening_service()
                
                S, pgx_details = await compute_pgx_safety(
                    pharmacogenes=pharmacogenes,
                    drug=drug,
                    trial={"drug": drug},  # Minimal trial dict
                    pgx_service=pgx_service
                )
                S_available = True
            except Exception as e:
                logger.warning(f"Failed to compute PGx safety: {e}")
                S = 1.0  # Default safe if computation fails
                caveats.append(f"PGx safety computation failed: {str(e)}")
    
    # Default S if still None
    if S is None:
        S = 1.0  # Default safe if no PGx data
        caveats.append("PGx safety not available - using default 1.0")
    
    S = round(float(S), 3)
    
    # Determine component availability
    component_available = {
        "D": D_available,
        "P": P_available,
        "M": M_available,
        "T": T_available,
        "S": S_available
    }
    
    # Get weights and normalize for missing components
    weights = get_holistic_score_weights(
        use_case=use_case,
        disease_site=disease_site,
        regimen_class=regimen_class
    )
    
    normalized_weights = normalize_weights_for_missing_components(
        weights=weights,
        component_available=component_available,
        use_case=use_case
    )
    
    # Compute overall score
    overall = (
        normalized_weights["D"] * D +
        normalized_weights["P"] * P +
        normalized_weights["M"] * M +
        normalized_weights["T"] * T +
        normalized_weights["S"] * S
    )
    overall = round(overall, 3)
    
    # Generate interpretation
    interpretation, recommendation = _interpret_score(
        overall=overall,
        D=D,
        P=P,
        M=M,
        T=T,
        S=S,
        use_case=use_case,
        pgx_details=pgx_details
    )
    
    # Generate interpretation
    interpretation, recommendation = _interpret_score(
        overall=overall,
        D=D,
        P=P,
        M=M,
        T=T,
        S=S,
        use_case=use_case,
        pgx_details=pgx_details
    )
    
    # Build provenance
    provenance = {
        "service": "HolisticClinicalBenefitService",
        "version": "1.0",
        "use_case": use_case,
        "formula": f"{normalized_weights['D']:.2f}×D + {normalized_weights['P']:.2f}×P + {normalized_weights['M']:.2f}×M + {normalized_weights['T']:.2f}×T + {normalized_weights['S']:.2f}×S",
        "csi_source": "yes" if csi_outputs else "no",
        "ruo": "Research Use Only"
    }
    
    return {
        "D": D,
        "P": P,
        "M": M,
        "T": T,
        "S": S,
        "overall": overall,
        "weights": normalized_weights,
        "component_available": component_available,
        "mechanism_alignment": mechanism_alignment,
        "pgx_details": pgx_details,
        "interpretation": interpretation,
        "recommendation": recommendation,
        "caveats": caveats,
        "provenance": provenance
    }


def _interpret_score(
    overall: float,
    D: float,
    P: float,
    M: float,
    T: float,
    S: float,
    use_case: str,
    pgx_details: Dict[str, Any]
) -> tuple[str, str]:
    """
    Generate interpretation and recommendation from holistic score.
    
    Uses same thresholds as holistic_score service:
    - HIGH: ≥0.8
    - MEDIUM: ≥0.6
    - LOW: ≥0.4
    - <0.4: VERY_LOW
    """
    # Check for hard contraindication
    if pgx_details.get("contraindicated"):
        return "CONTRAINDICATED", (
            f"⛔ CONTRAINDICATED: {pgx_details.get('reason')}. "
            f"Consider alternative regimen or modified protocol."
        )
    
    # Interpret overall score
    if overall >= 0.8:
        return "HIGH", (
            f"✅ HIGH CLINICAL BENEFIT (score: {overall:.2f}). "
            f"Strong alignment across multiple dimensions (D={D:.2f}, P={P:.2f}, M={M:.2f}, T={T:.2f}, S={S:.2f}). "
            f"Recommend proceeding with this regimen."
        )
    
    elif overall >= 0.6:
        concerns = []
        if M < 0.6:
            concerns.append(f"moderate mechanism fit (M={M:.2f})")
        if P < 0.5:
            concerns.append(f"poor prognosis (P={P:.2f})")
        if T < 0.4:
            concerns.append(f"concerning response dynamics (T={T:.2f})")
        if S < 0.8:
            concerns.append(f"dose adjustment may be needed (S={S:.2f})")
        
        concern_str = ", ".join(concerns) if concerns else "borderline scores"
        return "MEDIUM", (
            f"⚠️ MODERATE CLINICAL BENEFIT (score: {overall:.2f}). "
            f"Proceed with caution due to: {concern_str}. "
            f"Consider additional monitoring or alternative regimens."
        )
    
    elif overall >= 0.4:
        return "LOW", (
            f"⚠️ LOW CLINICAL BENEFIT (score: {overall:.2f}). "
            f"Significant concerns: D={D:.2f}, P={P:.2f}, M={M:.2f}, T={T:.2f}, S={S:.2f}. "
            f"Consider alternative regimens with better alignment."
        )
    
    else:
        return "VERY_LOW", (
            f"❌ VERY LOW CLINICAL BENEFIT (score: {overall:.2f}). "
            f"Poor alignment across multiple dimensions. "
            f"Recommend alternative regimen search."
        )


class HolisticClinicalBenefitService:
    """
    Service class for computing Holistic Clinical Benefit Scores.
    
    Wraps the main function for easier integration.
    """
    
    async def compute_score(
        self,
        patient_id: str,
        regimen_id: str,
        use_case: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Compute holistic clinical benefit score."""
        return await compute_holistic_clinical_benefit_score(
            patient_id=patient_id,
            regimen_id=regimen_id,
            use_case=use_case,
            **kwargs
        )
