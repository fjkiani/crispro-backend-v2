#!/usr/bin/env python3
"""Workstream C — original CV-scheme reconstruction + 7 counterfactual schemes.

Audit branch: audit/track-b-claim-forensics-v1. Consumes ONLY the committed
v1.1 correction layer + frozen v1.0 raw matrix at 1e3fbaf (byte-unchanged).

Locked estimator (identical to track_b_findings_v1_1.py): L2 logistic,
C=1.0 fixed a priori, lbfgs, max_iter=5000, random_state=20260815;
fold-contained train z-score (ddof=1) unless stated otherwise.

Schemes
-------
1 pooled_stratified_10fold   — random pooled stratified 10-fold, cohort ignored
                               (the scheme the original design string implies).
                               Arms: panel / cohort-only / platform-only /
                               prevalence-only. Global-label permutation null.
2 pooled_cohort_identity_only — the prohibited contrast isolated (== scheme-1
                               cohort arm; re-derives committed values).
3 loco_cohort_balanced       — LOCO, inverse-cohort-size sample weights.
4 frozen_five_loco           — LOCO on the shipped v3 5-gene set.
5 fourteen_gene_loco_reproduction — bit-exact replica of the delivered v1.1
                               findings LOCO + bootstrap + permutation +
                               prohibited contrast; validated against committed
                               findings_loco.json (tolerance 1e-9).
6 select_within_fold_loco    — top-5 reselected inside each training fold
                               (repo's univariate |std. coef| rule), honest.
7 select_global_then_loco    — top-5 selected once on ALL population samples,
                               then LOCO (the leaky protocol the repo admits).
                               selection_optimism = scheme7 - scheme6.
6r/7r                        — full repo-audit replica (class_weight='balanced'
                               everywhere, StandardScaler ddof=0): what the
                               repo's own gate WOULD have reported had the
                               denominator matched.

Endpoint-filter optimism: schemes 4+5 across all 5 cuts x 2 populations.
Repo's own gate: selection_audit_track_b.py run against v1.1-derived data
roots (FCI + CAN) — expected BLOCKED_DENOMINATOR_MISMATCH (694/63, 668/62
vs receipt 518/52): the claim is unauditable by the repo's own gate because
no derivable denominator equals 518/52 (Workstream B: 0/18 variants).

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

import numpy as np
import pyarrow.parquet as pq
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
from sklearn.model_selection import StratifiedKFold
from sklearn.preprocessing import StandardScaler
import os

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
V1 = REPO / "data" / "track_b_public_v1"
V11 = REPO / "data" / "track_b_public_v1_1"
COMMITTED_FINDINGS = pathlib.Path(os.environ.get("TRACK_B_COMMITTED_FINDINGS", "/mnt/results/track_b_findings_v1_1/findings_loco.json"))
REPO_AUDIT_SCRIPT = REPO / "api/services/resistance_prophet/research/selection_audit_track_b.py"
OUT_DIR = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))

PANEL14 = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN", "PALB2", "BRCA1", "BRCA2",
           "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS"]
FIVE_V3 = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
CUTS = {"d91_25": 91.25, "d152_5": 152.5, "d183": 183.0,
        "d213_5": 213.5, "d365_25": 365.25}
POPS = {
    "FIVE_COHORT_INTERNAL": "in_population_five_cohort_internal",
    "CURATED_OVARIAN_CANONICAL_COMPATIBLE":
        "in_population_curated_ovarian_canonical_compatible",
}
SEED = 20260815
C_FIXED = 1.0
V3_RECEIPT_OOF_AUC = 0.6438038705480565
MAX_TOLERATED_OPTIMISM = 0.02          # repo gate, selection_audit_track_b.py
MIN_FOLDS_SELECTING_CONTRACT_SET = 4   # repo gate


# --------------------------------------------------------------------------- io
def _tab(path: pathlib.Path) -> dict:
    t = pq.read_table(path)
    return {c: t.column(c).to_pylist() for c in t.column_names}


def load() -> dict:
    man = _tab(V11 / "cohort_sample_manifest_v1_1.parquet")
    raw = _tab(V1 / "track_b_14gene_expression.parquet")
    resc = _tab(V11 / "track_b_14gene_expression_canonical_rescaled.parquet")
    assert man["public_sample_id"] == raw["public_sample_id"] == resc["public_sample_id"]
    n = len(man["public_sample_id"])
    X_raw = np.array([[raw[g][i] for g in PANEL14] for i in range(n)], dtype=float)
    X_res = np.array([[resc[g][i] for g in PANEL14] for i in range(n)], dtype=float)
    assert np.isfinite(X_raw).all() and np.isfinite(X_res).all()
    return {
        "ids": man["public_sample_id"],
        "cohort": np.array(man["cohort_accession"]),
        "platform": np.array(man["geo_platform_id"]),
        "X_raw": X_raw,
        "X_res": X_res,
        "man": man,
    }


def subset(d: dict, pop_col: str, cut_key: str) -> dict:
    """Population + endpoint-definite filter, exactly as v1.1 findings main()."""
    man = d["man"]
    in_pop = np.array(man[pop_col], dtype=bool)
    cls = np.array(man[f"endpoint_class_{cut_key}"])
    definite = (cls == "RESISTANT") | (cls == "SENSITIVE")
    keep = in_pop & definite
    return {
        "y": (cls[keep] == "RESISTANT").astype(int),
        "cohort": d["cohort"][keep],
        "platform": d["platform"][keep],
        "X_raw": d["X_raw"][keep],
        "X_res": d["X_res"][keep],
        "ids": [i for i, k in zip(d["ids"], keep) if k],
        "n_dropped_indeterminate": int((in_pop & ~definite).sum()),
    }


# ------------------------------------------------------------------- primitives
def _auc(y: np.ndarray, p: np.ndarray):
    if len(np.unique(y)) < 2:
        return None
    return float(roc_auc_score(y, p))


def _fit_predict(Xtr, ytr, Xte, sample_weight=None, class_weight=None) -> np.ndarray:
    """v1.1 estimator. class_weight=None reproduces track_b_findings_v1_1 exactly."""
    if len(np.unique(ytr)) < 2:
        return np.full(len(Xte), float(ytr.mean()))
    kw = dict(penalty="l2", C=C_FIXED, max_iter=5000, solver="lbfgs",
              random_state=SEED)
    if class_weight is not None:
        kw["class_weight"] = class_weight
    m = LogisticRegression(**kw)
    m.fit(Xtr, ytr, sample_weight=sample_weight)
    return m.predict_proba(Xte)[:, 1]


def _zscore_fold(Xtr, Xte):
    """Fold-contained standardization (ddof=1), v1.1 verbatim."""
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0, ddof=1)
    sd = np.where(sd > 0, sd, 1.0)
    return (Xtr - mu) / sd, (Xte - mu) / sd


def _onehot(values: np.ndarray, levels: list) -> np.ndarray:
    return np.array([[1.0 if v == lv else 0.0 for lv in levels] for v in values])


def _select_repo_rule(Xtr: np.ndarray, ytr: np.ndarray, k: int = 5) -> list:
    """Repo's prespecified rule (selection_audit_track_b.py): univariate
    |standardized logistic coefficient|, class_weight='balanced', top-k.
    Returns sorted column indices into the 14-gene panel."""
    scaler = StandardScaler().fit(Xtr)
    Z = scaler.transform(Xtr)
    scores = []
    for j in range(Z.shape[1]):
        lr = LogisticRegression(class_weight="balanced", max_iter=2000)
        lr.fit(Z[:, [j]], ytr)
        scores.append(abs(float(lr.coef_[0][0])))
    order = sorted(range(len(scores)), key=lambda j: -scores[j])
    return sorted(order[:k])


# ------------------------------------------------------------------------ LOCO
def loco(X, y, cohort, platform, genes=None, select_within_fold=False,
         cohort_balanced=False, repo_full=False, collect_pred=False) -> dict:
    """LOCO evaluation. Defaults reproduce v1.1 findings loco() exactly
    (14 genes, fold-contained train z-score, no class weight, no selection).
    Baselines (cohort/platform/prevalence) are included only in the plain
    reproduction configuration."""
    cl = sorted(set(cohort))
    pl = sorted(set(platform))
    plain = (genes is None and not select_within_fold and not cohort_balanced
             and not repo_full)
    gidx = list(range(len(PANEL14))) if genes is None else [PANEL14.index(g) for g in genes]
    per_cohort: dict[str, dict] = {}
    pooled = {k: [] for k in ("panel",)}
    if plain:
        pooled.update({k: [] for k in ("cohort_only", "platform_only", "prevalence_only")})
    pooled_y: list = []
    fold_selections: dict[str, list] = {}

    for held in cl:
        te = cohort == held
        tr = ~te
        ytr, yte = y[tr], y[te]
        use = list(gidx)
        if select_within_fold:
            if len(np.unique(ytr)) < 2:
                use = list(gidx)[:5]
            else:
                use = _select_repo_rule(X[tr][:, gidx], ytr, k=5)
                use = [gidx[j] for j in use]
            fold_selections[held] = [PANEL14[j] for j in use]
        if repo_full:
            scaler = StandardScaler().fit(X[np.ix_(tr, use)])
            Xtr, Xte = scaler.transform(X[np.ix_(tr, use)]), scaler.transform(X[np.ix_(te, use)])
            p_panel = _fit_predict(Xtr, ytr, Xte, class_weight="balanced")
        else:
            Xtr, Xte = _zscore_fold(X[np.ix_(tr, use)], X[np.ix_(te, use)])
            sw = None
            if cohort_balanced:
                counts = {c: int((cohort[tr] == c).sum()) for c in set(cohort[tr])}
                sw = np.array([1.0 / counts[c] for c in cohort[tr]])
                sw *= tr.sum() / sw.sum()
            p_panel = _fit_predict(Xtr, ytr, Xte, sample_weight=sw)

        rec = {
            "n_test": int(te.sum()),
            "events_test": int(yte.sum()),
            "n_train": int(tr.sum()),
            "events_train": int(ytr.sum()),
            "train_prevalence": float(ytr.mean()),
            "test_prevalence": float(yte.mean()) if te.sum() else None,
            "auc_panel": _auc(yte, p_panel),
            "brier_panel": float(brier_score_loss(yte, p_panel)) if te.sum() else None,
        }
        if plain:
            p_cohort = _fit_predict(_onehot(cohort[tr], cl), ytr, _onehot(cohort[te], cl))
            p_plat = _fit_predict(_onehot(platform[tr], pl), ytr, _onehot(platform[te], pl))
            p_prev = np.full(te.sum(), float(ytr.mean()))
            rec.update({
                "auc_cohort_only": _auc(yte, p_cohort),
                "auc_platform_only": _auc(yte, p_plat),
                "auc_prevalence_only": _auc(yte, p_prev),
                "brier_prevalence_only": float(brier_score_loss(yte, p_prev)) if te.sum() else None,
            })
            pooled["cohort_only"].extend(p_cohort.tolist())
            pooled["platform_only"].extend(p_plat.tolist())
            pooled["prevalence_only"].extend(p_prev.tolist())
        per_cohort[held] = rec
        pooled["panel"].extend(p_panel.tolist())
        pooled_y.extend(yte.tolist())

    py = np.array(pooled_y)
    out = {
        "per_cohort": per_cohort,
        "pooled_across_folds": {k: _auc(py, np.array(v)) for k, v in pooled.items()},
        "fold_selections": fold_selections or None,
    }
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
    if collect_pred:
        out["_pooled_arrays"] = {"y": py.tolist(), "panel": pooled["panel"]}
    return out


def bootstrap_within_cohort(res: dict, n_boot: int = 2000) -> dict:
    """v1.1 verbatim: cluster bootstrap over cohorts, event-weighted."""
    rng = np.random.default_rng(SEED)
    per = res["per_cohort"]
    keys = [k for k in per if per[k]["auc_panel"] is not None]
    if len(keys) < 2:
        return {"ci95": None, "n_boot": 0}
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


def permutation_p_loco(X, y, cohort, platform, observed, n_perm=1000, **loco_kw) -> dict:
    """v1.1 verbatim scheme: labels permuted WITHIN cohort, prevalence preserved."""
    rng = np.random.default_rng(SEED + 1)
    null = []
    for _ in range(n_perm):
        yp = y.copy()
        for c in set(cohort):
            m = cohort == c
            yp[m] = rng.permutation(y[m])
        r = loco(X, yp, cohort, platform, **loco_kw)
        v = r["within_cohort_auc_event_weighted_mean"]
        if v is not None:
            null.append(v)
    null = np.array(null)
    p = float((1 + (null >= observed).sum()) / (1 + len(null)))
    return {"n_perm": len(null), "p_one_sided": p,
            "null_mean": float(null.mean()), "null_sd": float(null.std(ddof=1)),
            "scheme": "labels permuted within cohort; cohort prevalence preserved"}


# ------------------------------------------------- scheme 1/2: pooled random CV
def pooled_stratified_cv(X, y, cohort, platform, n_splits=10, n_perm=1000) -> dict:
    """PROHIBITED scheme, computed to quantify the spurious signal. Arms:
    panel (fold-contained z-score), cohort-only, platform-only, prevalence-only.
    Permutation: GLOBAL label shuffle (matches the pooled design's implication)."""
    cl, pl = sorted(set(cohort)), sorted(set(platform))
    Xc, Xp = _onehot(cohort, cl), _onehot(platform, pl)

    def run(yy):
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=SEED)
        out = {k: [] for k in ("panel", "cohort_only", "platform_only", "prevalence_only")}
        true = []
        for tr, te in skf.split(Xc, yy):
            Xtr, Xte = _zscore_fold(X[tr], X[te])
            out["panel"].extend(_fit_predict(Xtr, yy[tr], Xte).tolist())
            out["cohort_only"].extend(_fit_predict(Xc[tr], yy[tr], Xc[te]).tolist())
            out["platform_only"].extend(_fit_predict(Xp[tr], yy[tr], Xp[te]).tolist())
            out["prevalence_only"].extend([float(yy[tr].mean())] * len(te))
            true.extend(yy[te].tolist())
        true = np.array(true)
        return {k: _auc(true, np.array(v)) for k, v in out.items()}

    observed = run(y)
    rng = np.random.default_rng(SEED + 2)
    null = []
    for _ in range(n_perm):
        yp = rng.permutation(y)
        v = run(yp)["panel"]
        if v is not None:
            null.append(v)
    null = np.array(null)
    return {
        "scheme": f"stratified random pooled {n_splits}-fold, cohort ignored",
        "status": "PROHIBITED_SCHEME_REPORTED_FOR_CONTRAST_ONLY",
        "auc": observed,
        "permutation_panel": {
            "n_perm": len(null),
            "p_one_sided": float((1 + (null >= observed["panel"]).sum()) / (1 + len(null))),
            "null_mean": float(null.mean()), "null_sd": float(null.std(ddof=1)),
            "scheme": "labels permuted GLOBALLY (pooled design implies global null)",
        },
        "interpretation": (
            "A model given NOTHING but the cohort label reaches the cohort_only AUC "
            "under random pooled CV. Any pooled panel AUC is bounded below by that "
            "value as spurious signal; only the excess over it could be biology."
        ),
    }


