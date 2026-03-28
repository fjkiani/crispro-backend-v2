"""
Holistic Score Models

Data classes and types for holistic score computation.
Updated (Feb 23 2026): Added RankingTrace, resistance risk fields,
versioning constants, and fixed score weights to 0.4/0.3/0.15/0.15.
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Any, Optional

# Manager-Approved Score Weights (authoritative)
MECHANISM_FIT_WEIGHT = 0.4   # Tumor-drug pathway alignment
ELIGIBILITY_WEIGHT = 0.3     # Traditional criteria
PGX_SAFETY_WEIGHT = 0.15     # Dosing tolerability
RESISTANCE_RISK_WEIGHT = 0.15 # Time-to-resistance outcome

# Thresholds
CONTRAINDICATION_THRESHOLD = 0.1  # PGx adjustment ≤ 0.1 = contraindicated

# Phase 4: Auditable ranking config
MARS_RULES_VERSION = "v1.0.0-phase4"
TAGS_SCHEMA_VERSION = "v1.0.0"
SCORING_ENGINE_VERSION = "v2.1.0-honest-ranking"


@dataclass
class RankingTrace:
    """Auditable trace of why a trial received its score."""
    trial_id: str
    patient_profile_used: Dict[str, Any]
    gate_results: List[Dict[str, Any]]
    score_components: List[float]
    pre_gate_score: float
    post_gate_score: float
    final_score: float
    hard_fail: bool
    hard_fail_reasons: List[str]
    version_hashes: Dict[str, str]


@dataclass
class HolisticScoreResult:
    """Unified Patient-Trial-Dose Feasibility Score"""

    # Final score used for ranking (post-gate)
    holistic_score: float          # 0.0 - 1.0 (Strict Post-Gate)

    # Pre-gate score (model view)
    pre_gate_score: float

    # Component scores
    mechanism_fit_score: float     # 0.0 - 1.0
    eligibility_score: float       # 0.0 - 1.0
    pgx_safety_score: float        # 0.0 - 1.0
    resistance_risk_score: float   # 0.0 - 1.0

    # Component weights (for transparency)
    weights: Dict[str, float]

    # Detailed breakdown
    mechanism_alignment: Dict[str, float]  # Per-pathway alignment
    eligibility_breakdown: List[str]       # Human-readable gate messages
    pgx_details: Dict[str, Any]            # Pharmacogene details

    # Interpretation
    interpretation: str    # "HIGH", "MEDIUM", "LOW", "CONTRAINDICATED"
    recommendation: str    # Human-readable recommendation
    caveats: List[str]     # Warnings/caveats

    # Provenance
    provenance: Dict[str, Any]

    # Resistance risk provenance
    resistance_risk_provenance: Optional[Dict[str, Any]] = None

    # Explicit semantic fields
    resistance_risk_policy_ran: bool = False           # True when KillChain processed data
    resistance_risk_conclusion_is_default: bool = True  # True when result is neutral 0.5

    # Optional structured gate outputs
    eligibility_gate_results: Optional[List[Dict[str, Any]]] = None

    # Phase 2B Missingness Safety Tracking
    missingness_tracking_active: bool = False
    vector_inputs_observed: List[str] = field(default_factory=list)
    vector_inputs_missing: List[str] = field(default_factory=list)

    # Phase 4 Auditability
    ranking_trace: Optional[RankingTrace] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
