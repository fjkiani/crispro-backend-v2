"""
CSI (Clinical Scoring Integrator) v0 Service

Predictive core for Holistic Clinical Benefit Score.
Provides mechanism-fit (M) and baseline-risk (P_contrib) components.

CSI v0 is the preferred source for M and part of P in Holistic Score.
Holistic Score gracefully falls back to direct computation if CSI unavailable.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, List, Optional, Any
import logging
from datetime import datetime

from .models import CSIv0Result
from .mechanism_fit import compute_csi_mechanism_fit
from .baseline_risk import compute_csi_baseline_risk

logger = logging.getLogger(__name__)


async def compute_csi_v0(
    patient_id: str,
    regimen_id: str,
    # Patient context
    patient_mechanism_vector: List[float],
    # Regimen context
    regimen_moa_vector: List[float],
    # Optional inputs for baseline risk
    timing_features: Optional[Dict[str, Any]] = None,
    clinical_features: Optional[Dict[str, Any]] = None,
    # Extended context (optional)
    patient_profile: Optional[Dict[str, Any]] = None,
    regimen: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None
) -> CSIv0Result:
    """
    Compute CSI v0 outputs for Holistic Clinical Benefit Score.
    
    CSI v0 provides:
    - mechanism_fit (M): Mechanism alignment between patient and regimen
    - baseline_risk (P_contrib): Baseline prognostic risk component
    
    Args:
        patient_id: Patient identifier
        regimen_id: Regimen identifier
        patient_mechanism_vector: Patient 7D mechanism vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        regimen_moa_vector: Regimen 7D MoA vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        timing_features: Timing features from Timing Engine (optional, for baseline_risk)
        clinical_features: Clinical features (optional, for baseline_risk)
        patient_profile: Extended patient profile (optional)
        regimen: Extended regimen dict (optional)
        config: Optional configuration dict
    
    Returns:
        CSIv0Result with mechanism_fit, baseline_risk, and provenance
    """
    logger.info(
        f"Computing CSI v0: patient_id={patient_id}, regimen_id={regimen_id}"
    )
    
    # Extract disease_site and regimen_class for baseline risk
    disease_site = None
    regimen_class = None
    
    if clinical_features:
        disease_site = clinical_features.get("disease_site")
    
    if timing_features:
        regimen_type = timing_features.get("regimen_type")
        if regimen_type:
            from api.services.resistance.config.timing_config import get_regimen_biomarker_class
            regimen_class = get_regimen_biomarker_class(regimen_type, disease_site)
    
    # 1. Compute mechanism fit (M component)
    mechanism_fit, mechanism_alignment = compute_csi_mechanism_fit(
        patient_mechanism_vector=patient_mechanism_vector,
        regimen_moa_vector=regimen_moa_vector,
        patient_profile=patient_profile,
        regimen=regimen
    )
    
    # 2. Compute baseline risk (P_contrib component)
    baseline_risk = compute_csi_baseline_risk(
        timing_features=timing_features,
        disease_site=disease_site,
        regimen_class=regimen_class,
        clinical_features=clinical_features,
        config=config
    )
    
    # Build provenance
    provenance = {
        "service": "CSI_v0",
        "version": "1.0",
        "patient_id": patient_id,
        "regimen_id": regimen_id,
        "components": {
            "mechanism_fit": {
                "source": "cosine_similarity",
                "patient_vector_provided": patient_mechanism_vector is not None,
                "regimen_vector_provided": regimen_moa_vector is not None
            },
            "baseline_risk": {
                "source": "timing_features_and_clinical",
                "timing_features_provided": timing_features is not None,
                "clinical_features_provided": clinical_features is not None
            }
        },
        "ruo": "Research Use Only"
    }
    
    result = CSIv0Result(
        mechanism_fit=mechanism_fit,
        baseline_risk=baseline_risk,
        mechanism_alignment=mechanism_alignment,
        provenance=provenance
    )
    
    logger.info(
        f"✅ CSI v0 computed: mechanism_fit={mechanism_fit:.3f}, "
        f"baseline_risk={baseline_risk:.3f}"
    )
    
    return result


class CSIService:
    """
    CSI v0 Service class.
    
    Wraps the main function for easier integration.
    """
    
    async def compute(
        self,
        patient_id: str,
        regimen_id: str,
        patient_mechanism_vector: List[float],
        regimen_moa_vector: List[float],
        **kwargs
    ) -> CSIv0Result:
        """Compute CSI v0 outputs."""
        return await compute_csi_v0(
            patient_id=patient_id,
            regimen_id=regimen_id,
            patient_mechanism_vector=patient_mechanism_vector,
            regimen_moa_vector=regimen_moa_vector,
            **kwargs
        )
