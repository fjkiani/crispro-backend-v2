"""Track B v1.1 findings analysis.

Consumes ONLY the committed v1.1 correction layer plus the frozen v1.0 raw matrix.
Honours every contract encoded in the corrected dataset:

  * leave-one-cohort-out (LOCO) is the only permitted evaluation scheme
  * random / stratified-random pooled CV is PROHIBITED and is computed here once,
    explicitly labelled, for the sole purpose of quantifying the spurious signal
    the prohibition exists to block
  * cohort-only, platform-only and prevalence-only baselines accompany every
    model comparison
  * normalization is fitted inside the fold; a second, label-blind but
    transductive-on-features variant (the canonical per-study rescaling) is
    reported alongside it rather than substituted for it
  * both prespecified populations and all five endpoint cuts are evaluated

No v2/v3 coefficient is read or reproduced. Nothing here is written into the
committed data layer. RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import json
import pathlib

import os

import numpy as np
import pyarrow.parquet as pq
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
V1 = REPO / "data" / "track_b_public_v1"
V11 = REPO / "data" / "track_b_public_v1_1"
OUT = pathlib.Path("/mnt/results/track_b_findings_v1_1")

PANEL = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN", "PALB2", "BRCA1", "BRCA2",
         "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS"]
ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
CUTS = {"d91_25": 91.25, "d152_5": 152.5, "d183": 183.0,
        "d213_5": 213.5, "d365_25": 365.25}
POPS = {
    "FIVE_COHORT_INTERNAL": "in_population_five_cohort_internal",
    "CURATED_OVARIAN_CANONICAL_COMPATIBLE":
        "in_population_curated_ovarian_canonical_compatible",
}
SEED = 20260815
C_FIXED = 1.0  # fixed a priori; never tuned against a held-out cohort


# --------------------------------------------------------------------------- io
def _tab(path: pathlib.Path) -> dict:
    t = pq.read_table(path)
    return {c: t.column(c).to_pylist() for c in t.column_names}


def load() -> dict:
    man = _tab(V11 / "cohort_sample_manifest_v1_1.parquet")
    raw = _tab(V1 / "track_b_14gene_expression.parquet")
    resc = _tab(V11 / "track_b_14gene_expression_canonical_rescaled.parquet")
    assert man["public_sample_id"] == raw["public_sample_id"] == resc["public_sample_id"]
    ids = man["public_sample_id"]
    n = len(ids)
    X_raw = np.array([[raw[g][i] for g in PANEL] for i in range(n)], dtype=float)
    X_res = np.array([[resc[g][i] for g in PANEL] for i in range(n)], dtype=float)
    assert np.isfinite(X_raw).all() and np.isfinite(X_res).all()
    return {
        "ids": ids,
        "cohort": np.array(man["cohort_accession"]),
        "platform": np.array(man["geo_platform_id"]),
        "X_raw": X_raw,
        "X_res": X_res,
        "man": man,
    }


# ------------------------------------------------------------------- evaluation
def _auc(y: np.ndarray, p: np.ndarray) -> float | None:
    """AUC, or None when the fold carries only one class (structurally undefined)."""
    if len(np.unique(y)) < 2:
        return None
    return float(roc_auc_score(y, p))


def _fit_predict(Xtr, ytr, Xte) -> np.ndarray:
    if len(np.unique(ytr)) < 2:  # degenerate training label vector
        return np.full(len(Xte), float(ytr.mean()))
    m = LogisticRegression(penalty="l2", C=C_FIXED, max_iter=5000,
                           solver="lbfgs", random_state=SEED)
    m.fit(Xtr, ytr)
    return m.predict_proba(Xte)[:, 1]


def _zscore_fold(Xtr, Xte):
    """Fold-contained standardization: statistics from TRAINING cohorts only."""
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0, ddof=1)
    sd = np.where(sd > 0, sd, 1.0)
    return (Xtr - mu) / sd, (Xte - mu) / sd


def _onehot(values: np.ndarray, levels: list[str]) -> np.ndarray:
    return np.array([[1.0 if v == lv else 0.0 for lv in levels] for v in values])


def loco(X: np.ndarray, y: np.ndarray, cohort: np.ndarray, platform: np.ndarray,
         mode: str) -> dict:
    """Leave-one-cohort-out evaluation of the panel plus the three baselines."""
    cl = sorted(set(cohort))
    pl = sorted(set(platform))
    per_cohort: dict[str, dict] = {}
    pooled = {k: [] for k in ("panel", "cohort_only", "platform_only",
                              "prevalence_only")}
    pooled_y: list[float] = []
    pooled_cohort: list[str] = []

    for held in cl:
        te = cohort == held
        tr = ~te
        ytr, yte = y[tr], y[te]
        if mode == "fold_contained_train_zscore":
            Xtr, Xte = _zscore_fold(X[tr], X[te])
        elif mode == "within_cohort_canonical_rescaled":
            Xtr, Xte = X[tr], X[te]  # already per-study z-scored upstream
        else:  # pragma: no cover
            raise ValueError(mode)

        p_panel = _fit_predict(Xtr, ytr, Xte)
        p_cohort = _fit_predict(_onehot(cohort[tr], cl), ytr, _onehot(cohort[te], cl))
        p_plat = _fit_predict(_onehot(platform[tr], pl), ytr, _onehot(platform[te], pl))
        p_prev = np.full(te.sum(), float(ytr.mean()))

        per_cohort[held] = {
            "n_test": int(te.sum()),
            "events_test": int(yte.sum()),
            "n_train": int(tr.sum()),
            "events_train": int(ytr.sum()),
            "train_prevalence": float(ytr.mean()),
            "test_prevalence": float(yte.mean()) if te.sum() else None,
            "auc_panel": _auc(yte, p_panel),
            "auc_cohort_only": _auc(yte, p_cohort),
            "auc_platform_only": _auc(yte, p_plat),
            "auc_prevalence_only": _auc(yte, p_prev),
            "brier_panel": float(brier_score_loss(yte, p_panel)) if te.sum() else None,
            "brier_prevalence_only": (
                float(brier_score_loss(yte, p_prev)) if te.sum() else None
            ),
            "cohort_only_is_constant_within_fold": bool(
                np.unique(np.round(p_cohort, 12)).size == 1
            ),
            "platform_only_is_constant_within_fold": bool(
                np.unique(np.round(p_plat, 12)).size == 1
            ),
        }
        pooled["panel"].extend(p_panel.tolist())
        pooled["cohort_only"].extend(p_cohort.tolist())
        pooled["platform_only"].extend(p_plat.tolist())
        pooled["prevalence_only"].extend(p_prev.tolist())
        pooled_y.extend(yte.tolist())
        pooled_cohort.extend([held] * int(te.sum()))

    py = np.array(pooled_y)
    out = {
        "normalization_mode": mode,
        "per_cohort": per_cohort,
        "pooled_across_folds": {
            k: _auc(py, np.array(v)) for k, v in pooled.items()
        },
        "pooled_note": (
            "Concatenating held-out predictions across folds re-introduces "
            "between-cohort prevalence differences. Compare it against the "
            "cohort_only pooled value on the same line before reading it as skill."
        ),
    }
    # event-weighted mean of the defined within-cohort AUCs
    vals = [(v["auc_panel"], v["events_test"]) for v in per_cohort.values()
            if v["auc_panel"] is not None]
    if vals:
        w = np.array([e for _, e in vals], dtype=float)
        a = np.array([x for x, _ in vals], dtype=float)
        out["within_cohort_auc_event_weighted_mean"] = float((a * w).sum() / w.sum())
        out["within_cohort_auc_unweighted_mean"] = float(a.mean())
        out["n_folds_with_defined_auc"] = len(vals)
    else:
        out["within_cohort_auc_event_weighted_mean"] = None
        out["n_folds_with_defined_auc"] = 0
    out["_pooled_arrays"] = {"y": py.tolist(), "cohort": pooled_cohort,
                             "panel": pooled["panel"],
                             "cohort_only": pooled["cohort_only"]}
    return out


def bootstrap_within_cohort(res: dict, n_boot: int = 2000) -> dict:
    """Cluster bootstrap over cohorts of the event-weighted within-cohort AUC."""
    rng = np.random.default_rng(SEED)
    per = res["per_cohort"]
    keys = [k for k in per if per[k]["auc_panel"] is not None]
    if len(keys) < 2:
        return {"ci95": None, "n_boot": 0,
                "reason": "fewer than two folds with a defined AUC"}
    a = np.array([per[k]["auc_panel"] for k in keys])
    w = np.array([per[k]["events_test"] for k in keys], dtype=float)
    draws = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(keys), len(keys))
        ww = w[idx]
        if ww.sum() == 0:
            continue
        draws.append(float((a[idx] * ww).sum() / ww.sum()))
    q = np.percentile(draws, [2.5, 97.5])
    return {"ci95": [float(q[0]), float(q[1])], "n_boot": len(draws),
            "method": "cluster bootstrap over the 5 cohorts, event-weighted"}


def permutation_p(X, y, cohort, platform, mode, observed, n_perm: int = 1000) -> dict:
    """Permute labels WITHIN cohort, preserving each cohort's prevalence exactly."""
    rng = np.random.default_rng(SEED + 1)
    null = []
    for _ in range(n_perm):
        yp = y.copy()
        for c in set(cohort):
            m = cohort == c
            yp[m] = rng.permutation(y[m])
        r = loco(X, yp, cohort, platform, mode)
        v = r["within_cohort_auc_event_weighted_mean"]
        if v is not None:
            null.append(v)
    null = np.array(null)
    p = float((1 + (null >= observed).sum()) / (1 + len(null)))
    return {"n_perm": len(null), "p_one_sided": p,
            "null_mean": float(null.mean()), "null_sd": float(null.std(ddof=1)),
            "scheme": "labels permuted within cohort; cohort prevalence preserved"}


