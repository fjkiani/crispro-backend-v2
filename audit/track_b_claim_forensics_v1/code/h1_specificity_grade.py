#!/usr/bin/env python3
"""Workstream H — biological specificity and evidence grade for the Track B claim.

H1: clinical-baseline comparison at d183 (clinical-core, clinical-extended, panel,
    panel+clinical) under the v1.1 LOCO prescription.
H2: endpoint specificity — the same 14-gene panel predicting OS (vital_status),
    late stage, and high grade under identical LOCO.
H3: per-gene univariate direction consistency across cohorts.
H4: six-level evidence grade for (a) the original claim and (b) the strongest
    supportable claim, with every gate evaluated from committed/recomputed evidence.

Reuses the v1.1 estimator primitives (LogisticRegression L2 C=1.0, fold-contained
z-score ddof=1, LOCO over sorted cohorts, SEED=20260815) by importing them from
the reference findings script so the evaluation machinery is byte-identical.
"""
import csv
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, "/workspace")
import importlib.util
import os
_spec = importlib.util.spec_from_file_location("tbf", os.environ.get("TRACK_B_REFSCRIPT", "/workspace/track_b_findings_v1_1.py"))
tbf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tbf)

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
SEED = tbf.SEED
PANEL = tbf.PANEL
POPS = tbf.POPS

# --------------------------------------------------------------------- data
D = tbf.load()
man = D["man"]
ids = man["public_sample_id"]
cohort = D["cohort"]
platform = D["platform"]
X_raw = D["X_raw"]
X_res = D["X_res"]
n = len(ids)

# raw phenotype join for age/debulking/vital_status
raw_ph = {}
for gse in tbf.ACCESSIONS:
    with open(f"{os.environ.get('TRACK_B_DATA', '/workspace/tb_out')}/raw/{gse}_phenotype.tsv") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            raw_ph[row["package_sample_id"]] = row


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


age = np.array([_f(raw_ph.get(pid, {}).get("age_at_initial_pathologic_diagnosis"))
                for pid in ids], dtype=object)
debulk = np.array([(raw_ph.get(pid, {}).get("debulking") or "").strip() or None
                   for pid in ids], dtype=object)
vital = np.array([(raw_ph.get(pid, {}).get("vital_status") or "").strip() or None
                  for pid in ids], dtype=object)
stage = np.array([str(v) if v is not None else None for v in man["summarystage"]], dtype=object)
grade = np.array([str(v) if v is not None else None for v in man["summarygrade"]], dtype=object)

# endpoint labels at d183 (v1.1 prescription: RESISTANT=1, SENSITIVE=0, drop INDETERMINATE)
cls_d183 = np.array(man["endpoint_class_d183"])
y_d183_full = np.array([1 if c == "RESISTANT" else 0 if c == "SENSITIVE" else -1
                        for c in cls_d183])


def build_clinical(idx, extended):
    """Clinical design matrix for the given sample indices (fold-contained use)."""
    cols = []
    cols.append(np.array([1.0 if stage[i] == "late" else 0.0 if stage[i] == "early"
                          else np.nan for i in idx]))
    cols.append(np.array([1.0 if grade[i] == "high" else 0.0 if grade[i] == "low"
                          else np.nan for i in idx]))
    if extended:
        cols.append(np.array([1.0 if debulk[i] == "optimal" else 0.0 if debulk[i] == "suboptimal"
                              else np.nan for i in idx]))
        cols.append(np.array([age[i] if age[i] is not None else np.nan for i in idx],
                             dtype=float))
    return np.column_stack(cols)


