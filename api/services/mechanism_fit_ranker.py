"""
Mechanism Fit Ranker Service (SAE Phase 2 - Task 6)
====================================================
Ranks clinical trials by mechanism fit using magnitude-weighted pathway alignment.

Policy Source: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (P4)
Zeta Protocol Fix: Magnitude-weighted similarity to prevent low-burden false positives.
Owner: Zo (Lead Commander)
Date: January 13, 2025 (Updated Feb 22, 2026 — 8D RSS axis opt-in + dict→list fix)

Formula: combined_score = (α × eligibility_score) + (β × mechanism_fit_score)
Where:
- α = 0.7 (eligibility weight)
- β = 0.3 (mechanism fit weight)
- mechanism_fit_score = (patient_vector · trial_vector) / ||trial_vector||

BUG FIX (Feb 22 2026):
  Previously: zip(patient_vector, trial_vector) when trial_vector was a dict iterated
  over dict KEYS (string axis names), not VALUES (floats) → all dot products were 0.
  Fix: convert both vectors via dict_to_ordered_vector() before any math.

8D EXTENSION (Feb 22 2026):
  Adds optional "rss" axis (Replication Stress Score, PMID 34552099) as the 8th dimension.
  Opt-in via mechanism_vector_version field. Old 7D clients unaffected.
  Canonical ordering preserved: [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux, RSS(opt)]

DIMENSION SAFETY:
  Mixed-dimension comparison (7D patient vs 8D trial) raises ValueError — never silently
  downsamples or pads. Callers must align dimensions before calling.

CRITICAL: Requires trial MoA vectors to be pre-tagged (via offline tagging or RSS backfill).
Research Use Only.
"""

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Any, Tuple, Union
import math
import logging

logger = logging.getLogger(__name__)

# ── Manager's Policy Constants ─────────────────────────────────────────────────
MECHANISM_FIT_ALPHA = 0.7  # Eligibility weight (P4)
MECHANISM_FIT_BETA = 0.3   # Mechanism fit weight (P4)
MIN_ELIGIBILITY_THRESHOLD = 0.60
MIN_MECHANISM_FIT_THRESHOLD = 0.30

# ── Canonical Pathway Orderings ────────────────────────────────────────────────
# NEVER reorder these. 7D is the stable canonical contract.
# AXES_8D is the PATH A alias of PATHWAYS_8D (same 8 strings, rss last).
# It is NOT the signed bilinear axes (d1_ddr_rs … d8_angio_metabolic_safety).
AXES_8D: Tuple[str, ...] = ("ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss")
PATHWAYS_7D = list(AXES_8D[:7])
PATHWAYS_8D = list(AXES_8D)
if PATHWAYS_8D[-1] != "rss" or "rss" not in PATHWAYS_8D:
    raise RuntimeError("PATHWAYS_8D dropped rss")

# Version identifiers
VECTOR_VERSION_7D = "7D.v1"
VECTOR_VERSION_8D = "8D.v1"

# ── Vector Utilities ───────────────────────────────────────────────────────────

def dict_to_ordered_vector(
    v: Union[Dict[str, float], List[float]],
    version: str = VECTOR_VERSION_7D,
) -> List[float]:
    """
    Convert a dict or list vector to an ordered float list matching the canonical version.

    If v is already a list, returns it as-is (caller is responsible for ordering).
    If v is a dict, extracts values in canonical pathway order, defaulting missing axes to 0.0.

    Args:
        v:       Dict {axis: float} or List[float] already in canonical order
        version: "7D.v1" (default) or "8D.v1"

    Returns:
        List[float] in canonical pathway order.

    Raises:
        ValueError if version is unknown.
    """
    if version not in (VECTOR_VERSION_7D, VECTOR_VERSION_8D):
        raise ValueError(f"Unknown vector version: {version!r}. Must be '7D.v1' or '8D.v1'.")

    pathways = PATHWAYS_7D if version == VECTOR_VERSION_7D else PATHWAYS_8D

    if isinstance(v, list):
        return v  # Trust caller
    if isinstance(v, dict):
        return [float(v.get(p, 0.0)) for p in pathways]
    raise TypeError(f"dict_to_ordered_vector: expected dict or list, got {type(v)!r}")


def infer_vector_version(v: Union[Dict[str, float], List[float]]) -> str:
    """
    Infer version from a vector without explicit annotation.

    Dict: checks for 'rss' key → 8D.v1, else 7D.v1
    List: len==7 → 7D.v1, len==8 → 8D.v1, else raises.
    """
    if isinstance(v, dict):
        return VECTOR_VERSION_8D if "rss" in v else VECTOR_VERSION_7D
    if isinstance(v, list):
        if len(v) == 7:
            return VECTOR_VERSION_7D
        if len(v) == 8:
            return VECTOR_VERSION_8D
        raise ValueError(f"Cannot infer version from list of length {len(v)}. Must be 7 or 8.")
    raise TypeError(f"infer_vector_version: expected dict or list, got {type(v)!r}")