def prohibited_pooled_cv(y, cohort, platform, n_splits: int = 10) -> dict:
    """PROHIBITED scheme, computed once to quantify the spurious signal."""
    from sklearn.model_selection import StratifiedKFold
    cl, pl = sorted(set(cohort)), sorted(set(platform))
    Xc, Xp = _onehot(cohort, cl), _onehot(platform, pl)
    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=SEED)
    pc, pp, yy = [], [], []
    for tr, te in skf.split(Xc, y):
        pc.extend(_fit_predict(Xc[tr], y[tr], Xc[te]).tolist())
        pp.extend(_fit_predict(Xp[tr], y[tr], Xp[te]).tolist())
        yy.extend(y[te].tolist())
    yy = np.array(yy)
    return {
        "status": "PROHIBITED_SCHEME_REPORTED_FOR_CONTRAST_ONLY",
        "scheme": f"stratified random pooled {n_splits}-fold, cohort ignored",
        "auc_cohort_identity_only": _auc(yy, np.array(pc)),
        "auc_platform_identity_only": _auc(yy, np.array(pp)),
        "interpretation": (
            "A model given NOTHING but the cohort label reaches this AUC under "
            "random pooled CV. Any pooled AUC at or below it is explicable by "
            "cohort membership alone and is not evidence of biological signal."
        ),
    }