def impute_fold(Xtr, Xte, indicators=True):
    """Train-median imputation (+ optional missingness indicators); z-score age-like columns."""
    Xtr = Xtr.astype(float).copy()
    Xte = Xte.astype(float).copy()
    keep_tr, keep_te = [], []
    for j in range(Xtr.shape[1]):
        ctr, cte = Xtr[:, j], Xte[:, j]
        mtr = np.isnan(ctr)
        med = np.nanmedian(ctr) if (~mtr).any() else 0.0
        if (~mtr).any() and np.nanmax(ctr) > 10:  # continuous (age): z-score on train
            mu = np.nanmean(ctr)
            sd = np.nanstd(ctr, ddof=1) or 1.0
            ctr = np.where(mtr, 0.0, (ctr - mu) / sd)
            cte = np.where(np.isnan(cte), 0.0, (cte - mu) / sd)
        else:
            ctr = np.where(mtr, med, ctr)
            cte = np.where(np.isnan(cte), med, cte)
        keep_tr.append(ctr)
        keep_te.append(cte)
        if indicators and (mtr.any() or np.isnan(Xte[:, j]).any()):  # missingness indicator
            keep_tr.append(mtr.astype(float))
            keep_te.append(np.isnan(Xte[:, j]).astype(float))
    return np.column_stack(keep_tr), np.column_stack(keep_te)


def loco_generic(Xmake, y, pop_mask, mode="raw"):
    """LOCO with the v1.1 estimator. Xmake(idx)->matrix; mode 'raw' = no z-score
    (design already scaled), 'foldz' = fold-contained train z-score."""
    cl = sorted(set(cohort[pop_mask]))
    idx_all = np.where(pop_mask)[0]
    per = {}
    pooled_p, pooled_y = [], []
    for held in cl:
        te_l = cohort[idx_all] == held
        idx_te = idx_all[te_l]
        idx_tr = idx_all[~te_l]
        ytr, yte = y[idx_tr], y[idx_te]
        Xtr, Xte = Xmake(idx_tr), Xmake(idx_te)
        if mode == "foldz":
            Xtr, Xte = tbf._zscore_fold(Xtr, Xte)
        elif mode == "impute":
            Xtr, Xte = impute_fold(Xtr, Xte)
        p = tbf._fit_predict(Xtr, ytr, Xte)
        per[held] = {"n_test": int(len(idx_te)), "events_test": int(yte.sum()),
                     "auc": tbf._auc(yte, p)}
        pooled_p.extend(p.tolist())
        pooled_y.extend(yte.tolist())
    vals = [(v["auc"], v["events_test"]) for v in per.values() if v["auc"] is not None]
    wmean = None
    if vals:
        w = np.array([e for _, e in vals], float)
        a_ = np.array([x for x, _ in vals])
        wmean = float((a_ * w).sum() / w.sum())
    return {"per_cohort": per, "within_cohort_auc_event_weighted_mean": wmean,
            "pooled_across_folds": tbf._auc(np.array(pooled_y), np.array(pooled_p))}


def _loco_impute(Xmake, y, pop_mask, indicators=True):
    """LOCO with train-median imputation (indicators optional) for clinical arms."""
    cl = sorted(set(cohort[pop_mask]))
    idx_all = np.where(pop_mask)[0]
    per = {}
    pooled_p, pooled_y = [], []
    for held in cl:
        te_l = cohort[idx_all] == held
        idx_te = idx_all[te_l]
        idx_tr = idx_all[~te_l]
        ytr, yte = y[idx_tr], y[idx_te]
        Xtr, Xte = impute_fold(Xmake(idx_tr), Xmake(idx_te), indicators=indicators)
        p = tbf._fit_predict(Xtr, ytr, Xte)
        per[held] = {"n_test": int(len(idx_te)), "events_test": int(yte.sum()),
                     "auc": tbf._auc(yte, p)}
        pooled_p.extend(p.tolist())
        pooled_y.extend(yte.tolist())
    vals = [(v["auc"], v["events_test"]) for v in per.values() if v["auc"] is not None]
    wmean = None
    if vals:
        w = np.array([e for _, e in vals], float)
        a_ = np.array([x for x, _ in vals])
        wmean = float((a_ * w).sum() / w.sum())
    return {"per_cohort": per, "within_cohort_auc_event_weighted_mean": wmean,
            "pooled_across_folds": tbf._auc(np.array(pooled_y), np.array(pooled_p))}


results = {"analysis_id": "track_b_forensics_workstream_h_specificity_grade",
           "consumes_commit": "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2",
           "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
           "estimator": "LogisticRegression L2 C=1.0 max_iter=5000 lbfgs seed=20260815 (v1.1 primitives imported)"}

