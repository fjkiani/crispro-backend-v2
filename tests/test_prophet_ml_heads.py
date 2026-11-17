"""Runtime guards for predict_prophet_ml_head promotion_status policy."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from api.services.resistance_prophet.constants import (
    ProphetMLHeadQuarantinedError,
    _promotion_allows_ml_probability,
    _promotion_is_quarantined,
    predict_prophet_ml_head,
    prophet_ml_head_decision,
)
from api.services.resistance_prophet.synthetic_data_quarantine import (
    SYNTHETIC_QUARANTINED_BASENAMES,
    assert_path_not_quarantined_for_ingest,
    is_quarantined_synthetic_basename,
)


def test_synthetic_quarantine_basenames():
    assert "GSE131978_ARIEL2_PARP_Dormancy_Table.csv" in SYNTHETIC_QUARANTINED_BASENAMES
    assert is_quarantined_synthetic_basename("TCGA_OV_Master_Door_Senolytic_Table.csv")
    with pytest.raises(Exception):
        assert_path_not_quarantined_for_ingest(
            Path("/tmp/TCGA_OV_Master_Door_Senolytic_Table.csv")
        )


def test_promotion_helpers():
    assert _promotion_is_quarantined("QUARANTINED_SYNTHETIC_OR_ABSENT")
    assert _promotion_allows_ml_probability("PROMOTED")
    assert _promotion_allows_ml_probability("PROMOTED_FROM_GDSC_OV")
    assert not _promotion_allows_ml_probability("RANKING_ONLY")


def test_parp_not_trained_quarantined_no_probability_no_raise():
    out = predict_prophet_ml_head("PARP", {"S3_diag": 0.1})
    assert out["ml_probability"] is None
    assert out["status"] == "NOT_TRAINED"
    assert out["mode"] == "heuristic_fallback"


def test_britroc_promoted_emits_probability():
    out = predict_prophet_ml_head("britroc_s3_diagnosis", {"S3_diag": 0.0})
    assert out["status"] == "LEARNED_PASS"
    assert out["mode"] == "learned"
    assert out["ml_probability"] is not None
    assert 0.0 <= out["ml_probability"] <= 1.0


def test_ranking_only_learned_pass_no_probability(tmp_path):
    fake_contract = {
        "sha256": "test",
        "heads": {
            "FAKE_RANKING_ONLY": {
                "status": "LEARNED_PASS",
                "promotion_status": "RANKING_ONLY",
                "inference": {"columns": ["x"], "mean": [0.0], "scale": [1.0], "coef": [1.0], "intercept": 0.0},
            }
        },
    }
    p = tmp_path / "prophet_learned_ml_weights_v1.json"
    p.write_text(json.dumps(fake_contract))
    with patch(
        "api.services.resistance_prophet.constants.prophet_ml_contract_path",
        return_value=p,
    ):
        out = predict_prophet_ml_head("FAKE_RANKING_ONLY", {"x": 1.0})
    assert out["ml_probability"] is None
    assert out["mode"] == "ranking_only"
    assert out["status"] == "LEARNED_PASS"


def test_ranking_only_cell_line_head_no_probability():
    head = "Door1_GDSC_AZD6738_PAN_SOLID_RESID"
    out = predict_prophet_ml_head(head, {"PARP1_expr": 1.0, "SLFN11_expr": 1.0})
    assert out["ml_probability"] is None
    assert out["status"] == "CELL_LINE_MEDIAN_IC50_NOT_CLINICAL"


def test_quarantined_learned_pass_raises(tmp_path):
    fake_contract = {
        "sha256": "test",
        "heads": {
            "FAKE_QUARANTINED": {
                "status": "LEARNED_PASS",
                "promotion_status": "QUARANTINED_SYNTHETIC_OR_ABSENT",
                "inference": {
                    "columns": ["x"],
                    "mean": [0.0],
                    "scale": [1.0],
                    "coef": [1.0],
                    "intercept": 0.0,
                },
            }
        },
    }
    p = tmp_path / "prophet_learned_ml_weights_v1.json"
    p.write_text(json.dumps(fake_contract))
    with patch(
        "api.services.resistance_prophet.constants.prophet_ml_contract_path",
        return_value=p,
    ):
        with pytest.raises(ProphetMLHeadQuarantinedError):
            predict_prophet_ml_head("FAKE_QUARANTINED", {"x": 1.0})


def test_head_decision_ranking_only_no_probability():
    head = "Door1_GDSC_AZD6738_PAN_SOLID_RESID"
    d = prophet_ml_head_decision(head)
    assert d.get("ml_probability") is None
    assert d["mode"] in ("ranking_only", "heuristic_fallback_only", "fail_closed", "not_promoted_for_probability")