# ------------------------------------------------------- repo's own audit gate
def build_repo_data_root(d: dict, pop_col: str, root: pathlib.Path) -> dict:
    """Lay out v1.1 data as data/track_b/<GSE>/{expression,labels}.tsv
    (raw v1.0 expression values; d183 endpoint-definite labels)."""
    s = subset(d, pop_col, "d183")
    counts = {}
    for c in sorted(set(s["cohort"])):
        cdir = root / "data" / "track_b" / c
        cdir.mkdir(parents=True, exist_ok=True)
        idx = np.where(s["cohort"] == c)[0]
        with open(cdir / "expression.tsv", "w") as fh:
            fh.write("sample_id\t" + "\t".join(PANEL14) + "\n")
            for i in idx:
                vals = "\t".join(repr(float(v)) for v in s["X_raw"][i])
                fh.write(f"{s['ids'][i]}\t{vals}\n")
        with open(cdir / "labels.tsv", "w") as fh:
            fh.write("sample_id\tresistant\n")
            for i in idx:
                fh.write(f"{s['ids'][i]}\t{int(s['y'][i])}\n")
        counts[c] = {"n": int(len(idx)), "events": int(s["y"][idx].sum())}
    return {"n_total": int(s["y"].size), "n_events": int(s["y"].sum()),
            "per_cohort": counts}


