"""PATHWAYS_8D alias vs separate frozen bilinear engine. Fixture is the JSON cohort vector."""
from __future__ import annotations

import json
import math
from pathlib import Path

from api.services.mechanism_fit_ranker import AXES_8D, PATHWAYS_7D, PATHWAYS_8D
from api.services.trials.bilinear_ml_loto import (
    SIGNED_AXES_8D,
    load_bilinear_contract,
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
    data = load_bilinear_contract(_JSON)
    cohort = next(
        c
        for c in json.loads(_JSON.read_text())["loto_patient_cohorts"]
        if c["cohort_id"] == "GSE165897_Door2_n11"
    )
    p = cohort["learned_loto_vector_8d"]
    axes = data["signed_axes_8d"]
    patient = {ax: float(p[i]) for i, ax in enumerate(axes)}
    body = score_bilinear_ml_loto(
        patient,
        {"BCLxL_Dasatinib_Senolytic": 1.0},
        contract=data,
    )
    col = data["moa_classes_15"].index("BCLxL_Dasatinib_Senolytic")
    trial = [float(row[col]) for row in data["W_MoA_matrix"]]
    norm = math.sqrt(sum(x * x for x in trial))
    raw = sum(a * b for a, b in zip(p, trial))
    assert body["moa_width"] == 15
    assert abs(body["score_raw"] - raw) < 1e-9
    assert abs(body["rank_score"] - (1.0 / (1.0 + math.exp(-raw)))) < 1e-9
