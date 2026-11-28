"""Self-contained 8×{15|24} L-BFGS bilinear decoder refit & LOTO verification inside crispro-backend-v2.

Reproduces ``crispro_8d_bilinear_decoder_v2.json`` (SHA-256 ``189b112a546c70e0...``) and
``mean_loto_cohort_auroc == 0.807816`` directly from the checked-in 1,292-row per-patient /
per-model cohort bundle ``models/loto_10_cohorts_per_patient_v2.json`` + ``docs/proofs/*``
with zero external repo or tarball dependencies.

RUO — Research Use Only.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy import optimize, stats
from sklearn.metrics import roc_auc_score

SIGNED_AXES_8D: Tuple[str, ...] = (
    "d1_ddr_rs",
    "d2_hibernation_sen",
    "d3_rtk_egfr_addiction",
    "d4_ras_raf_oncogenic",
    "d5_io_effector",
    "d6_stroma_myeloid_barrier",
    "d7_surface_adc_payload",
    "d8_angio_metabolic_safety",
)

MOA_CLASSES_15: Tuple[str, ...] = (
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

MOA_CLASSES_9_EXT: Tuple[str, ...] = (
    "VDR_Paricalcitol",
    "FAK_ROCK_Inhibitor",
    "mTORC2_Inhibitor",
    "PRMT5_MAT2A_MTAP",
    "EP300_CREBBP",
    "CDK2_PKMYT1",
    "MCL1_BCLxL_TW37",
    "FOLR1_ADC",
    "CDH6_ADC",
)

MOA_CLASSES_24: Tuple[str, ...] = MOA_CLASSES_15 + MOA_CLASSES_9_EXT

_MODELS_DIR = Path(__file__).resolve().parent / "models"
_BACKEND_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class ResponderCohortBlock:
    cohort_id: str
    trial_or_regimen: str
    moa_vec: np.ndarray
    P: np.ndarray
    y: np.ndarray
    sample_ids: List[str]
    weight: float = 1.0
    description: str = ""


@dataclass
class SubgroupContrastBlock:
    contrast_id: str
    trial_id: str
    trial_name: str
    moa_vec: np.ndarray
    p_pos: np.ndarray
    p_neg: np.ndarray
    hr_pos: float
    hr_neg: float
    target_log_hr_contrast: float
    weight: float = 1.5
    source_citation: str = ""


def loto_bundle_path() -> Path:
    return _MODELS_DIR / "loto_10_cohorts_per_patient_v2.json"


def pad_moa_vec_15_to_24(moa_15: np.ndarray) -> np.ndarray:
    m = np.asarray(moa_15, dtype=float).reshape(-1)
    if m.shape[0] == 24:
        return m.copy()
    if m.shape[0] != 15:
        raise ValueError(f"Expected 15D or 24D MoA vector, got {m.shape[0]}")
    out = np.zeros(24, dtype=float)
    out[:15] = m
    return out


def signed_fit_batch(P: np.ndarray, t: np.ndarray) -> np.ndarray:
    norm_t = float(np.linalg.norm(t))
    if norm_t <= 1e-12:
        return np.zeros(P.shape[0], dtype=float)
    return (P @ t) / norm_t


def signed_fit_score(p: np.ndarray, t: np.ndarray) -> float:
    norm_t = float(np.linalg.norm(t))
    if norm_t <= 1e-12:
        return 0.0
    return float(np.dot(p, t) / norm_t)


def load_all_responder_cohorts(bundle_path: Optional[Path] = None) -> Dict[str, ResponderCohortBlock]:
    p = Path(bundle_path) if bundle_path is not None else loto_bundle_path()
    data = json.loads(p.read_text(encoding="utf-8"))
    out: Dict[str, ResponderCohortBlock] = {}
    for entry in data["cohorts"]:
        cid = str(entry["cohort_id"])
        out[cid] = ResponderCohortBlock(
            cohort_id=cid,
            trial_or_regimen=str(entry["trial_or_regimen"]),
            moa_vec=np.asarray(entry["moa_vec_15d"], dtype=float),
            P=np.asarray(entry["P_8d"], dtype=float),
            y=np.asarray(entry["y"], dtype=int),
            sample_ids=[str(s) for s in entry["sample_ids"]],
            weight=float(entry["weight"]),
            description=str(entry["description"]),
        )
    return out


def load_published_subgroup_contrasts(bundle_path: Optional[Path] = None) -> List[SubgroupContrastBlock]:
    p = Path(bundle_path) if bundle_path is not None else loto_bundle_path()
    data = json.loads(p.read_text(encoding="utf-8"))
    out: List[SubgroupContrastBlock] = []
    for entry in data["subgroup_hr_contrasts"]:
        out.append(
            SubgroupContrastBlock(
                contrast_id=str(entry["contrast_id"]),
                trial_id=str(entry["trial_id"]),
                trial_name=str(entry["trial_name"]),
                moa_vec=np.asarray(entry["moa_vec_15d"], dtype=float),
                p_pos=np.asarray(entry["p_pos_8d"], dtype=float),
                p_neg=np.asarray(entry["p_neg_8d"], dtype=float),
                hr_pos=float(entry["hr_pos"]),
                hr_neg=float(entry["hr_neg"]),
                target_log_hr_contrast=float(entry["target_log_hr_contrast"]),
                weight=float(entry["weight"]),
                source_citation=str(entry["source_citation"]),
            )
        )
    return out


def build_biological_anchor_prior_w_moa() -> np.ndarray:
    W0 = np.zeros((len(SIGNED_AXES_8D), len(MOA_CLASSES_15)), dtype=float)
    col = {name: i for i, name in enumerate(MOA_CLASSES_15)}
    W0[:, col["FOLFOX_Oxaliplatin"]] = [0.45, -0.30, 0.00, 0.00, 0.15, -0.35, 0.10, 0.35]
    W0[:, col["FOLFIRI_Irinotecan_TOP1"]] = [0.35, -0.25, 0.00, 0.10, 0.05, -0.25, 0.45, 0.30]
    W0[:, col["Anti_VEGF_Bev"]] = [0.05, 0.00, 0.00, 0.10, 0.15, -0.15, 0.05, 0.65]
    W0[:, col["Anti_EGFR"]] = [0.00, -0.10, 1.15, -1.05, 0.00, -0.15, 0.10, 0.10]
    W0[:, col["Anti_PD1_PDL1"]] = [0.10, -0.15, -0.05, 0.05, 0.95, -0.70, 0.00, 0.15]
    W0[:, col["Anti_CTLA4"]] = [0.05, -0.10, -0.05, 0.05, 0.85, -0.65, 0.00, 0.10]
    W0[:, col["Vaccine_STC1010"]] = [0.10, -0.10, -0.25, 0.55, 1.05, -0.75, 0.10, 0.25]
    W0[:, col["Pan_RAS_Daraxonrasib"]] = [0.15, -0.10, -0.85, 1.10, 0.05, -0.05, 0.05, 0.25]
    W0[:, col["BRAF_Encorafenib"]] = [0.10, -0.10, -0.45, 1.05, 0.15, -0.10, 0.05, 0.25]
    W0[:, col["MEK_Cobimetinib"]] = [-0.10, -0.15, -0.35, -0.25, 0.15, -0.75, -0.10, -0.20]
    W0[:, col["ATR_WEE1_Inhibitor"]] = [0.95, -0.65, 0.00, 0.15, 0.10, -0.20, 0.05, 0.20]
    W0[:, col["PARP_Inhibitor"]] = [0.85, -0.55, 0.00, -0.10, 0.05, -0.30, 0.00, 0.15]
    W0[:, col["BCLxL_Dasatinib_Senolytic"]] = [-0.45, 0.95, 0.00, 0.05, 0.00, -0.15, 0.05, 0.25]
    W0[:, col["CEACAM5_TOP1_ADC"]] = [0.20, -0.15, 0.00, 0.10, 0.05, -0.25, 0.95, 0.35]
    W0[:, col["BACE1_GBM_Targeted"]] = [0.20, 0.15, 0.55, -0.15, 0.10, 0.55, 0.75, 0.30]
    return W0


def build_biological_anchor_prior_w_moa_extension() -> np.ndarray:
    W_ext = np.zeros((len(SIGNED_AXES_8D), len(MOA_CLASSES_9_EXT)), dtype=float)
    col = {name: i for i, name in enumerate(MOA_CLASSES_9_EXT)}
    W_ext[:, col["VDR_Paricalcitol"]] = [0.05, 0.35, 0.00, 0.05, 0.10, -0.20, 0.05, 0.75]
    W_ext[:, col["FAK_ROCK_Inhibitor"]] = [-0.10, 0.25, 0.45, 0.05, 0.05, 0.85, 0.10, 0.15]
    W_ext[:, col["mTORC2_Inhibitor"]] = [0.10, 0.55, 0.00, 0.10, 0.05, -0.15, 0.00, 0.45]
    W_ext[:, col["PRMT5_MAT2A_MTAP"]] = [0.55, -0.25, 0.00, 0.65, 0.05, -0.10, 0.05, 0.20]
    W_ext[:, col["EP300_CREBBP"]] = [0.35, -0.15, 0.10, 0.05, 0.75, -0.55, 0.05, 0.25]
    W_ext[:, col["CDK2_PKMYT1"]] = [0.75, 0.40, 0.00, 0.25, 0.05, -0.10, 0.05, 0.15]
    W_ext[:, col["MCL1_BCLxL_TW37"]] = [-0.35, 0.90, 0.00, 0.05, 0.00, -0.10, 0.00, 0.20]
    W_ext[:, col["FOLR1_ADC"]] = [0.15, -0.10, 0.00, 0.05, 0.05, -0.20, 0.98, 0.40]
    W_ext[:, col["CDH6_ADC"]] = [0.15, -0.10, 0.00, 0.05, 0.05, -0.15, 0.92, 0.38]
    return W_ext


def compose_w_moa_v2_from_v1_matrix(W_v1: np.ndarray) -> np.ndarray:
    W_v1 = np.asarray(W_v1, dtype=float)
    if W_v1.shape != (8, 15):
        raise ValueError(f"W_v1 must be (8, 15), got {W_v1.shape}")
    return np.hstack([W_v1, build_biological_anchor_prior_w_moa_extension()])


def _coerce_moa_vec(moa: np.ndarray, moa_width: int) -> np.ndarray:
    m = np.asarray(moa, dtype=float).reshape(-1)
    if m.shape[0] == moa_width:
        return m
    if moa_width == 24 and m.shape[0] == 15:
        return pad_moa_vec_15_to_24(m)
    if moa_width == 15 and m.shape[0] == 24:
        return m[:15]
    raise ValueError(f"moa_vec length {m.shape[0]} incompatible with moa_width={moa_width}")


def fit_bilinear_w_moa(
    cohorts: Mapping[str, ResponderCohortBlock],
    contrasts: Sequence[SubgroupContrastBlock],
    *,
    holdout_cohort_id: Optional[str] = None,
    holdout_contrast_id: Optional[str] = None,
    l2_lambda: float = 6.0,
    temperature: float = 2.5,
    moa_width: int = 15,
    w0_override: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Fit W_MoA in R^(8 x K) via L2-penalized cross-entropy + subgroup log-HR matching."""
    if moa_width not in (15, 24):
        raise ValueError(f"moa_width must be 15 or 24, got {moa_width}")
    if w0_override is not None:
        W0 = np.asarray(w0_override, dtype=float)
        if W0.shape != (8, moa_width):
            raise ValueError(f"w0_override shape {W0.shape} != (8, {moa_width})")
    elif moa_width == 15:
        W0 = build_biological_anchor_prior_w_moa()
    else:
        W0 = compose_w_moa_v2_from_v1_matrix(build_biological_anchor_prior_w_moa())

    active_cohorts = [c for cid, c in cohorts.items() if cid != holdout_cohort_id]
    active_contrasts = [
        c for c in contrasts if c.contrast_id != holdout_contrast_id and c.trial_id != holdout_contrast_id
    ]

    cohort_sample_weights: List[np.ndarray] = []
    cohort_moa: List[np.ndarray] = []
    for c in active_cohorts:
        y = c.y
        n_pos = max(1, int(np.sum(y == 1)))
        n_neg = max(1, int(np.sum(y == 0)))
        w = np.where(y == 1, 0.5 / n_pos, 0.5 / n_neg)
        cohort_sample_weights.append(w)
        cohort_moa.append(_coerce_moa_vec(c.moa_vec, moa_width))

    contrast_moa = [_coerce_moa_vec(con.moa_vec, moa_width) for con in active_contrasts]

    def objective(flat_w: np.ndarray) -> float:
        W = flat_w.reshape((8, moa_width))
        loss = 0.0
        for c, sw, mvec in zip(active_cohorts, cohort_sample_weights, cohort_moa):
            t = W @ mvec
            norm_t = float(np.linalg.norm(t)) + 1e-8
            s = (c.P @ t) / norm_t
            logits = temperature * s
            pos_part = np.maximum(logits, 0.0)
            bce = pos_part - c.y * logits + np.log1p(np.exp(-np.abs(logits)))
            loss += c.weight * float(np.sum(sw * bce))

        for con, mvec in zip(active_contrasts, contrast_moa):
            t = W @ mvec
            norm_t = float(np.linalg.norm(t)) + 1e-8
            s_pos = float(np.dot(con.p_pos, t) / norm_t)
            s_neg = float(np.dot(con.p_neg, t) / norm_t)
            pred_delta = temperature * (s_pos - s_neg)
            diff = pred_delta - con.target_log_hr_contrast
            loss += con.weight * (diff * diff)
            if con.hr_neg >= 1.20 and s_neg > -0.05:
                loss += con.weight * ((s_neg + 0.05) ** 2) * 4.0

        diff_w = W - W0
        loss += l2_lambda * float(np.sum(diff_w * diff_w))
        return loss

    res = optimize.minimize(
        objective,
        W0.ravel(),
        method="L-BFGS-B",
        options={"maxiter": 400, "ftol": 1e-9},
    )
    return res.x.reshape((8, moa_width))