def run_repo_audit_gate(d: dict) -> dict:
    """Run the repo's own selection_audit_track_b.py against v1.1-derived
    data roots. Expected: BLOCKED_DENOMINATOR_MISMATCH for both populations,
    because no derivable v1.1 denominator equals the receipt's 518/52."""
    out = {}
    for tag, pop_col in (("FIVE_COHORT_INTERNAL", POPS["FIVE_COHORT_INTERNAL"]),
                         ("CURATED_OVARIAN_CANONICAL_COMPATIBLE",
                          POPS["CURATED_OVARIAN_CANONICAL_COMPATIBLE"])):
        root = pathlib.Path(f"{os.environ.get('TRACK_B_GATE_DATAROOT', '/workspace/tb_audit_dataroot')}/{tag.lower()}")
        built = build_repo_data_root(d, pop_col, root)
        proc = subprocess.run(
            [sys.executable, str(REPO_AUDIT_SCRIPT), "--data-root", str(root)],
            capture_output=True, text=True)
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError:
            result = {"parse_error": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
        out[tag] = {
            "data_root_built": built,
            "exit_code": proc.returncode,
            "status": result.get("status"),
            "detail": result.get("detail"),
            "expected_status": "BLOCKED_DENOMINATOR_MISMATCH",
            "gate_behaviour_as_expected": (
                proc.returncode == 4
                and result.get("status") == "BLOCKED_DENOMINATOR_MISMATCH"),
        }
    return out


# ------------------------------------------------------------------- comparison
def _diff(a, b, path=""):
    """Max |a-b| over two nested numeric structures (None-safe)."""
    worst = (0.0, "")
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k in b:
                w = _diff(a[k], b[k], f"{path}.{k}")
                if w[0] > worst[0]:
                    worst = w
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if a is None or b is None:
            return (0.0, path) if a is b else (float("inf"), path)
        return (abs(float(a) - float(b)), path)
    return worst


def reproduction_check(recomputed: dict, committed: dict) -> dict:
    """Compare scheme-5 output against committed findings_loco.json values."""
    checks = []
    for pop in POPS:
        for cut in CUTS:
            cell = committed["cells"][f"{pop}__{cut}"]["modes"]["fold_contained_train_zscore"]
            rec = recomputed[pop][cut]
            for key in ("within_cohort_auc_event_weighted_mean",
                        "within_cohort_auc_unweighted_mean"):
                w = _diff(rec["loco"][key], cell[key], key)
                checks.append({"pop": pop, "cut": cut, "quantity": key,
                               "recomputed": rec["loco"][key], "committed": cell[key],
                               "abs_diff": w[0], "pass": w[0] < 1e-9})
            for coh in cell["per_cohort"]:
                for key in ("auc_panel", "auc_cohort_only", "auc_platform_only",
                            "brier_panel", "brier_prevalence_only"):
                    a = rec["loco"]["per_cohort"][coh].get(key)
                    b = cell["per_cohort"][coh].get(key)
                    d = abs(a - b) if (a is not None and b is not None) else (0.0 if a is b else float("inf"))
                    checks.append({"pop": pop, "cut": cut,
                                   "quantity": f"per_cohort.{coh}.{key}",
                                   "recomputed": a, "committed": b,
                                   "abs_diff": d, "pass": d < 1e-9})
            for key in cell["pooled_across_folds"]:
                a = rec["loco"]["pooled_across_folds"].get(key)
                b = cell["pooled_across_folds"][key]
                d = abs(a - b) if (a is not None and b is not None) else float("inf")
                checks.append({"pop": pop, "cut": cut,
                               "quantity": f"pooled_across_folds.{key}",
                               "recomputed": a, "committed": b,
                               "abs_diff": d, "pass": d < 1e-9})
        # d183-only: bootstrap + permutation + prohibited contrast
        cell = committed["cells"][f"{pop}__d183"]["modes"]["fold_contained_train_zscore"]
        rec = recomputed[pop]["d183"]
        for key, ra, rb in (
            ("bootstrap.ci95", rec["bootstrap"]["ci95"], cell["bootstrap_within_cohort"]["ci95"]),
            ("permutation.p_one_sided", rec["permutation"]["p_one_sided"], cell["permutation"]["p_one_sided"]),
            ("permutation.null_mean", rec["permutation"]["null_mean"], cell["permutation"]["null_mean"]),
            ("prohibited.auc_cohort_identity_only", rec["prohibited"]["auc"]["cohort_only"],
             committed["cells"][f"{pop}__d183"]["prohibited_contrast"]["auc_cohort_identity_only"]),
            ("prohibited.auc_platform_identity_only", rec["prohibited"]["auc"]["platform_only"],
             committed["cells"][f"{pop}__d183"]["prohibited_contrast"]["auc_platform_identity_only"]),
        ):
            if isinstance(ra, list):
                d = max(abs(x - y) for x, y in zip(ra, rb))
            else:
                d = abs(ra - rb)
            checks.append({"pop": pop, "cut": "d183", "quantity": key,
                           "recomputed": ra, "committed": rb,
                           "abs_diff": d, "pass": d < 1e-9})
    n_pass = sum(1 for c in checks if c["pass"])
    return {"n_checks": len(checks), "n_pass": n_pass,
            "all_pass": n_pass == len(checks),
            "max_abs_diff": max(c["abs_diff"] for c in checks),
            "worst": max(checks, key=lambda c: c["abs_diff"]),
            "checks": checks}


# ------------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true",
                    help="d183/FCI only, 50 permutations, 200 bootstraps")
    ap.add_argument("--out", default=str(OUT_DIR / "cv_scheme_comparison.json"))
    args = ap.parse_args()
    n_perm = 50 if args.smoke else 1000
    n_boot = 200 if args.smoke else 2000
    pops = {"FIVE_COHORT_INTERNAL": POPS["FIVE_COHORT_INTERNAL"]} if args.smoke else POPS
    cuts = {"d183": 183.0} if args.smoke else CUTS

    d = load()
    res: dict = {
        "analysis_id": "track_b_forensics_workstream_c_cv_schemes",
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
        "consumes_commit": "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2",
        "estimator": {"family": "L2 logistic regression", "C": C_FIXED,
                      "solver": "lbfgs", "max_iter": 5000, "random_state": SEED,
                      "normalization": "fold-contained train z-score (ddof=1)",
                      "hyperparameter_tuning": "NONE",
                      "v2_v3_coefficients_read": False},
        "primary_metric": "within_cohort_auc_event_weighted_mean (v1.1 headline metric)",
        "v3_receipt_oof_auc": V3_RECEIPT_OOF_AUC,
        "n_perm": n_perm, "n_boot": n_boot,
        "schemes": {},
    }

    for pop_name, pop_col in pops.items():
        res["schemes"][pop_name] = {}
        for cut_key in cuts:
            s = subset(d, pop_col, cut_key)
            X, y, cohort, platform = s["X_raw"], s["y"], s["cohort"], s["platform"]
            cell = {"n": int(y.size), "events": int(y.sum()),
                    "prevalence": float(y.mean()),
                    "n_dropped_indeterminate_at_this_cut": s["n_dropped_indeterminate"]}

            # --- scheme 5: fourteen-gene LOCO reproduction (all cuts)
            r5 = loco(X, y, cohort, platform)
            cell["scheme5_fourteen_gene_loco"] = {
                "within_cohort_auc_event_weighted_mean": r5["within_cohort_auc_event_weighted_mean"],
                "within_cohort_auc_unweighted_mean": r5["within_cohort_auc_unweighted_mean"],
                "pooled_across_folds": r5["pooled_across_folds"],
                "per_cohort": r5["per_cohort"],
            }
            if cut_key == "d183":
                cell["scheme5_fourteen_gene_loco"]["bootstrap"] = bootstrap_within_cohort(r5, n_boot)
                cell["scheme5_fourteen_gene_loco"]["permutation"] = permutation_p_loco(
                    X, y, cohort, platform,
                    r5["within_cohort_auc_event_weighted_mean"], n_perm)
                # --- schemes 1+2: prohibited pooled CV (d183 only)
                cell["scheme1_pooled_stratified_10fold"] = pooled_stratified_cv(
                    X, y, cohort, platform, n_perm=n_perm)
                cell["scheme2_pooled_cohort_identity_only"] = {
                    "auc_cohort_identity_only": cell["scheme1_pooled_stratified_10fold"]["auc"]["cohort_only"],
                    "auc_platform_identity_only": cell["scheme1_pooled_stratified_10fold"]["auc"]["platform_only"],
                    "note": "identical to scheme-1 cohort/platform arms; isolated for clarity",
                }
                # --- scheme 3: LOCO cohort-balanced (d183 only)
                r3 = loco(X, y, cohort, platform, cohort_balanced=True)
                cell["scheme3_loco_cohort_balanced"] = {
                    "within_cohort_auc_event_weighted_mean": r3["within_cohort_auc_event_weighted_mean"],
                    "pooled_across_folds": r3["pooled_across_folds"],
                    "per_cohort": {k: {"auc_panel": v["auc_panel"], "events_test": v["events_test"]}
                                   for k, v in r3["per_cohort"].items()},
                    "bootstrap": bootstrap_within_cohort(r3, n_boot),
                    "weighting": "sample_weight = 1/n_training_cohort, rescaled to sum n_train",
                }
                # --- schemes 6/7: selection counterfactuals (d183 only)
                r6 = loco(X, y, cohort, platform, select_within_fold=True)
                g_global = _select_repo_rule(X, y, k=5)
                r7 = loco(X, y, cohort, platform, genes=[PANEL14[j] for j in g_global])
                r6r = loco(X, y, cohort, platform, select_within_fold=True, repo_full=True)
                r7r = loco(X, y, cohort, platform, genes=[PANEL14[j] for j in g_global],
                           repo_full=True)
                perm6 = permutation_p_loco(X, y, cohort, platform,
                                           r6["within_cohort_auc_event_weighted_mean"],
                                           n_perm, select_within_fold=True)
                contract = set(FIVE_V3)
                n_match = sum(1 for f in (r6r["fold_selections"] or {}).values()
                              if set(f) == contract)
                cell["scheme6_select_within_fold_loco"] = {
                    "within_cohort_auc_event_weighted_mean": r6["within_cohort_auc_event_weighted_mean"],
                    "pooled_across_folds": r6["pooled_across_folds"],
                    "per_cohort": {k: {"auc_panel": v["auc_panel"], "events_test": v["events_test"]}
                                   for k, v in r6["per_cohort"].items()},
                    "fold_selections": r6["fold_selections"],
                    "bootstrap": bootstrap_within_cohort(r6, n_boot),
                    "permutation": perm6,
                }
                cell["scheme7_select_global_then_loco"] = {
                    "within_cohort_auc_event_weighted_mean": r7["within_cohort_auc_event_weighted_mean"],
                    "pooled_across_folds": r7["pooled_across_folds"],
                    "per_cohort": {k: {"auc_panel": v["auc_panel"], "events_test": v["events_test"]}
                                   for k, v in r7["per_cohort"].items()},
                    "globally_selected_genes": [PANEL14[j] for j in g_global],
                    "bootstrap": bootstrap_within_cohort(r7, n_boot),
                }
                cell["scheme6r_repo_rule_full_replica"] = {
                    "within_cohort_auc_event_weighted_mean": r6r["within_cohort_auc_event_weighted_mean"],
                    "pooled_across_folds": r6r["pooled_across_folds"],
                    "fold_selections": r6r["fold_selections"],
                    "n_folds_reselecting_contract_set": n_match,
                }
                cell["scheme7r_repo_rule_full_replica"] = {
                    "within_cohort_auc_event_weighted_mean": r7r["within_cohort_auc_event_weighted_mean"],
                    "pooled_across_folds": r7r["pooled_across_folds"],
                }
                opt = (r7["within_cohort_auc_event_weighted_mean"]
                       - r6["within_cohort_auc_event_weighted_mean"])
                opt_r = (r7r["within_cohort_auc_event_weighted_mean"]
                         - r6r["within_cohort_auc_event_weighted_mean"])
                cell["selection_optimism"] = {
                    "v11_estimator_arm": {"scheme7_minus_scheme6": opt,
                                          "exceeds_repo_tolerance_0_02": bool(opt > MAX_TOLERATED_OPTIMISM)},
                    "repo_full_replica_arm": {"scheme7r_minus_scheme6r": opt_r,
                                              "exceeds_repo_tolerance_0_02": bool(opt_r > MAX_TOLERATED_OPTIMISM)},
                    "repo_gates": {"MAX_TOLERATED_OPTIMISM": MAX_TOLERATED_OPTIMISM,
                                   "MIN_FOLDS_SELECTING_CONTRACT_SET": MIN_FOLDS_SELECTING_CONTRACT_SET},
                }

            # --- scheme 4: frozen v3 five (all cuts)
            r4 = loco(X, y, cohort, platform, genes=FIVE_V3)
            cell["scheme4_frozen_five_loco"] = {
                "within_cohort_auc_event_weighted_mean": r4["within_cohort_auc_event_weighted_mean"],
                "pooled_across_folds": r4["pooled_across_folds"],
                "per_cohort": {k: {"auc_panel": v["auc_panel"], "events_test": v["events_test"]}
                               for k, v in r4["per_cohort"].items()},
            }
            if cut_key == "d183":
                cell["scheme4_frozen_five_loco"]["bootstrap"] = bootstrap_within_cohort(r4, n_boot)
                cell["scheme4_frozen_five_loco"]["permutation"] = permutation_p_loco(
                    X, y, cohort, platform,
                    r4["within_cohort_auc_event_weighted_mean"], n_perm, genes=FIVE_V3)

            res["schemes"][pop_name][cut_key] = cell

    # endpoint-filter optimism: spread of scheme-4/5 wmean across cuts
    efo = {}
    for pop_name in res["schemes"]:
        efo[pop_name] = {}
        for scheme in ("scheme4_frozen_five_loco", "scheme5_fourteen_gene_loco"):
            vals = {c: res["schemes"][pop_name][c][scheme]["within_cohort_auc_event_weighted_mean"]
                    for c in res["schemes"][pop_name]}
            ns = {c: {"n": res["schemes"][pop_name][c]["n"],
                      "events": res["schemes"][pop_name][c]["events"]}
                  for c in res["schemes"][pop_name]}
            efo[pop_name][scheme] = {
                "wmean_auc_by_cut": vals, "n_events_by_cut": ns,
                "spread_max_minus_min": float(max(vals.values()) - min(vals.values())),
            }
    res["endpoint_filter_optimism"] = efo

    # reproduction check vs committed findings (full run only)
    if not args.smoke and COMMITTED_FINDINGS.exists():
        committed = json.loads(COMMITTED_FINDINGS.read_text())
        recomputed = {pop: {cut: {"loco": res["schemes"][pop][cut]["scheme5_fourteen_gene_loco"]
                                  | {"per_cohort": res["schemes"][pop][cut]["scheme5_fourteen_gene_loco"]["per_cohort"]},
                                  "bootstrap": res["schemes"][pop][cut]["scheme5_fourteen_gene_loco"].get("bootstrap"),
                                  "permutation": res["schemes"][pop][cut]["scheme5_fourteen_gene_loco"].get("permutation"),
                                  "prohibited": res["schemes"][pop][cut].get("scheme1_pooled_stratified_10fold")}
                            for cut in CUTS} for pop in POPS}
        res["scheme5_reproduction_check_vs_committed_findings"] = reproduction_check(recomputed, committed)

    # repo's own audit gate (full run only)
    if not args.smoke:
        res["repo_own_selection_audit_gate"] = run_repo_audit_gate(d)

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=1))
    print(f"wrote {out_path}")
    if not args.smoke and "scheme5_reproduction_check_vs_committed_findings" in res:
        chk = res["scheme5_reproduction_check_vs_committed_findings"]
        print(f"reproduction: {chk['n_pass']}/{chk['n_checks']} PASS, max_abs_diff={chk['max_abs_diff']:.3e}")
    for pop in res["schemes"]:
        c = res["schemes"][pop]["d183"]
        print(f"[{pop} d183] pooled panel {c['scheme1_pooled_stratified_10fold']['auc']['panel']:.4f} "
              f"| cohort-only pooled {c['scheme2_pooled_cohort_identity_only']['auc_cohort_identity_only']:.4f} "
              f"| 14g LOCO {c['scheme5_fourteen_gene_loco']['within_cohort_auc_event_weighted_mean']:.4f} "
              f"| frozen5 LOCO {c['scheme4_frozen_five_loco']['within_cohort_auc_event_weighted_mean']:.4f} "
              f"| sel-within {c['scheme6_select_within_fold_loco']['within_cohort_auc_event_weighted_mean']:.4f} "
              f"| sel-global {c['scheme7_select_global_then_loco']['within_cohort_auc_event_weighted_mean']:.4f} "
              f"| optimism {c['selection_optimism']['v11_estimator_arm']['scheme7_minus_scheme6']:+.4f}")


if __name__ == "__main__":
    main()
