#!/usr/bin/env python3
"""
Comprehensive Test Suite for Surrogate Validation Platform

Tests:
1. Surrogate formula computation
2. Logistic validation with bootstrap CIs
3. Model comparison (DeLong test)
4. ECW/TBW validation script
5. API endpoints (if available)
"""

import sys
from pathlib import Path

# Add scripts directory to path
SCRIPTS_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPTS_DIR))

import numpy as np
import pandas as pd
from sklearn.datasets import make_classification


def test_surrogate_formula():
    """Test surrogate formula computation."""
    print("\n" + "="*60)
    print("TEST 1: Surrogate Formula Computation")
    print("="*60)
    
    try:
        from surrogate_formula import compute_surrogate_biomarker, compute_ecw_tbw_surrogate
        
        # Create test data
        df = pd.DataFrame({
            'BMI': [25, 30, 22, 28],
            'albumin': [4.0, 3.5, 4.2, 3.8],
            'age': [55, 65, 50, 60],
        })
        
        # Test generic formula
        result = compute_surrogate_biomarker(
            cohort_df=df,
            formula="(BMI / albumin) * (1 + (age - 60) * 0.01)",
            threshold=0.42,
            threshold_direction="greater",
        )
        
        assert 'surrogate_value' in result.columns
        assert 'surrogate_group' in result.columns
        print("✅ Generic surrogate formula computation: PASSED")
        
        # Test ECW/TBW specific function
        result2 = compute_ecw_tbw_surrogate(df, threshold=0.42)
        assert 'ecw_tbw_surrogate' in result2.columns
        assert 'ecw_tbw_group' in result2.columns
        print("✅ ECW/TBW surrogate computation: PASSED")
        
        return True
    except Exception as e:
        print(f"❌ Surrogate formula test FAILED: {e}")
        return False


def test_logistic_validation():
    """Test logistic regression validation."""
    print("\n" + "="*60)
    print("TEST 2: Logistic Regression Validation")
    print("="*60)
    
    try:
        from logistic_validation import logistic_auroc_cv
        
        # Generate synthetic data
        X, y = make_classification(
            n_samples=200,
            n_features=3,
            n_informative=2,
            n_redundant=1,
            n_classes=2,
            random_state=42,
        )
        
        result = logistic_auroc_cv(X, y, cv=5)
        
        assert 'auroc' in result
        assert 'ci_lower' in result
        assert 'ci_upper' in result
        assert result['auroc'] > 0.5  # Should be better than random
        print(f"✅ Logistic validation: PASSED (AUROC={result['auroc']:.3f})")
        
        return True
    except Exception as e:
        print(f"❌ Logistic validation test FAILED: {e}")
        return False


def test_model_comparison():
    """Test model comparison (DeLong test)."""
    print("\n" + "="*60)
    print("TEST 3: Model Comparison (DeLong Test)")
    print("="*60)
    
    try:
        from model_comparison import compare_models, delong_test
        
        # Generate synthetic data
        np.random.seed(42)
        n = 200
        y_true = np.random.binomial(1, 0.3, n)
        
        # Baseline model (lower performance)
        baseline_scores = np.random.rand(n) * 0.5 + 0.3
        
        # Surrogate model (higher performance)
        surrogate_scores = baseline_scores + np.random.rand(n) * 0.2 + 0.1
        surrogate_scores = np.clip(surrogate_scores, 0, 1)
        
        # Test DeLong test directly
        delong_result = delong_test(y_true, baseline_scores, surrogate_scores)
        assert 'p_value' in delong_result
        assert 'difference' in delong_result
        print(f"✅ DeLong test: PASSED (p={delong_result['p_value']:.4f})")
        
        # Test compare_models
        comparison = compare_models(
            y_true,
            baseline_scores,
            surrogate_scores,
            baseline_name="Baseline",
            surrogate_name="Surrogate",
        )
        assert 'comparison' in comparison
        assert 'delong_test' in comparison
        print(f"✅ Model comparison: PASSED")
        
        return True
    except Exception as e:
        print(f"❌ Model comparison test FAILED: {e}")
        return False


def test_validation_utils():
    """Test validation utilities."""
    print("\n" + "="*60)
    print("TEST 4: Validation Utilities")
    print("="*60)
    
    try:
        from _validation_utils import km_and_logrank
        
        # Create test survival data
        df = pd.DataFrame({
            'time': [100, 200, 150, 300, 250, 180, 220, 280],
            'event': [True, False, True, False, True, True, False, True],
            'group': ['Low', 'Low', 'High', 'High', 'Low', 'High', 'Low', 'High'],
        })
        
        result = km_and_logrank(
            df=df,
            time_col='time',
            event_col='event',
            group_col='group',
            group_a='Low',
            group_b='High',
        )
        
        assert 'p_value' in result
        assert 'n_a' in result
        assert 'n_b' in result
        print(f"✅ KM and log-rank test: PASSED (p={result.get('p_value', 'N/A')})")
        
        return True
    except Exception as e:
        print(f"❌ Validation utilities test FAILED: {e}")
        return False


def main():
    """Run all tests."""
    print("\n" + "="*60)
    print("SURROGATE VALIDATION PLATFORM - TEST SUITE")
    print("="*60)
    
    results = []
    
    results.append(("Surrogate Formula", test_surrogate_formula()))
    results.append(("Logistic Validation", test_logistic_validation()))
    results.append(("Model Comparison", test_model_comparison()))
    results.append(("Validation Utilities", test_validation_utils()))
    
    # Summary
    print("\n" + "="*60)
    print("TEST SUMMARY")
    print("="*60)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✅ PASSED" if result else "❌ FAILED"
        print(f"{name}: {status}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n🎉 All tests passed!")
        return 0
    else:
        print(f"\n⚠️  {total - passed} test(s) failed")
        return 1


if __name__ == "__main__":
    exit(main())



