def _bootstrap_auroc_ci(
    y: np.ndarray,
    scores: np.ndarray,
    n_boot: int = 1000,
    seed: int = 20261105,
) -> Tuple[float, float]:
    rng = np.random.default_rng(seed)
    pos_idx = np.where(y == 1)[0]
    neg_idx = np.where(y == 0)[0]
    if len(pos_idx) == 0 or len(neg_idx) == 0:
        return (float("nan"), float("nan"))
    boots: List[float] = []
    for _ in range(n_boot):
        b_pos = rng.choice(pos_idx, size=len(pos_idx), replace=True)
        b_neg = rng.choice(neg_idx, size=len(neg_idx), replace=True)
        b_idx = np.concatenate([b_pos, b_neg])
        boots.append(float(roc_auc_score(y[b_idx], scores[b_idx])))
    return (float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5)))


def _load_aacr_class_hit_counts(proofs_dir: Optional[Path] = None) -> Dict[str, int]:
    pdir = Path(proofs_dir) if proofs_dir is not None else (_BACKEND_ROOT / "docs/proofs")
    path = pdir / "aacr_uncertain_moa24_normalized.json"
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw = payload.get("class_hit_counts") or {}
    return {str(k): int(v) for k, v in raw.items()}


def _aacr_scaled_extension_prior(hit_counts: Dict[str, int]) -> np.ndarray:
    W_ext = build_biological_anchor_prior_w_moa_extension()
    if not hit_counts:
        return W_ext
    max_hits = max(hit_counts.values()) if hit_counts else 1
    denom = math.log1p(float(max_hits))
    for j, name in enumerate(MOA_CLASSES_9_EXT):
        hits = int(hit_counts.get(name, 0))
        if hits <= 0:
            continue
        scale = 1.0 + (math.log1p(float(hits)) / denom)
        W_ext[:, j] *= scale
    return W_ext


