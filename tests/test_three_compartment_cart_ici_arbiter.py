"""Tests for three-compartment CAR-T/ICI arbiter (RUO)."""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import numpy as np
import pytest

from api.services.io_engine.three_compartment_cart_ici_arbiter import (
    ALL_PANEL_GENES,
    compute_three_compartment_scores,
    evaluate_solid_tumor_microenvironment_gates,
    evaluate_week4_blood_gates,
    get_metric_locks,
    load_gse168204_receipt_summary,
    run_three_compartment_arbiter,
    run_unified_three_compartment_arbiter,
    score_compartment_c1,
    score_compartment_c2,
    score_compartment_c3,
)


def _synthetic_panel(n: int, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    patients = {}
    for i in range(n):
        expr = {g: float(rng.lognormal(0, 1)) for g in ALL_PANEL_GENES}
        patients[f"P{i}"] = expr
    return patients


def test_empty_input():
    out = compute_three_compartment_scores({})
    assert out["ruo"] is True
    assert out["patients"] == []


def test_scores_present_for_all_panel_genes():
    patients = _synthetic_panel(6)
    out = compute_three_compartment_scores(patients)
    assert out["n_patients"] == 6
    assert len(out["patients"]) == 6
    for row in out["patients"]:
        for key in (
            "E_effector",
            "S_triad",
            "naive_bulk_TCF7_minus_TOX",
            "E_effector_myeloid_gated",
            "z_SLC2A3_GLUT3",
        ):
            assert key in row["scores"]
            assert row["scores"][key] is not None


def test_e_effector_formula_matches_manual_z():
    """Two-patient cohort: verify 0.5*(z683+zGNLY)."""
    patients = {
        "A": {"ZNF683": 10.0, "GNLY": 2.0, **{g: 1.0 for g in ALL_PANEL_GENES if g not in ("ZNF683", "GNLY")}},
        "B": {"ZNF683": 4.0, "GNLY": 8.0, **{g: 1.0 for g in ALL_PANEL_GENES if g not in ("ZNF683", "GNLY")}},
    }
    out = compute_three_compartment_scores(patients)
    z683_a = (10 - 7) / 3  # mean 7, sd 3
    z683_b = (4 - 7) / 3
    zgnly_a = (2 - 5) / 3
    zgnly_b = (8 - 5) / 3
    expected_a = 0.5 * (z683_a + zgnly_a)
    expected_b = 0.5 * (z683_b + zgnly_b)
    scores = {p["patient_id"]: p["scores"]["E_effector"] for p in out["patients"]}
    assert scores["A"] == pytest.approx(expected_a, rel=1e-5)
    assert scores["B"] == pytest.approx(expected_b, rel=1e-5)


def test_cohort_metrics_with_labels():
    patients = _synthetic_panel(12, seed=7)
    labels = {pid: (1 if i < 6 else 0) for i, pid in enumerate(patients)}
    out = run_three_compartment_arbiter(patients, response_labels=labels)
    assert out["cohort_metrics"] is not None
    naive = out["cohort_metrics"]["naive_bulk_TCF7_minus_TOX"]
    assert naive["n"] == 12
    assert naive["auroc"] is not None
    assert 0.0 <= naive["auroc"] <= 1.0


def test_insufficient_n_for_auroc():
    patients = _synthetic_panel(3)
    labels = {"P0": 1, "P1": 0, "P2": 1}
    out = run_three_compartment_arbiter(patients, response_labels=labels)
    naive = out["cohort_metrics"]["naive_bulk_TCF7_minus_TOX"]
    assert naive["auroc"] is None
    assert naive.get("reason") == "insufficient_n_or_single_class"


def test_router_three_compartment_endpoint():
    from fastapi.testclient import TestClient
    from main_minimal import app

    client = TestClient(app)
    patients = _synthetic_panel(5)
    r = client.post(
        "/api/io/three-compartment-cart-ici",
        json={"expression_by_patient": patients},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["n_patients"] == 5
    assert data["method"] == "three_compartment_cart_ici_v1"


def test_metric_locks_c1_c2_auroc():
    locks = get_metric_locks()
    assert locks["c1_cart_infusion_bag"]["Bag_Index_3_primary_CR_auroc"] == pytest.approx(0.880952380952381)
    assert locks["c1_cart_infusion_bag"]["Bag_Index_3_primary_CR_q"] == pytest.approx(0.008307831178192)
    assert locks["c2_cart_in_vivo_blood"]["pooled_oof_auroc"] == pytest.approx(0.782051282051282)
    prose = locks["c2_cart_in_vivo_blood"]["coefficients_prose_reference"]
    assert prose["intercept"] == pytest.approx(-0.223724)
    assert prose["load_ZNF683"] == pytest.approx(0.409429)


def test_week4_blood_gates_p8_p6():
    g = evaluate_week4_blood_gates(
        {"tgfb1_cxcr4_fakeout_fraction": 0.6, "top1_clone_pct": 3.0}
    )
    assert g["gate1_tgfb1_cxcr4_fakeout_fail"] is True
    assert g["gate2_polyclonal_top1_lt_5pct"] is True


def test_score_compartment_c1_warnings():
    out = score_compartment_c1(
        {
            "bag_gate": "literal_CD8",
            "n_CD8": 100,
            "M_ratio": 0.2,
            "M_expr": 0.1,
            "f_cyto_marker": 0.55,
            "n_memory": 50,
            "n_cyto": 10,
            "n_exhausted": 5,
        }
    )
    assert "Bag_Index_3" in out["result"]
    assert any("AACR_TGFb" in w for w in out["warnings"])


def test_score_compartment_c2_cyto_absent_gate():
    c2 = {
        "log_baseline_spd": 2.0,
        "prior_regimens": 1,
        "prior_autologous_transplant": 0,
        "load_ZNF683": 0.0,
        "load_GNLY": 0.0,
        "cyto_absent": 1,
    }
    out = score_compartment_c2(c2, week4_case={"top1_clone_pct": 10.0})
    assert "ridge_logit_probability" in out["result"] or "probability" in out["result"]


def test_score_compartment_c3_biopsy_riaz_context():
    means = {
        "TCF7": 3.26,
        "ZNF683": 1.29,
        "GNLY": 3.58,
        "CD8A": 4.36,
        "CD8B": 3.11,
        "CD4": 6.42,
        "IL7R": 3.82,
        "FOXP3": 1.85,
        "IL2RA": 3.43,
    }
    out = score_compartment_c3(
        biopsy_payload={"mode": "bulk", "context": "Riaz_GSE91061|on_treatment", "expression": means}
    )
    assert out["ici_contract"]["E_effector"] is not None
    assert out["ici_contract"]["S_triad"] is not None


def test_solid_tumor_apcaf_treg_sink():
    expr = {g: 5.0 for g in ALL_PANEL_GENES}
    expr["CD80"] = 0.0
    expr["CD86"] = 0.0
    g = evaluate_solid_tumor_microenvironment_gates(expr)
    assert g["apcaf_treg_sink"] is True


def test_unified_arbiter_three_compartments():
    uni = run_unified_three_compartment_arbiter(
        c1_payload={
            "bag_gate": "literal_CD8",
            "n_CD8": 50,
            "M_ratio": 0.3,
            "M_expr": 0.2,
            "f_cyto_marker": 0.1,
            "n_memory": 20,
            "n_cyto": 5,
            "n_exhausted": 2,
        },
        c2_payload={
            "log_baseline_spd": 3.0,
            "prior_regimens": 0,
            "prior_autologous_transplant": 1,
            "load_ZNF683": 0.5,
            "load_GNLY": 0.4,
            "cyto_absent": 0,
        },
        c3_bulk_expression_by_patient=_synthetic_panel(4),
    )
    assert set(uni["compartments"].keys()) == {"C1", "C2", "C3"}


def test_load_gse168204_receipt_summary_optional():
    summary = load_gse168204_receipt_summary()
    if summary is not None:
        assert "scores" in summary or "n_patients_mapped" in summary


def test_router_unified_score_endpoint():
    from fastapi.testclient import TestClient
    from main_minimal import app

    client = TestClient(app)
    r = client.post(
        "/api/io/three-compartment/score",
        json={
            "expression_by_patient": _synthetic_panel(3),
            "unified": False,
        },
    )
    assert r.status_code == 200, r.text