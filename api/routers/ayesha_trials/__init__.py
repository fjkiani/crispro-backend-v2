"""
Ayesha Trials Router Package

Modularized router for Ayesha trial search functionality.
Replaces legacy monolithic router with maintainable modules.
"""
from .schemas import AyeshaTrialSearchRequest, AyeshaTrialSearchResponse
from .enrichment import (
    enrich_trial_with_moa,
    parse_interventions_for_drug_names,
    compute_holistic_scores_for_trials,
    get_trial_moa_vectors
)
from .recommendations import generate_soc_recommendation
from .refresh import compute_freshness_metadata, refresh_top_trials_bounded
from .discovery import discover_ayesha_candidates, enrich_sqlite_candidates

# Import the modular router
from .routes import router

__all__ = [
    "router",
    "AyeshaTrialSearchRequest",
    "AyeshaTrialSearchResponse",
    "enrich_trial_with_moa",
    "parse_interventions_for_drug_names",
    "compute_holistic_scores_for_trials",
    "get_trial_moa_vectors",
    "generate_soc_recommendation",
    "compute_freshness_metadata",
    "refresh_top_trials_bounded",
    "discover_ayesha_candidates",
    "enrich_sqlite_candidates"
]