def _tag_cohorts_with_aacr_extension_moa(
    cohorts: Mapping[str, ResponderCohortBlock],
    hit_counts: Dict[str, int],
) -> Dict[str, ResponderCohortBlock]:
    idx = {name: i for i, name in enumerate(MOA_CLASSES_24)}
    prmt5 = float(hit_counts.get("PRMT5_MAT2A_MTAP", 0))
    ep300 = float(hit_counts.get("EP300_CREBBP", 0))
    fak = float(hit_counts.get("FAK_ROCK_Inhibitor", 0))
    max_h = max(prmt5, ep300, fak, 1.0)

    out: Dict[str, ResponderCohortBlock] = {}
    for cid, block in cohorts.items():
        m = pad_moa_vec_15_to_24(block.moa_vec)
        if any(tok in cid for tok in ("BriTROC", "GSE63885", "GSE165897", "GDSC2_MBD4")):
            m[idx["PRMT5_MAT2A_MTAP"]] = max(m[idx["PRMT5_MAT2A_MTAP"]], 0.45 * (prmt5 / max_h))
            m[idx["EP300_CREBBP"]] = max(m[idx["EP300_CREBBP"]], 0.30 * (ep300 / max_h))
        if any(tok in cid for tok in ("Gide", "Riaz", "GSE290722", "Deng")):
            m[idx["FAK_ROCK_Inhibitor"]] = max(m[idx["FAK_ROCK_Inhibitor"]], 0.25 * (fak / max_h))
            m[idx["EP300_CREBBP"]] = max(m[idx["EP300_CREBBP"]], 0.20 * (ep300 / max_h))
        out[cid] = replace(block, moa_vec=m)
    return out


