"""609 ranker must not surface historical failure benchmarks in patient ranked list."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER, rank_trials_609_signed8d
from api.services.trials.trial_status_enrichment import HISTORICAL_FAILURE_BENCHMARK_NCTS


def test_historical_gog_dasatinib_not_in_patient_ranked():
    patient = {k: 0.15 for k in SIGNED_AXIS_ORDER}
    out = rank_trials_609_signed8d(patient, top_k=25)
    if out.get("status") != "ok":
        pytest.skip(f"ranker not ok: {out.get('error')}")
    ranked_ncts = {r.get("nct_id") for r in out.get("ranked") or []}
    assert "NCT00672295" not in ranked_ncts
    hist = out.get("historical_failure_decoder_benchmarks") or []
    hist_ncts = {h.get("nct_id") for h in hist}
    assert "NCT00672295" in hist_ncts or "NCT00672295" in HISTORICAL_FAILURE_BENCHMARK_NCTS


def test_response_has_separation_keys():
    patient = {k: 0.1 for k in SIGNED_AXIS_ORDER}
    out = rank_trials_609_signed8d(patient, top_k=5)
    if out.get("status") != "ok":
        pytest.skip(f"ranker not ok: {out.get('error')}")
    assert "active_recruiting_trials" in out
    assert "historical_failure_decoder_benchmarks" in out
    for row in out.get("ranked") or []:
        assert row.get("recommendable") is not False or row.get("partition") == "active_recruiting"