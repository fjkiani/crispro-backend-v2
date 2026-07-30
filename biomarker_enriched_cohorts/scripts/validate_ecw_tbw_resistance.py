#!/usr/bin/env python3
"""
ECW/TBW Surrogate Validation for Platinum Resistance Prediction

Purpose:
- Validate ECW/TBW ratio as a surrogate biomarker for platinum resistance
- Compare ECW/TBW + BRCA/HRD model vs BRCA/HRD baseline
- Generate publication-ready validation metrics

Hypothesis:
- ECW/TBW ratio predicts platinum resistance (PFI < 6 months) in ovarian cancer
- ECW/TBW + BRCA/HRD improves prediction over BRCA/HRD alone

Outputs:
- reports/validate_ecw_tbw_resistance_<tag>.json
- reports/validate_ecw_tbw_resistance_<tag>.md
- figures/figure_ecw_tbw_km_curves.png
- figures/figure_ecw_tbw_roc_curves.png
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Dict, Any, Optional

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from lifelines import CoxPHFitter

# Import our new modules
from surrogate_formula import compute_ecw_tbw_surrogate
from logistic_validation import logistic_auroc_cv
from model_comparison import compare_models, delong_test

# Import existing validation utilities
from _validation_utils import (
    CohortPaths,
    km_and_logrank,
    load_tcga_ov_enriched_v2,
    now_utc_iso,
    write_json,
    write_md,
)


def cox_hr(
    sub: pd.DataFrame,
    time_col: str,
    event_col: str,
    group_col: str,
    pos_label: str = "Positive",
) -> tuple[Optional[float], tuple[Optional[float], Optional[float]], Optional[float]]:
    """Cox HR (Positive vs Negative) with robust CI column handling."""
    df = sub[[time_col, event_col, group_col]].copy()
    df[time_col] = pd.to_numeric(df[time_col], errors="coerce")
    df[event_col] = df[event_col].map(
        lambda x: 1 if x is True or x == 1 else (0 if x is False or x == 0 else np.nan)
    )
    df = df.dropna(subset=[time_col, event_col, group_col])

    # binary indicator: 1 for Positive
    df["x"] = (df[group_col] == pos_label).astype(int)

    if df["x"].nunique() < 2:
        return None, (None, None), None

    cph = CoxPHFitter()
    try:
        cph.fit(df[[time_col, event_col, "x"]], duration_col=time_col, event_col=event_col)
        coef = float(cph.params_["x"])
        hr = float(np.exp(coef))

        ci = cph.confidence_intervals_.loc["x"]
        lo_key = next((k for k in ci.index if "lower" in str(k).lower()), None)
        hi_key = next((k for k in ci.index if "upper" in str(k).lower()), None)
        if lo_key is None or hi_key is None:
            return hr, (None, None), float(cph.summary.loc["x", "p"])
        lo = float(np.exp(ci[lo_key]))
        hi = float(np.exp(ci[hi_key]))

        p = float(cph.summary.loc["x", "p"])
        return hr, (lo, hi), p
    except Exception:
        return None, (None, None), None


def create_platinum_resistance_endpoint(
    df: pd.DataFrame,
    pfs_days_col: str = "pfs_days",
    threshold_days: float = 180.0,  # 6 months
) -> pd.DataFrame:
    """
    Create platinum resistance endpoint: PFI < 6 months = resistant.
    
    Args:
        df: DataFrame with PFS data
        pfs_days_col: Column name for PFS in days
        threshold_days: Threshold for resistance (default: 180 days = 6 months)
    
    Returns:
        DataFrame with added 'platinum_resistant' column (1 = resistant, 0 = sensitive)
    """
    df = df.copy()
    
    # Platinum resistance = PFS < 6 months (180 days)
    df["platinum_resistant"] = (
        pd.to_numeric(df[pfs_days_col], errors="coerce") < threshold_days
    ).astype(int)
    
    # Only label patients with valid PFS data
    df.loc[pd.isna(df[pfs_days_col]), "platinum_resistant"] = np.nan
    
    return df


def build_baseline_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Build baseline model features (BRCA/HRD status).
    
    Returns:
        DataFrame with added feature columns for baseline model
    """
    df = df.copy()
    
    # BRCA status: 1 if BRCA1/2 mutated, 0 otherwise
    df["brca_mutated"] = (
        df["brca_somatic"].notna() & (df["brca_somatic"] != "None")
    ).astype(int)
    
    # HRD status: 1 if HRD-High, 0 otherwise
    df["hrd_high"] = (df["hrd_proxy"] == "HRD-High").astype(int)
    
    return df


