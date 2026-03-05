"""
BACKWARD-COMPAT SHIM — holistic_score_service.py

All logic has been moved to the api/services/holistic_score/ package (Feb 23 2026).
This file exists solely so that existing callers that import from here continue to work:

    from api.services.holistic_score_service import get_holistic_score_service
    from api.services.holistic_score_service import HolisticScoreResult
    from api.services.holistic_score_service import HolisticScoreService

DO NOT add new logic here. Use api/services/holistic_score/ instead.
"""

from api.services.holistic_score import (
    HolisticScoreService,
    HolisticScoreResult,
    get_holistic_score_service,
    MECHANISM_FIT_WEIGHT,
    ELIGIBILITY_WEIGHT,
    PGX_SAFETY_WEIGHT,
    RESISTANCE_RISK_WEIGHT,
    compute_mechanism_fit,
    compute_eligibility,
    compute_pgx_safety,
    interpret_score,
    compute_resistance_risk,
)
from api.services.holistic_score.models import (
    RankingTrace,
    MARS_RULES_VERSION,
    TAGS_SCHEMA_VERSION,
    SCORING_ENGINE_VERSION,
    CONTRAINDICATION_THRESHOLD,
)

__all__ = [
    "HolisticScoreService",
    "HolisticScoreResult",
    "RankingTrace",
    "get_holistic_score_service",
    "MECHANISM_FIT_WEIGHT",
    "ELIGIBILITY_WEIGHT",
    "PGX_SAFETY_WEIGHT",
    "RESISTANCE_RISK_WEIGHT",
    "CONTRAINDICATION_THRESHOLD",
    "MARS_RULES_VERSION",
    "TAGS_SCHEMA_VERSION",
    "SCORING_ENGINE_VERSION",
    "compute_mechanism_fit",
    "compute_eligibility",
    "compute_pgx_safety",
    "interpret_score",
    "compute_resistance_risk",
]