# ------------------------------------------------------------------------ main
def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    d = load()
    man = d["man"]
    results: dict = {
        "analysis_id": "track_b_findings_v1_1",
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
        "consumes_commit": "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2",
        "pre_correction_parent": "88a019555300f9eaa1d2bd06f363c239da0c1a89",
        "model": {
            "family": "L2 logistic regression on the 14-gene panel",
            "C": C_FIXED,
            "hyperparameter_tuning": "NONE; C fixed a priori, never tuned on a held-out cohort",
            "v2_v3_coefficients_read": False,
        },
        "validation_scheme": "leave_one_cohort_out",
        "prohibited_scheme_token": (
            "RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING"
        ),
        "cells": {},
    }

    for pop_name, pop_col in POPS.items():
        in_pop = np.array(man[pop_col], dtype=bool)
        for cut_key, cut_days in CUTS.items():
            cls = np.array(man[f"endpoint_class_{cut_key}"])
            definite = (cls == "RESISTANT") | (cls == "SENSITIVE")
            keep = in_pop & definite
            y = (cls[keep] == "RESISTANT").astype(int)
            cohort, platform = d["cohort"][keep], d["platform"][keep]
            cell_key = f"{pop_name}__{cut_key}"
            cell: dict = {
                "population": pop_name,
                "endpoint_cut_days": cut_days,
                "n": int(keep.sum()),
                "events": int(y.sum()),
                "prevalence": float(y.mean()),
                "n_dropped_indeterminate_at_this_cut": int(
                    (in_pop & ~definite).sum()
                ),
                "cohort_distribution": {
                    a: {"n": int((cohort == a).sum()),
                        "events": int(y[cohort == a].sum())}
                    for a in ACCESSIONS
                },
                "modes": {},
            }
            for mode, X in (("fold_contained_train_zscore", d["X_raw"]),
                            ("within_cohort_canonical_rescaled", d["X_res"])):
                r = loco(X[keep], y, cohort, platform, mode)
                pooled_arrays = r.pop("_pooled_arrays")
                r["bootstrap_within_cohort"] = bootstrap_within_cohort(r)
                if cut_key == "d183":  # headline cell only; permutation is costly
                    obs = r["within_cohort_auc_event_weighted_mean"]
                    if obs is not None:
                        r["permutation"] = permutation_p(
                            X[keep], y, cohort, platform, mode, obs, n_perm=1000
                        )
                del pooled_arrays
                cell["modes"][mode] = r
            cell["prohibited_contrast"] = prohibited_pooled_cv(y, cohort, platform)
            results["cells"][cell_key] = cell
            print(f"{cell_key:52s} n={cell['n']:4d} ev={cell['events']:3d} "
                  f"foldz={cell['modes']['fold_contained_train_zscore']['within_cohort_auc_event_weighted_mean']} "
                  f"resc={cell['modes']['within_cohort_canonical_rescaled']['within_cohort_auc_event_weighted_mean']} "
                  f"prohibited_cohortAUC="
                  f"{cell['prohibited_contrast']['auc_cohort_identity_only']}")

    # prevalence heterogeneity re-derived per cut, per population
    het = {}
    for pop_name, pop_col in POPS.items():
        in_pop = np.array(man[pop_col], dtype=bool)
        for cut_key in CUTS:
            cls = np.array(man[f"endpoint_class_{cut_key}"])
            keep = in_pop & ((cls == "RESISTANT") | (cls == "SENSITIVE"))
            y = (cls[keep] == "RESISTANT").astype(int)
            coh = d["cohort"][keep]
            table = np.array([[int(((coh == a) & (y == 1)).sum()),
                              int(((coh == a) & (y == 0)).sum())] for a in ACCESSIONS])
            chi2, p, dof, _ = stats.chi2_contingency(table, correction=False)
            prev = {a: (float(y[coh == a].mean()) if (coh == a).sum() else None)
                    for a in ACCESSIONS}
            vals = [v for v in prev.values() if v not in (None, 0.0)]
            het[f"{pop_name}__{cut_key}"] = {
                "chi2": float(chi2), "dof": int(dof), "p_value": float(p),
                "significant_at_0_05": bool(p < 0.05),
                "cohort_prevalence": prev,
                "prevalence_ratio_max_over_min": (
                    float(max(vals) / min(vals)) if len(vals) > 1 else None
                ),
            }
    results["prevalence_heterogeneity_by_cell"] = het

    (OUT / "findings_loco.json").write_text(json.dumps(results, indent=2) + "\n")
    print("\nwrote", OUT / "findings_loco.json")


if __name__ == "__main__":
    main()