def build_surrogate_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Build surrogate model features (ECW/TBW + BRCA/HRD).
    
    Returns:
        DataFrame with added feature columns for surrogate model
    """
    df = df.copy()
    
    # Use baseline features
    df = build_baseline_features(df)
    
    # Add ECW/TBW surrogate value (already computed)
    # Keep as continuous feature
    
    return df


def plot_km_curves(
    km_stats: Dict[str, Any],
    title: str,
    out_path: Path,
) -> None:
    """Plot Kaplan-Meier survival curves."""
    kmf_a = km_stats.get("kmf_a")
    kmf_b = km_stats.get("kmf_b")
    
    if kmf_a is None or kmf_b is None:
        return
    
    fig, ax = plt.subplots(figsize=(10, 6))
    
    kmf_a.plot_survival_function(ax=ax, ci_show=True, label=kmf_a.label)
    kmf_b.plot_survival_function(ax=ax, ci_show=True, label=kmf_b.label)
    
    ax.set_title(title)
    ax.set_xlabel("Days")
    ax.set_ylabel("Survival Probability")
    ax.grid(True, alpha=0.25)
    
    p_value = km_stats.get("p_value")
    if p_value is not None:
        ax.text(
            0.98, 0.02,
            f"Log-rank p={p_value:.3g}",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=9,
        )
    
    ax.legend()
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def plot_roc_curves(
    baseline_result: Dict[str, Any],
    surrogate_result: Dict[str, Any],
    out_path: Path,
) -> None:
    """Plot ROC curves for baseline vs surrogate models."""
    fig, ax = plt.subplots(figsize=(8, 8))
    
    # Baseline ROC
    baseline_roc = baseline_result.get("roc_curve", {})
    if baseline_roc:
        ax.plot(
            baseline_roc["fpr"],
            baseline_roc["tpr"],
            label=f"Baseline (AUC={baseline_result['auroc']:.3f})",
            linewidth=2,
        )
    
    # Surrogate ROC
    surrogate_roc = surrogate_result.get("roc_curve", {})
    if surrogate_roc:
        ax.plot(
            surrogate_roc["fpr"],
            surrogate_roc["tpr"],
            label=f"Surrogate (AUC={surrogate_result['auroc']:.3f})",
            linewidth=2,
        )
    
    # Diagonal reference line
    ax.plot([0, 1], [0, 1], "k--", alpha=0.5, label="Random")
    
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title("ROC Curves: Baseline vs Surrogate Model")
    ax.legend()
    ax.grid(True, alpha=0.25)
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cohort_json",
        type=str,
        default=None,
        help="Path to enriched cohort JSON (default: from COHORT_JSON env or data/tcga_ov_enriched_v2.json)",
    )
    ap.add_argument(
        "--time_col",
        type=str,
        default="pfs_days",
        help="Time column for survival analysis (default: pfs_days)",
    )
    ap.add_argument(
        "--event_col",
        type=str,
        default="pfs_event",
        help="Event column for survival analysis (default: pfs_event)",
    )
    ap.add_argument(
        "--ecw_tbw_threshold",
        type=float,
        default=0.42,
        help="ECW/TBW threshold for high/low grouping (default: 0.42 from Katsura 2023)",
    )
    ap.add_argument(
        "--resistance_threshold_days",
        type=float,
        default=180.0,
        help="Platinum resistance threshold in days (default: 180 = 6 months)",
    )
    ap.add_argument(
        "--tag",
        type=str,
        default=None,
        help="Tag for output files (default: inferred from cohort name)",
    )
    args = ap.parse_args()

    # Setup paths
    root = Path(__file__).resolve().parent.parent
    paths = CohortPaths(root=root)
    
    cohort_path = Path(args.cohort_json) if args.cohort_json else paths.cohort_json
    if not cohort_path.exists():
        print(f"❌ Cohort file not found: {cohort_path}")
        return 1

    tag = args.tag or cohort_path.stem.replace("_enriched_v", "_").replace("_v2", "").replace("_v3", "")
    
    paths.figures_dir.mkdir(parents=True, exist_ok=True)
    paths.reports_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print("ECW/TBW SURROGATE VALIDATION FOR PLATINUM RESISTANCE")
    print("=" * 80)
    print()

    # Step 1: Load cohort
    print("📊 Step 1: Loading cohort...")
    df = load_tcga_ov_enriched_v2(cohort_path)
    print(f"   ✅ Loaded {len(df)} patients")
    
    # Check for required fields
    required_fields = ["bmi", "albumin", "age", "pfs_days", "pfs_event"]
    missing_fields = [f for f in required_fields if f not in df.columns]
    if missing_fields:
        print(f"   ⚠️  Missing fields: {missing_fields}")
        print(f"   💡 Run build_cbioportal_enriched_cohort.py with --study_id to extract BMI/albumin/age")
        return 1

    # Step 2: Compute ECW/TBW surrogate
    print()
    print("📊 Step 2: Computing ECW/TBW surrogate...")
    df = compute_ecw_tbw_surrogate(df, threshold=args.ecw_tbw_threshold)
    
    n_high = (df["ecw_tbw_group"] == "High").sum()
    n_low = (df["ecw_tbw_group"] == "Low").sum()
    n_unknown = (df["ecw_tbw_group"] == "Unknown").sum()
    print(f"   ✅ High ECW/TBW: {n_high} patients")
    print(f"   ✅ Low ECW/TBW: {n_low} patients")
    if n_unknown > 0:
        print(f"   ⚠️  Unknown: {n_unknown} patients (missing BMI/albumin/age)")

    # Step 3: Create platinum resistance endpoint
    print()
    print("📊 Step 3: Creating platinum resistance endpoint...")
    df = create_platinum_resistance_endpoint(
        df,
        pfs_days_col=args.time_col,
        threshold_days=args.resistance_threshold_days,
    )
    
    n_resistant = df["platinum_resistant"].sum()
    n_sensitive = (df["platinum_resistant"] == 0).sum()
    print(f"   ✅ Resistant (PFI < {args.resistance_threshold_days} days): {n_resistant} patients")
    print(f"   ✅ Sensitive: {n_sensitive} patients")

    # Step 4: Survival Analysis (KM + Cox)
    print()
    print("📊 Step 4: Running survival analysis...")
    
    # Filter to patients with valid data
    survival_df = df[
        df[[args.time_col, args.event_col, "ecw_tbw_group"]].notna().all(axis=1)
    ].copy()
    survival_df = survival_df[survival_df["ecw_tbw_group"].isin(["High", "Low"])]
    
    if len(survival_df) < 20:
        print(f"   ⚠️  Insufficient data for survival analysis (n={len(survival_df)})")
        return 1
    
    # Kaplan-Meier
    km_stats = km_and_logrank(
        df=survival_df,
        time_col=args.time_col,
        event_col=args.event_col,
        group_col="ecw_tbw_group",
        group_a="Low",
        group_b="High",
    )
    
    print(f"   ✅ Log-rank p-value: {km_stats.get('p_value'):.4f}")
    print(f"   ✅ Median PFS (Low): {km_stats.get('median_days_a'):.1f} days")
    print(f"   ✅ Median PFS (High): {km_stats.get('median_days_b'):.1f} days")
    
    # Cox Proportional Hazards
    hr, (hr_lo, hr_hi), cox_p = cox_hr(
        sub=survival_df,
        time_col=args.time_col,
        event_col=args.event_col,
        group_col="ecw_tbw_group",
        pos_label="High",
    )
    
    if hr is not None:
        print(f"   ✅ Cox HR (High vs Low): {hr:.2f} ({hr_lo:.2f}-{hr_hi:.2f}), p={cox_p:.4f}")
    
    # Plot KM curves
    km_fig_path = paths.figures_dir / f"figure_ecw_tbw_km_curves_{tag}.png"
    plot_km_curves(km_stats, f"PFS by ECW/TBW Group ({tag})", km_fig_path)
    print(f"   ✅ Saved KM curves: {km_fig_path}")

    # Step 5: Classification Validation (LogReg + AUROC)
    print()
    print("📊 Step 5: Running classification validation...")
    
    # Filter to patients with all required data
    classification_df = df[
        df[["platinum_resistant", "ecw_tbw_surrogate", "brca_somatic", "hrd_proxy"]].notna().all(axis=1)
    ].copy()
    
    if len(classification_df) < 20:
        print(f"   ⚠️  Insufficient data for classification (n={len(classification_df)})")
        return 1
    
    # Build features
    classification_df = build_baseline_features(classification_df)
    classification_df = build_surrogate_features(classification_df)
    
    # Prepare data
    y = classification_df["platinum_resistant"].values
    
    # Baseline model: BRCA + HRD
    X_baseline = classification_df[["brca_mutated", "hrd_high"]].values
    baseline_result = logistic_auroc_cv(X_baseline, y, cv=5)
    
    print(f"   ✅ Baseline (BRCA/HRD) AUROC: {baseline_result['auroc']:.3f} ({baseline_result['ci_lower']:.3f}-{baseline_result['ci_upper']:.3f})")
    
    # Surrogate model: ECW/TBW + BRCA + HRD
    X_surrogate = classification_df[["ecw_tbw_surrogate", "brca_mutated", "hrd_high"]].values
    surrogate_result = logistic_auroc_cv(X_surrogate, y, cv=5)
    
    print(f"   ✅ Surrogate (ECW/TBW+BRCA/HRD) AUROC: {surrogate_result['auroc']:.3f} ({surrogate_result['ci_lower']:.3f}-{surrogate_result['ci_upper']:.3f})")
    
    # Model comparison (DeLong test)
    # Get predictions for comparison
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import cross_val_predict
    
    baseline_model = LogisticRegression(max_iter=1000, random_state=42)
    surrogate_model = LogisticRegression(max_iter=1000, random_state=42)
    
    baseline_scores = cross_val_predict(baseline_model, X_baseline, y, cv=5, method='predict_proba')[:, 1]
    surrogate_scores = cross_val_predict(surrogate_model, X_surrogate, y, cv=5, method='predict_proba')[:, 1]
    
    comparison_result = compare_models(
        y,
        baseline_scores,
        surrogate_scores,
        baseline_name="BRCA/HRD Alone",
        surrogate_name="ECW/TBW + BRCA/HRD",
    )
    
    print(f"   ✅ Improvement: {comparison_result['comparison']['improvement']:+.3f} ({comparison_result['comparison']['improvement_pct']:+.1f}%)")
    print(f"   ✅ DeLong test p-value: {comparison_result['delong_test']['p_value']:.4f}")
    
    # Plot ROC curves
    roc_fig_path = paths.figures_dir / f"figure_ecw_tbw_roc_curves_{tag}.png"
    plot_roc_curves(baseline_result, surrogate_result, roc_fig_path)
    print(f"   ✅ Saved ROC curves: {roc_fig_path}")

    # Step 6: Compile results
    print()
    print("📊 Step 6: Compiling results...")
    
    results = {
        "run": {
            "generated_at": now_utc_iso(),
            "cohort_path": str(cohort_path),
            "tag": tag,
            "ecw_tbw_threshold": args.ecw_tbw_threshold,
            "resistance_threshold_days": args.resistance_threshold_days,
        },
        "cohort": {
            "n_total": int(len(df)),
            "n_high_ecw_tbw": int(n_high),
            "n_low_ecw_tbw": int(n_low),
            "n_resistant": int(n_resistant),
            "n_sensitive": int(n_sensitive),
        },
        "survival_analysis": {
            "n_analyzed": int(len(survival_df)),
            "logrank_p_value": km_stats.get("p_value"),
            "logrank_statistic": km_stats.get("test_statistic"),
            "median_pfs_low_days": km_stats.get("median_days_a"),
            "median_pfs_high_days": km_stats.get("median_days_b"),
            "cox_hr_high_vs_low": hr,
            "cox_hr_ci": [hr_lo, hr_hi] if hr is not None else None,
            "cox_p_value": cox_p,
        },
        "classification_validation": {
            "n_analyzed": int(len(classification_df)),
            "baseline_model": {
                "name": "BRCA/HRD Alone",
                "predictors": ["brca_mutated", "hrd_high"],
                "auroc": baseline_result["auroc"],
                "auroc_ci": [baseline_result["ci_lower"], baseline_result["ci_upper"]],
                "sensitivity": baseline_result["sensitivity"],
                "specificity": baseline_result["specificity"],
                "ppv": baseline_result["ppv"],
                "npv": baseline_result["npv"],
            },
            "surrogate_model": {
                "name": "ECW/TBW + BRCA/HRD",
                "predictors": ["ecw_tbw_surrogate", "brca_mutated", "hrd_high"],
                "auroc": surrogate_result["auroc"],
                "auroc_ci": [surrogate_result["ci_lower"], surrogate_result["ci_upper"]],
                "sensitivity": surrogate_result["sensitivity"],
                "specificity": surrogate_result["specificity"],
                "ppv": surrogate_result["ppv"],
                "npv": surrogate_result["npv"],
            },
            "model_comparison": comparison_result,
        },
        "figures": {
            "km_curves": str(km_fig_path),
            "roc_curves": str(roc_fig_path),
        },
    }
    
    # Save JSON report
    json_path = paths.reports_dir / f"validate_ecw_tbw_resistance_{tag}.json"
    write_json(json_path, results)
    print(f"   ✅ Saved JSON report: {json_path}")
    
    # Generate markdown summary
    md_lines = [
        "# ECW/TBW Surrogate Validation for Platinum Resistance",
        "",
        f"**Generated:** {results['run']['generated_at']}",
        f"**Cohort:** {tag}",
        "",
        "## Summary",
        "",
        f"- **Total Patients:** {results['cohort']['n_total']}",
        f"- **High ECW/TBW:** {results['cohort']['n_high_ecw_tbw']} ({results['cohort']['n_high_ecw_tbw']/results['cohort']['n_total']*100:.1f}%)",
        f"- **Low ECW/TBW:** {results['cohort']['n_low_ecw_tbw']} ({results['cohort']['n_low_ecw_tbw']/results['cohort']['n_total']*100:.1f}%)",
        f"- **Platinum Resistant:** {results['cohort']['n_resistant']} ({results['cohort']['n_resistant']/results['cohort']['n_total']*100:.1f}%)",
        "",
        "## Survival Analysis",
        "",
        f"- **Log-rank p-value:** {results['survival_analysis']['logrank_p_value']:.4f}",
        f"- **Median PFS (Low ECW/TBW):** {results['survival_analysis']['median_pfs_low_days']:.1f} days",
        f"- **Median PFS (High ECW/TBW):** {results['survival_analysis']['median_pfs_high_days']:.1f} days",
        f"- **Cox HR (High vs Low):** {results['survival_analysis']['cox_hr_high_vs_low']:.2f} ({results['survival_analysis']['cox_hr_ci'][0]:.2f}-{results['survival_analysis']['cox_hr_ci'][1]:.2f}), p={results['survival_analysis']['cox_p_value']:.4f}",
        "",
        "## Classification Validation",
        "",
        "### Baseline Model (BRCA/HRD Alone)",
        f"- **AUROC:** {results['classification_validation']['baseline_model']['auroc']:.3f} ({results['classification_validation']['baseline_model']['auroc_ci'][0]:.3f}-{results['classification_validation']['baseline_model']['auroc_ci'][1]:.3f})",
        f"- **Sensitivity:** {results['classification_validation']['baseline_model']['sensitivity']:.3f}",
        f"- **Specificity:** {results['classification_validation']['baseline_model']['specificity']:.3f}",
        "",
        "### Surrogate Model (ECW/TBW + BRCA/HRD)",
        f"- **AUROC:** {results['classification_validation']['surrogate_model']['auroc']:.3f} ({results['classification_validation']['surrogate_model']['auroc_ci'][0]:.3f}-{results['classification_validation']['surrogate_model']['auroc_ci'][1]:.3f})",
        f"- **Sensitivity:** {results['classification_validation']['surrogate_model']['sensitivity']:.3f}",
        f"- **Specificity:** {results['classification_validation']['surrogate_model']['specificity']:.3f}",
        "",
        "### Model Comparison",
        f"- **Improvement:** {comparison_result['comparison']['improvement']:+.3f} ({comparison_result['comparison']['improvement_pct']:+.1f}%)",
        f"- **DeLong test p-value:** {comparison_result['delong_test']['p_value']:.4f}",
        "",
        "## Figures",
        "",
        f"- **KM Curves:** {results['figures']['km_curves']}",
        f"- **ROC Curves:** {results['figures']['roc_curves']}",
    ]
    
    md_path = paths.reports_dir / f"validate_ecw_tbw_resistance_{tag}.md"
    write_md(md_path, "\n".join(md_lines))
    print(f"   ✅ Saved Markdown report: {md_path}")

    print()
    print("=" * 80)
    print("✅ ECW/TBW VALIDATION COMPLETE")
    print("=" * 80)
    
    return 0


if __name__ == "__main__":
    exit(main())



















