"""
Patent Falsification & Publication 19 Tensor Operators (FALSIFICATION BENCHMARK ONLY).

CRITICAL ARCHITECTURAL BOUNDARY:
  - Op4 (`op4_subgate` / `SUBGATE_OPERATOR_MATRIX`) is retained strictly for historical
    falsification parity in Publication 19 / Patent v2 (`run_8d_patent_falsification_additive_dilution.py`).
  - DO NOT import `op4_subgate` or this module into production `api/services/therapy_fit_v4/`.
  - Zero hardcoded drug-name or recipe-name branches: all vectors (`m_j24`, `t_pos_8d`,
    `SUBGATE_OPERATOR_MATRIX`) are loaded from SHA-locked `door2_empirical_admissibility_v1.json`
    and evaluated via vectorized NumPy linear algebra (`X @ w`).

Research Use Only (RUO).
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LassoCV
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import KFold
from sklearn.preprocessing import StandardScaler


EXPECTED_DOOR2_BUNDLE_CANONICAL_SHA256 = (
    "e60360dbae26e9207efd435776da70785d99f431c6133b24f129ace6f9476953"
)

_DEFAULT_BUNDLE = (
    Path(__file__).resolve().parents[1]
    / "resources"
    / "models"
    / "door2_empirical_admissibility_v1.json"
)


def finite_spearman(a: np.ndarray, b: np.ndarray) -> float:
    a_arr, b_arr = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a_arr) < 3:
        return 0.0
    r, _ = stats.spearmanr(a_arr, b_arr)
    return float(r) if np.isfinite(r) else 0.0


def finite_auroc(y_cont: np.ndarray, pred: np.ndarray) -> float:
    y_arr = np.asarray(y_cont, dtype=float)
    p_arr = np.asarray(pred, dtype=float)
    if len(y_arr) < 4:
        return 0.5
    thr = np.quantile(y_arr, 0.75)
    y_bin = (y_arr >= thr).astype(int)
    if len(np.unique(y_bin)) < 2:
        return 0.5
    return float(roc_auc_score(y_bin, p_arr))


def _norm_key(drug: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(drug or "").strip().lower()).strip("_")


@lru_cache(maxsize=2)
def _load_verified_bundle(path_str: str) -> Dict[str, Any]:
    p = Path(path_str)
    raw = p.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    declared_sha = str(data.get("canonical_payload_sha256") or "")
    verify_copy = {k: v for k, v in data.items() if k != "canonical_payload_sha256"}
    computed_sha = hashlib.sha256(
        json.dumps(verify_copy, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if computed_sha != declared_sha or computed_sha != EXPECTED_DOOR2_BUNDLE_CANONICAL_SHA256:
        raise RuntimeError(
            f"SHA-256 verification failed for {p}: computed={computed_sha}, "
            f"declared={declared_sha}, expected={EXPECTED_DOOR2_BUNDLE_CANONICAL_SHA256}"
        )
    data["_raw_file_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def load_door2_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_BUNDLE
    return _load_verified_bundle(str(p.resolve()))


def resolve_drug_entry(drug: str, bundle: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    b = bundle or load_door2_bundle()
    dl = str(drug or "").lower().strip()
    drugs = b.get("drugs") or {}
    if dl in drugs:
        return drugs[dl]
    nk = _norm_key(drug)
    if nk in drugs:
        return drugs[nk]
    for entry in drugs.values():
        for pat in entry.get("match_patterns") or []:
            if str(pat) in dl:
                return entry
    if "__default__" in drugs:
        return drugs["__default__"]
    raise KeyError(f"Drug entry missing from declarative registry: {drug!r}")


def drug_m_j24(drug: str, bundle: Optional[Dict[str, Any]] = None) -> np.ndarray:
    ent = resolve_drug_entry(drug, bundle)
    return np.asarray(ent["m_j24"], dtype=float)


def drug_t_pos_unsigned(drug: str, bundle: Optional[Dict[str, Any]] = None) -> np.ndarray:
    ent = resolve_drug_entry(drug, bundle)
    return np.clip(np.asarray(ent["t_pos_8d"], dtype=float), 0.0, 1.0)


def _z1d(v: np.ndarray) -> np.ndarray:
    arr = np.asarray(v, dtype=float)
    sd = float(np.std(arr))
    return (arr - float(np.mean(arr))) / sd if sd > 1e-12 else np.zeros_like(arr)


def eval_subgate_operator(spec: Dict[str, Any], mat: pd.DataFrame) -> np.ndarray:
    """Evaluate declarative sparse linear operator via single matrix-vector dot product."""
    weights: Dict[str, float] = {
        str(k): float(v) for k, v in dict(spec.get("weights") or {}).items()
    }
    if not weights:
        return np.zeros(len(mat), dtype=float)

    present_cols = [c for c in weights if c in mat.columns]
    if not present_cols:
        out = np.zeros(len(mat), dtype=float)
    else:
        X_sub = mat[present_cols].to_numpy(dtype=float, copy=False)
        w_vec = np.asarray([weights[c] for c in present_cols], dtype=float)
        out = X_sub @ w_vec

    if bool(spec.get("post_zscore", False)):
        return _z1d(out)
    return np.asarray(out, dtype=float)


def op4_subgate(drug: str, mat: pd.DataFrame, bundle: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """Falsification-only operator: evaluates declarative SUBGATE_OPERATOR_MATRIX."""
    ent = resolve_drug_entry(drug, bundle)
    return eval_subgate_operator(ent.get("SUBGATE_OPERATOR_MATRIX") or {}, mat)


def zscore_matrix_cols(X: np.ndarray) -> np.ndarray:
    arr = np.asarray(X, dtype=float)
    mu = np.mean(arr, axis=0, keepdims=True)
    sd = np.std(arr, axis=0, keepdims=True)
    return np.where(sd >= 1e-12, (arr - mu) / np.where(sd >= 1e-12, sd, 1.0), 0.0)


def op1_cosine(P8: np.ndarray, t_pos: np.ndarray) -> np.ndarray:
    p_pos = 1.0 / (1.0 + np.exp(-np.asarray(P8, dtype=float)))
    t_vec = np.clip(np.asarray(t_pos, dtype=float), 0.0, 1.0)
    t_norm = float(np.linalg.norm(t_vec))
    if t_norm < 1e-12:
        return np.zeros(len(P8), dtype=float)
    p_norms = np.linalg.norm(p_pos, axis=1)
    denom = p_norms * t_norm + 1e-12
    return (p_pos @ t_vec) / denom


def op2_bilinear(P8: np.ndarray, W2: np.ndarray, m24: np.ndarray) -> np.ndarray:
    w8 = np.asarray(W2, dtype=float) @ np.asarray(m24, dtype=float).reshape(-1)
    Xz = zscore_matrix_cols(P8)
    p_t = np.tanh(Xz / 1.5)
    return np.asarray(p_t @ w8, dtype=float)


def compute_effective_axis_participation(P8: np.ndarray) -> np.ndarray:
    """
    Effective number of active axes per sample (inverse Simpson / L1^2-over-L2^2 participation ratio):
        N_eff(x) = (sum_k |x_k|)^2 / (sum_k x_k^2 + eps)
    Ranges from 1.0 (pure 1D target-locked signal) to 8.0 (uniformly dense 8D phenotype).
    """
    X = np.asarray(P8, dtype=float)
    l1_sq = np.sum(np.abs(X), axis=1) ** 2
    l2_sq = np.sum(X * X, axis=1)
    return np.where(l2_sq > 1e-18, l1_sq / l2_sq, 0.0)


def op5_claim8_two_regime(
    P8: np.ndarray,
    W2: np.ndarray,
    m24: np.ndarray,
    localized_target_score: np.ndarray,
    *,
    neff_threshold: float = 1.5,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Patent v2 Claim 8 Two-Regime Combiner:
      - Dense multi-axis regime (N_eff > neff_threshold): signed 8Dx24 bilinear projection (Op2)
      - Sparse target-locked regime (N_eff <= neff_threshold): localized target-locked score
    Both regimes are column z-standardized so transitions across samples preserve rank calibration.
    Returns (combined_score, n_eff_vector).
    """
    s_dense = _z1d(op2_bilinear(P8, W2, m24))
    s_local = _z1d(np.asarray(localized_target_score, dtype=float))
    # Compute N_eff on tanh-bounded z-scored axes so constant baseline offsets don't inflate sparsity
    p_bounded = np.tanh(zscore_matrix_cols(P8) / 1.5)
    n_eff = compute_effective_axis_participation(p_bounded)
    combined = np.where(n_eff > float(neff_threshold), s_dense, s_local)
    return np.asarray(combined, dtype=float), n_eff


