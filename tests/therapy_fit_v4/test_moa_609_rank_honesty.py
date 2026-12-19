"""609-trial ranker: international vs landmark partition, calibration, tie-break."""
from __future__ import annotations

import math

import pytest

from api.services.trials import moa_609_ranker as ranker
from api.services.trials.moa_609_ranker import (
    ACTIVE_STATUSES,
    HISTORICAL_LANDMARK_NCTS,
    SIGNED_AXIS_ORDER,
    rank_trials_609_signed8d,
)


def _patient_8d_moderate() -> dict:
    return {
        "d1_ddr_rs": 0.35,
        "d2_hibernation_sen": 0.20,
        "d3_rtk_egfr_addiction": 0.10,
        "d4_ras_raf_oncogenic": -0.05,
        "d5_io_effector": 0.15,
        "d6_stroma_myeloid_barrier": 0.10,
        "d7_surface_adc_payload": 0.25,
        "d8_angio_metabolic_safety": 0.05,
    }


def _patient_8d_high_signal() -> dict:
    return {ax: 0.95 for ax in SIGNED_AXIS_ORDER}


def _stub_compiled_trials_same_score() -> dict:
    vec = {ax: 0.85 for ax in SIGNED_AXIS_ORDER}

    def _trial(nct_id: str, phase: str) -> dict:
        return {
            "nct_id": nct_id,
            "title": "Phase trial in ovarian epithelial carcinoma",
            "conditions": ["Ovarian Cancer"],
            "allowed_cancer_lineages": ["ovarian_cancer", "ovarian"],
            "cancer_types": ["ovarian"],
            "countries": ["United States"],
            "geography_known": True,
            "has_new_york_site": True,
            "overall_status": "RECRUITING",
            "phases": [phase],
            "learned_signed_8d": dict(vec),
            "moa_24d_weights": {"DDR_Inhibitor": 1.0},
        }

    return {
        "trials": {
            "NCT09000009": _trial("NCT09000009", "PHASE3"),
            "NCT01000001": _trial("NCT01000001", "PHASE1"),
        },
        "hrr_deficiency_gene_set": [],
        "hrd_score_positive_threshold": 42,
    }


def test_non_recruiting_landmarks_stay_out_of_international_only() -> None:
    res = rank_trials_609_signed8d(
        _patient_8d_moderate(),
        top_k=50,
        disease="ovarian_cancer",
        active_door="DOOR_1_DDR_REPLICATION_STRESS",
        patient_country="United States",
        patient_location="New York, NY",
    )
    assert res["status"] == "ok"
    international_ids = {t["nct_id"] for t in res.get("international_only_trials") or []}
    historical_ids = {t["nct_id"] for t in res.get("historical_landmark_trials") or []}
    assert not (international_ids & HISTORICAL_LANDMARK_NCTS)
    for nct in ("NCT03287271", "NCT05691504", "NCT04616534"):
        if nct in historical_ids:
            row = next(t for t in res["historical_landmark_trials"] if t["nct_id"] == nct)
            assert row.get("recommendable") is False
            assert nct not in international_ids
    for row in res.get("international_only_trials") or []:
        status = (row.get("overall_status") or "").upper()
        assert status in ACTIVE_STATUSES, f"{row.get('nct_id')} has non-recruiting status {status!r}"


def test_calibrated_match_score_strict_below_one_on_high_signal() -> None:
    res = rank_trials_609_signed8d(
        _patient_8d_high_signal(),
        top_k=609,
        disease="ovarian_cancer",
        patient_country="United States",
        patient_location="New York, NY",
    )
    assert res["status"] == "ok"
    assert res.get("international_only_trials")
    assert res.get("historical_landmark_trials")

    p = ranker._patient_vec(_patient_8d_high_signal())
    active = res.get("active_recruiting_trials") or []
    assert active, "expected at least one active recruiting trial on high-signal vector"
    for row in active[:5]:
        raw = float(row.get("match_score") or 0.0)
        cal = float(row.get("calibrated_match_score") or 0.0)
        expected_cal = 1.0 - math.exp(-max(0.0, raw))
        assert cal == pytest.approx(expected_cal, abs=2e-3)
        assert cal < 1.0
        t = [float((row.get("learned_signed_8d") or {}).get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
        p_norm = math.sqrt(sum(x * x for x in p))
        t_norm = math.sqrt(sum(x * x for x in t))
        ndot = ranker._dot_score_normalized(p, t)
        if raw > p_norm * t_norm:
            assert expected_cal < 1.0
        if ndot > 0.5:
            assert cal < 1.0
    assert float(active[0]["match_score"]) > 0.5


def test_sort_tiebreak_uses_nct_id_not_phase_rank(monkeypatch: pytest.MonkeyPatch) -> None:
    ranker._load_compiled_trials_cached.cache_clear()
    ranker._load_ctgov_cache.cache_clear()
    monkeypatch.setattr(ranker, "_load_ctgov_cache", lambda: {})
    monkeypatch.setattr(ranker, "_load_compiled_trials_cached", lambda _k: _stub_compiled_trials_same_score())

    res = rank_trials_609_signed8d(
        _patient_8d_high_signal(),
        top_k=10,
        disease="ovarian_cancer",
        patient_country="United States",
        patient_location="New York, NY",
    )
    assert res["status"] == "ok"
    active = res.get("active_recruiting_trials") or []
    assert len(active) == 2
    assert active[0]["nct_id"] == "NCT01000001"
    assert active[1]["nct_id"] == "NCT09000009"
    for row in active:
        assert "phase_rank" not in row