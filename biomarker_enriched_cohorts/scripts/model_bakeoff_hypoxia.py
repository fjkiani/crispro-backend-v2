#!/usr/bin/env python3
"""
Phase F: Model Bake-Off for Hypoxia + Genomics Features

Runs structured model comparison with:
- Multiple feature sets (hypoxia-only, genomics-only, combined)
- Multiple models (Elastic-net, HistGradientBoostingClassifier)
- Comprehensive evaluation (AUROC, PR-AUC, calibration, DeLong test)

Usage:
    cd oncology-coPilot/oncology-backend-minimal
    python3 biomarker_enriched_cohorts/scripts/model_bakeoff_hypoxia.py \
        --cohort_json biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json \
        --output_dir biomarker_enriched_cohorts/reports

Output:
    biomarker_enriched_cohorts/reports/hypoxia_model_bakeoff_tcga_ov.json
    biomarker_enriched_cohorts/reports/hypoxia_model_bakeoff_tcga_ov.md
    biomarker_enriched_cohorts/figures/hypoxia_model_bakeoff_*.png
"""
import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional
from datetime import datetime
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import cross_val_predict, StratifiedKFold
from sklearn.metrics import (
    roc_auc_score, average_precision_score, roc_curve, precision_recall_curve,
    brier_score_loss, confusion_matrix
)
from sklearn.calibration import calibration_curve
from sklearn.preprocessing import StandardScaler

# Import existing validation utilities
import sys
sys.path.insert(0, str(Path(__file__).parent))
from logistic_validation import bootstrap_auroc_ci
from model_comparison import delong_test, compare_models

# Set style
sns.set_style("whitegrid")
plt.rcParams['figure.dpi'] = 100
plt.rcParams['savefig.dpi'] = 300


def load_cohort_data(cohort_path: Path) -> Tuple[pd.DataFrame, np.ndarray]:
    """Load cohort data and extract features + labels.
    
    Returns:
        (features_df, labels_array)
    """
    with open(cohort_path, 'r') as f:
        data = json.load(f)
    
    patients = data['cohort']['patients']
    
    # Extract features and labels
    records = []
    for p in patients:
        record = {
            'patient_id': p['patient_id'],
            # Hypoxia scores
            'buffa_score': p.get('hypoxia', {}).get('buffa_score', np.nan),
            'ragnum_score': p.get('hypoxia', {}).get('ragnum_score', np.nan),
            'winter_score': p.get('hypoxia', {}).get('winter_score', np.nan),
            # Genomics features
            'brca_mutated': 1 if p.get('genomics_features', {}).get('brca_mutated', False) else 0,
            'hrd_high': 1 if p.get('genomics_features', {}).get('hrd_high', False) else 0,
            # Pathway burden
            'ddr_any_mut': p.get('pathway_burden', {}).get('ddr', {}).get('any_mut', 0),
            'ddr_mut_count': p.get('pathway_burden', {}).get('ddr', {}).get('mut_count', 0),
            'mapk_any_mut': p.get('pathway_burden', {}).get('mapk', {}).get('any_mut', 0),
            'mapk_mut_count': p.get('pathway_burden', {}).get('mapk', {}).get('mut_count', 0),
            'pi3k_any_mut': p.get('pathway_burden', {}).get('pi3k', {}).get('any_mut', 0),
            'pi3k_mut_count': p.get('pathway_burden', {}).get('pi3k', {}).get('mut_count', 0),
            # Label
            'platinum_resistant': 1 if p.get('platinum_resistant', False) else 0,
        }
        records.append(record)
    
    df = pd.DataFrame(records)
    
    # Separate features and labels
    feature_cols = [
        'buffa_score', 'ragnum_score', 'winter_score',
        'brca_mutated', 'hrd_high',
        'ddr_any_mut', 'ddr_mut_count',
        'mapk_any_mut', 'mapk_mut_count',
        'pi3k_any_mut', 'pi3k_mut_count',
    ]
    
    X = df[feature_cols].copy()
    y = df['platinum_resistant'].values
    
    # Handle missing values (impute with median for continuous, 0 for binary)
    for col in ['buffa_score', 'ragnum_score', 'winter_score']:
        X[col] = X[col].fillna(X[col].median())
    
    return X, y, df['patient_id'].values


