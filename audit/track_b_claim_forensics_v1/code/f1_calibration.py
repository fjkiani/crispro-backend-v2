#!/usr/bin/env python3
"""Workstream F — discrimination vs calibration; Brier-target reproduction.

The original Track B claim shipped a Brier of 0.22715 with verdict
CALIBRATED_RUO and never persisted OOF predictions. This driver:
 1. Regenerates OOF predictions (14-gene L2 logistic, LOCO, both populations,
    all 5 endpoint cuts, both normalization modes) and PERSISTS them with
    sample IDs — the artifact the original pipeline never wrote.
 2. Full calibration suite per cell: AUROC, AUPRC (+ cluster-bootstrap CIs),
    Brier, prevalence-baseline Brier, BSS, calibration intercept/slope,
    reliability curve, sens/spec/PPV/NPV at threshold 0.5 and at the
    prevalence-matched threshold, decision-curve net benefit 0.05-0.40.
 3. Reproduces the committed aggregate d183 Brier targets two ways:
    from regenerated OOF and from committed per-cohort values (n-weighted).
       internal  : 0.08536 / 0.08331 / -0.0247  (model / baseline / BSS)
       canonical : 0.09003 / 0.08520 / -0.0567

Outputs: calibration_brier_analysis.json, oof_predictions_v1_1.csv,
         fig_reliability_d183.png, fig_dca_d183.png
RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import json
import pathlib
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (roc_auc_score, average_precision_score,
                             brier_score_loss)
import os

plt.rcParams["font.family"] = ["Liberation Sans", "Arimo", "DejaVu Sans"]

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
V1 = REPO / "data" / "track_b_public_v1"
V11 = REPO / "data" / "track_b_public_v1_1"
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
RESULTS = pathlib.Path(os.environ.get("TRACK_B_RESULTS", "/mnt/results/track_b_forensics_v1"))

_SVG_ID_RE = re.compile(r"[mp][0-9a-f]{9,}")


def _savefig_deterministic(fig, stem):
    """Save PNG + SVG with deterministic SVG element ids (matplotlib's default
    m<9-hex> marker ids are uuid4-random per process)."""
    fig.savefig(OUT / f"{stem}.png", dpi=200)
    fig.savefig(OUT / f"{stem}.svg")
    p = OUT / f"{stem}.svg"
    seen: dict[str, str] = {}

    def _sub(m):
        tok = m.group(0)
        if tok not in seen:
            seen[tok] = f"{tok[0]}{len(seen) + 1:09d}"
        return seen[tok]

    p.write_text(_SVG_ID_RE.sub(_sub, p.read_text()))
CONSUMES = "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2"

PANEL14 = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN", "PALB2", "BRCA1", "BRCA2",
           "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS"]
CUTS = {"d91_25": 91.25, "d152_5": 152.5, "d183": 183.0,
        "d213_5": 213.5, "d365_25": 365.25}
POPS = {"FIVE_COHORT_INTERNAL": "in_population_five_cohort_internal",
        "CURATED_OVARIAN_CANONICAL_COMPATIBLE":
        "in_population_curated_ovarian_canonical_compatible"}
SEED = 20260815
C_FIXED = 1.0
N_BOOT = 2000

# committed aggregate d183 Brier targets (model / prevalence baseline / BSS)
TARGETS = {"FIVE_COHORT_INTERNAL": (0.08536, 0.08331, -0.0247),
           "CURATED_OVARIAN_CANONICAL_COMPATIBLE": (0.09003, 0.08520, -0.0567)}


def _tab(path):
    t = pq.read_table(path)
    return {c: t.column(c).to_pylist() for c in t.column_names}


def load():
    man = _tab(V11 / "cohort_sample_manifest_v1_1.parquet")
    raw = _tab(V1 / "track_b_14gene_expression.parquet")
    resc = _tab(V11 / "track_b_14gene_expression_canonical_rescaled.parquet")
    assert man["public_sample_id"] == raw["public_sample_id"] == resc["public_sample_id"]
    n = len(man["public_sample_id"])
    X_raw = np.array([[raw[g][i] for g in PANEL14] for i in range(n)], dtype=float)
    X_res = np.array([[resc[g][i] for g in PANEL14] for i in range(n)], dtype=float)
    return {"ids": man["public_sample_id"], "cohort": np.array(man["cohort_accession"]),
            "X_raw": X_raw, "X_res": X_res, "man": man}


def _fit_predict(Xtr, ytr, Xte):
    if len(np.unique(ytr)) < 2:
        return np.full(len(Xte), float(ytr.mean()))
    m = LogisticRegression(penalty="l2", C=C_FIXED, max_iter=5000,
                           solver="lbfgs", random_state=SEED)
    m.fit(Xtr, ytr)
    return m.predict_proba(Xte)[:, 1]


def _zscore_fold(Xtr, Xte):
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0, ddof=1)
    sd = np.where(sd > 0, sd, 1.0)
    return (Xtr - mu) / sd, (Xte - mu) / sd


def oof_loco(X, y, cohort, mode):
    """Return per-sample OOF predictions AND the per-fold train-prevalence
    baseline predictions (aligned to y order). The committed aggregate Brier
    baseline is the fold-train-prevalence baseline, n-weighted across folds."""
    p = np.full(len(y), np.nan)
    p_prev = np.full(len(y), np.nan)
    for held in sorted(set(cohort)):
        te = cohort == held
        tr = ~te
        if mode == "fold_contained_train_zscore":
            Xtr, Xte = _zscore_fold(X[tr], X[te])
        else:
            Xtr, Xte = X[tr], X[te]
        p[te] = _fit_predict(Xtr, y[tr], Xte)
        p_prev[te] = float(y[tr].mean())
    return p, p_prev


def calibration_intercept_slope(y, p):
    """Logistic recalibration: y ~ 1 + logit(p). intercept~0 & slope~1 = calibrated."""
    z = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
    m = LogisticRegression(penalty=None, solver="lbfgs", max_iter=5000)
    m.fit(z.reshape(-1, 1), y)
    return float(m.intercept_[0]), float(m.coef_[0][0])


def reliability_bins(y, p, n_bins=10):
    qs = np.quantile(p, np.linspace(0, 1, n_bins + 1))
    qs[0], qs[-1] = -1e-9, 1 + 1e-9
    rows = []
    for i in range(n_bins):
        m = (p > qs[i]) & (p <= qs[i + 1])
        if m.sum():
            rows.append({"bin": i, "n": int(m.sum()),
                         "mean_predicted": float(p[m].mean()),
                         "observed_fraction": float(y[m].mean())})
    return rows


def dca(y, p, grid):
    n = len(y)
    nb = []
    for pt in grid:
        pred = p >= pt
        tp = float(((pred == 1) & (y == 1)).sum())
        fp = float(((pred == 1) & (y == 0)).sum())
        nb.append((tp / n) - (fp / n) * (pt / (1 - pt)))
    prev = y.mean()
    nb_all = [prev - (1 - prev) * (pt / (1 - pt)) for pt in grid]
    return np.array(nb), np.array(nb_all)


def confusion_at(y, p, thr):
    pred = (p >= thr).astype(int)
    tp = int(((pred == 1) & (y == 1)).sum()); fp = int(((pred == 1) & (y == 0)).sum())
    tn = int(((pred == 0) & (y == 0)).sum()); fn = int(((pred == 0) & (y == 1)).sum())
    return {"threshold": float(thr), "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "sensitivity": tp / (tp + fn) if tp + fn else None,
            "specificity": tn / (tn + fp) if tn + fp else None,
            "ppv": tp / (tp + fp) if tp + fp else None,
            "npv": tn / (tn + fn) if tn + fn else None}


def cluster_boot_metric(y, p, cohort, metric, n_boot=N_BOOT):
    """Cluster bootstrap over cohorts of a pooled-OOF metric."""
    rng = np.random.default_rng(SEED)
    cl = sorted(set(cohort))
    vals = []
    for _ in range(n_boot):
        draw = rng.choice(cl, size=len(cl), replace=True)
        idx = np.concatenate([np.where(cohort == c)[0] for c in draw])
        yy, pp = y[idx], p[idx]
        if len(np.unique(yy)) < 2:
            continue
        vals.append(metric(yy, pp))
    q = np.percentile(vals, [2.5, 97.5])
    return [float(q[0]), float(q[1])]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    d = load()
    man = d["man"]
    cells = {}
    pred_frames = []

    for pop, col in POPS.items():
        in_pop = np.array(man[col], dtype=bool)
        for ck in CUTS:
            cls = np.array(man[f"endpoint_class_{ck}"])
            keep = in_pop & ((cls == "RESISTANT") | (cls == "SENSITIVE"))
            y = (cls[keep] == "RESISTANT").astype(int)
            cohort = d["cohort"][keep]
            ids = [i for i, k in zip(d["ids"], keep) if k]
            for mode, X in (("fold_contained_train_zscore", d["X_raw"][keep]),
                            ("within_cohort_canonical_rescaled", d["X_res"][keep])):
                p, p_prev = oof_loco(X, y, cohort, mode)
                prev = float(y.mean())
                brier = float(brier_score_loss(y, p))
                brier_base = float(brier_score_loss(y, p_prev))  # fold-train-prevalence baseline (committed definition)
                bss = 1.0 - brier / brier_base
                ci_int, ci_slope = calibration_intercept_slope(y, p)
                thr_prev = float(np.quantile(p, 1 - prev))
                key = f"{pop}__{ck}__{mode}"
                cells[key] = {
                    "population": pop, "endpoint_cut": ck, "normalization": mode,
                    "n": int(len(y)), "events": int(y.sum()), "prevalence": prev,
                    "auroc": float(roc_auc_score(y, p)),
                    "auroc_ci95_cluster_boot": cluster_boot_metric(y, p, cohort, roc_auc_score),
                    "auprc": float(average_precision_score(y, p)),
                    "auprc_ci95_cluster_boot": cluster_boot_metric(y, p, cohort, average_precision_score),
                    "auprc_prevalence_baseline": prev,
                    "brier": brier, "brier_prevalence_baseline": brier_base, "bss": bss,
                    "calibration_intercept": ci_int, "calibration_slope": ci_slope,
                    "reliability_bins": reliability_bins(y, p),
                    "confusion_at_0_5": confusion_at(y, p, 0.5),
                    "confusion_at_prevalence_matched": confusion_at(y, p, thr_prev),
                }
                pred_frames.append(pd.DataFrame({
                    "public_sample_id": ids, "population": pop, "endpoint_cut": ck,
                    "normalization": mode, "y_true": y, "oof_pred": p,
                    "oof_pred_prevalence_baseline": p_prev,
                    "cohort": cohort}))

    # ---- persist OOF predictions (the artifact the original never shipped) --
    preds = pd.concat(pred_frames, ignore_index=True)
    preds.to_csv(OUT / "oof_predictions_v1_1.csv", index=False)

    # ---- d183 aggregate Brier reproduction ----------------------------------
    committed = json.loads(pathlib.Path(os.environ.get("TRACK_B_COMMITTED_FINDINGS", "/mnt/results/track_b_findings_v1_1/findings_loco.json")).read_text())
    repro = {}
    for pop in POPS:
        # (a) from regenerated OOF (foldz mode)
        cell = cells[f"{pop}__d183__fold_contained_train_zscore"]
        regen = (round(cell["brier"], 5), round(cell["brier_prevalence_baseline"], 5),
                 round(cell["bss"], 4))
        # (b) from committed per-cohort values, n-weighted
        pc = committed["cells"][f"{pop}__d183"]["modes"]["fold_contained_train_zscore"]["per_cohort"]
        n = np.array([v["n_test"] for v in pc.values()], dtype=float)
        bb = np.array([v["brier_panel"] for v in pc.values()])
        bp = np.array([v["brier_prevalence_only"] for v in pc.values()])
        from_committed = (round(float((bb * n).sum() / n.sum()), 5),
                          round(float((bp * n).sum() / n.sum()), 5),
                          round(1 - float((bb * n).sum() / (bp * n).sum()), 4))
        tgt = TARGETS[pop]
        repro[pop] = {
            "target_model_baseline_bss": list(tgt),
            "from_regenerated_oof": list(regen),
            "from_committed_per_cohort_n_weighted": list(from_committed),
            "regenerated_matches_target": (np.allclose(regen[0], tgt[0], atol=5e-4)
                                           and np.allclose(regen[1], tgt[1], atol=5e-4)
                                           and np.allclose(regen[2], tgt[2], atol=5e-3)),
            "committed_n_weighted_matches_target": (np.allclose(from_committed[0], tgt[0], atol=5e-4)
                                                    and np.allclose(from_committed[1], tgt[1], atol=5e-4)
                                                    and np.allclose(from_committed[2], tgt[2], atol=5e-3)),
        }

    # ---- figures (d183, foldz, both populations) -----------------------------
    fig_paths = {}
    grid = np.linspace(0.05, 0.40, 36)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6))
    for ax, pop in zip(axes, POPS):
        cell = cells[f"{pop}__d183__fold_contained_train_zscore"]
        rb = cell["reliability_bins"]
        ax.plot([0, 1], [0, 1], ls="--", lw=1, color="0.6", label="ideal")
        ax.plot([r["mean_predicted"] for r in rb], [r["observed_fraction"] for r in rb],
                "o-", color="#0279EE", label="14-gene LOCO OOF")
        ax.axhline(cell["prevalence"], ls=":", lw=1, color="#FF9400",
                   label=f"prevalence {cell['prevalence']:.3f}")
        ax.set_xlabel("mean predicted risk (decile bins)")
        ax.set_ylabel("observed resistant fraction")
        ax.set_title(pop.replace("_", " ").title() + " — d183")
        ax.set_xlim(0, max(0.6, ax.get_xlim()[1])); ax.set_ylim(0, 1)
        ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    _savefig_deterministic(fig, "fig_reliability_d183")
    plt.close(fig)
    fig_paths["reliability"] = "fig_reliability_d183.png"

    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True)
    for ax, pop in zip(axes, POPS):
        ck = f"{pop}__d183__fold_contained_train_zscore"
        # recover y, p from the persisted frame
        sub = preds[(preds.population == pop) & (preds.endpoint_cut == "d183")
                    & (preds.normalization == "fold_contained_train_zscore")]
        y = sub["y_true"].to_numpy(int); p = sub["oof_pred"].to_numpy(float)
        nb, nb_all = dca(y, p, grid)
        ax.plot(grid, nb, color="#0279EE", label="14-gene model")
        ax.plot(grid, nb_all, color="#FF9400", label="treat all")
        ax.axhline(0, color="0.6", ls="--", lw=1, label="treat none")
        ax.set_xlabel("threshold probability")
        ax.set_ylabel("net benefit")
        ax.set_title(pop.replace("_", " ").title() + " — d183")
        ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    _savefig_deterministic(fig, "fig_dca_d183")
    plt.close(fig)
    fig_paths["dca"] = "fig_dca_d183.png"

    res = {"analysis_id": "track_b_forensics_workstream_f_calibration_brier",
           "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
           "consumes_commit": CONSUMES,
           "oof_predictions_persisted": "oof_predictions_v1_1.csv",
           "n_oof_rows": int(len(preds)),
           "cells": cells,
           "d183_brier_target_reproduction": repro,
           "figures": fig_paths,
           "headline_context": {
               "original_claim_brier": 0.22715163413648767,
               "original_claim_prevalence_baseline_brier": 0.09030873123537216,
               "original_claim_ratio": 2.515278766838846,
               "reading": ("The original receipt's own arithmetic shows the model Brier "
                           "2.5153x WORSE than the prevalence baseline; the v1.1 LOCO OOF "
                           "reproduction quantifies the same failure on derivable data."),
           }}
    (OUT / "calibration_brier_analysis.json").write_text(json.dumps(res, indent=1))
    for f in ("calibration_brier_analysis.json", "oof_predictions_v1_1.csv",
              "fig_reliability_d183.png", "fig_dca_d183.png"):
        (RESULTS / f).write_bytes((OUT / f).read_bytes())
    print("cells:", len(cells), "| OOF rows:", len(preds))
    for pop in POPS:
        r = repro[pop]
        print(f"{pop}: regen {r['from_regenerated_oof']} vs target {r['target_model_baseline_bss']} "
              f"-> regen match {r['regenerated_matches_target']}, committed match {r['committed_n_weighted_matches_target']}")
    d183 = cells["FIVE_COHORT_INTERNAL__d183__fold_contained_train_zscore"]
    print(f"FCI d183 foldz: AUROC {d183['auroc']:.4f} {d183['auroc_ci95_cluster_boot']} | "
          f"Brier {d183['brier']:.5f} vs base {d183['brier_prevalence_baseline']:.5f} | BSS {d183['bss']:.4f} | "
          f"cal int {d183['calibration_intercept']:.3f} slope {d183['calibration_slope']:.3f}")


if __name__ == "__main__":
    main()
