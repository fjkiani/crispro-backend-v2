"""Frozen signed bilinear 8D trial scorer (engine=bilinear_ml_loto).

Separate coordinate system from PATHWAYS_8D / AXES_8D
(ddr, mapk, pi3k, vegf, her2, io, efflux, rss).

Signed axes are d1_ddr_rs … d8_angio_metabolic_safety, p in [-1, +1]^8.
Trial vector is t = W_MoA @ m, W loaded from crispro_8d_bilinear_decoder_v1.json.
Query scoring does not refit W and does not read PATHWAYS_8D.

Research Use Only.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping

ENGINE_ID = "bilinear_ml_loto"
COORDINATE_SYSTEM = "signed_bilinear_8d"

SIGNED_AXES_8D: tuple[str, ...] = (
    "d1_ddr_rs",
    "d2_hibernation_sen",
    "d3_rtk_egfr_addiction",
    "d4_ras_raf_oncogenic",
    "d5_io_effector",
    "d6_stroma_myeloid_barrier",
    "d7_surface_adc_payload",
    "d8_angio_metabolic_safety",
)

MOA_CLASSES_15: tuple[str, ...] = (
    "FOLFOX_Oxaliplatin",
    "FOLFIRI_Irinotecan_TOP1",
    "Anti_VEGF_Bev",
    "Anti_EGFR",
    "Anti_PD1_PDL1",
    "Anti_CTLA4",
    "Vaccine_STC1010",
    "Pan_RAS_Daraxonrasib",
    "BRAF_Encorafenib",
    "MEK_Cobimetinib",
    "ATR_WEE1_Inhibitor",
    "PARP_Inhibitor",
    "BCLxL_Dasatinib_Senolytic",
    "CEACAM5_TOP1_ADC",
    "BACE1_GBM_Targeted",
)


class BilinearDecoderInputError(Exception):
    def __init__(self, message: str, *, code: str, missing: list[str] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.missing = list(missing or [])


def contract_path() -> Path:
    return Path(__file__).resolve().parent / "models" / "crispro_8d_bilinear_decoder_v1.json"


def load_bilinear_contract(path: Path | None = None) -> dict[str, Any]:
    contract_file = path or contract_path()
    if not contract_file.is_file():
        raise BilinearDecoderInputError(
            f"bilinear contract missing at {contract_file}",
            code="contract_missing",
            missing=["crispro_8d_bilinear_decoder_v1.json"],
        )
    data = json.loads(contract_file.read_text())
    if data.get("signed_axes_8d") != list(SIGNED_AXES_8D) or data.get("moa_classes_15") != list(MOA_CLASSES_15):
        raise BilinearDecoderInputError(
            "contract axes or MoA columns do not match the frozen module constants",
            code="contract_shape_mismatch",
        )
    matrix = data.get("W_MoA_matrix")
    if (
        not isinstance(matrix, list)
        or len(matrix) != 8
        or any(not isinstance(row, list) or len(row) != 15 for row in matrix)
    ):
        raise BilinearDecoderInputError(
            "W_MoA_matrix is not 8x15",
            code="contract_shape_mismatch",
        )
    return data


def _moa_vec(weights: Mapping[str, float]) -> list[float]:
    vec = [0.0] * len(MOA_CLASSES_15)
    index = {name: i for i, name in enumerate(MOA_CLASSES_15)}
    for key, value in weights.items():
        vec[index[str(key)]] = float(value)
    return vec


def _matmul_w_m(matrix: list[list[float]], moa: list[float]) -> list[float]:
    return [sum(float(row[j]) * moa[j] for j in range(15)) for row in matrix]


def score_bilinear_ml_loto(
    payload: Mapping[str, Any],
    *,
    contract_path_override: Path | None = None,
) -> dict[str, Any]:
    """Score frozen W_MoA. Does not refit. Does not accept PATHWAYS_8D patient_vector."""
    if payload.get("p_signed_8d") is None:
        raise BilinearDecoderInputError(
            "bilinear_ml_loto requires p_signed_8d. PATHWAYS_8D is a different coordinate system.",
            code="missing_features",
            missing=["p_signed_8d"],
        )
    raw_p = payload["p_signed_8d"]
    if not isinstance(raw_p, (list, tuple)) or len(raw_p) != 8:
        raise BilinearDecoderInputError(
            "p_signed_8d must be a length-8 list",
            code="shape_mismatch",
            missing=["p_signed_8d"],
        )
    try:
        p = [float(x) for x in raw_p]
    except (TypeError, ValueError) as exc:
        raise BilinearDecoderInputError(
            "p_signed_8d contains non-numeric values",
            code="shape_mismatch",
        ) from exc
    if any(not math.isfinite(x) for x in p) or any(abs(x) > 1.0 + 1e-6 for x in p):
        raise BilinearDecoderInputError(
            "p_signed_8d values must be finite and in [-1, 1]",
            code="shape_mismatch",
        )

    moa = payload.get("moa_weights")
    if not isinstance(moa, Mapping) or len(moa) == 0:
        raise BilinearDecoderInputError(
            "bilinear_ml_loto requires moa_weights over the 15 Drug MoA columns",
            code="missing_features",
            missing=["moa_weights"],
        )
    unknown = [str(k) for k in moa.keys() if k not in MOA_CLASSES_15]
    if unknown:
        raise BilinearDecoderInputError(
            f"unknown moa columns: {unknown}",
            code="shape_mismatch",
        )
    try:
        weights = {str(k): float(v) for k, v in moa.items()}
    except (TypeError, ValueError) as exc:
        raise BilinearDecoderInputError(
            "moa_weights values must be numeric",
            code="shape_mismatch",
        ) from exc
    if not any(abs(v) > 0.0 for v in weights.values()):
        raise BilinearDecoderInputError(
            "moa_weights are all zero",
            code="shape_mismatch",
        )

    contract = load_bilinear_contract(contract_path_override)
    trial = _matmul_w_m(contract["W_MoA_matrix"], _moa_vec(weights))
    norm_t = math.sqrt(sum(x * x for x in trial))
    if norm_t <= 1e-12:
        raise BilinearDecoderInputError(
            "frozen W_MoA @ moa_weights has zero norm",
            code="shape_mismatch",
        )
    score = sum(a * b for a, b in zip(p, trial)) / norm_t
    return {
        "engine": ENGINE_ID,
        "model_id": contract.get("model_id"),
        "coordinate_system": COORDINATE_SYSTEM,
        "signed_axes_8d": list(contract["signed_axes_8d"]),
        "distinct_from_pathways_8d": True,
        "refit_on_query": False,
        "weights_source": "crispro_8d_bilinear_decoder_v1.json",
        "ruo": True,
        "contract_status": contract.get("contract_status"),
        "score": score,
        "trial_vector_raw": trial,
        "l2_norm_trial": norm_t,
        "p_signed_8d": p,
        "moa_weights": weights,
    }