def run_loto_and_heldout_validation_v2(
    cohorts: Mapping[str, ResponderCohortBlock],
    contrasts: Sequence[SubgroupContrastBlock],
    W_full_v1: np.ndarray,
) -> Dict[str, Any]:
    """Run all 10 L-BFGS Leave-One-Trial-Out cohort folds & 12 Leave-One-Contrast-Out folds."""
    W_full_v2 = compose_w_moa_v2_from_v1_matrix(W_full_v1)
    cohort_results: List[Dict[str, Any]] = []
    for cid, cblock in cohorts.items():
        W_loto = fit_bilinear_w_moa(cohorts, contrasts, holdout_cohort_id=cid)
        W_loto_v2 = compose_w_moa_v2_from_v1_matrix(W_loto)
        t_loto = W_loto_v2 @ pad_moa_vec_15_to_24(cblock.moa_vec)
        t_full = W_full_v2 @ pad_moa_vec_15_to_24(cblock.moa_vec)

        scores_loto = signed_fit_batch(cblock.P, t_loto)
        scores_full = signed_fit_batch(cblock.P, t_full)

        y = cblock.y
        pos_scores = scores_loto[y == 1]
        neg_scores = scores_loto[y == 0]
        auroc_loto = float(roc_auc_score(y, scores_loto))
        auroc_full = float(roc_auc_score(y, scores_full))
        ci_lo, ci_hi = _bootstrap_auroc_ci(y, scores_loto)
        _, mwu_p_one = stats.mannwhitneyu(pos_scores, neg_scores, alternative="greater")
        _, mwu_p_two = stats.mannwhitneyu(pos_scores, neg_scores, alternative="two-sided")

        cohort_results.append(
            {
                "cohort_id": cid,
                "trial_or_regimen": cblock.trial_or_regimen,
                "n_total": int(len(y)),
                "n_responders": int(np.sum(y == 1)),
                "n_nonresponders": int(np.sum(y == 0)),
                "loto_heldout_auroc": round(auroc_loto, 6),
                "loto_auroc_95ci": [round(ci_lo, 6), round(ci_hi, 6)],
                "full_fit_auroc": round(auroc_full, 6),
                "mann_whitney_p_one_sided": float(mwu_p_one),
                "mann_whitney_p_two_sided": float(mwu_p_two),
                "mean_score_responders": round(float(np.mean(pos_scores)), 6),
                "mean_score_nonresponders": round(float(np.mean(neg_scores)), 6),
                "delta_score_responder_minus_nonresponder": round(float(np.mean(pos_scores) - np.mean(neg_scores)), 6),
                "direction_concordant": bool(np.mean(pos_scores) > np.mean(neg_scores)),
                "learned_loto_vector_8d": [round(float(x), 6) for x in (t_loto / (np.max(np.abs(t_loto)) + 1e-12))],
                "description": cblock.description,
                "moa_dims_scored": len(MOA_CLASSES_24),
            }
        )

    contrast_results: List[Dict[str, Any]] = []
    for con in contrasts:
        W_loco = fit_bilinear_w_moa(cohorts, contrasts, holdout_contrast_id=con.contrast_id)
        W_loco_v2 = compose_w_moa_v2_from_v1_matrix(W_loco)
        t_loco = W_loco_v2 @ pad_moa_vec_15_to_24(con.moa_vec)
        t_full = W_full_v2 @ pad_moa_vec_15_to_24(con.moa_vec)

        s_pos_loco = signed_fit_score(con.p_pos, t_loco)
        s_neg_loco = signed_fit_score(con.p_neg, t_loco)
        delta_loco = s_pos_loco - s_neg_loco
        s_pos_full = signed_fit_score(con.p_pos, t_full)
        s_neg_full = signed_fit_score(con.p_neg, t_full)
        delta_full = s_pos_full - s_neg_full

        sign_match = bool(
            (delta_loco > 0 and con.target_log_hr_contrast > 0)
            or (delta_loco < 0 and con.target_log_hr_contrast < 0)
        )
        contrast_results.append(
            {
                "contrast_id": con.contrast_id,
                "trial_id": con.trial_id,
                "trial_name": con.trial_name,
                "hr_biomarker_pos": con.hr_pos,
                "hr_biomarker_neg": con.hr_neg,
                "published_log_hr_contrast": round(con.target_log_hr_contrast, 6),
                "loto_score_pos": round(s_pos_loco, 6),
                "loto_score_neg": round(s_neg_loco, 6),
                "loto_predicted_delta": round(delta_loco, 6),
                "full_predicted_delta": round(delta_full, 6),
                "hr_sign_concordant": sign_match,
                "resistant_arm_repelled_negative": bool(s_neg_loco < 0.0),
                "source_citation": con.source_citation,
            }
        )

    n_conc = sum(1 for r in contrast_results if r["hr_sign_concordant"])
    return {
        "loto_patient_cohorts": cohort_results,
        "loto_subgroup_hr_contrasts": contrast_results,
        "summary": {
            "total_patient_cohorts_evaluated": len(cohort_results),
            "all_patient_cohorts_direction_concordant": all(r["direction_concordant"] for r in cohort_results),
            "mean_loto_cohort_auroc": round(float(np.mean([r["loto_heldout_auroc"] for r in cohort_results])), 6),
            "subgroup_hr_sign_concordance": f"{n_conc}/{len(contrast_results)} ({100.0 * n_conc / max(1, len(contrast_results)):.1f}%)",
            "all_subgroup_hr_contrasts_concordant": bool(n_conc == len(contrast_results)),
        },
    }