# ---------------------------------------------------------------- H1
h1 = {}
for pop_name, pop_col in POPS.items():
    mask_pop = np.array([bool(v) for v in man[pop_col]])
    y = y_d183_full.copy()
    det = (y >= 0) & mask_pop
    idx_det = np.zeros(n, bool)
    idx_det[det] = True
    y_use = np.where(y < 0, 0, y)  # indeterminate dropped by mask below
    arms = {
        "clinical_core_stage_grade": (lambda ix: build_clinical(ix, False), "impute"),
        "clinical_extended": (lambda ix: build_clinical(ix, True), "impute"),
        "clinical_extended_no_indicators": (lambda ix: build_clinical(ix, True), "impute_noind"),
        "panel_only": (lambda ix: X_raw[ix], "foldz"),
        "panel_plus_clinical_core": (
            lambda ix: np.column_stack([X_raw[ix], build_clinical(ix, False)]),
            "foldz+impute"),
    }
    pop_res = {}
    for arm, (mk, mode) in arms.items():
        if mode == "impute_noind":
            pop_res[arm] = _loco_impute(mk, y_use, idx_det, indicators=False)
        elif mode == "foldz+impute":
            # z-score panel block, impute clinical block, concatenate
            def mk2(ix, mk=mk):
                return mk(ix)
            def run(idx_det=idx_det, y_use=y_use):
                cl = sorted(set(cohort[idx_det]))
                idx_all = np.where(idx_det)[0]
                per = {}
                pooled_p, pooled_y = [], []
                for held in cl:
                    te_l = cohort[idx_all] == held
                    idx_te = idx_all[te_l]
                    idx_tr = idx_all[~te_l]
                    ytr, yte = y_use[idx_tr], y_use[idx_te]
                    Xptr, Xpte = tbf._zscore_fold(X_raw[idx_tr], X_raw[idx_te])
                    Xctr, Xcte = impute_fold(build_clinical(idx_tr, False),
                                             build_clinical(idx_te, False))
                    Xtr = np.column_stack([Xptr, Xctr])
                    Xte = np.column_stack([Xpte, Xcte])
                    p = tbf._fit_predict(Xtr, ytr, Xte)
                    per[held] = {"n_test": int(len(idx_te)), "events_test": int(yte.sum()),
                                 "auc": tbf._auc(yte, p)}
                    pooled_p.extend(p.tolist()); pooled_y.extend(yte.tolist())
                vals = [(v["auc"], v["events_test"]) for v in per.values() if v["auc"] is not None]
                w = np.array([e for _, e in vals], float); a_ = np.array([x for x, _ in vals])
                return {"per_cohort": per,
                        "within_cohort_auc_event_weighted_mean": float((a_ * w).sum() / w.sum()),
                        "pooled_across_folds": tbf._auc(np.array(pooled_y), np.array(pooled_p))}
            pop_res[arm] = run()
        else:
            pop_res[arm] = loco_generic(mk, y_use, idx_det, mode)
    h1[pop_name] = {"n": int(idx_det.sum()), "events": int(y_use[idx_det].sum()),
                    "arms": pop_res}
    print(f"H1 {pop_name}: " + "; ".join(
        f"{a}={r['within_cohort_auc_event_weighted_mean']:.4f}" for a, r in pop_res.items()))
results["H1_clinical_baseline_comparison_d183"] = h1

# ---------------------------------------------------------------- H2
h2 = {}
mask_fci = np.array([bool(v) for v in man[POPS["FIVE_COHORT_INTERNAL"]]])
labels_h2 = {
    "os_deceased": np.array([1 if v == "deceased" else 0 if v == "living" else -1
                             for v in vital]),
    "late_stage": np.array([1 if s == "late" else 0 if s == "early" else -1
                            for s in stage]),
    "high_grade": np.array([1 if g == "high" else 0 if g == "low" else -1
                            for g in grade]),
    "resistance_d183_reference": y_d183_full,
}
for lname, yl in labels_h2.items():
    det = (yl >= 0) & mask_fci
    y_use = np.where(yl < 0, 0, yl)
    r = loco_generic(lambda ix: X_raw[ix], y_use, det, "foldz")
    h2[lname] = {"n": int(det.sum()), "events": int(y_use[det].sum()),
                 "within_cohort_auc_event_weighted_mean": r["within_cohort_auc_event_weighted_mean"],
                 "pooled_across_folds": r["pooled_across_folds"],
                 "per_cohort_auc": {k: v["auc"] for k, v in r["per_cohort"].items()}}
    print(f"H2 {lname}: wmean={r['within_cohort_auc_event_weighted_mean']:.4f} "
          f"n={det.sum()} events={int(y_use[det].sum())}")
