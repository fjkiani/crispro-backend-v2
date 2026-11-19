"""
Mechanism Fit Calculator

Computes mechanism fit score using PATH A magnitude-weighted alignment:
    fit = clip((patient . trial) / ||trial||, 0, 1)

8-axis canonical order: DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux, RSS.
If one vector is 7D and the other is 8D, pad the shorter with 0.0 on RSS.

Default PATH A (NOT cosine). Set CRISPRO_MECHANISM_FIT_USE_COSINE=1 for legacy PATH B.
"""

from typing import Dict, List, Any, Optional, Tuple
import logging
import math
import os

from .utils import dict_to_vector, l2_normalize

logger = logging.getLogger(__name__)

PATHWAY_NAMES_8D = ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux", "RSS"]

_USE_COSINE = os.environ.get("CRISPRO_MECHANISM_FIT_USE_COSINE", "").strip() in (
    "1",
    "true",
    "TRUE",
)


def _pad_to_8d(vec: List[float]) -> List[float]:
    """Pad 7D → 8D with RSS=0.0; truncate >8 to first 8; leave 8 as-is."""
    out = [float(x) for x in vec]
    if len(out) == 7:
        out.append(0.0)
    elif len(out) < 7:
        out.extend([0.0] * (8 - len(out)))
    elif len(out) > 8:
        out = out[:8]
    return out


def _align_vectors(
    patient_vector: List[float], trial_moa: List[float]
) -> Tuple[Optional[List[float]], Optional[List[float]]]:
    """Align 7D/8D mismatch by padding RSS=0.0. Return None,None if unrecoverable."""
    lp, lt = len(patient_vector), len(trial_moa)
    if lp == lt:
        if lp in (7, 8):
            # Normalize both to 8D for consistent pathway_names
            return _pad_to_8d(patient_vector), _pad_to_8d(trial_moa)
        if lp > 8:
            return patient_vector[:8], trial_moa[:8]
        return patient_vector, trial_moa
    # 7D vs 8D: pad the 7D with RSS=0.0
    if {lp, lt} == {7, 8}:
        return _pad_to_8d(patient_vector), _pad_to_8d(trial_moa)
    logger.warning(
        "Vector length mismatch (unrecoverable): patient=%s, trial=%s", lp, lt
    )
    return None, None


def _align_score(patient_vector: List[float], trial_moa: List[float]) -> float:
    if _USE_COSINE:
        patient_norm = l2_normalize(patient_vector)
        trial_norm = l2_normalize(trial_moa)
        return sum(p * t for p, t in zip(patient_norm, trial_norm))
    dot_product = sum(p * t for p, t in zip(patient_vector, trial_moa))
    trial_magnitude = math.sqrt(sum(t * t for t in trial_moa))
    if trial_magnitude == 0.0:
        return 0.0
    return dot_product / trial_magnitude


def compute_mechanism_fit(
    patient_profile: Dict[str, Any],
    trial: Dict[str, Any],
) -> Tuple[Optional[float], Dict[str, float]]:
    """
    Compute mechanism fit from 7D/8D vectors (array or dict).

    PATH A: (patient · trial) / ||trial|| clipped [0,1] (unless cosine env set).
    """
    patient_vector = patient_profile.get("mechanism_vector")
    trial_moa = trial.get("moa_vector")

    if not patient_vector or not trial_moa:
        return None, {}

    if isinstance(trial_moa, dict):
        trial_moa = dict_to_vector(trial_moa)
    if isinstance(patient_vector, dict):
        patient_vector = dict_to_vector(patient_vector)

    patient_vector, trial_moa = _align_vectors(list(patient_vector), list(trial_moa))
    if patient_vector is None or trial_moa is None:
        return None, {}

    score = max(0.0, min(1.0, _align_score(patient_vector, trial_moa)))

    alignment: Dict[str, float] = {}
    for i, name in enumerate(PATHWAY_NAMES_8D[: len(patient_vector)]):
        alignment[name] = round(patient_vector[i] * trial_moa[i], 3)

    return round(score, 3), alignment


def compute_mechanism_fit_with_missingness(
    patient_profile: Dict[str, Any],
    trial: Dict[str, Any],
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

    observed: List[str] = []
    missing: List[str] = []
    if isinstance(patient_vector, dict):
        patient_vector, observed, missing = dict_to_vector(
            patient_vector, tested_axes=tested_axes, return_missingness=True
        )

    patient_vector, trial_moa = _align_vectors(list(patient_vector), list(trial_moa))
    if patient_vector is None or trial_moa is None:
        return None, {}, observed, missing

    score = max(0.0, min(1.0, _align_score(patient_vector, trial_moa)))

    alignment: Dict[str, float] = {}
    for i, name in enumerate(PATHWAY_NAMES_8D[: len(patient_vector)]):
        alignment[name] = round(patient_vector[i] * trial_moa[i], 3)

    return round(score, 3), alignment, observed, missing