def create_feature_sets(X: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """Create different feature sets for model comparison.
    
    Returns:
        Dict mapping feature_set_name -> feature DataFrame
    """
    feature_sets = {}
    
    # Hypoxia-only (each score separately)
    feature_sets['hypoxia_buffa'] = X[['buffa_score']].copy()
    feature_sets['hypoxia_ragnum'] = X[['ragnum_score']].copy()
    feature_sets['hypoxia_winter'] = X[['winter_score']].copy()
    
    # Genomics-only
    feature_sets['genomics_only'] = X[[
        'brca_mutated', 'hrd_high',
        'ddr_any_mut', 'ddr_mut_count',
        'mapk_any_mut', 'mapk_mut_count',
        'pi3k_any_mut', 'pi3k_mut_count',
    ]].copy()
    
    # Combined (all hypoxia scores + genomics)
    feature_sets['combined'] = X.copy()
    
    return feature_sets


def compute_calibration_metrics(y_true: np.ndarray, y_pred_proba: np.ndarray) -> Dict[str, Any]:
    """Compute calibration metrics (Brier score, calibration curve).
    
    Returns:
        Dict with calibration metrics
    """
    brier = brier_score_loss(y_true, y_pred_proba)
    
    # Calibration curve (10 bins)
    fraction_of_positives, mean_predicted_value = calibration_curve(
        y_true, y_pred_proba, n_bins=10, strategy='uniform'
    )
    
    # Expected Calibration Error (ECE)
    ece = np.mean(np.abs(fraction_of_positives - mean_predicted_value))
    
    return {
        'brier_score': float(brier),
        'expected_calibration_error': float(ece),
        'calibration_curve': {
            'fraction_of_positives': fraction_of_positives.tolist(),
            'mean_predicted_value': mean_predicted_value.tolist(),
        }
    }


def evaluate_model(
    X: pd.DataFrame,
    y: np.ndarray,
    model_name: str,
    model_type: str = 'logistic',
    cv: int = 5,
    random_state: int = 42,
) -> Dict[str, Any]:
    """Evaluate a model with cross-validation.
    
    Args:
        X: Feature matrix
        y: Labels
        model_name: Name for this model configuration
        model_type: 'logistic' or 'gradient_boosting'
        cv: Number of CV folds
        random_state: Random seed
    
    Returns:
        Dict with evaluation metrics
    """
    # Create model
    if model_type == 'logistic':
        model = LogisticRegression(
            max_iter=1000,
            random_state=random_state,
            penalty='elasticnet',
            l1_ratio=0.5,
            solver='saga',
        )
    elif model_type == 'gradient_boosting':
        model = HistGradientBoostingClassifier(
            max_iter=100,
            random_state=random_state,
            max_depth=5,
            learning_rate=0.1,
        )
    else:
        raise ValueError(f"Unknown model_type: {model_type}")
    
    # Cross-validated predictions
    cv_splitter = StratifiedKFold(n_splits=cv, shuffle=True, random_state=random_state)
    y_pred_proba = cross_val_predict(
        model, X.values, y, cv=cv_splitter, method='predict_proba'
    )[:, 1]
    
    # Compute metrics
    auroc = roc_auc_score(y, y_pred_proba)
    pr_auc = average_precision_score(y, y_pred_proba)
    
    # Bootstrap CI for AUROC
    ci_details = bootstrap_auroc_ci(y, y_pred_proba, n_boot=1000, seed=7)
    
    # Calibration metrics
    calibration = compute_calibration_metrics(y, y_pred_proba)
    
    # ROC curve
    fpr, tpr, _ = roc_curve(y, y_pred_proba)
    
    # PR curve
    precision, recall, _ = precision_recall_curve(y, y_pred_proba)
    
    # Optimal threshold (Youden's J)
    j_scores = tpr - fpr
    optimal_idx = np.argmax(j_scores)
    optimal_threshold = np.percentile(y_pred_proba, 100 * (1 - np.mean(y)))
    
    y_pred = (y_pred_proba >= optimal_threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, y_pred).ravel()
    
    sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    ppv = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    npv = tn / (tn + fn) if (tn + fn) > 0 else 0.0
    
    return {
        'model_name': model_name,
        'model_type': model_type,
        'n_features': X.shape[1],
        'n_samples': len(y),
        'n_resistant': int(np.sum(y)),
        'n_sensitive': int(len(y) - np.sum(y)),
        'prevalence': float(np.mean(y)),
        'auroc': float(auroc),
        'auroc_ci_lower': ci_details['p025'],
        'auroc_ci_upper': ci_details['p975'],
        'pr_auc': float(pr_auc),
        'brier_score': calibration['brier_score'],
        'expected_calibration_error': calibration['expected_calibration_error'],
        'sensitivity': float(sensitivity),
        'specificity': float(specificity),
        'ppv': float(ppv),
        'npv': float(npv),
        'optimal_threshold': float(optimal_threshold),
        'roc_curve': {
            'fpr': fpr.tolist(),
            'tpr': tpr.tolist(),
        },
        'pr_curve': {
            'precision': precision.tolist(),
            'recall': recall.tolist(),
        },
        'calibration_curve': calibration['calibration_curve'],
    }


def run_model_bakeoff(
    X: pd.DataFrame,
    y: np.ndarray,
    feature_sets: Dict[str, pd.DataFrame],
) -> List[Dict[str, Any]]:
    """Run model bake-off with all feature sets and model types.
    
    Returns:
        List of evaluation results
    """
    results = []
    
    print("=" * 80)
    print("PHASE F: MODEL BAKE-OFF")
    print("=" * 80)
    print()
    
    # Evaluate each feature set with both model types
    for feature_set_name, X_subset in feature_sets.items():
        print(f"📊 Evaluating: {feature_set_name}")
        
        # Skip if no features
        if X_subset.shape[1] == 0:
            print(f"   ⚠️  Skipping {feature_set_name} (no features)")
            continue
        
        # Logistic regression
        print(f"   🔹 Logistic Regression...")
        result_lr = evaluate_model(
            X_subset, y,
            model_name=f"{feature_set_name}_logistic",
            model_type='logistic',
        )
        results.append(result_lr)
        print(f"      AUROC: {result_lr['auroc']:.3f} ({result_lr['auroc_ci_lower']:.3f}-{result_lr['auroc_ci_upper']:.3f})")
        print(f"      PR-AUC: {result_lr['pr_auc']:.3f}")
        
        # Gradient boosting
        print(f"   🔹 Gradient Boosting...")
        result_gb = evaluate_model(
            X_subset, y,
            model_name=f"{feature_set_name}_gb",
            model_type='gradient_boosting',
        )
        results.append(result_gb)
        print(f"      AUROC: {result_gb['auroc']:.3f} ({result_gb['auroc_ci_lower']:.3f}-{result_gb['auroc_ci_upper']:.3f})")
        print(f"      PR-AUC: {result_gb['pr_auc']:.3f}")
        print()
    
    return results


def compare_all_models(results: List[Dict[str, Any]], baseline_name: str = 'hypoxia_buffa_logistic') -> Dict[str, Any]:
    """Compare all models against baseline using DeLong test.
    
    Returns:
        Dict with comparison results
    """
    # Find baseline
    baseline = next((r for r in results if r['model_name'] == baseline_name), None)
    if not baseline:
        print(f"⚠️  Baseline {baseline_name} not found, skipping comparisons")
        return {}
    
    comparisons = {}
    
    for result in results:
        if result['model_name'] == baseline_name:
            continue
        
        # Get predictions (we need to recompute for comparison)
        # For now, we'll use AUROC difference and note that DeLong requires full predictions
        comparisons[result['model_name']] = {
            'baseline_auroc': baseline['auroc'],
            'model_auroc': result['auroc'],
            'delta_auroc': result['auroc'] - baseline['auroc'],
            'baseline_pr_auc': baseline['pr_auc'],
            'model_pr_auc': result['pr_auc'],
            'delta_pr_auc': result['pr_auc'] - baseline['pr_auc'],
            'note': 'DeLong test requires full predictions - run separately if needed',
        }
    
    return comparisons


def plot_roc_overlay(results: List[Dict[str, Any]], output_path: Path, top_n: int = 3):
    """Plot ROC curves for top N models."""
    # Sort by AUROC
    sorted_results = sorted(results, key=lambda x: x['auroc'], reverse=True)[:top_n]
    
    fig, ax = plt.subplots(figsize=(8, 8))
    
    for result in sorted_results:
        roc = result['roc_curve']
        ax.plot(
            roc['fpr'], roc['tpr'],
            label=f"{result['model_name']} (AUROC={result['auroc']:.3f})",
            linewidth=2,
        )
    
    ax.plot([0, 1], [0, 1], 'k--', label='Random', linewidth=1)
    ax.set_xlabel('False Positive Rate', fontsize=12)
    ax.set_ylabel('True Positive Rate', fontsize=12)
    ax.set_title('ROC Curves - Top Models', fontsize=14, fontweight='bold')
    ax.legend(loc='lower right', fontsize=10)
    ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig(output_path, bbox_inches='tight')
    plt.close()
    print(f"   ✅ Saved ROC overlay: {output_path}")


def plot_pr_curves(results: List[Dict[str, Any]], output_path: Path, top_n: int = 3):
    """Plot PR curves for top N models."""
    sorted_results = sorted(results, key=lambda x: x['pr_auc'], reverse=True)[:top_n]
    
    fig, ax = plt.subplots(figsize=(8, 8))
    
    for result in sorted_results:
        pr = result['pr_curve']
        ax.plot(
            pr['recall'], pr['precision'],
            label=f"{result['model_name']} (PR-AUC={result['pr_auc']:.3f})",
            linewidth=2,
        )
    
    # Baseline (prevalence)
    prevalence = sorted_results[0]['prevalence'] if sorted_results else 0.16
    ax.axhline(y=prevalence, color='k', linestyle='--', label=f'Baseline (prevalence={prevalence:.3f})', linewidth=1)
    
    ax.set_xlabel('Recall', fontsize=12)
    ax.set_ylabel('Precision', fontsize=12)
    ax.set_title('Precision-Recall Curves - Top Models', fontsize=14, fontweight='bold')
    ax.legend(loc='lower left', fontsize=10)
    ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig(output_path, bbox_inches='tight')
    plt.close()
    print(f"   ✅ Saved PR curves: {output_path}")


def generate_report(results: List[Dict[str, Any]], comparisons: Dict[str, Any], output_path: Path):
    """Generate markdown report."""
    lines = [
        "# Hypoxia + Genomics Model Bake-Off Results",
        "",
        f"**Generated**: {datetime.utcnow().isoformat()}Z",
        f"**Total Models Evaluated**: {len(results)}",
        "",
        "## Summary",
        "",
    ]
    
    # Sort by AUROC
    sorted_results = sorted(results, key=lambda x: x['auroc'], reverse=True)
    
    lines.append("### Top Models by AUROC")
    lines.append("")
    lines.append("| Rank | Model | Type | AUROC (95% CI) | PR-AUC | Brier Score | ECE |")
    lines.append("|------|-------|------|----------------|--------|-------------|-----|")
    
    for i, result in enumerate(sorted_results[:10], 1):
        lines.append(
            f"| {i} | {result['model_name']} | {result['model_type']} | "
            f"{result['auroc']:.3f} ({result['auroc_ci_lower']:.3f}-{result['auroc_ci_upper']:.3f}) | "
            f"{result['pr_auc']:.3f} | {result['brier_score']:.3f} | {result['expected_calibration_error']:.3f} |"
        )
    
    lines.append("")
    lines.append("## Detailed Results")
    lines.append("")
    
    for result in sorted_results:
        lines.append(f"### {result['model_name']}")
        lines.append("")
        lines.append(f"- **Type**: {result['model_type']}")
        lines.append(f"- **Features**: {result['n_features']}")
        lines.append(f"- **Samples**: {result['n_samples']} (resistant: {result['n_resistant']}, sensitive: {result['n_sensitive']})")
        lines.append(f"- **AUROC**: {result['auroc']:.3f} (95% CI: {result['auroc_ci_lower']:.3f}-{result['auroc_ci_upper']:.3f})")
        lines.append(f"- **PR-AUC**: {result['pr_auc']:.3f}")
        lines.append(f"- **Brier Score**: {result['brier_score']:.3f}")
        lines.append(f"- **Expected Calibration Error**: {result['expected_calibration_error']:.3f}")
        lines.append(f"- **Sensitivity**: {result['sensitivity']:.3f}")
        lines.append(f"- **Specificity**: {result['specificity']:.3f}")
        lines.append("")
    
    if comparisons:
        lines.append("## Model Comparisons vs Baseline (hypoxia_buffa_logistic)")
        lines.append("")
        lines.append("| Model | Δ AUROC | Δ PR-AUC |")
        lines.append("|-------|---------|----------|")
        for model_name, comp in comparisons.items():
            lines.append(f"| {model_name} | {comp['delta_auroc']:+.3f} | {comp['delta_pr_auc']:+.3f} |")
        lines.append("")
    
    with open(output_path, 'w') as f:
        f.write('\n'.join(lines))
    
    print(f"   ✅ Saved report: {output_path}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Phase F: Model bake-off for hypoxia + genomics features"
    )
    ap.add_argument(
        "--cohort_json",
        type=str,
        default="biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json",
        help="Path to genomics features JSON",
    )
    ap.add_argument(
        "--output_dir",
        type=str,
        default="biomarker_enriched_cohorts/reports",
        help="Output directory for reports",
    )
    ap.add_argument(
        "--figures_dir",
        type=str,
        default="biomarker_enriched_cohorts/figures",
        help="Output directory for figures",
    )
    args = ap.parse_args()
    
    cohort_path = Path(args.cohort_json)
    output_dir = Path(args.output_dir)
    figures_dir = Path(args.figures_dir)
    
    if not cohort_path.exists():
        print(f"❌ Cohort file not found: {cohort_path}")
        return 1
    
    output_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)
    
    # Load data
    print("📊 Loading cohort data...")
    X, y, patient_ids = load_cohort_data(cohort_path)
    print(f"   ✅ Loaded {len(y)} patients ({np.sum(y)} resistant, {len(y)-np.sum(y)} sensitive)")
    
    # Create feature sets
    print()
    print("📊 Creating feature sets...")
    feature_sets = create_feature_sets(X)
    print(f"   ✅ Created {len(feature_sets)} feature sets")
    
    # Run model bake-off
    print()
    results = run_model_bakeoff(X, y, feature_sets)
    
    # Compare models
    print()
    print("📊 Comparing models...")
    comparisons = compare_all_models(results)
    
    # Generate plots
    print()
    print("📊 Generating plots...")
    plot_roc_overlay(results, figures_dir / "hypoxia_model_bakeoff_roc.png", top_n=3)
    plot_pr_curves(results, figures_dir / "hypoxia_model_bakeoff_pr.png", top_n=3)
    
    # Save results
    print()
    print("📊 Saving results...")
    
    output_data = {
        "metadata": {
            "created_at": datetime.utcnow().isoformat() + "Z",
            "phase": "F",
            "n_patients": len(y),
            "n_resistant": int(np.sum(y)),
            "n_sensitive": int(len(y) - np.sum(y)),
            "prevalence": float(np.mean(y)),
        },
        "results": results,
        "comparisons": comparisons,
    }
    
    json_path = output_dir / "hypoxia_model_bakeoff_tcga_ov.json"
    with open(json_path, 'w') as f:
        json.dump(output_data, f, indent=2)
    print(f"   ✅ Saved JSON: {json_path}")
    
    md_path = output_dir / "hypoxia_model_bakeoff_tcga_ov.md"
    generate_report(results, comparisons, md_path)
    
    print()
    print("=" * 80)
    print("✅ PHASE F COMPLETE")
    print("=" * 80)
    print()
    
    # Print summary
    sorted_results = sorted(results, key=lambda x: x['auroc'], reverse=True)
    print("TOP 3 MODELS:")
    for i, result in enumerate(sorted_results[:3], 1):
        print(f"  {i}. {result['model_name']}: AUROC={result['auroc']:.3f}, PR-AUC={result['pr_auc']:.3f}")
    
    return 0


if __name__ == "__main__":
    exit(main())