def op3_lasso_oof(X: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, float, float, float]:
    X_arr = np.asarray(X, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    n = len(y_arr)
    if n < 5:
        return np.zeros(n), 0.0, 0.5, 0.0
    oof = np.zeros(n)
    n_splits = min(5, n)
    kf = KFold(n_splits=n_splits, shuffle=True, random_state=42)
    nz_axes: list[int] = []
    alphas = np.logspace(-2.5, 0.5, 25)
    for tr, te in kf.split(X_arr):
        if len(tr) < 3:
            oof[te] = 0.0
            continue
        scaler = StandardScaler()
        X_tr = scaler.fit_transform(X_arr[tr])
        X_va = scaler.transform(X_arr[te])
        y_tr = y_arr[tr]
        lasso = LassoCV(alphas=alphas, cv=min(5, len(tr)), random_state=42, max_iter=8000)
        lasso.fit(X_tr, y_tr)
        if np.all(np.abs(lasso.coef_) < 1e-6):
            oof[te] = 0.0
        else:
            oof[te] = lasso.predict(X_va)
        nz_axes.append(int(np.sum(np.abs(lasso.coef_) > 1e-4)))
    mean_nz = float(np.mean(nz_axes)) if nz_axes else 0.0
    return oof, finite_spearman(y_arr, oof), finite_auroc(y_arr, oof), mean_nz
