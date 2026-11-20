"""MoA honesty parity — no synthetic zero vectors for ranking/display alignment."""

import pytest

from api.services import trial_data_enricher as _tde

# trial_matching_agent imports helpers not yet on enricher; stub for focused unit tests.
if not hasattr(_tde, "extract_enrollment_criteria"):
    _tde.extract_enrollment_criteria = lambda _trial: ("", [], [])
if not hasattr(_tde, "extract_genetic_requirements"):
    _tde.extract_genetic_requirements = lambda _trial: []
if not hasattr(_tde, "extract_therapy_types"):
    _tde.extract_therapy_types = lambda _trial: []

from api.services.mechanism_fit_ranker import resolve_moa_vector_status
from api.services.trials.trial_matching_agent import TrialMatchingAgent


def test_build_trial_match_missing_moa_no_synthetic_alignment():
    agent = TrialMatchingAgent()
    trial = {
        "nct_id": "NCTTEST",
        "title": "MoA missing trial",
        "eligibility_score": 0.8,
        "moa_source": "none",
        "moa_confidence": 0.0,
    }
    mechanism_vector = [0.9, 0.1, 0.2, 0.3, 0.0, 0.4, 0.1]

    match = agent._build_trial_match(trial, {}, None, mechanism_vector)

    assert trial.get("moa_vector_status") == "missing"
    assert match.mechanism_alignment == {}
    assert "moa_vector" not in trial or trial.get("moa_vector") is None


def test_build_trial_match_real_moa_computes_alignment():
    agent = TrialMatchingAgent()
    moa_vector = [0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    trial = {
        "nct_id": "NCTREAL",
        "title": "PARP trial",
        "eligibility_score": 0.9,
        "moa_vector": moa_vector,
        "moa_source": "registry",
        "moa_confidence": 0.95,
        "moa_vector_status": "real",
    }
    mechanism_vector = [0.9, 0.1, 0.2, 0.3, 0.0, 0.4, 0.1]

    match = agent._build_trial_match(trial, {}, None, mechanism_vector)

    assert match.mechanism_alignment.get("DDR") == pytest.approx(0.8)


def test_advanced_queries_style_missing_moa_prepared_fields():
    """Mirror advanced_trial_queries.py prepared_trial branch when extract fails."""
    prepared = {
        "nct_id": "NCTMISS",
        "moa_confidence": 0.5,
        "moa_source": "stale",
    }
    prepared.pop("moa_vector", None)
    prepared["moa_confidence"] = 0.0
    prepared["moa_source"] = "none"
    prepared["moa_vector_status"] = "missing"

    assert "moa_vector" not in prepared
    assert prepared["moa_source"] == "none"
    assert resolve_moa_vector_status(prepared) == "missing"
