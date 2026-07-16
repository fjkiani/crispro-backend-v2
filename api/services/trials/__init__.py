"""
Trial Matching Service - Module 05

Provides mechanism-based trial matching using:
- AutonomousTrialAgent for query generation and search
- MechanismFitRanker for mechanism-based ranking
- TrialDataEnricher for MoA extraction and eligibility
"""

# NOTE: trial_matching_agent pulls in heavy/optional transitive deps
# (trial_data_enricher, LLM clients, etc.). Import it TOLERANTLY so that
# lightweight submodules of this package — patient_vector_translator,
# mechanism_matcher, elite_registry_loader (used by the /api/v1/trials/match_patient
# route) — remain importable even when the agent's optional deps are unavailable in
# a given environment. Without this guard a missing symbol in trial_data_enricher
# would poison the entire `api.services.trials` package import.
try:
    from .trial_matching_agent import (
        TrialMatchingAgent,
        TrialMatch,
        TrialMatchingResult,
        TrialStatus,
        TrialPhase,
        TrialMoA,
        EligibilityCriteria,
    )

    __all__ = [
        'TrialMatchingAgent',
        'TrialMatch',
        'TrialMatchingResult',
        'TrialStatus',
        'TrialPhase',
        'TrialMoA',
        'EligibilityCriteria',
    ]
except Exception as _agent_import_err:  # pragma: no cover - env-dependent
    import logging as _logging

    _logging.getLogger(__name__).warning(
        "trials.trial_matching_agent unavailable (%s); lightweight trial-matching "
        "submodules remain importable.", _agent_import_err,
    )
    __all__ = []


