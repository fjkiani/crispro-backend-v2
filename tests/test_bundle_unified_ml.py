"""Unified ML stages on therapy-fit bundle (offline)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from api.ml.unified_ml_bundle_stages import build_unified_ml_bundle_stages
from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER


def test_build_unified_ml_bundle_stages_keys():
    tf = {"patient_8d_vector": {k: 0.1 for k in SIGNED_AXIS_ORDER}}
    out = build_unified_ml_bundle_stages(
        cn_segments=None,
        therapy_fit_v4=tf,
        three_compartment=None,
        include_three_compartment=False,
    )
    assert "stages" in out
    stages = out["stages"]
    assert "stage2a_bilinear_8d_moa" in stages
    assert "stage2a_trials_609_bilinear" in stages
    assert "stage2_s2_sl_loao" in stages
    s2 = stages["stage2_s2_sl_loao"]
    assert s2.get("status") == "receipt_verified"
    assert s2.get("runtime_joblib_inference") == "blocked"
    s609 = stages["stage2a_trials_609_bilinear"]
    assert s609.get("status") in ("ok", "skipped")
    if s609.get("status") == "ok":
        assert isinstance(s609.get("ranked"), list)
        assert s609.get("ranked_count", 0) > 0


def test_stage1_s3_when_cn_segments():
    segments = [
        {
            "sample_id": "S1",
            "chromosome": "1",
            "start": 1,
            "end": 1000,
            "seg_value": 0.0,
        }
    ]
    out = build_unified_ml_bundle_stages(
        cn_segments=segments,
        cn_specimen_timing="diagnosis",
    )
    s3 = out["stages"].get("stage1_s3_macintyre")
    assert s3 is not None
    assert s3.get("status") in ("ok", "error", "skipped")


def test_stage2d_when_three_compartment_included():
    tc = {"prediction_probability": 0.42, "model_version": "cart_ici_v3"}
    out = build_unified_ml_bundle_stages(
        three_compartment=tc,
        include_three_compartment=True,
    )
    s2d = out["stages"].get("stage2d_cart_ici_v3")
    assert s2d is not None
    assert s2d.get("status") == "ok"
    assert s2d.get("prediction_probability") == 0.42