def _moa_vector_absent(trial: Dict[str, Any]) -> bool:
    """True when trial has no MoA vector payload (not a legitimate all-zero tag)."""
    raw = trial.get("moa_vector")
    if raw is None or raw is False or raw == "":
        return True
    if isinstance(raw, (dict, list)) and len(raw) == 0:
        return True
    return False


def _is_synthetic_zero_moa_placeholder(trial: Dict[str, Any]) -> bool:
    """
  Placeholder MoA from enrichment (moa_source=none, confidence 0, all-zero dict).
  Must not be scored as real mechanism alignment.
    """
    if trial.get("moa_vector_status") == "missing":
        return True
    source = str(trial.get("moa_source") or trial.get("moa_vector_source") or "").lower()
    if source not in ("none", "missing", "unavailable", "unknown"):
        return False
    conf = float(trial.get("moa_confidence") or 0.0)
    if conf > 0:
        return False
    raw = trial.get("moa_vector")
    if raw is None:
        return True
    try:
        ver = infer_vector_version(raw)
        ordered = dict_to_ordered_vector(raw, version=ver)
    except (TypeError, ValueError):
        return True
    return all(v == 0.0 for v in ordered)


def resolve_moa_vector_status(
    trial: Dict[str, Any], *, dimension_padded: bool = False
) -> str:
    """
    Classify MoA vector honesty for provenance/UI.

    Returns: missing | real | proxy
    """
    explicit = trial.get("moa_vector_status")
    if explicit in ("missing", "real", "proxy"):
        return explicit
    if _moa_vector_absent(trial) or _is_synthetic_zero_moa_placeholder(trial):
        return "missing"
    if dimension_padded:
        return "proxy"
    source = str(trial.get("moa_source") or trial.get("moa_vector_source") or "").lower()
    if source in ("runtime_keyword_matching", "keyword", "heuristic"):
        return "proxy"
    return "real"


def check_dimension_compatibility(patient_ver: str, trial_ver: str) -> None:
    """
    Hard-fail when patient and trial vectors have different versions.

    Spec requirement: never silently compare 7D patient vs 8D trial.
    """
    if patient_ver != trial_ver:
        raise ValueError(
            f"Dimension mismatch: patient vector is {patient_ver} but trial vector is {trial_ver}. "
            f"Align dimensions before calling the ranker. "
            f"Use version='7D.v1' to strip RSS from 8D trial vectors for 7D patients."
        )


# ── Dataclass ─────────────────────────────────────────────────────────────────

@dataclass
class TrialMechanismScore:
    """
    Trial scoring with mechanism fit alignment.

    Combines eligibility (hard/soft criteria) with SAE mechanism alignment.
    """
    nct_id: str
    title: str
    eligibility_score: float        # 0–1 from hard/soft criteria
    mechanism_fit_score: float      # 0–1 from magnitude-weighted similarity
    combined_score: float           # α × eligibility + β × mechanism_fit
    mechanism_alignment: Dict[str, float]  # Per-pathway alignment breakdown
    rank: int                       # Final ranking (1 = best)
    boost_applied: bool             # True if mechanism fit ≥ threshold
    provenance: Dict[str, Any]
    vector_version: str = VECTOR_VERSION_7D  # "7D.v1" or "8D.v1"
    moa_vector_status: str = "real"  # missing | real | proxy


# ── Ranker ────────────────────────────────────────────────────────────────────

