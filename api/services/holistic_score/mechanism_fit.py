"""
Mechanism Fit Calculator

Computes mechanism fit score using PATH A magnitude-weighted alignment:
    fit = clip((patient . trial) / ||trial||, 0, 1)

This is the SIGNED, locked production formula (identical to
api/services/mechanism_fit_ranker.py._calculate_weighted_fit). It is NOT cosine
similarity: it does NOT normalise by ||patient||. Cosine (normalising BOTH
vectors) is PATH B and is prohibited — it let a low-burden patient score 1.0
against a high-intensity trial. Reconciled 2026-08-03 (was PATH B cosine).
"""

from typing import Dict, List, Any, Optional, Tuple
import logging
import math

from .utils import dict_to_vector

logger = logging.getLogger(__name__)


def compute_mechanism_fit(
    patient_profile: Dict[str, Any],
    trial: Dict[str, Any]
) -> Tuple[Optional[float], Dict[str, float]]:
    """
    Compute mechanism fit score from 7D vectors.
    
    Handles both array format [0.95, 0.0, ...] and dict format {"ddr": 0.95, ...}
    Uses PATH A magnitude-weighted alignment: (patient . trial) / ||trial|| (NOT cosine).
    
    Args:
        patient_profile: Patient data with mechanism_vector
        trial: Trial data with moa_vector
    
    Returns:
        Tuple of (mechanism_fit_score, mechanism_alignment_dict)
    """
    patient_vector = patient_profile.get("mechanism_vector")
    trial_moa = trial.get("moa_vector")
    
    if not patient_vector or not trial_moa:
        return None, {}
    
    # Convert dict to array if needed
    if isinstance(trial_moa, dict):
        trial_moa = dict_to_vector(trial_moa)
    if isinstance(patient_vector, dict):
        patient_vector = dict_to_vector(patient_vector)
    
    # Ensure vectors are same length (7D expected)
    if len(patient_vector) != len(trial_moa):
        logger.warning(
            f"Vector length mismatch: patient={len(patient_vector)}, "
            f"trial={len(trial_moa)}"
        )
        return None, {}
    
    # PATH A magnitude-weighted fit: (patient . trial) / ||trial||, clipped [0,1].
    # Normalise by trial magnitude ONLY (never ||patient||) — cosine is PATH B.
    dot_product = sum(p * t for p, t in zip(patient_vector, trial_moa))
    trial_magnitude = math.sqrt(sum(t * t for t in trial_moa))
    if trial_magnitude == 0.0:
        return 0.0, {}
    score = max(0.0, min(1.0, dot_product / trial_magnitude))
    
    # Pathway alignment breakdown: raw per-axis product patient_i * trial_i
    # (matches mechanism_fit_ranker._compute_pathway_alignment).
    pathway_names = ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux"]
    alignment = {}
    for i, name in enumerate(pathway_names[:len(patient_vector)]):
        alignment[name] = round(patient_vector[i] * trial_moa[i], 3)
    
    return round(score, 3), alignment


def compute_mechanism_fit_with_missingness(
    patient_profile: Dict[str, Any],
    trial: Dict[str, Any]
) -> Tuple[Optional[float], Dict[str, float], List[str], List[str]]:
    """
    Phase 2B Missingness variant of compute_mechanism_fit.
    Returns (score, alignment, observed_axes, missing_axes).
    """
    patient_vector = patient_profile.get("mechanism_vector")
    trial_moa = trial.get("moa_vector")
    tested_axes = patient_profile.get("tested_axes")
    
    if not patient_vector or not trial_moa:
        return None, {}, [], []
    
    if isinstance(trial_moa, dict):
        trial_moa = dict_to_vector(trial_moa)
        
    observed = []
    missing = []
    if isinstance(patient_vector, dict):
        patient_vector, observed, missing = dict_to_vector(
            patient_vector, tested_axes=tested_axes, return_missingness=True
        )
    
    if len(patient_vector) != len(trial_moa):
        logger.warning(
            f"Vector length mismatch: patient={len(patient_vector)}, "
            f"trial={len(trial_moa)}"
        )
        return None, {}, observed, missing
    
    # PATH A magnitude-weighted fit (see compute_mechanism_fit). Missingness is
    # handled upstream by dict_to_vector (untested axes zero-filled); the formula
    # itself is unchanged: (patient . trial) / ||trial||, clipped [0,1].
    dot_product = sum(p * t for p, t in zip(patient_vector, trial_moa))
    trial_magnitude = math.sqrt(sum(t * t for t in trial_moa))
    if trial_magnitude == 0.0:
        return 0.0, {}, observed, missing
    score = max(0.0, min(1.0, dot_product / trial_magnitude))
    
    pathway_names = ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux", "RSS"]
    alignment = {}
    for i, name in enumerate(pathway_names[:len(patient_vector)]):
        alignment[name] = round(patient_vector[i] * trial_moa[i], 3)
    
    return round(score, 3), alignment, observed, missing
