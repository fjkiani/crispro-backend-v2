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
        attraction, opposition, _ = ranker._signed_bilinear_terms(p, t)
        bilinear = attraction + opposition
        if bilinear > 0.5:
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


def test_breast_endocrine_cdks_not_soc_wiped_by_ovarian_contraindications() -> None:
    cases = [
        ("NCT05467891", "Ribociclib plus letrozole breast cancer"),
        ("NCT05638594", "Letrozole anastrozole endocrine therapy breast"),
        ("NCT05891093", "Fulvestrant endocrine resistant breast cancer"),
    ]
    for nct, title in cases:
        trial = {"nct_id": nct, "title": title, "interventions_list": [], "moa_24d_weights": {}}
        blocked = ranker._has_contraindicated_intervention(
            trial,
            None,
            resolved_disease="breast",
        )
        assert blocked is False, f"{nct} should not be contraindicated for breast disease"


def test_breast_er_hr_uniform_high_signal_surfaces_endocrine_cdk_trials() -> None:
    """Regression: uniform 0.95 patient vector must not drop RECRUITING breast endocrine/CDK trials."""
    ranker.clear_trials_cache()
    patient = {ax: 0.95 for ax in SIGNED_AXIS_ORDER}
    res = rank_trials_609_signed8d(
        patient,
        top_k=609,
        disease="breast",
        patient_country="United States",
        patient_location="New York, NY",
    )
    assert res["status"] == "ok"
    active_ids = {t["nct_id"] for t in (res.get("active_recruiting_trials") or [])}
    intl_ids = {t["nct_id"] for t in (res.get("international_only_trials") or [])}
    recruiting_ids = active_ids | intl_ids
    assert "NCT05467891" in active_ids, "US-recruiting ribociclib/letrozole trial must surface domestically"
    for nct in ("NCT05638594", "NCT05891093"):
        assert nct in recruiting_ids, f"{nct} must not be dropped by nonpositive bilinear score"
    ribo_hits = [
        t
        for t in (res.get("active_recruiting_trials") or []) + (res.get("international_only_trials") or [])
        if "ribociclib" in (t.get("title") or "").lower()
    ]
    assert ribo_hits, "expected at least one ribociclib trial among recruiting partitions"
    assert res["active_door"] == "DOOR_2_HIBERNATION_SENOLYTIC"


def test_breast_brca_tnbc_ddr_dominant_stays_door1() -> None:
    """BRCA1/2 TNBC (d1=0.95 DDR-high, d2=0.35) must NOT be misrouted into Door 2."""
    ranker.clear_trials_cache()
    patient = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    patient["d1_ddr_rs"] = 0.95
    patient["d2_hibernation_sen"] = 0.35
    assert ranker._infer_active_door(patient, None, resolved_disease="breast") == (
        "DOOR_1_DDR_REPLICATION_STRESS"
    )
    res = rank_trials_609_signed8d(
        patient,
        top_k=609,
        disease="breast",
        patient_country="United States",
        patient_location="New York, NY",
    )
    assert res["status"] == "ok"
    assert res["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"


def test_trop2_adc_maps_ceacam5_8d_and_exclusive_trop2_mailbox() -> None:
    from api.services.trials.bilinear_ml_loto import load_bilinear_contract_prefer_v2
    from api.services.trials.moa_drug_mapper import map_drugs_to_moa24, project_signed_8d

    moa24, extra, _matched = map_drugs_to_moa24("Sacituzumab govitecan Trodelvy TROP-2")
    assert float(moa24.get("CEACAM5_TOP1_ADC", 0.0)) > 0.0
    assert float(extra.get("TACSTD2_TOP1_ADC", 0.0)) > 0.0

    w_moa = load_bilinear_contract_prefer_v2()["W_MoA_matrix"]
    vec8 = project_signed_8d(moa24, w_moa)
    assert float(vec8.get("d7_surface_adc_payload", 0.0)) > 0.0

    p = [0.0] * 8
    p[6] = 0.5  # d7_surface_adc_payload
    trial = {
        "title": "Trodelvy sacituzumab govitecan TROP-2",
        "interventions_list": ["Sacituzumab govitecan"],
        "moa_24d_weights": moa24,
        "moa_extra_weights": extra,
        "learned_signed_8d": {ax: 0.0 for ax in SIGNED_AXIS_ORDER},
    }
    v14 = {
        "z_CEACAM5": 2.0,
        "z_TACSTD2": None,
        "v2_moa24_hazards": {},
    }
    _score, _base_dot, subgate_dot, drivers = ranker._bilinear_with_orthogonal_subgates(
        p,
        p,
        trial,
        None,
        "DOOR_1_DDR_REPLICATION_STRESS",
        v14_subgates=v14,
    )
    assert "ADC_Gate1_Mailbox_Measured" not in drivers
    # Trial MoA may list CEACAM5_TOP1_ADC for W_MoA projection; mailbox must not credit z_CEACAM5.
    assert subgate_dot == pytest.approx(0.0, abs=1e-6)


def test_raw_bilinear_score_is_base_dot_not_subgate_augmented(monkeypatch: pytest.MonkeyPatch) -> None:
    vec = {ax: 0.6 for ax in SIGNED_AXIS_ORDER}
    trial = {
        "nct_id": "NCT09999901",
        "title": "Olaparib PARP inhibitor ovarian epithelial carcinoma",
        "conditions": ["Ovarian Cancer"],
        "allowed_cancer_lineages": ["ovarian"],
        "countries": ["United States"],
        "geography_known": True,
        "has_new_york_site": True,
        "overall_status": "RECRUITING",
        "learned_signed_8d": vec,
        "moa_24d_weights": {"PARP_Inhibitor": 1.0},
    }
    ranker._load_compiled_trials_cached.cache_clear()
    ranker._load_ctgov_cache.cache_clear()
    monkeypatch.setattr(ranker, "_load_ctgov_cache", lambda: {})
    monkeypatch.setattr(
        ranker,
        "_load_compiled_trials_cached",
        lambda _k: {"trials": {"NCT09999901": trial}, "hrr_deficiency_gene_set": [], "hrd_score_positive_threshold": 42},
    )

    patient = _patient_8d_moderate()
    v14 = {
        "brca12_alt": True,
        "Door1A_PARP_Specific": 0.8,
        "v2_moa24_hazards": {},
    }
    res = rank_trials_609_signed8d(
        patient,
        top_k=5,
        disease="ovarian_cancer",
        v14_subgates=v14,
    )
    assert res["status"] == "ok"
    row = (res.get("active_recruiting_trials") or res.get("ranked") or [])[0]
    base_dot = float(row["base_dot"])
    subgate_dot = float(row["orthogonal_subgate_dot"])
    assert subgate_dot != 0.0
    assert float(row["raw_bilinear_score"]) == pytest.approx(round(base_dot, 4))
    assert float(row["match_score"]) == pytest.approx(round(base_dot + subgate_dot, 4), abs=1e-3)