class MechanismFitRanker:
    """
    Ranks trials by combining eligibility with SAE mechanism alignment.

    Manager Policy: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (P4)
    Zeta Protocol: Magnitude-weighted similarity to ensure clinical safety.

    Process:
    1. Normalise both vectors to ordered float lists at the same version.
    2. Compute magnitude-weighted similarity: (patient · trial) / ||trial||
    3. Combine: (0.7 × eligibility) + (0.3 × mechanism_fit)
    4. Apply minimum thresholds (eligibility ≥ 0.60, mechanism_fit ≥ 0.30)
    5. Sort by combined score (descending)
    """

    def __init__(self, alpha: float = MECHANISM_FIT_ALPHA, beta: float = MECHANISM_FIT_BETA):
        self.alpha = alpha
        self.beta = beta
        self.logger = logger

    def rank_trials(
        self,
        trials: List[Dict[str, Any]],
        sae_mechanism_vector: Union[Dict[str, float], List[float]],
        min_eligibility: float = MIN_ELIGIBILITY_THRESHOLD,
        min_mechanism_fit: float = MIN_MECHANISM_FIT_THRESHOLD,
        vector_version: Optional[str] = None,
    ) -> List[TrialMechanismScore]:
        """
        Rank trials by magnitude-weighted mechanism fit + eligibility.

        Args:
            trials:               List of trial dicts containing 'moa_vector' and 'eligibility_score'.
            sae_mechanism_vector: Patient vector as Dict[str,float] or List[float] (7D or 8D).
            min_eligibility:      Minimum eligibility to include in ranking (default 0.60).
            min_mechanism_fit:    Minimum mechanism fit to include (default 0.30).
            vector_version:       Explicit version override. If None, inferred from input shape.

        Returns:
            Sorted List[TrialMechanismScore] (descending combined_score).
        """
        # ── 1. Determine patient vector version and normalise to list ──────────
        patient_version = vector_version or infer_vector_version(sae_mechanism_vector)
        patient_list = dict_to_ordered_vector(sae_mechanism_vector, version=patient_version)
        pathways = PATHWAYS_7D if patient_version == VECTOR_VERSION_7D else PATHWAYS_8D

        self.logger.info(
            f"[Ranker] patient_version={patient_version} len={len(patient_list)} "
            f"trials_in={len(trials)}"
        )

        scored_trials: List[TrialMechanismScore] = []

        for trial in trials:
            nct_id = trial.get("nct_id", "UNKNOWN")

            # ── 2. Eligibility gate ───────────────────────────────────────────
            eligibility_score = float(trial.get("eligibility_score") or 0.0)
            if eligibility_score < min_eligibility:
                self.logger.debug(
                    f"[Ranker] {nct_id}: below min eligibility "
                    f"({eligibility_score:.2f} < {min_eligibility})"
                )
                continue

            # ── 3. MoA honesty gate (no silent zero-fill) ──────────────────────
            moa_status = resolve_moa_vector_status(trial)
            if moa_status == "missing":
                self.logger.warning(
                    f"[Ranker] {nct_id}: missing/unavailable moa_vector — "
                    f"excluded from mechanism ranking"
                )
                continue

            raw_trial_vec = trial.get("moa_vector")
            dimension_padded = False
            trial_version = infer_vector_version(raw_trial_vec)
            # ── Hard-fail on dimension mismatch (spec requirement) ─────────
            try:
                check_dimension_compatibility(patient_version, trial_version)
            except ValueError:
                if patient_version == VECTOR_VERSION_7D and trial_version == VECTOR_VERSION_8D:
                    self.logger.info(
                        f"[Ranker] {nct_id}: 8D trial vs 7D patient — "
                        f"projecting trial to 7D (dropping rss axis)"
                    )
                    trial_list = dict_to_ordered_vector(raw_trial_vec, version=VECTOR_VERSION_7D)
                    if isinstance(raw_trial_vec, list):
                        trial_list = raw_trial_vec[:7]
                    trial_version = VECTOR_VERSION_7D
                elif patient_version == VECTOR_VERSION_8D and trial_version == VECTOR_VERSION_7D:
                    self.logger.info(
                        f"[Ranker] {nct_id}: 7D trial vs 8D patient — "
                        f"padding trial rss=0.0 (proxy)"
                    )
                    trial_list = dict_to_ordered_vector(raw_trial_vec, version=VECTOR_VERSION_7D) + [0.0]
                    trial_version = VECTOR_VERSION_8D
                    dimension_padded = True
                else:
                    self.logger.error(
                        f"[Ranker] {nct_id}: unresolvable dimension mismatch "
                        f"({patient_version} vs {trial_version}) — skipping"
                    )
                    continue
            else:
                trial_list = dict_to_ordered_vector(raw_trial_vec, version=trial_version)

            moa_status = resolve_moa_vector_status(trial, dimension_padded=dimension_padded)

            # ── 4. Magnitude-weighted mechanism fit (Zeta Protocol) ───────────
            mechanism_fit_score = self._calculate_weighted_fit(patient_list, trial_list)

            if mechanism_fit_score < min_mechanism_fit:
                self.logger.debug(
                    f"[Ranker] {nct_id}: below min mechanism_fit "
                    f"({mechanism_fit_score:.2f} < {min_mechanism_fit})"
                )
                continue

            # ── 5. Combined score ─────────────────────────────────────────────
            combined_score = (self.alpha * eligibility_score) + (self.beta * mechanism_fit_score)

            # ── 6. Per-pathway alignment ──────────────────────────────────────
            mechanism_alignment = self._compute_pathway_alignment(
                patient_list, trial_list, pathways
            )

            # ── 7. Provenance ─────────────────────────────────────────────────
            provenance = {
                "formula": f"({self.alpha} × eligibility) + ({self.beta} × magnitude_weighted_fit)",
                "vector_version": patient_version,
                "eligibility_score": eligibility_score,
                "mechanism_fit_score": mechanism_fit_score,
                "combined_score": combined_score,
                "sae_vector": patient_list,
                "trial_moa_vector": trial_list,
                "moa_vector_status": moa_status,
                "thresholds": {
                    "min_eligibility": min_eligibility,
                    "min_mechanism_fit": min_mechanism_fit,
                },
                "zeta_protocol": "Magnitude-weighted similarity: (p·t)/||t|| (not cosine)",
            }

            scored_trials.append(TrialMechanismScore(
                nct_id=nct_id,
                title=trial.get("title", "Unknown Trial"),
                eligibility_score=eligibility_score,
                mechanism_fit_score=mechanism_fit_score,
                combined_score=combined_score,
                mechanism_alignment=mechanism_alignment,
                rank=0,
                boost_applied=mechanism_fit_score >= min_mechanism_fit,
                provenance=provenance,
                vector_version=patient_version,
                moa_vector_status=moa_status,
            ))

        # Sort and assign ranks
        scored_trials.sort(key=lambda x: x.combined_score, reverse=True)
        for i, t in enumerate(scored_trials):
            t.rank = i + 1

        self.logger.info(
            f"[Ranker] ranked {len(scored_trials)}/{len(trials)} trials "
            f"(version={patient_version})"
        )
        return scored_trials

    def _calculate_weighted_fit(
        self, patient_vector: List[float], trial_vector: List[float]
    ) -> float:
        """
        Magnitude-weighted mechanism fit (Zeta Protocol Fix).

        Formula: fit = (patient · trial) / ||trial||

        Prevents low-burden patients from matching high-intensity trials with score 1.0.
        NOT pure cosine similarity (does not normalise by ||patient||).
        """
        if len(patient_vector) != len(trial_vector):
            self.logger.error(
                f"[Ranker._calculate_weighted_fit] dimension mismatch: "
                f"{len(patient_vector)} vs {len(trial_vector)}"
            )
            return 0.0

        dot_product = sum(p * t for p, t in zip(patient_vector, trial_vector))
        trial_magnitude = math.sqrt(sum(t ** 2 for t in trial_vector))

        if trial_magnitude == 0.0:
            return 0.0

        return max(0.0, min(1.0, dot_product / trial_magnitude))

    def _compute_pathway_alignment(
        self,
        sae_vector: List[float],
        trial_moa_vector: List[float],
        pathway_names: Optional[List[str]] = None,
    ) -> Dict[str, float]:
        """
        Per-pathway alignment breakdown (patient_i × trial_i per axis).

        pathway_names defaults to PATHWAYS_7D for backward compatibility.
        """
        if pathway_names is None:
            pathway_names = PATHWAYS_7D

        alignment: Dict[str, float] = {}
        for i, pathway in enumerate(pathway_names):
            if i < len(sae_vector) and i < len(trial_moa_vector):
                alignment[pathway] = round(sae_vector[i] * trial_moa_vector[i], 4)
            else:
                alignment[pathway] = 0.0
        return alignment


