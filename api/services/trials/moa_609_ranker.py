"""Rank MacDonald 609-trial registry by signed 8D cosine vs patient vector (RUO)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

_COMPILED_609 = (
    Path(__file__).resolve().parents[2] / "resources" / "compiled_609_trials_bilinear_8d_v2.json"
)

# Axis order must match therapy_fit_v4 `build_patient_8d_vector` / bilinear decoder.
SIGNED_AXIS_ORDER = [
    "d1_ddr_rs",
    "d2_hibernation_sen",
    "d3_rtk_egfr_addiction",
    "d4_ras_raf_oncogenic",
    "d5_io_effector",
    "d6_stroma_myeloid_barrier",
    "d7_surface_adc_payload",
    "d8_angio_metabolic_safety",
]


def _trial_vector(trial: Dict[str, Any]) -> Optional[np.ndarray]:
    signed = trial.get("learned_signed_8d")
    if not isinstance(signed, dict):
        return None
    vec = []
    for k in SIGNED_AXIS_ORDER:
        if k not in signed:
            return None
        vec.append(float(signed[k]))
    arr = np.asarray(vec, dtype=float)
    if not np.all(np.isfinite(arr)):
        return None
    return arr


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        raise ValueError("vector dimension mismatch")
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-12 or nb < 1e-12:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _trials_from_compiled(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        trials = data.get("trials")
        if isinstance(trials, list):
            return trials
        if isinstance(trials, dict):
            return list(trials.values())
    return []


@lru_cache(maxsize=1)
def _load_trials() -> List[Dict[str, Any]]:
    if not _COMPILED_609.is_file():
        return []
    with open(_COMPILED_609, encoding="utf-8") as fh:
        data = json.load(fh)
    return _trials_from_compiled(data)


def patient_dict_to_signed_list(patient_8d: Dict[str, Any]) -> List[float]:
    return [float(patient_8d.get(k, 0.0)) for k in SIGNED_AXIS_ORDER]


def rank_trials_609_signed8d(
    patient_8d: Dict[str, Any],
    *,
    top_k: int = 10,
) -> Dict[str, Any]:
    """Return top-k NCT trials ranked by cosine alignment on learned_signed_8d."""
    trials = _load_trials()
    if not trials:
        return {
            "status": "error",
            "reason": "compiled_609_trials_bilinear_8d_v2.json missing or empty",
            "trial_count": 0,
            "ranked": [],
            "artifact": str(_COMPILED_609.name),
            "ruo": True,
        }
    p_vec = np.asarray(patient_dict_to_signed_list(patient_8d), dtype=float)
    ranked: List[Dict[str, Any]] = []
    skipped = 0
    for tr in trials:
        t_vec = _trial_vector(tr)
        if t_vec is None:
            skipped += 1
            continue
        score = _cosine(p_vec, t_vec)
        ranked.append(
            {
                "nct_id": tr.get("nct_id") or tr.get("nctId"),
                "title": tr.get("title") or tr.get("brief_title"),
                "mechanism_fit_score": round(score, 4),
                "learned_signed_8d": tr.get("learned_signed_8d"),
                "source": tr.get("source") or "compiled_609_bilinear_v2",
            }
        )
    ranked.sort(key=lambda r: -r["mechanism_fit_score"])
    return {
        "status": "ok",
        "trial_count": len(trials),
        "ranked_count": len(ranked),
        "skipped_missing_vector": skipped,
        "patient_8d_axes": SIGNED_AXIS_ORDER,
        "ranked": ranked[: max(1, int(top_k))],
        "artifact": str(_COMPILED_609.name),
        "ruo": True,
    }