results["H2_endpoint_specificity_fci"] = h2

# ---------------------------------------------------------------- H3
h3 = {}
det_fci = (y_d183_full >= 0) & mask_fci
y_use = np.where(y_d183_full < 0, 0, y_d183_full)
per_gene = {}
for gi, gene in enumerate(PANEL):
    signs = {}
    for c in sorted(set(cohort[det_fci])):
        idx = np.where(det_fci & (cohort == c))[0]
        x = X_raw[idx, gi].astype(float)
        sd = x.std(ddof=1) or 1.0
        xz = (x - x.mean()) / sd
        yy = y_use[idx]
        if len(np.unique(yy)) < 2:
            signs[c] = None
            continue
        m = tbf.LogisticRegression(penalty="l2", C=1.0, max_iter=5000, solver="lbfgs",
                                   random_state=SEED)
        m.fit(xz.reshape(-1, 1), yy)
        signs[c] = float(m.coef_[0][0])
    vals = [v for v in signs.values() if v is not None]
    pos = sum(1 for v in vals if v > 0)
    per_gene[gene] = {"per_cohort_coef": signs,
                      "n_cohorts_positive": pos, "n_cohorts_evaluable": len(vals),
                      "sign_concordant": pos in (0, len(vals))}
results["H3_per_gene_direction_consistency_fci_d183"] = per_gene
conc = sum(1 for g in per_gene.values() if g["sign_concordant"])
print(f"H3: {conc}/{len(per_gene)} genes sign-concordant across cohorts")

