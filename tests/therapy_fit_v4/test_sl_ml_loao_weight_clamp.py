"""Fail-closed guard: `sl_ml_loao_composite_weight` must clamp to 0.0 without portable provenance."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from api.services.therapy_fit_v4 import score_therapy_fit_v4, v14_artifact_loaders
from api.services.therapy_fit_v4 import v14_door1_scorer
from tests.therapy_fit_v4.conftest import make_synth_hgsoc_pretx_req

_PORTABLE_PATH = (
    Path(v14_door1_scorer.__file__).resolve().parents[2]
    / "resources"
    / "models"
    / "crispro_sl_ml_v2_portable.json"
)


def _catalog_with_loao_weight(weight: float):
    base = copy.deepcopy(v14_artifact_loaders._load_clinical_gate_catalog())
    head = dict(base.get("door1_head_combiner") or {})
    head["sl_ml_loao_composite_weight"] = weight
    head["sl_ml_loao_role"] = "composite_contributor"
    base["door1_head_combiner"] = head
    return base


def test_real_portable_artifact_lacks_provenance_and_n_positive() -> None:
    """Anchor the premise: the on-disk artifact has neither `provenance` nor `n_positive`."""
    assert _PORTABLE_PATH.is_file(), f"missing artifact: {_PORTABLE_PATH}"
    payload = json.loads(_PORTABLE_PATH.read_text(encoding="utf-8"))
    assert "provenance" not in payload
    assert payload.get("n_positive") is None


def test_loao_weight_clamped_to_zero_and_rank_order_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = make_synth_hgsoc_pretx_req()
    baseline = score_therapy_fit_v4(req)
    baseline_order = [d.drug_name for d in baseline.ranked_drugs]
    baseline_scores = [d.composite_score for d in baseline.ranked_drugs]

    monkeypatch.setattr(
        v14_door1_scorer,
        "_load_clinical_gate_catalog",
        lambda: _catalog_with_loao_weight(0.5),
    )
    clamped = score_therapy_fit_v4(make_synth_hgsoc_pretx_req())

    receipts = [
        d.statistical_receipts or {}
        for d in clamped.ranked_drugs
        if (d.statistical_receipts or {}).get("sl_ml_weight_clamped_reason") is not None
    ]
    assert receipts, "expected at least one Door-1 receipt carrying the clamp reason"
    for r in receipts:
        assert r["sl_ml_loao_composite_weight"] == 0.0
        assert r["sl_ml_weight_clamped_reason"] == "PORTABLE_ARTIFACT_MISSING_PROVENANCE"

    assert [d.drug_name for d in clamped.ranked_drugs] == baseline_order
    assert [d.composite_score for d in clamped.ranked_drugs] == baseline_scores
