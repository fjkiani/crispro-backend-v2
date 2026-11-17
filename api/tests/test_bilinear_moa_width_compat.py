"""Bilinear 8×15 (v1) vs 8×24 (v2) contract width plumbing — no LOTO re-derivation."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.ml.crispro_unified_ml import get_unified_ml_engine
from api.services.trials.bilinear_ml_loto import (
    load_bilinear_contract,
    load_bilinear_contract_prefer_v2,
    resolve_moa_class_list,
    resolve_moa_width,
    resolve_w_moa_matrix,
    score_bilinear_ml_loto,
)

_V1 = (
    Path(__file__).resolve().parents[1]
    / "services"
    / "trials"
    / "models"
    / "crispro_8d_bilinear_decoder_v1.json"
)
_V2 = _V1.with_name("crispro_8d_bilinear_decoder_v2.json")


def test_load_v1_contract_width_15() -> None:
    data = load_bilinear_contract(_V1)
    assert resolve_moa_width(data) == 15
    assert resolve_w_moa_matrix(data).shape == (8, 15)
    assert len(resolve_moa_class_list(data)) == 15


def test_prefer_v2_falls_back_to_v1_when_absent() -> None:
    if _V2.is_file():
        pytest.skip("v2 present; use test_load_v2_contract_when_present")
    data = load_bilinear_contract_prefer_v2()
    assert resolve_moa_width(data) == 15
    assert resolve_w_moa_matrix(data).shape == (8, 15)


def test_unified_ml_v1_scores_15d() -> None:
    engine = get_unified_ml_engine()
    patient = [0.1] * 8
    out = engine.predict_trial_moa_scores(patient)
    assert out["moa_width"] == 15
    assert len(out["scores_15d"]) == 15
    assert len(out["scores_moa"]) == 15


@pytest.mark.skipif(
    not _V2.is_file(),
    reason="v2 decoder not vendored yet (sibling expand agent)",
)
def test_load_v2_contract_when_present() -> None:
    data = load_bilinear_contract(_V2)
    assert resolve_moa_width(data) == 24
    assert resolve_w_moa_matrix(data).shape == (8, 24)


def test_score_bilinear_inline_8x24_synthetic() -> None:
    classes_24 = [f"M{i}" for i in range(24)]
    w = [[0.01 * (i + j) for j in range(24)] for i in range(8)]
    axes = [f"a{i}" for i in range(8)]
    contract = {
        "signed_axes_8d": axes,
        "moa_classes_24": classes_24,
        "moa_width": 24,
        "W_MoA_matrix": w,
        "_resolved_moa_classes": classes_24,
        "_resolved_moa_width": 24,
    }
    patient = {ax: 1.0 for ax in axes}
    body = score_bilinear_ml_loto(
        patient,
        {"M0": 1.0, "M20": 0.5},
        contract=contract,
    )
    assert body["moa_width"] == 24
    assert "v2" in body["scoring_provenance"]["model_version"]
    assert isinstance(body["score_raw"], float)