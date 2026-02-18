# Hypoxia + Genomics Model Bake-Off Results

**Generated**: 2026-01-03T05:59:48.665570Z
**Total Models Evaluated**: 10

## Summary

### Top Models by AUROC

| Rank | Model | Type | AUROC (95% CI) | PR-AUC | Brier Score | ECE |
|------|-------|------|----------------|--------|-------------|-----|
| 1 | hypoxia_buffa_gb | gradient_boosting | 0.600 (0.483-0.701) | 0.214 | 0.137 | 0.077 |
| 2 | combined_gb | gradient_boosting | 0.526 (0.412-0.636) | 0.190 | 0.156 | 0.258 |
| 3 | hypoxia_buffa_logistic | logistic | 0.496 (0.395-0.593) | 0.160 | 0.138 | 0.082 |
| 4 | hypoxia_ragnum_gb | gradient_boosting | 0.488 (0.387-0.590) | 0.153 | 0.144 | 0.117 |
| 5 | genomics_only_gb | gradient_boosting | 0.479 (0.381-0.575) | 0.157 | 0.136 | 0.000 |
| 6 | combined_logistic | logistic | 0.429 (0.339-0.523) | 0.139 | 0.142 | 0.209 |
| 7 | genomics_only_logistic | logistic | 0.427 (0.326-0.525) | 0.142 | 0.138 | 0.133 |
| 8 | hypoxia_ragnum_logistic | logistic | 0.422 (0.331-0.517) | 0.136 | 0.138 | 0.113 |
| 9 | hypoxia_winter_logistic | logistic | 0.422 (0.327-0.517) | 0.135 | 0.141 | 0.140 |
| 10 | hypoxia_winter_gb | gradient_boosting | 0.376 (0.279-0.477) | 0.127 | 0.153 | 0.148 |

## Detailed Results

### hypoxia_buffa_gb

- **Type**: gradient_boosting
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.600 (95% CI: 0.483-0.701)
- **PR-AUC**: 0.214
- **Brier Score**: 0.137
- **Expected Calibration Error**: 0.077
- **Sensitivity**: 0.273
- **Specificity**: 0.841

### combined_gb

- **Type**: gradient_boosting
- **Features**: 11
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.526 (95% CI: 0.412-0.636)
- **PR-AUC**: 0.190
- **Brier Score**: 0.156
- **Expected Calibration Error**: 0.258
- **Sensitivity**: 0.242
- **Specificity**: 0.853

### hypoxia_buffa_logistic

- **Type**: logistic
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.496 (95% CI: 0.395-0.593)
- **PR-AUC**: 0.160
- **Brier Score**: 0.138
- **Expected Calibration Error**: 0.082
- **Sensitivity**: 0.121
- **Specificity**: 0.829

### hypoxia_ragnum_gb

- **Type**: gradient_boosting
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.488 (95% CI: 0.387-0.590)
- **PR-AUC**: 0.153
- **Brier Score**: 0.144
- **Expected Calibration Error**: 0.117
- **Sensitivity**: 0.061
- **Specificity**: 0.806

### genomics_only_gb

- **Type**: gradient_boosting
- **Features**: 8
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.479 (95% CI: 0.381-0.575)
- **PR-AUC**: 0.157
- **Brier Score**: 0.136
- **Expected Calibration Error**: 0.000
- **Sensitivity**: 0.182
- **Specificity**: 0.788

### combined_logistic

- **Type**: logistic
- **Features**: 11
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.429 (95% CI: 0.339-0.523)
- **PR-AUC**: 0.139
- **Brier Score**: 0.142
- **Expected Calibration Error**: 0.209
- **Sensitivity**: 0.061
- **Specificity**: 0.818

### genomics_only_logistic

- **Type**: logistic
- **Features**: 8
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.427 (95% CI: 0.326-0.525)
- **PR-AUC**: 0.142
- **Brier Score**: 0.138
- **Expected Calibration Error**: 0.133
- **Sensitivity**: 0.182
- **Specificity**: 0.765

### hypoxia_ragnum_logistic

- **Type**: logistic
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.422 (95% CI: 0.331-0.517)
- **PR-AUC**: 0.136
- **Brier Score**: 0.138
- **Expected Calibration Error**: 0.113
- **Sensitivity**: 0.091
- **Specificity**: 0.824

### hypoxia_winter_logistic

- **Type**: logistic
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.422 (95% CI: 0.327-0.517)
- **PR-AUC**: 0.135
- **Brier Score**: 0.141
- **Expected Calibration Error**: 0.140
- **Sensitivity**: 0.030
- **Specificity**: 0.812

### hypoxia_winter_gb

- **Type**: gradient_boosting
- **Features**: 1
- **Samples**: 203 (resistant: 33, sensitive: 170)
- **AUROC**: 0.376 (95% CI: 0.279-0.477)
- **PR-AUC**: 0.127
- **Brier Score**: 0.153
- **Expected Calibration Error**: 0.148
- **Sensitivity**: 0.061
- **Specificity**: 0.818

## Model Comparisons vs Baseline (hypoxia_buffa_logistic)

| Model | Δ AUROC | Δ PR-AUC |
|-------|---------|----------|
| hypoxia_buffa_gb | +0.104 | +0.053 |
| hypoxia_ragnum_logistic | -0.073 | -0.024 |
| hypoxia_ragnum_gb | -0.007 | -0.007 |
| hypoxia_winter_logistic | -0.074 | -0.025 |
| hypoxia_winter_gb | -0.120 | -0.034 |
| genomics_only_logistic | -0.069 | -0.018 |
| genomics_only_gb | -0.017 | -0.004 |
| combined_logistic | -0.067 | -0.021 |
| combined_gb | +0.031 | +0.030 |
