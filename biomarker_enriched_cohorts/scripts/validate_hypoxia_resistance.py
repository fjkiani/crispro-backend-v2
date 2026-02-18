#!/usr/bin/env python3
"""
Hypoxia Score Surrogate Validation for Platinum Resistance Prediction

Purpose:
- Validate hypoxia score (BUFFA) as a surrogate biomarker for platinum resistance
- Compare hypoxia alone vs BRCA/HRD baseline vs hypoxia + BRCA/HRD combined
- Generate publication-ready validation metrics

Hypothesis:
- High hypoxia score predicts platinum resistance (PFS < 6 months) in ovarian cancer
- Hypoxia + BRCA/HRD improves prediction over BRCA/HRD alone

Outputs:
- reports/validate_hypoxia_resistance_<tag>.json
- reports/validate_hypoxia_resistance_<tag>.md
- figures/figure_hypoxia_km_curves.png
- figures/figure_hypoxia_roc_curves.png
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Any, Optional

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from lifelines import CoxPHFitter

# Import our platform components
import sys
SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

from logistic_validation import logistic_auroc_cv
from model_comparison import compare_models
from _validation_utils import km_and_logrank, write_json, write_md, now_utc_iso
from baseline_comparison_io import cox_hr


def cox_hr_wrapper(
    sub: pd.DataFrame,
    time_col: str,
    event_col: str,
    group_col: str,
    pos_label: str = "High",
) -> tuple[Optional[float], tuple[Optional[float], Optional[float]], Optional[float]]:
    """Wrapper for cox_hr function."""
    return cox_hr(sub, time_col=time_col, event_col=event_col, group_col=group_col, pos_label=pos_label)


def load_hypoxia_cohort(cohort_path: Path) -> pd.DataFrame:
    """Load hypoxia-enriched cohort JSON."""
    with open(cohort_path) as f:
        data = json.load(f)
    
    patients = data.get("cohort", {}).get("patients", [])
    rows = []
    
    for pt in patients:
        hypoxia = pt.get("hypoxia", {})
        outcomes = pt.get("outcomes", {})
        biomarkers = pt.get("biomarkers", {})
        
        rows.append({
            "patient_id": pt.get("patient_id"),
            "buffa_hypoxia_score": hypoxia.get("buffa_score"),
            "ragnum_hypoxia_score": hypoxia.get("ragnum_score"),
            "winter_hypoxia_score": hypoxia.get("winter_score"),
            "pfs_days": outcomes.get("pfs_days"),
            "pfs_event": outcomes.get("pfs_event"),
            "pfs_months": outcomes.get("pfs_months"),
            "os_days": outcomes.get("os_days"),
            "os_event": outcomes.get("os_event"),
            "os_months": outcomes.get("os_months"),
            "platinum_resistant": pt.get("platinum_resistant"),
            "age": pt.get("demographics", {}).get("age"),
            "brca_somatic": biomarkers.get("brca_somatic"),
            "brca_germline": biomarkers.get("brca_germline"),
            "hrd_proxy": biomarkers.get("hrd_proxy"),
            "brca_mutated": biomarkers.get("brca_mutated", False),
            "hrd_high": biomarkers.get("hrd_high", False),
        })
    
    df = pd.DataFrame(rows)
    
    # Convert types
    for col in ["buffa_hypoxia_score", "ragnum_hypoxia_score", "winter_hypoxia_score", 
                "pfs_days", "os_days", "pfs_months", "os_months", "age"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    
    # Convert boolean columns
    for col in ["pfs_event", "os_event", "platinum_resistant", "brca_mutated", "hrd_high"]:
        if col in df.columns:
            df[col] = df[col].map(lambda x: True if x is True or x == 1 else (False if x is False or x == 0 else np.nan))
    
    return df


def create_hypoxia_groups(df: pd.DataFrame, score_col: str = "buffa_hypoxia_score") -> pd.DataFrame:
    """
    Create High/Low hypoxia groups based on median split.
    
    Args:
        df: DataFrame with hypoxia scores
        score_col: Column name for hypoxia score (default: buffa_hypoxia_score)
    
    Returns:
        DataFrame with added 'hypoxia_group' column
    """
    df = df.copy()
    
    # Calculate median
    median_score = df[score_col].median()
    
    # Create groups
    df["hypoxia_group"] = pd.Series([None] * len(df), dtype='object')
    known_scores = df[score_col].notna()
    df.loc[known_scores & (df[score_col] > median_score), "hypoxia_group"] = "High"
    df.loc[known_scores & (df[score_col] <= median_score), "hypoxia_group"] = "Low"
    
    return df, median_score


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
    hypoxia_result: Dict[str, Any],
    baseline_result: Dict[str, Any],
    combined_result: Dict[str, Any],
    out_path: Path,
) -> None:
    """Plot ROC curves for all three models."""
    fig, ax = plt.subplots(figsize=(8, 8))
    
    # Hypoxia alone
    hypoxia_roc = hypoxia_result.get("roc_curve", {})
    if hypoxia_roc:
        ax.plot(
            hypoxia_roc["fpr"],
            hypoxia_roc["tpr"],
            label=f"Hypoxia Alone (AUC={hypoxia_result['auroc']:.3f})",
            linewidth=2,
        )
    
    # Baseline (BRCA/HRD)
    baseline_roc = baseline_result.get("roc_curve", {})
    if baseline_roc:
        ax.plot(
            baseline_roc["fpr"],
            baseline_roc["tpr"],
            label=f"BRCA/HRD Baseline (AUC={baseline_result['auroc']:.3f})",
            linewidth=2,
        )
    
    # Combined
    combined_roc = combined_result.get("roc_curve", {})
    if combined_roc:
        ax.plot(
            combined_roc["fpr"],
            combined_roc["tpr"],
            label=f"Hypoxia + BRCA/HRD (AUC={combined_result['auroc']:.3f})",
            linewidth=2,
            linestyle="--",
        )
    
    # Diagonal reference line
    ax.plot([0, 1], [0, 1], "k--", alpha=0.5, label="Random")
    
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title("ROC Curves: Hypoxia vs Baseline vs Combined")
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
        required=True,
        help="Path to hypoxia-enriched cohort JSON",
    )
    ap.add_argument(
        "--endpoint",
        type=str,
        default="pfs",
        choices=["pfs", "os", "pfi"],
        help="Endpoint for survival analysis: pfs (PFS), os (OS), or pfi (PFI, same as PFS in TCGA-OV) (default: pfs)",
    )
    ap.add_argument(
        "--time_col",
        type=str,
        default=None,
        help="Time column for survival analysis (overrides --endpoint if provided)",
    )
    ap.add_argument(
        "--event_col",
        type=str,
        default=None,
        help="Event column for survival analysis (overrides --endpoint if provided)",
    )
    ap.add_argument(
        "--hypoxia_score",
        type=str,
        default="buffa",
        choices=["buffa", "ragnum", "winter"],
        help="Hypoxia score to use (default: buffa)",
    )
    ap.add_argument(
        "--tag",
        type=str,
        default=None,
        help="Tag for output files (default: inferred from cohort name)",
    )
    args = ap.parse_args()
    
    # Map endpoint to time/event columns if not explicitly provided
    if args.time_col is None or args.event_col is None:
        endpoint_map = {
            "pfs": ("pfs_days", "pfs_event"),
            "os": ("os_days", "os_event"),
            "pfi": ("pfs_days", "pfs_event"),  # PFI = PFS in TCGA-OV
        }
        if args.endpoint in endpoint_map:
            args.time_col, args.event_col = endpoint_map[args.endpoint]
        else:
            # Fallback to PFS if endpoint not recognized
            args.time_col, args.event_col = endpoint_map["pfs"]

    # Setup paths
    root = Path(__file__).resolve().parent.parent
    cohort_path = Path(args.cohort_json)
    
    if not cohort_path.exists():
        print(f"❌ Cohort file not found: {cohort_path}")
        return 1

    # Build tag: include endpoint and hypoxia score
    base_tag = args.tag or cohort_path.stem
    tag = f"{base_tag}_{args.hypoxia_score}_{args.endpoint}"
    
    figures_dir = root / "figures"
    reports_dir = root / "reports"
    figures_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print("HYPOXIA SURROGATE VALIDATION FOR PLATINUM RESISTANCE")
    print("=" * 80)
    print()

    # Step 1: Load cohort
    print("📊 Step 1: Loading hypoxia-enriched cohort...")
    df = load_hypoxia_cohort(cohort_path)
    print(f"   ✅ Loaded {len(df)} patients")
    
    # Check required fields
    score_col = f"{args.hypoxia_score}_hypoxia_score"
    if score_col not in df.columns:
        print(f"   ❌ Hypoxia score column not found: {score_col}")
        return 1
    
    n_resistant = int(df["platinum_resistant"].sum()) if "platinum_resistant" in df.columns else 0
    n_sensitive = int((df["platinum_resistant"] == False).sum()) if "platinum_resistant" in df.columns else 0
    print(f"   ✅ Platinum Resistant: {n_resistant} patients")
    print(f"   ✅ Platinum Sensitive: {n_sensitive} patients")

    # Step 2: Create hypoxia groups (median split)
    print()
    print(f"📊 Step 2: Creating hypoxia groups ({args.hypoxia_score.upper()} score, median split)...")
    df, median_score = create_hypoxia_groups(df, score_col=score_col)
    
    n_high = (df["hypoxia_group"] == "High").sum()
    n_low = (df["hypoxia_group"] == "Low").sum()
    print(f"   ✅ High Hypoxia: {n_high} patients (median threshold: {median_score:.2f})")
    print(f"   ✅ Low Hypoxia: {n_low} patients")

    # Step 3: Survival Analysis (KM + Cox)
    print()
    print("📊 Step 3: Running survival analysis...")
    
    # Filter to valid data
    survival_df = df[
        df[[args.time_col, args.event_col, "hypoxia_group"]].notna().all(axis=1)
    ].copy()
    survival_df = survival_df[survival_df["hypoxia_group"].isin(["High", "Low"])]
    
    if len(survival_df) < 20:
        print(f"   ⚠️  Insufficient data for survival analysis (n={len(survival_df)})")
        return 1
    
    # Kaplan-Meier
    km_stats = km_and_logrank(
        df=survival_df,
        time_col=args.time_col,
        event_col=args.event_col,
        group_col="hypoxia_group",
        group_a="Low",
        group_b="High",
    )
    
    endpoint_label = args.endpoint.upper()
    print(f"   ✅ Log-rank p-value: {km_stats.get('p_value'):.4f}")
    print(f"   ✅ Median {endpoint_label} (Low): {km_stats.get('median_days_a'):.1f} days")
    print(f"   ✅ Median {endpoint_label} (High): {km_stats.get('median_days_b'):.1f} days")
    
    # Cox Proportional Hazards
    hr, (hr_lo, hr_hi), cox_p = cox_hr_wrapper(
        sub=survival_df,
        time_col=args.time_col,
        event_col=args.event_col,
        group_col="hypoxia_group",
        pos_label="High",
    )
    
    if hr is not None:
        print(f"   ✅ Cox HR (High vs Low): {hr:.2f} ({hr_lo:.2f}-{hr_hi:.2f}), p={cox_p:.4f}")
    
    # Plot KM curves
    km_fig_path = figures_dir / f"figure_hypoxia_km_curves_{tag}.png"
    plot_km_curves(km_stats, f"{endpoint_label} by Hypoxia Group ({args.hypoxia_score.upper()}, {base_tag})", km_fig_path)
    print(f"   ✅ Saved KM curves: {km_fig_path}")

    # Step 4: Classification Validation (LogReg + AUROC)
    print()
    print("📊 Step 4: Running classification validation...")
    
    # Filter to valid data
    classification_df = df[
        df[["platinum_resistant", score_col, "brca_mutated", "hrd_high"]].notna().all(axis=1)
    ].copy()
    
    if len(classification_df) < 20:
        print(f"   ⚠️  Insufficient data for classification (n={len(classification_df)})")
        return 1
    
    y = classification_df["platinum_resistant"].astype(int).values
    
    # Model 1: Hypoxia alone
    print("   Testing Model 1: Hypoxia alone...")
    X_hypoxia = classification_df[[score_col]].values
    hypoxia_result = logistic_auroc_cv(X_hypoxia, y, cv=5)
    print(f"      ✅ AUROC: {hypoxia_result['auroc']:.3f} ({hypoxia_result['ci_lower']:.3f}-{hypoxia_result['ci_upper']:.3f})")
    
    # Model 2: BRCA/HRD baseline
    print("   Testing Model 2: BRCA/HRD baseline...")
    X_baseline = classification_df[["brca_mutated", "hrd_high"]].values
    baseline_result = logistic_auroc_cv(X_baseline, y, cv=5)
    print(f"      ✅ AUROC: {baseline_result['auroc']:.3f} ({baseline_result['ci_lower']:.3f}-{baseline_result['ci_upper']:.3f})")
    
    # Model 3: Hypoxia + BRCA/HRD combined
    print("   Testing Model 3: Hypoxia + BRCA/HRD combined...")
    X_combined = classification_df[[score_col, "brca_mutated", "hrd_high"]].values
    combined_result = logistic_auroc_cv(X_combined, y, cv=5)
    print(f"      ✅ AUROC: {combined_result['auroc']:.3f} ({combined_result['ci_lower']:.3f}-{combined_result['ci_upper']:.3f})")
    
    # Model comparison (DeLong test)
    print()
    print("📊 Step 5: Comparing models (DeLong test)...")
    
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import cross_val_predict
    
    baseline_model = LogisticRegression(max_iter=1000, random_state=42)
    combined_model = LogisticRegression(max_iter=1000, random_state=42)
    
    baseline_scores = cross_val_predict(baseline_model, X_baseline, y, cv=5, method='predict_proba')[:, 1]
    combined_scores = cross_val_predict(combined_model, X_combined, y, cv=5, method='predict_proba')[:, 1]
    
    comparison_result = compare_models(
        y,
        baseline_scores,
        combined_scores,
        baseline_name="BRCA/HRD Alone",
        surrogate_name="Hypoxia + BRCA/HRD",
    )
    
    print(f"   ✅ Improvement: {comparison_result['comparison']['improvement']:+.3f} ({comparison_result['comparison']['improvement_pct']:+.1f}%)")
    print(f"   ✅ DeLong test p-value: {comparison_result['delong_test']['p_value']:.4f}")
    print(f"   ✅ Significant: {comparison_result['comparison']['is_significant']}")
    
    # Also compare hypoxia vs baseline
    hypoxia_model = LogisticRegression(max_iter=1000, random_state=42)
    hypoxia_scores = cross_val_predict(hypoxia_model, X_hypoxia, y, cv=5, method='predict_proba')[:, 1]
    
    hypoxia_vs_baseline = compare_models(
        y,
        baseline_scores,
        hypoxia_scores,
        baseline_name="BRCA/HRD Alone",
        surrogate_name="Hypoxia Alone",
    )
    
    print(f"   ✅ Hypoxia vs Baseline improvement: {hypoxia_vs_baseline['comparison']['improvement']:+.3f} ({hypoxia_vs_baseline['comparison']['improvement_pct']:+.1f}%)")
    print(f"   ✅ Hypoxia vs Baseline p-value: {hypoxia_vs_baseline['delong_test']['p_value']:.4f}")
    
    # Plot ROC curves
    roc_fig_path = figures_dir / f"figure_hypoxia_roc_curves_{tag}.png"
    plot_roc_curves(hypoxia_result, baseline_result, combined_result, roc_fig_path)
    print(f"   ✅ Saved ROC curves: {roc_fig_path}")

    # Step 6: Compile results
    print()
    print("📊 Step 6: Compiling results...")
    
    results = {
        "run": {
            "generated_at": now_utc_iso(),
            "cohort_path": str(cohort_path),
            "tag": tag,
            "hypoxia_score_used": args.hypoxia_score.upper(),
            "endpoint": args.endpoint.upper(),
            "median_threshold": float(median_score),
            "endpoint": {
                "time_col": args.time_col,
                "event_col": args.event_col,
                "label": endpoint_label,
            },
        },
        "cohort": {
            "n_total": int(len(df)),
            "n_high_hypoxia": int(n_high),
            "n_low_hypoxia": int(n_low),
            "n_resistant": int(n_resistant),
            "n_sensitive": int(n_sensitive),
        },
        "survival_analysis": {
            "n_analyzed": int(len(survival_df)),
            "endpoint": endpoint_label,
            "logrank_p_value": km_stats.get("p_value"),
            "logrank_statistic": km_stats.get("test_statistic"),
            f"median_{args.endpoint.lower()}_low_days": km_stats.get("median_days_a"),
            f"median_{args.endpoint.lower()}_high_days": km_stats.get("median_days_b"),
            "cox_hr_high_vs_low": hr,
            "cox_hr_ci": [hr_lo, hr_hi] if hr is not None else None,
            "cox_p_value": cox_p,
        },
        "classification_validation": {
            "n_analyzed": int(len(classification_df)),
            "hypoxia_alone": {
                "name": f"{args.hypoxia_score.upper()} Hypoxia Alone",
                "predictors": [score_col],
                "auroc": hypoxia_result["auroc"],
                "auroc_ci": [hypoxia_result["ci_lower"], hypoxia_result["ci_upper"]],
                "sensitivity": hypoxia_result["sensitivity"],
                "specificity": hypoxia_result["specificity"],
                "ppv": hypoxia_result["ppv"],
                "npv": hypoxia_result["npv"],
            },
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
            "combined_model": {
                "name": f"{args.hypoxia_score.upper()} Hypoxia + BRCA/HRD",
                "predictors": [score_col, "brca_mutated", "hrd_high"],
                "auroc": combined_result["auroc"],
                "auroc_ci": [combined_result["ci_lower"], combined_result["ci_upper"]],
                "sensitivity": combined_result["sensitivity"],
                "specificity": combined_result["specificity"],
                "ppv": combined_result["ppv"],
                "npv": combined_result["npv"],
            },
            "model_comparison": {
                "hypoxia_vs_baseline": hypoxia_vs_baseline,
                "combined_vs_baseline": comparison_result,
            },
        },
        "figures": {
            "km_curves": str(km_fig_path),
            "roc_curves": str(roc_fig_path),
        },
    }
    
    # Save JSON report
    json_path = reports_dir / f"validate_hypoxia_resistance_{tag}.json"
    write_json(json_path, results)
    print(f"   ✅ Saved JSON report: {json_path}")
    
    # Generate markdown summary
    md_lines = [
        "# Hypoxia Surrogate Validation for Platinum Resistance",
        "",
        f"**Generated:** {results['run']['generated_at']}",
        f"**Cohort:** {tag}",
        f"**Hypoxia Score:** {args.hypoxia_score.upper()}",
        "",
        "## Summary",
        "",
        f"- **Total Patients:** {results['cohort']['n_total']}",
        f"- **High Hypoxia:** {results['cohort']['n_high_hypoxia']} ({results['cohort']['n_high_hypoxia']/results['cohort']['n_total']*100:.1f}%)",
        f"- **Low Hypoxia:** {results['cohort']['n_low_hypoxia']} ({results['cohort']['n_low_hypoxia']/results['cohort']['n_total']*100:.1f}%)",
        f"- **Platinum Resistant:** {results['cohort']['n_resistant']} ({results['cohort']['n_resistant']/results['cohort']['n_total']*100:.1f}%)",
        f"- **Median Threshold:** {results['run']['median_threshold']:.2f}",
        "",
        "## Survival Analysis",
        "",
        f"- **Endpoint:** {results['run']['endpoint']['label']}",
        f"- **Log-rank p-value:** {results['survival_analysis']['logrank_p_value']:.4f}",
        f"- **Median {results['run']['endpoint']['label']} (Low Hypoxia):** {results['survival_analysis'].get(f'median_{args.endpoint.lower()}_low_days', results['survival_analysis'].get('median_pfs_low_days', 'N/A')):.1f} days",
        f"- **Median {results['run']['endpoint']['label']} (High Hypoxia):** {results['survival_analysis'].get(f'median_{args.endpoint.lower()}_high_days', results['survival_analysis'].get('median_pfs_high_days', 'N/A')):.1f} days",
        f"- **Cox HR (High vs Low):** {results['survival_analysis']['cox_hr_high_vs_low']:.2f} ({results['survival_analysis']['cox_hr_ci'][0]:.2f}-{results['survival_analysis']['cox_hr_ci'][1]:.2f}), p={results['survival_analysis']['cox_p_value']:.4f}",
        "",
        "## Classification Validation",
        "",
        "### Hypoxia Alone",
        f"- **AUROC:** {results['classification_validation']['hypoxia_alone']['auroc']:.3f} ({results['classification_validation']['hypoxia_alone']['auroc_ci'][0]:.3f}-{results['classification_validation']['hypoxia_alone']['auroc_ci'][1]:.3f})",
        f"- **Sensitivity:** {results['classification_validation']['hypoxia_alone']['sensitivity']:.3f}",
        f"- **Specificity:** {results['classification_validation']['hypoxia_alone']['specificity']:.3f}",
        "",
        "### Baseline Model (BRCA/HRD Alone)",
        f"- **AUROC:** {results['classification_validation']['baseline_model']['auroc']:.3f} ({results['classification_validation']['baseline_model']['auroc_ci'][0]:.3f}-{results['classification_validation']['baseline_model']['auroc_ci'][1]:.3f})",
        f"- **Sensitivity:** {results['classification_validation']['baseline_model']['sensitivity']:.3f}",
        f"- **Specificity:** {results['classification_validation']['baseline_model']['specificity']:.3f}",
        "",
        "### Combined Model (Hypoxia + BRCA/HRD)",
        f"- **AUROC:** {results['classification_validation']['combined_model']['auroc']:.3f} ({results['classification_validation']['combined_model']['auroc_ci'][0]:.3f}-{results['classification_validation']['combined_model']['auroc_ci'][1]:.3f})",
        f"- **Sensitivity:** {results['classification_validation']['combined_model']['sensitivity']:.3f}",
        f"- **Specificity:** {results['classification_validation']['combined_model']['specificity']:.3f}",
        "",
        "## Model Comparison",
        "",
        "### Hypoxia vs Baseline",
        f"- **Improvement:** {hypoxia_vs_baseline['comparison']['improvement']:+.3f} ({hypoxia_vs_baseline['comparison']['improvement_pct']:+.1f}%)",
        f"- **DeLong test p-value:** {hypoxia_vs_baseline['delong_test']['p_value']:.4f}",
        f"- **Significant:** {hypoxia_vs_baseline['comparison']['is_significant']}",
        "",
        "### Combined vs Baseline",
        f"- **Improvement:** {comparison_result['comparison']['improvement']:+.3f} ({comparison_result['comparison']['improvement_pct']:+.1f}%)",
        f"- **DeLong test p-value:** {comparison_result['delong_test']['p_value']:.4f}",
        f"- **Significant:** {comparison_result['comparison']['is_significant']}",
        "",
        "## Figures",
        "",
        f"- **KM Curves:** {results['figures']['km_curves']}",
        f"- **ROC Curves:** {results['figures']['roc_curves']}",
    ]
    
    md_path = reports_dir / f"validate_hypoxia_resistance_{tag}.md"
    write_md(md_path, "\n".join(md_lines))
    print(f"   ✅ Saved Markdown report: {md_path}")

    print()
    print("=" * 80)
    print("✅ HYPOXIA VALIDATION COMPLETE")
    print("=" * 80)
    print()
    print("📊 KEY FINDINGS:")
    print(f"   • Hypoxia alone AUROC: {hypoxia_result['auroc']:.3f}")
    print(f"   • Baseline (BRCA/HRD) AUROC: {baseline_result['auroc']:.3f}")
    print(f"   • Combined AUROC: {combined_result['auroc']:.3f}")
    print(f"   • Combined improvement: {comparison_result['comparison']['improvement']:+.3f} ({comparison_result['comparison']['improvement_pct']:+.1f}%)")
    if comparison_result['comparison']['is_significant']:
        print(f"   • ✅ SIGNIFICANT improvement (p={comparison_result['delong_test']['p_value']:.4f})")
    else:
        print(f"   • ⚠️  Not significant (p={comparison_result['delong_test']['p_value']:.4f})")
    
    return 0


if __name__ == "__main__":
    exit(main())

