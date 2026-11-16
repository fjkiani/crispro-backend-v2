"""Tests for three-compartment CAR-T/ICI arbiter (RUO)."""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import numpy as np
import pytest

from api.services.io_engine.three_compartment_cart_ici_arbiter import (
    ALL_PANEL_GENES,
    compute_three_compartment_scores,
    run_three_compartment_arbiter,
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