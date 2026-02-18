"""
CSI v0 Mechanism Fit Component (M)

Computes mechanism alignment between patient tumor biology and regimen mechanism.
Reuses holistic_score mechanism_fit logic for consistency.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, List, Any, Optional, Tuple
import logging

from api.services.holistic_score.mechanism_fit import compute_mechanism_fit as compute_mechanism_fit_base
from api.services.holistic_score.utils import dict_to_vector, l2_normalize

logger = logging.getLogger(__name__)


def compute_csi_mechanism_fit(
    patient_mechanism_vector: List[float],
    regimen_moa_vector: List[float],
    patient_profile: Optional[Dict[str, Any]] = None,
    regimen: Optional[Dict[str, Any]] = None
) -> Tuple[float, Dict[str, float]]:
    """
    Compute CSI mechanism fit score from 7D vectors.
    
    This is the M component for Holistic Clinical Benefit Score.
    Uses same logic as holistic_score mechanism_fit for consistency.
    
    Args:
        patient_mechanism_vector: Patient 7D mechanism vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        regimen_moa_vector: Regimen 7D MoA vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        patient_profile: Optional patient profile (for fallback/extended context)
        regimen: Optional regimen dict (for fallback/extended context)
    
    Returns:
        Tuple of (mechanism_fit_score, mechanism_alignment_dict)
        - mechanism_fit_score: Cosine similarity [0, 1]
        - mechanism_alignment: Per-pathway alignment scores
    """
    if not patient_mechanism_vector or not regimen_moa_vector:
        logger.warning("Missing mechanism vectors - returning default")
        return 0.5, {}
    
    # Ensure vectors are 7D
    if len(patient_mechanism_vector) != 7 or len(regimen_moa_vector) != 7:
        logger.warning(f"Vector length mismatch: patient={len(patient_mechanism_vector)}, regimen={len(regimen_moa_vector)}")
        return 0.5, {}
    
    # Use base mechanism_fit computation (same as holistic_score)
    patient_dict = {"mechanism_vector": patient_mechanism_vector}
    regimen_dict = {"moa_vector": regimen_moa_vector}
    
    mechanism_fit_score, mechanism_alignment = compute_mechanism_fit_base(
        patient_profile=patient_dict,
        trial=regimen_dict
    )
    
    if mechanism_fit_score is None:
        mechanism_fit_score = 0.5
        mechanism_alignment = {}
    
    return mechanism_fit_score, mechanism_alignment
