"""Contract-faithful immunotherapy arbiter tests (ported moat expectations, no elo_bridge)."""

from __future__ import annotations

import math

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.immunotherapy_arbiter import cart_router, immunotherapy_router
from api.services.immunotherapy.cart_ici_v3 import load_cart_contract, load_v3_contract


@pytest.fixture(name="client")
def _client() -> TestClient:
    app = FastAPI()
    app.include_router(immunotherapy_router)
    app.include_router(cart_router)
    return TestClient(app)


def test_contract_loaded() -> None:
    from api.services.immunotherapy.cart_ici_v3 import load_arbiter_v3_contract

    arb = load_arbiter_v3_contract()
    assert arb["contract_version"] == "zeta_immunotherapy_contract_v3"
    assert arb["contract_status"] == "evidence_bound_exploratory_prioritization"


def test_bag_ac01_golden(client: TestClient) -> None:
    resp = client.post(
        "/api/immunotherapy/arbiter/score",
        json={
            "specimen": "cart_infusion_bag",
            "bag_gate": "literal_CD8",
            "n_CD8": 1520,
            "M_ratio": 1.14149467448654,
            "M_expr": 1.087685923313923,
            "f_cyto_marker": 0.78421052631579,
            "n_memory": 1375,
            "n_cyto": 1192,
            "n_exhausted": 623,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert math.isclose(body["Bag_Index_1"], 0.5516124652233043, rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(body["Bag_Index_3"], -0.4004107904839966, rel_tol=0.0, abs_tol=1e-12)
    assert body["risk_flag"] is None


def test_bag_ac18_burnout_flags(client: TestClient) -> None:
    v3 = load_v3_contract()
    ac18_row = next(
        r for r in v3["v12"]["patient_inputs"]["bag"]
        if r["patient_id"] == "ac18" and r["gate"] == "literal_CD8"
    )
    resp = client.post(
        "/api/cart/arbiter/score",
        json={
            "specimen": "cart_infusion_bag",
            "bag_gate": "literal_CD8",
            "n_CD8": ac18_row["n_CD8"],
            "M_ratio": ac18_row["M_ratio"],
            "M_expr": ac18_row["M_expr"],
            "f_cyto_marker": ac18_row["f_cyto_marker"],
            "n_memory": ac18_row["n_memory"],
            "n_cyto": ac18_row["n_cyto"],
            "n_exhausted": ac18_row["n_exhausted"],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["risk_flag"] == "EX_VIVO_CYTOTOXIC_DIFFERENTIATION_RISK"
    assert body["flag"] == "EX_VIVO_PREMATURE_BURNOUT"


def test_blood_p26_ridge_probability(client: TestClient) -> None:
    cart = load_cart_contract()
    p26_feats = next(x["features"] for x in cart["inference_examples"] if x["patient_id"] == "P26")
    resp = client.post(
        "/api/immunotherapy/arbiter/score",
        json={"specimen": "cart_in_vivo_blood", **p26_feats},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ruo"] is True
    assert math.isclose(body["probability"], 0.6420115698079313, rel_tol=0.0, abs_tol=1e-12)


def test_ici_pd1_35_gide(client: TestClient) -> None:
    v3 = load_v3_contract()
    mel_rows = v3["v12"]["patient_inputs"]["melanoma"]
    genes = ["TCF7", "ZNF683", "GNLY", "CD8A", "CD8B", "CD4", "IL7R", "FOXP3", "IL2RA"]
    row = next(r for r in mel_rows if r["patient_id"] == "PD1_35" and r["timepoint"] == "pretreatment")
    resp = client.post(
        "/api/immunotherapy/arbiter/score",
        json={
            "specimen": "ici_tumor_biopsy",
            "mode": "bulk",
            "context": "Gide_PRJEB23709|pretreatment",
            "expression": {g: row[f"expr_{g}"] for g in genes},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert math.isclose(body["E_effector"], 1.187228927951933, rel_tol=0.0, abs_tol=1e-9)
