"""
Mechanism Matcher — PATH A (signed) fit-only ranking of the Elite Registry.

Given a patient 8D mechanism vector, ranks the 144-trial Elite Registry by the **signed
PATH A** magnitude-weighted fit and returns the Top-K.

    fit = clip( (patient · trial) / ||trial||_2 , 0, 1 )      # PATH A — NOT cosine

This is the SIGNED production formula. It normalises by the TRIAL magnitude only (never by
the patient norm), which is what distinguishes PATH A from cosine similarity (PATH B, which is
prohibited). The math here is verified identical to
`mechanism_fit_ranker.MechanismFitRanker._calculate_weighted_fit`.

Fit-only ranking: the Elite Registry carries no eligibility_score, so the eligibility gate
(0.7·elig + 0.3·fit, min_eligibility 0.60) is out of scope for this endpoint by design. We rank
purely on mechanistic fit, matching the `match_patient` endpoint contract.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Dict, List, Any

logger = logging.getLogger(__name__)

# Canonical axis order — MUST match mechanism_fit_ranker.PATHWAYS_8D
AXES: List[str] = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]


def _ordered(vec: Dict[str, float]) -> List[float]:
    """Extract an 8D dict into canonical AXES order, defaulting missing axes to 0.0."""
    return [float(vec.get(a, 0.0) or 0.0) for a in AXES]


def path_a_fit(patient_vec: List[float], trial_vec: List[float]) -> float:
    """
    Signed PATH A magnitude-weighted fit: clip((p·t)/||t||, 0, 1).

    Identical to mechanism_fit_ranker._calculate_weighted_fit. NOT cosine similarity —
    the denominator is ||trial|| only, with no ||patient|| term.
    """
    if len(patient_vec) != len(trial_vec):
        return 0.0
    dot = sum(p * t for p, t in zip(patient_vec, trial_vec))
    trial_mag = math.sqrt(sum(t * t for t in trial_vec))
    if trial_mag == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / trial_mag))


@dataclass
class TrialMatch:
    trial_id: str
    fit_score: float
    primary_moa: str
    disease: str
    title: str
    mechanism_rationale: str
    overlapping_axes: List[str]        # axes where both patient and trial are nonzero
    trial_vector: Dict[str, float]


def _build_rationale(
    patient_vec: Dict[str, float],
    trial_vec: Dict[str, float],
    trial_rationale: str,
) -> (List[str], str):
    """
    Explain WHY the trial matched: the axes where the patient's mechanism burden overlaps
    the trial's mechanism, ranked by contribution, plus the trial's own MoA rationale.
    """
    contribs = []
    for a in AXES:
        pv = float(patient_vec.get(a, 0.0) or 0.0)
        tv = float(trial_vec.get(a, 0.0) or 0.0)
        if pv > 0 and tv > 0:
            contribs.append((a, pv * tv))
    contribs.sort(key=lambda x: -x[1])
    overlapping = [a for a, _ in contribs]

    if overlapping:
        axis_str = ", ".join(
            f"{a} (patient {patient_vec.get(a,0):.2f} × trial {trial_vec.get(a,0):.2f})"
            for a, _ in contribs
        )
        why = f"Mechanistic overlap on {axis_str}."
    else:
        why = "No positive mechanistic overlap (fit driven by shared-axis geometry)."

    rationale = why
    if trial_rationale:
        rationale += f" Trial MoA: {trial_rationale}"
    return overlapping, rationale


def match_patient_to_trials(
    patient_vector: Dict[str, float],
    registry: Dict[str, Any],
    top_k: int = 3,
) -> List[TrialMatch]:
    """
    Rank all trials in the registry by PATH A fit against the patient vector; return Top-K.

    Args:
        patient_vector: {axis: value} 8D patient mechanism vector.
        registry:       {trial_id: record} Elite Registry (record has 'moa_vector' etc.).
        top_k:          number of top matches to return (default 3).

    Returns:
        List[TrialMatch] sorted by fit_score desc, then primary confidence desc, then trial_id.
    """
    p_ordered = _ordered(patient_vector)

    scored: List[tuple] = []  # (fit, confidence, trial_id, TrialMatch)
    for trial_id, rec in registry.items():
        mv = rec.get("moa_vector") or {}
        t_ordered = _ordered(mv)
        fit = path_a_fit(p_ordered, t_ordered)
        if fit <= 0.0:
            continue
        overlapping, rationale = _build_rationale(patient_vector, mv, rec.get("rationale", ""))
        m = TrialMatch(
            trial_id=trial_id,
            fit_score=round(fit, 4),
            primary_moa=rec.get("primary_moa", ""),
            disease=rec.get("disease", ""),
            title=rec.get("title", ""),
            mechanism_rationale=rationale,
            overlapping_axes=overlapping,
            trial_vector={a: round(float(mv.get(a, 0.0) or 0.0), 4) for a in AXES},
        )
        scored.append((fit, float(rec.get("confidence", 0.0) or 0.0), trial_id, m))

    # deterministic ordering: fit desc, confidence desc, trial_id asc
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
    return [m for _, _, _, m in scored[:top_k]]