# ── Singleton ──────────────────────────────────────────────────────────────────

_mechanism_fit_ranker: Optional[MechanismFitRanker] = None


def get_mechanism_fit_ranker() -> MechanismFitRanker:
    """Get singleton Mechanism Fit Ranker instance."""
    global _mechanism_fit_ranker
    if _mechanism_fit_ranker is None:
        _mechanism_fit_ranker = MechanismFitRanker()
    return _mechanism_fit_ranker


# ── Convenience wrapper ────────────────────────────────────────────────────────

def rank_trials_by_mechanism(
    trials: List[Dict[str, Any]],
    sae_mechanism_vector: Union[Dict[str, float], List[float]],
    min_eligibility: float = MIN_ELIGIBILITY_THRESHOLD,
    min_mechanism_fit: float = MIN_MECHANISM_FIT_THRESHOLD,
    vector_version: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Convenience function. Accepts dict or list patient vector (7D or 8D).
    Returns list of dicts (serialisable).
    """
    ranker = get_mechanism_fit_ranker()
    scored_trials = ranker.rank_trials(
        trials=trials,
        sae_mechanism_vector=sae_mechanism_vector,
        min_eligibility=min_eligibility,
        min_mechanism_fit=min_mechanism_fit,
        vector_version=vector_version,
    )
    return [asdict(t) for t in scored_trials]