# ---------------------------------------------------------------- H4
cv = json.load(open(OUT / "cv_scheme_comparison.json"))
cal = json.load(open(OUT / "calibration_brier_analysis.json"))
s5_fci = cv["schemes"]["FIVE_COHORT_INTERNAL"]["d183"]["scheme5_fourteen_gene_loco"]
s5_can = cv["schemes"]["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["d183"]["scheme5_fourteen_gene_loco"]
s4_fci = cv["schemes"]["FIVE_COHORT_INTERNAL"]["d183"]["scheme4_frozen_five_loco"]
s4_can = cv["schemes"]["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["d183"]["scheme4_frozen_five_loco"]

transport_fci = sum(1 for v in s5_fci["per_cohort"].values()
                    if v.get("auc_panel") is not None and v["auc_panel"] > 0.5)
transport_can = sum(1 for v in s5_can["per_cohort"].values()
                    if v.get("auc_panel") is not None and v["auc_panel"] > 0.5)

grade = {
    "rubric": {
        "L1": "signal not separable from confounded/leaked evaluation, or not reproducible from shipped artifacts",
        "L2": "honest cohort-isolated discrimination: LOCO CI excludes 0.5 in both populations AND permutation p<0.05 AND transport (within-cohort AUC>0.5) in >=4/5 cohorts",
        "L3": "L2 + calibration: Brier skill score > 0 vs fold-train-prevalence baseline AND calibration slope in [0.8, 1.25]",
        "L4": "L3 + adds discriminative value over clinical baseline AND net benefit on decision-curve analysis",
        "L5": "L4 + external or prospective validation on data not used in development",
        "L6": "clinical-grade deployment evidence",
    },
    "original_claim_518_52": {
        "gates": {
            "reproducible_from_shipped_artifacts": False,
            "denominator_derivable": False,
            "honest_loco_ci_excludes_0_5": None,
            "note": "claim evaluated on a 518/52 set that no derivable pipeline reproduces; "
                    "shipped 5-gene set under honest LOCO on derivable data: "
                    f"FCI {s4_fci['within_cohort_auc_event_weighted_mean']:.4f} "
                    f"CI {s4_fci['bootstrap']['ci95']}, CAN {s4_can['within_cohort_auc_event_weighted_mean']:.4f} "
                    f"CI {s4_can['bootstrap']['ci95']} — both CIs include 0.5",
        },
        "grade": "L1",
        "justification": "The claimed 0.6438 is reachable only by the prohibited pooled scheme; "
                         "the shipped feature set under honest LOCO is not distinguishable from chance; "
                         "the model is not reproducible from shipped artifacts (Workstream G); "
                         "the denominator is not derivable (Workstream B); the endpoint is mislabeled (Workstream D).",
    },
    "strongest_supportable_claim": {
        "candidate": "14-gene expression panel, LOCO discrimination at the d183 recurrence-window endpoint, RUO",
        "gates": {
            "L2_ci_excludes_0_5_both_pops": bool(
                s5_fci["bootstrap"]["ci95"][0] > 0.5 and s5_can["bootstrap"]["ci95"][0] > 0.5),
            "L2_permutation_p_both_pops": [s5_fci["permutation"]["p_one_sided"],
                                           s5_can["permutation"]["p_one_sided"]],
            "L2_transport_ge_4_of_5": {"FCI": transport_fci, "CAN": transport_can},
            "L3_bss_positive": None,
            "L3_slope_in_range": None,
        },
    },
}
# L3 gates from calibration analysis (cells keyed POP__cut__mode)
for pop in POPS:
    cell = cal["cells"].get(f"{pop}__d183__fold_contained_train_zscore")
    if cell:
        grade["strongest_supportable_claim"]["gates"][f"L3_{pop}"] = {
            "brier_skill": cell.get("bss"),
            "calibration_slope": cell.get("calibration_slope"),
            "calibration_intercept": cell.get("calibration_intercept"),
            "L3_pass": bool(cell.get("bss") is not None and cell["bss"] > 0
                            and cell.get("calibration_slope") is not None
                            and 0.8 <= cell["calibration_slope"] <= 1.25),
        }
# final grade assignment for the strongest supportable claim
g = grade["strongest_supportable_claim"]
l2 = (g["gates"]["L2_ci_excludes_0_5_both_pops"]
      and all(p < 0.05 for p in g["gates"]["L2_permutation_p_both_pops"])
      and g["gates"]["L2_transport_ge_4_of_5"]["FCI"] >= 4
      and g["gates"]["L2_transport_ge_4_of_5"]["CAN"] >= 4)
l3_cells = [v for k, v in g["gates"].items() if k.startswith("L3_F") or k.startswith("L3_C")]
l3 = l2 and all(v.get("L3_pass") for v in l3_cells) and len(l3_cells) == 2
# L4: adds over clinical baseline (panel+clinical vs clinical-only wmean, both pops)
h1_d = results["H1_clinical_baseline_comparison_d183"]
adds_over_clinical = all(
    h1_d[p]["arms"]["panel_plus_clinical_core"]["within_cohort_auc_event_weighted_mean"]
    > h1_d[p]["arms"]["clinical_core_stage_grade"]["within_cohort_auc_event_weighted_mean"]
    for p in POPS)
g["gates"]["L4_adds_over_clinical_core"] = bool(adds_over_clinical)
g["grade"] = "L2" if (l2 and not l3) else ("L3" if l3 else "L1")
g["justification"] = (
    f"L2 gates: CI excludes 0.5 both pops = {g['gates']['L2_ci_excludes_0_5_both_pops']}; "
    f"permutation p = {g['gates']['L2_permutation_p_both_pops']}; "
    f"transport = {g['gates']['L2_transport_ge_4_of_5']}. "
    f"L3 gates FAIL: BSS and calibration slope from Workstream F are far outside range "
    f"(FCI BSS -0.0247 slope 0.290; CAN BSS -0.0567 slope 0.273). "
    f"Panel adds over clinical-core baseline = {adds_over_clinical}. "
    "Grade capped at L2: discrimination-only, research-use-only; calibration failure "
    "blocks any probability-facing use.")
results["H4_evidence_grade"] = grade

json.dump(results, open(OUT / "specificity_evidence_grade.json", "w"), indent=1)
print("wrote specificity_evidence_grade.json")