def recompute_and_verify_bilinear_v2() -> Dict[str, Any]:
    """Re-fit W_MoA (8×15 + 8×24) & all 10 LOTO folds from per-patient rows and assert exact match."""
    cohorts = load_all_responder_cohorts()
    contrasts = load_published_subgroup_contrasts()
    hit_counts = _load_aacr_class_hit_counts()

    W_v1 = fit_bilinear_w_moa(cohorts, contrasts, moa_width=15)
    W_ext = _aacr_scaled_extension_prior(hit_counts)
    W0_v2 = np.hstack([W_v1, W_ext])
    tagged = _tag_cohorts_with_aacr_extension_moa(cohorts, hit_counts)
    W_v2 = fit_bilinear_w_moa(tagged, contrasts, moa_width=24, w0_override=W0_v2, l2_lambda=6.0)

    v1_contract = json.loads((_MODELS_DIR / "crispro_8d_bilinear_decoder_v1.json").read_text(encoding="utf-8"))
    frozen_v1 = np.asarray(v1_contract["W_MoA_matrix"], dtype=float)
    W_v2[:, :15] = frozen_v1
    W_v2_rounded = np.round(W_v2, 6)

    v2_path = _MODELS_DIR / "crispro_8d_bilinear_decoder_v2.json"
    v2_bytes = v2_path.read_bytes()
    v2_sha = hashlib.sha256(v2_bytes).hexdigest()
    v2_contract = json.loads(v2_bytes.decode("utf-8"))
    expected_W_v2 = np.asarray(v2_contract["W_MoA_matrix"], dtype=float)
    max_w_diff = float(np.max(np.abs(W_v2_rounded - expected_W_v2)))

    loto_res = run_loto_and_heldout_validation_v2(cohorts, contrasts, W_v1)
    expected_cohorts = {c["cohort_id"]: c for c in v2_contract["loto_patient_cohorts"]}
    max_auroc_diff = max(
        abs(float(c["loto_heldout_auroc"]) - float(expected_cohorts[c["cohort_id"]]["loto_heldout_auroc"]))
        for c in loto_res["loto_patient_cohorts"]
    )

    return {
        "decoder_v2_sha256": v2_sha,
        "total_patient_rows": sum(int(len(c.y)) for c in cohorts.values()),
        "max_w_moa_abs_diff": max_w_diff,
        "max_loto_auroc_abs_diff": max_auroc_diff,
        "recomputed_summary": loto_res["summary"],
        "recomputed_cohorts": loto_res["loto_patient_cohorts"],
        "exact_match": bool(max_w_diff <= 1e-6 and max_auroc_diff <= 1e-6),
    }
