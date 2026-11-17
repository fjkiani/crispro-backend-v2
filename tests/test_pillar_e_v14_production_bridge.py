"""Pillar E v14 production bridge — SHA locks, predict surfaces, fail-closed (RUO)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.ayesha_therapy_fit import router as ayesha_router, v1_therapy_fit_router
from api.services.therapy_fit_v4 import (
    EXPECTED_PILLAR_E_V14_MODEL_SHA256,
    EXPECTED_PILLAR_E_V14_STANDALONE_SHA256,
    EXPECTED_V14_TRANSFORMS_SHA256,
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.pillar_e_v14_integration import (
    build_molecular_inputs_v14,
    build_pillar_e_v14_receipt,
    molecular_from_expression_centers,
    verify_pillar_e_v14_artifact_locks,
)
from api.services.therapy_fit_v4.resources import ovarian_two_door_standalone_v9 as v9


def test_pillar_e_v14_sha_parity() -> None:
    locks = verify_pillar_e_v14_artifact_locks()
    assert locks["pillar_e_v14_model.json"] == EXPECTED_PILLAR_E_V14_MODEL_SHA256
    assert locks["pillar_e_v14_orthogonal_standalone.py"] == EXPECTED_PILLAR_E_V14_STANDALONE_SHA256
    assert locks["v14_transforms_and_top4_heads.json"] == EXPECTED_V14_TRANSFORMS_SHA256


def _ledger_row(cell: str) -> dict:
    for row in v9.OVARIAN_RNA_METH_LEDGER:
        if row["cell"] == cell:
            return row
    raise KeyError(cell)


def test_rmg_i_2a_explain_heads() -> None:
    row = _ledger_row("RMG-I")
    t2 = Tier2TranscriptomicInput(
        timepoint="post_nact",
        post_H_clean=row["H"],
        post_S_sen=row["S"],
        pillar_e_molecular=molecular_from_expression_centers(),
    )
    pe = build_pillar_e_v14_receipt("hgsoc", t2, row["H"], row["S"])
    assert pe.enabled
    head_ids = {h.head_id for h in pe.heads}
    assert "v14_sparse_all28_logistic_q75" in head_ids
    assert "v14_unified_all28_logistic_positive" in head_ids
    assert "v14_unified_core8_logistic_positive" in head_ids
    exp = next(h for h in pe.heads if h.head_id == "v14_unified_all28_logistic_positive")
    assert exp.explain is True
    assert len(exp.predictions) >= 1


def test_snu_840_2b_scoring_head() -> None:
    row = _ledger_row("SNU-840")
    t2 = Tier2TranscriptomicInput(
        timepoint="post_nact",
        post_H_clean=row["H"],
        post_S_sen=row["S"],
        pillar_e_molecular=molecular_from_expression_centers(),
    )
    pe = build_pillar_e_v14_receipt("ovarian_cancer", t2, row["H"], row["S"])
    assert pe.enabled
    score = next(h for h in pe.heads if h.head_id == "v14_sparse_all28_logistic_q75")
    assert len(score.predictions) >= 1


def test_ak_door1_bundle_has_pillar_e_v14_receipts() -> None:
    req = TherapyFitV4Request(
        patient_id="AK",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(
            mbd4_lof=True,
            tp53_mut=True,
            brca_wt=True,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            post_H_clean=-0.5,
            post_S_sen=-0.3,
        ),
    )
    resp = score_therapy_fit_v4(req)
    pe = resp.pillar_e_v14
    assert pe is not None
    assert pe.door1_panel_summary.get("n_q_lt_0_05", 0) >= 1
    assert pe.biomni_selective_claim_refuted.get("per_unique_drug_BH_q05") == 0


def test_adc_surface_efo21_vs_oaw42() -> None:
    for cell in ("EFO-21", "OAW42"):
        row = _ledger_row(cell)
        t2 = Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=row["H"],
            post_S_sen=row["S"],
            pillar_e_molecular=molecular_from_expression_centers(),
            ceacam5_expr=0.5,
            top1_slfn11_score=0.3,
        )
        pe = build_pillar_e_v14_receipt("hgsoc", t2, row["H"], row["S"])
        assert pe.enabled
        scored = next(h for h in pe.heads if h.head_id == "v14_sparse_all28_logistic_q75")
        with_adc = [p for p in scored.predictions if p.adc_surface_payload_recommendations]
        assert with_adc, f"{cell} expected ADC surface hooks"


def test_strict_missing_genes_value_error() -> None:
    t2 = Tier2TranscriptomicInput(post_H_clean=1.0, post_S_sen=1.0, pillar_e_molecular={"VDR": 1.0})
    with pytest.raises(ValueError, match="missing or non-finite"):
        build_molecular_inputs_v14(t2, 1.0, 1.0, strict=True)


def test_api_422_on_incomplete_molecular_strict_bundle() -> None:
    app = FastAPI()
    app.include_router(ayesha_router)
    app.include_router(v1_therapy_fit_router)
    client = TestClient(app)
    payload = {
        "therapy_fit_v4_request": {
            "patient_id": "strict-fail",
            "cancer_type": "hgsoc",
            "tier2_rna": {
                "post_H_clean": 2.0,
                "post_S_sen": 3.0,
                "pillar_e_molecular": {"VDR": 1.0},
            },
        },
    }
    r = client.post("/api/ayesha/therapy-fit/bundle?level=l1", json=payload)
    assert r.status_code == 422


def test_blacklist_warnings_on_scored_drugs() -> None:
    row = _ledger_row("RMG-I")
    t2 = Tier2TranscriptomicInput(
        post_H_clean=row["H"],
        post_S_sen=row["S"],
        pillar_e_molecular=molecular_from_expression_centers(),
    )
    pe = build_pillar_e_v14_receipt("hgsoc", t2, row["H"], row["S"])
    all_drugs = {p.drug.lower() for h in pe.heads for p in h.predictions}
    if "vismodegib" in all_drugs or "venetoclax" in all_drugs:
        warnings = [w for h in pe.heads for p in h.predictions for w in p.warnings]
        assert any("vismodegib_mycaf_collapse_hazard" in w or "venetoclax_bcl2_decoy" in w for w in warnings)