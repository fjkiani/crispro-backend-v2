"""PATHWAYS_8D alias vs separate frozen bilinear engine. Fixture is the JSON cohort vector."""
from __future__ import annotations

import json
import math
from pathlib import Path

from api.services.mechanism_fit_ranker import AXES_8D, PATHWAYS_7D, PATHWAYS_8D
from api.services.trials.bilinear_ml_loto import (
    ENGINE_ID,
    SIGNED_AXES_8D,
    score_bilinear_ml_loto,
)

_JSON = (
    Path(__file__).resolve().parents[1]
    / "services"
    / "trials"
    / "models"
    / "crispro_8d_bilinear_decoder_v1.json"
)


def test_pathways_8d_alias_keeps_rss_and_is_not_signed() -> None:
    assert AXES_8D == ("ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss")
    assert PATHWAYS_8D == list(AXES_8D)
    assert PATHWAYS_7D == list(AXES_8D[:7])
    assert PATHWAYS_8D[-1] == "rss"
    assert tuple(PATHWAYS_8D) != SIGNED_AXES_8D
    assert "rss" not in SIGNED_AXES_8D


def test_bilinear_scores_json_door2_fixture() -> None:
    data = json.loads(_JSON.read_text())
    cohort = next(c for c in data["loto_patient_cohorts"] if c["cohort_id"] == "GSE165897_Door2_n11")
    p = cohort["learned_loto_vector_8d"]
    body = score_bilinear_ml_loto(
        {"p_signed_8d": p, "moa_weights": {"BCLxL_Dasatinib_Senolytic": 1.0}}
    )
    col = data["moa_classes_15"].index("BCLxL_Dasatinib_Senolytic")
    trial = [float(row[col]) for row in data["W_MoA_matrix"]]
    norm = math.sqrt(sum(x * x for x in trial))
    expected = sum(a * b for a, b in zip(p, trial)) / norm
    assert body["engine"] == ENGINE_ID
    assert body["refit_on_query"] is False
    assert body["distinct_from_pathways_8d"] is True
    assert abs(body["score"] - expected) < 1e-9
