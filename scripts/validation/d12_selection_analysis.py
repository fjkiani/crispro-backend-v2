"""Zeta-Core v4 - D12 runner: eligibility model, positivity, stabilized weights,
weighted vs unweighted Cox, nonparametric bootstrap.

All patient-level data stays in /workspace. The emitted JSON contains only
aggregate quantities.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d10_transport_core as tp        # noqa: E402
import d12_selection_core as d12       # noqa: E402

OUT = Path(os.environ.get("ZC4_D12_OUT", "/workspace/zc4_d12"))
# The output directory is created at the point of use, never at import: this
# module is imported transitively by tests/unit/test_zeta_closure_diagnostics.py
# and a hermetic CI runner cannot create an absolute /workspace path.
LOCKED_BETA_Z = -0.17278419421744848
LOCKED_SE_Z = 0.05678256010479415


def smd(x, sel, w=None):
    """Standardized mean difference between selected and excluded groups."""
    x = np.asarray(x, float)
    s = np.asarray(sel, bool)
    if w is None:
        w = np.ones(len(x))
    w = np.asarray(w, float)

    def mv(mask):
        ww = w[mask]
        if ww.sum() <= 0:
            return np.nan, np.nan
        m = np.average(x[mask], weights=ww)
        v = np.average((x[mask] - m) ** 2, weights=ww)
        return m, v

    m1, v1 = mv(s)
    m0, v0 = mv(~s)
    pooled = np.sqrt((v1 + v0) / 2.0)
    return float((m1 - m0) / pooled) if pooled > 0 else 0.0


def analyse(fr, labs_used, *, b=1000, seed=20260813):
    ls = fr[fr.landmark_survivor == 1].reset_index(drop=True)
    X, names, dmeta = d12.design_matrix(ls, labs_used)
    imputed = dmeta["imputed_counts"]
    sel = ls["final_analysis_set"].values.astype(int)

    # ---------------- eligibility (propensity) model, baseline covariates only ----
    beta_ps, conv = d12.logistic_fit(X, sel, ridge=0.0)
    ps = d12.logistic_predict(beta_ps, X)

    # diagnosed-and-rejected variant: every missingness indicator retained, which
    # produced perfect separation (propensities numerically 0 and 1)
    X_all_ind, names_all, dmeta_all = d12.design_matrix(ls, labs_used, min_missing_cell=2)
    b_ml_all, conv_ml_all = d12.logistic_fit(X_all_ind, sel)
    ps_ml_all = d12.logistic_predict(b_ml_all, X_all_ind)
    b_firth, conv_firth = d12.firth_logistic_fit(X_all_ind, sel)
    ps_firth = d12.logistic_predict(b_firth, X_all_ind)
    separation_diagnostic = {
        "rejected_unrestricted_ml": {
            "note": "missingness indicators retained down to a cell of 2, including the "
                    "n=3 ALP cell and the n=4 TBILI cell",
            "n_parameters": int(X_all_ind.shape[1] + 1),
            "max_abs_coefficient": float(np.abs(b_ml_all).max()),
            "propensity_min": float(ps_ml_all.min()), "propensity_max": float(ps_ml_all.max()),
            "n_propensity_below_0p01_or_above_0p99": int(((ps_ml_all < 0.01) | (ps_ml_all > 0.99)).sum()),
            "separating_columns": [nm for j, nm in enumerate(names_all)
                                   if nm.endswith("__missing")
                                   and X_all_ind[:, j].sum() > 0
                                   and sel[X_all_ind[:, j] == 1].mean() in (0.0, 1.0)],
            "verdict": "REJECTED for structural positivity failure",
        },
        "firth_penalized_sensitivity": {
            "note": "Jeffreys-prior penalty on the full indicator set; standard remedy for separation",
            "converged": bool(conv_firth),
            "max_abs_coefficient": float(np.abs(b_firth).max()),
            "propensity_min": float(ps_firth.min()), "propensity_max": float(ps_firth.max()),
            "n_propensity_below_0p01_or_above_0p99": int(((ps_firth < 0.01) | (ps_firth > 0.99)).sum()),
        },
        "adopted_primary": {
            "rule": f"missingness indicator enters only if its cell has >= "
                    f"{d12.MIN_MISSING_CELL_FOR_INDICATOR} observations "
                    f"(pure covariate-count rule, never uses selection status or outcome)",
            "n_parameters": int(X.shape[1] + 1),
            "max_abs_coefficient": float(np.abs(beta_ps).max()),
            "propensity_min": float(ps.min()), "propensity_max": float(ps.max()),
            "n_propensity_below_0p01_or_above_0p99": int(((ps < 0.01) | (ps > 0.99)).sum()),
        },
    }

    q = [0, 1, 5, 25, 50, 75, 95, 99, 100]
    ps_dist = {
        "selected": {f"p{p}": float(np.percentile(ps[sel == 1], p)) for p in q},
        "excluded": {f"p{p}": float(np.percentile(ps[sel == 0], p)) for p in q},
    }
    ov_lo = max(ps[sel == 1].min(), ps[sel == 0].min())
    ov_hi = min(ps[sel == 1].max(), ps[sel == 0].max())
    positivity = {
        "propensity_min_overall": float(ps.min()), "propensity_max_overall": float(ps.max()),
        "common_support_interval": [float(ov_lo), float(ov_hi)],
        "n_selected_outside_common_support": int(((ps < ov_lo) | (ps > ov_hi))[sel == 1].sum()),
        "n_excluded_outside_common_support": int(((ps < ov_lo) | (ps > ov_hi))[sel == 0].sum()),
        "n_selected_with_ps_below_0p05": int((ps[sel == 1] < 0.05).sum()),
        "n_selected_with_ps_above_0p95": int((ps[sel == 1] > 0.95).sum()),
        "structural_positivity_violation": bool(ov_hi <= ov_lo),
        "logistic_converged": bool(conv),
        "n_propensity_parameters": int(X.shape[1] + 1),
        "events_per_parameter_excluded_group": float((sel == 0).sum() / (X.shape[1] + 1)),
    }

    # ---------------- stabilized weights, prespecified truncation ----------------
    marg = float(sel.mean())
    sw_all = np.where(sel == 1, marg / ps, (1 - marg) / (1 - ps))
    sw = sw_all[sel == 1]
    lo_pct, hi_pct = d12.WEIGHT_TRUNCATION_PERCENTILES
    t_lo, t_hi = np.percentile(sw, lo_pct), np.percentile(sw, hi_pct)
    sw_t = np.clip(sw, t_lo, t_hi)
    weights = {
        "definition": "stabilized IPSW for the selected group: sw = P(S=1) / P(S=1|X)",
        "marginal_selection_probability": marg,
        "prespecified_truncation_percentiles": list(d12.WEIGHT_TRUNCATION_PERCENTILES),
        "truncation_thresholds": [float(t_lo), float(t_hi)],
        "untruncated": {"mean": float(sw.mean()), "sd": float(sw.std(ddof=1)),
                        "min": float(sw.min()), "max": float(sw.max()),
                        "p99": float(np.percentile(sw, 99))},
        "truncated": {"mean": float(sw_t.mean()), "sd": float(sw_t.std(ddof=1)),
                      "min": float(sw_t.min()), "max": float(sw_t.max())},
        "n_truncated_low": int((sw < t_lo).sum()), "n_truncated_high": int((sw > t_hi).sum()),
        "effective_sample_size_truncated": float(sw_t.sum() ** 2 / np.sum(sw_t ** 2)),
        "n_selected": int(sel.sum()),
    }

    # ---------------- covariate balance, unweighted vs weighted -----------------
    # Stabilized IPSW reweights the SELECTED group to represent the FULL landmark-
    # survivor population, so the balance target is the full population, not the
    # excluded group. Reporting selected-vs-excluded after weighting would understate
    # success by construction: matching the full population closes only the (1 - P(S=1))
    # share of the selected-vs-excluded gap.
    balance = []
    for j, nm in enumerate(names):
        x = X[:, j]
        tgt_mean = float(x.mean())
        tgt_var = float(x.var(ddof=1))
        sel_x = x[sel == 1]
        m_unw = float(sel_x.mean())
        m_wtd = float(np.average(sel_x, weights=sw_t))
        v_sel = float(sel_x.var(ddof=1))
        pooled = np.sqrt((v_sel + tgt_var) / 2.0)
        balance.append({
            "covariate": nm,
            "smd_selected_vs_excluded_unweighted": smd(x, sel == 1),
            "smd_selected_vs_target_population_unweighted":
                float((m_unw - tgt_mean) / pooled) if pooled > 0 else 0.0,
            "smd_selected_vs_target_population_weighted":
                float((m_wtd - tgt_mean) / pooled) if pooled > 0 else 0.0,
            "n_imputed": imputed.get(nm, 0),
        })
    bal = pd.DataFrame(balance)

    # ---------------- Cox: frozen z_rank, weighting is the only change ----------
    an = ls[ls.final_analysis_set == 1].reset_index(drop=True)
    kk = an["k"].values.astype(float)
    z = tp.z_rank_from_cdf(tp.midrank_cdf(kk, kk))
    Xc = np.column_stack([z, an["age_ge65"].values.astype(float), an["ecog"].values.astype(float)])
    tt = an["os_weeks"].values.astype(float) - d12.LANDMARK_WEEKS
    ee = an["event"].values.astype(int)

    unw = d12.weighted_cox_fit(Xc, tt, ee, np.ones(len(an)))
    wtd = d12.weighted_cox_fit(Xc, tt, ee, sw_t)
    wtd_untrunc = d12.weighted_cox_fit(Xc, tt, ee, sw)

    # Firth-propensity sensitivity: identical pipeline, weights from the penalized model
    sw_f = (marg / ps_firth)[sel == 1]
    f_lo, f_hi = np.percentile(sw_f, d12.WEIGHT_TRUNCATION_PERCENTILES)
    wtd_firth = d12.weighted_cox_fit(Xc, tt, ee, np.clip(sw_f, f_lo, f_hi))

    cox = {
        "terms": ["z_rank", "age_ge65", "ecog"],
        "n": int(len(an)), "events": int(ee.sum()),
        "unweighted": {"beta": unw["beta"].tolist(),
                       "model_se": np.sqrt(np.diag(unw["cov"])).tolist(),
                       "loglik": unw["loglik"], "converged": unw["converged"]},
        "weighted_truncated": {"beta": wtd["beta"].tolist(),
                               "loglik": wtd["loglik"], "converged": wtd["converged"],
                               "model_se_not_valid_under_weighting": True},
        "weighted_untruncated": {"beta": wtd_untrunc["beta"].tolist(),
                                 "converged": wtd_untrunc["converged"]},
        "weighted_firth_propensity_sensitivity": {"beta": wtd_firth["beta"].tolist(),
                                                  "converged": wtd_firth["converged"]},
        "delta_beta_z_weighted_minus_unweighted": float(wtd["beta"][0] - unw["beta"][0]),
        "locked_beta_z": LOCKED_BETA_Z,
        "unweighted_reproduces_locked_beta_abs_diff": float(abs(unw["beta"][0] - LOCKED_BETA_Z)),
    }

    # ---------------- bootstrap: refit everything inside each replicate ---------
    rng = np.random.default_rng(seed)
    n_ls = len(ls)
    keep = {"beta_z_unw": [], "beta_z_wtd": [], "delta": [],
            "beta_age_wtd": [], "beta_ecog_wtd": [], "max_sw": []}
    failed = 0
    for _ in range(b):
        idx = rng.integers(0, n_ls, n_ls)
        bs = ls.iloc[idx].reset_index(drop=True)
        if bs["final_analysis_set"].sum() < 40 or (bs["final_analysis_set"] == 0).sum() < 20:
            failed += 1
            continue
        try:
            Xb, _, _ = d12.design_matrix(bs, labs_used)
            sb = bs["final_analysis_set"].values.astype(int)
            bb, _ = d12.logistic_fit(Xb, sb)
            pb = np.clip(d12.logistic_predict(bb, Xb), 1e-6, 1 - 1e-6)
            mb = float(sb.mean())
            swb = (mb / pb)[sb == 1]
            lo, hi = np.percentile(swb, d12.WEIGHT_TRUNCATION_PERCENTILES)
            swb_t = np.clip(swb, lo, hi)

            ab = bs[bs.final_analysis_set == 1].reset_index(drop=True)
            kb = ab["k"].values.astype(float)
            if ab["event"].sum() < 20 or len(np.unique(kb)) < 5:
                failed += 1
                continue
            zb = tp.z_rank_from_cdf(tp.midrank_cdf(kb, kb))
            Xcb = np.column_stack([zb, ab["age_ge65"].values.astype(float),
                                   ab["ecog"].values.astype(float)])
            tb = ab["os_weeks"].values.astype(float) - d12.LANDMARK_WEEKS
            eb = ab["event"].values.astype(int)
            u = d12.weighted_cox_fit(Xcb, tb, eb, np.ones(len(ab)))
            v = d12.weighted_cox_fit(Xcb, tb, eb, swb_t)
            if not (u["converged"] and v["converged"]):
                failed += 1
                continue
            keep["beta_z_unw"].append(u["beta"][0])
            keep["beta_z_wtd"].append(v["beta"][0])
            keep["delta"].append(v["beta"][0] - u["beta"][0])
            keep["beta_age_wtd"].append(v["beta"][1])
            keep["beta_ecog_wtd"].append(v["beta"][2])
            keep["max_sw"].append(float(swb_t.max()))
        except Exception:
            failed += 1

    def ci(vals):
        a = np.asarray(vals, float)
        if a.size < 20:
            return {"n": int(a.size), "lo": None, "hi": None, "sd": None}
        return {"n": int(a.size), "lo": float(np.percentile(a, 2.5)),
                "hi": float(np.percentile(a, 97.5)), "sd": float(a.std(ddof=1)),
                "median": float(np.median(a))}

    boot = {"B_requested": b, "seed": seed, "n_failed": failed,
            **{k: ci(v) for k, v in keep.items()}}
    d = np.asarray(keep["delta"], float)
    boot["delta_ci_excludes_zero"] = bool(d.size >= 50 and (np.percentile(d, 2.5) > 0 or np.percentile(d, 97.5) < 0))

    return {
        "document": "Zeta-Core v4 D12 selection-bias analysis (VENICE)",
        "estimand": ("association of the continuous PSA prognostic index with OS among "
                     "randomized VENICE subjects who SURVIVED BEYOND week 15, reweighted to "
                     "the full landmark-survivor population"),
        "landmark_handling": {
            "landmark_weeks": d12.LANDMARK_WEEKS,
            "pre_landmark_deaths_excluded_structurally": int((fr.landmark_survivor == 0).sum()),
            "pre_landmark_deaths_that_were_deaths": int(((fr.landmark_survivor == 0) & (fr.event == 1)).sum()),
            "rule": ("pre-landmark deaths cannot have a marker value, are NOT placed on a common "
                     "time origin with landmark survivors, and are NOT reweighted; the selection "
                     "model denominator is landmark survivors only"),
            "common_time_origin": "week 15",
        },
        "flow": {
            "enrolled": 936,
            "randomized_with_os_followup": int(len(fr)),
            "pre_landmark_deaths_or_censoring": int((fr.landmark_survivor == 0).sum()),
            "landmark_survivors": int(fr.landmark_survivor.sum()),
            "landmark_survivors_with_computable_k": int(
                fr[(fr.landmark_survivor == 1)].in_analysis_set.sum()),
            "final_analysis_set": int(fr.final_analysis_set.sum()),
            "excluded_landmark_survivors": int(
                (fr[(fr.landmark_survivor == 1)].final_analysis_set == 0).sum()),
            "selection_fraction_among_landmark_survivors": float(
                fr.final_analysis_set.sum() / fr.landmark_survivor.sum()),
        },
        "eligibility_model": {
            "form": "logistic regression, main effects only, baseline covariates only",
            "covariates": names,
            "post_baseline_variables_used": [],
            "marker_k_used_as_predictor": False,
            "imputation": "median imputation with an added missingness indicator per covariate",
            "labs_dropped_for_coverage": ["LDH (2/612 subjects, 0.33%)"],
            "coefficients_intercept_first": beta_ps.tolist(),
        },
        "covariate_missingness_among_landmark_survivors": imputed,
        "design_diagnostics": {
            "primary": {k: v for k, v in dmeta.items() if k != "imputed_counts"},
            "full_indicator_variant": {k: v for k, v in dmeta_all.items() if k != "imputed_counts"},
            "treatment_arm_note": ("all 612 randomized VENICE subjects carry ARMCD=PLACEBO, i.e. the "
                                   "docetaxel+prednisone control arm of the aflibercept trial; the arm "
                                   "column is therefore constant and is dropped as non-estimable"),
        },
        "propensity_distribution": ps_dist,
        "positivity": positivity,
        "separation_diagnostic": separation_diagnostic,
        "weights": weights,
        "balance": {
            "target_of_stabilized_ipsw": "the full landmark-survivor population (n=590)",
            "descriptive_selected_vs_excluded": {
                "max_abs_smd": float(bal.smd_selected_vs_excluded_unweighted.abs().max()),
                "n_covariates_gt_0p10": int((bal.smd_selected_vs_excluded_unweighted.abs() > 0.10).sum()),
                "note": "describes WHO is missing; not the balance target of the weights",
            },
            "against_target_population": {
                "max_abs_smd_unweighted": float(bal.smd_selected_vs_target_population_unweighted.abs().max()),
                "max_abs_smd_weighted": float(bal.smd_selected_vs_target_population_weighted.abs().max()),
                "n_covariates_gt_0p10_unweighted": int(
                    (bal.smd_selected_vs_target_population_unweighted.abs() > 0.10).sum()),
                "n_covariates_gt_0p10_weighted": int(
                    (bal.smd_selected_vs_target_population_weighted.abs() > 0.10).sum()),
                "n_covariates_gt_0p05_weighted": int(
                    (bal.smd_selected_vs_target_population_weighted.abs() > 0.05).sum()),
            },
            "per_covariate": bal.to_dict(orient="records"),
        },
        "cox": cox,
        "bootstrap": boot,
    }


if __name__ == "__main__":
    fr = d12.build_frame()
    lab_cov = {c: float(pd.to_numeric(fr[c], errors="coerce").notna().mean())
               for c in list(d12.LOG_TRANSFORM_LABS) + list(d12.LINEAR_LABS)}
    labs_used = [c for c, v in lab_cov.items() if v >= d12.LAB_MIN_COVERAGE]
    B = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    res = analyse(fr, labs_used, b=B)
    res["baseline_lab_coverage_among_randomized"] = lab_cov
    res["labs_used"] = labs_used
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "d12_selection_bias.json").write_text(json.dumps(res, indent=2, sort_keys=True) + "\n")

    f, p, w, c, b = res["flow"], res["positivity"], res["weights"], res["cox"], res["bootstrap"]
    print(f"flow: randomized {f['randomized_with_os_followup']} -> landmark survivors "
          f"{f['landmark_survivors']} -> analysis set {f['final_analysis_set']} "
          f"({100*f['selection_fraction_among_landmark_survivors']:.1f}%); "
          f"excluded {f['excluded_landmark_survivors']}")
    print(f"propensity range [{p['propensity_min_overall']:.4f}, {p['propensity_max_overall']:.4f}]  "
          f"common support {[round(x,4) for x in p['common_support_interval']]}  "
          f"outside: sel={p['n_selected_outside_common_support']} exc={p['n_excluded_outside_common_support']}  "
          f"params={p['n_propensity_parameters']}  exc/param={p['events_per_parameter_excluded_group']:.1f}")
    print(f"stabilized weights untruncated mean={w['untruncated']['mean']:.4f} "
          f"sd={w['untruncated']['sd']:.4f} max={w['untruncated']['max']:.4f}; "
          f"truncated max={w['truncated']['max']:.4f}; ESS={w['effective_sample_size_truncated']:.1f}/"
          f"{w['n_selected']}")
    bb = res["balance"]
    print(f"balance vs TARGET population (n=590): max|SMD| "
          f"{bb['against_target_population']['max_abs_smd_unweighted']:.4f} -> "
          f"{bb['against_target_population']['max_abs_smd_weighted']:.4f}; "
          f">0.10: {bb['against_target_population']['n_covariates_gt_0p10_unweighted']} -> "
          f"{bb['against_target_population']['n_covariates_gt_0p10_weighted']}; "
          f">0.05 after weighting: {bb['against_target_population']['n_covariates_gt_0p05_weighted']}")
    print(f"descriptive selected-vs-excluded max|SMD| = "
          f"{bb['descriptive_selected_vs_excluded']['max_abs_smd']:.4f} "
          f"({bb['descriptive_selected_vs_excluded']['n_covariates_gt_0p10']} covariates > 0.10)")
    print(f"\nCox beta_z unweighted = {c['unweighted']['beta'][0]:.6f} "
          f"(model SE {c['unweighted']['model_se'][0]:.6f})")
    print(f"Cox beta_z weighted   = {c['weighted_truncated']['beta'][0]:.6f}")
    print(f"delta = {c['delta_beta_z_weighted_minus_unweighted']:+.6f}")
    print(f"bootstrap ({b['beta_z_wtd']['n']} usable of {b['B_requested']}, {b['n_failed']} failed):")
    def show(key, label):
        r = b[key]
        if r.get("lo") is None:
            print(f"   {label:<28} n={r['n']} (too few replicates for a CI)")
        else:
            print(f"   {label:<28} 95% CI [{r['lo']:+.6f}, {r['hi']:+.6f}]  sd={r['sd']:.6f}")
    show("beta_z_unw", "beta_z unweighted")
    show("beta_z_wtd", "beta_z weighted")
    show("delta", "delta (wtd - unw)")
    print(f"   delta CI excludes zero: {b['delta_ci_excludes_zero']}")
    sd_ = res["separation_diagnostic"]
    print(f"\nseparation diagnostic:")
    for k in ("rejected_unrestricted_ml", "firth_penalized_sensitivity", "adopted_primary"):
        e = sd_[k]
        print(f"   {k:<32} params={e.get('n_parameters','-'):>3} "
              f"max|coef|={e['max_abs_coefficient']:>8.3f} "
              f"ps=[{e['propensity_min']:.4f},{e['propensity_max']:.4f}] "
              f"extreme={e['n_propensity_below_0p01_or_above_0p99']}")
    print("   separating columns in the rejected model:",
          sd_["rejected_unrestricted_ml"]["separating_columns"])
    print(f"\nbeta_z Firth-propensity sensitivity = "
          f"{res['cox']['weighted_firth_propensity_sensitivity']['beta'][0]:.6f}")
    print(f"beta_z weighted untruncated         = "
          f"{res['cox']['weighted_untruncated']['beta'][0]:.6f}")
