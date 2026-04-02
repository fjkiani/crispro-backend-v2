"""
Synthetic Lethality & Essentiality Agent - Module 14

Identifies double-hit vulnerabilities and scores gene essentiality for precision drug targeting.
Synthetic Lethality & Essentiality Agent — Module 14

v3 engine (Sprint 4S hardened) is active via adapter.
Public API is unchanged from v2.
"""
# v3_adapter provides SyntheticLethalityAgent and HeuristicController
# as drop-in replacements. All downstream importers are unaffected.
from .v3_adapter import SyntheticLethalityAgent, HeuristicController
from .models import (
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    MutationInput,
    SLOptions,
    GeneEssentialityScore,
    PathwayAnalysis,
    DrugRecommendation,
    AIExplanation,
    EssentialityLevel,
    PathwayStatus,
)

__all__ = [
    "SyntheticLethalityAgent",
    "HeuristicController",
    "SyntheticLethalityRequest",
    "SyntheticLethalityResult",
    "MutationInput",
    "SLOptions",
    "GeneEssentialityScore",
    "PathwayAnalysis",
    "DrugRecommendation",
    "AIExplanation",
    "EssentialityLevel",
    "PathwayStatus",
]
