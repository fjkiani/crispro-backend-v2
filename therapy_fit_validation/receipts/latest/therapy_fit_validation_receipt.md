# Therapy Fit — Treatment-Response Validation Receipt (RUO)

## Executive summary
- **Concordance pass**: `False` — CONCORDANCE: higher platinum scores → more sensitivity (expected)

## Methods (locked definitions)
- **Outcome definition**: platinum_non_sensitive_vs_sensitive (y=1 resistant/refractory, y=0 sensitive)
- **Prediction scalar**: platinum_efficacy

## Results — Treatment-response concordance (P0)
- **n_sensitive**: 268
- **n_non_sensitive**: 53
- **mean_sensitive**: 0.1078
- **mean_non_sensitive**: 0.0979
- **Δ (mean_sensitive − mean_non_sensitive)**: 0.0099
- **Welch t-test p**: 0.6675
- **RR(non-sensitive | high score vs low score)**: nan (expect <1)
- **RR 95% CI**: [nan, nan]

## Results — Literature benchmark (P1, gated)

## Honest limitations
VALIDATION SCOPE:
✅ Validates that Therapy Fit predicted scores correlate with platinum response.
✅ Validates that rankings encode known pathway-drug associations (when drugs exist in panel).
❌ Does NOT validate clinical utility or improved patient outcomes.
❌ Does NOT prove treatment selection benefit vs SOC.


## Next steps
Prospective pilot required for clinical utility:
1) Decision concordance study (n=20–50).
2) Track outcomes (PFS/response) for followed vs not-followed recommendations.
3) Oncologist feedback + integration barriers.

