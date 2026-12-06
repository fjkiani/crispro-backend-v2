---
name: statistical-cohort-honesty-gate
description: >-
  Enforce strict cohort integrity, stratum disclosure, sign-convention locks,
  multiple-testing correction, collinearity checks, and composite-model ablation
  gates in biomedical statistics and pharmacogenomics analyses. Use whenever
  running cohort associations, survival/Cox models, drug-response screens,
  biomarker panels, subgroup stratifications, or falsification audits.
---

# Statistical & Cohort Honesty Gate

## Purpose
Eliminate silent cohort truncation, omitted confounders, collinearity leakage, inverted IC50/potency signs, composite-gate inflation, and narrative overclaims when running cohort analyses.

## Hard Laws (Instant REJECT on Violation)

1. **Dual-N Disclosure (`SAB_C_CCLE_N7_TRUNCATION` ban).** Never report only total dataset size (e.g. `N = 1,739`) when the tested positive/mutant stratum is small (e.g. `n_pos = 7`). EVERY statistical row MUST report `n_total`, `n_pos`, `n_neg`. Any stratum with `n_pos < 10` MUST carry `power_flag = "UNDERPOWERED_N_LT_10"` and cannot be framed as a pan-cohort rule.
2. **Mandatory Biological Confounder Strata (`SAB_C_OMITTED_STRATUM` ban).** Whenever testing a genomic or biomarker hypothesis, explicitly test AND report the required confounder strata side-by-side (e.g., MSI vs MSS, TP53-WT vs TP53-mut, lineage-stratified vs pan-cohort, coding vs non-coding). Omitting a pre-specified stratum = **REJECT**.
3. **Potency / Direction Sign-Convention Lock.** For drug sensitivity screens (IC50, AUC, Z-score), ALWAYS lock and print BOTH:
   - `rho_raw_ic50` (lower IC50 = more sensitive → negative rho means higher score = MORE sensitive), AND
   - `rho_potency` (`-IC50` or `1 - AUC`, where positive rho means higher score = MORE sensitive).
   If `sign(rho_potency) != -sign(rho_raw_ic50)` (when nonzero) → **INSTANT ABORT (`SIGN_FLIP_BUG`)**.
4. **Two-Sided Inference + BH-FDR + Uncertainty.** Every headline p-value MUST be **two-sided** (`p_2s`), accompanied by Benjamini-Hochberg FDR (`q_fdr`), effect size (Cohen's d / Cliff's delta / HR / Spearman rho), and **2,000-iteration bootstrap 95% CI** (`ci_lo`, `ci_hi`). For `n_pos <= 30`, ALSO run leave-one-out (LOO) jackknife (`loo_min_p_2s`, `loo_max_p_2s`) to prove one outlier donor/cell line is not driving the entire claim.
5. **No Structural Collinearity / Leakage (`SAB_A_HCOLLINEARITY` ban).** Never score a composite predictor `H = z(A) - z(B)` and simultaneously gate/filter targets on `corr(Y, B)` without computing variance inflation (`VIF`) and partial correlation controlling for `B`. Disclose any shared-component dependency explicitly.
6. **Composite Ablation Gate (`SAB_E_GATE_COMPOSITE_DEGRADATION` ban).** Any multi-gate or multi-feature score (`G1 * G2 * G3` or weighted sum) MUST be benchmarked against every constituent sub-component alone (`G1`, `G2`, `G3`). If the composite underperforms the best single sub-component → **verdict MUST be `FALSIFIED_COMPOSITE_DEGRADATION`**.
7. **Verdict-Wording Lock (`SAB_D1_CLAIM_REVERSAL_WORDING` ban).**
   - `REVERSAL` requires statistically significant opposite-sign effect in the subgroup (`p_2s < 0.05` in the opposite direction).
   - Reduced magnitude in the same direction is `ATTENUATION`, NEVER `REVERSAL`.
   - Signal present in 1–2 lineages but null/inverted pan-cohort is `LINEAGE_RESTRICTED`, NEVER `PAN_COHORT`.

## Mandatory Execution Steps

### Step 1 — Export Canonical Per-Test Results CSV
Every cohort run MUST emit a flat CSV/TSV with at least these columns:
`test_id,cohort,stratum,n_total,n_pos,n_neg,metric_name,effect_size,ci_lo,ci_hi,p_2s,q_fdr,verdict,power_flag`
(Plus `rho_raw_ic50` and `rho_potency` for any drug-sensitivity test, and `best_single_component_metric` for any composite test.)

### Step 2 — Run the Statistical Honesty Validator

```bash
python3 scripts/check_cohort_stats.py \
  --table /path/to/cohort_results.csv \
  --out /path/to/cohort_stats_gate.json
```

- Exit `0` (`PASS`): Every row obeys dual-N, bounds, sign-lock, power-flag, and composite-ablation rules.
- Exit `1` (`REJECT`): Fix the statistical/labeling violation before reporting.

### Step 3 — Forced Summary Table in Final Reply

| Test ID | Stratum | N_total / n_pos / n_neg | Effect (95% CI) | p_2s / q_fdr | LOO max p_2s | Verdict | Conf (H/M/L) |
|---|---|---|---|---|---|---|---|

## Depth Checklist

| # | Gate | Status |
|---|---|---|
| 1 | Dual-N (`n_total`, `n_pos`, `n_neg`) reported for 100% of rows | |
| 2 | Every `n_pos < 10` tagged `UNDERPOWERED_N_LT_10` | |
| 3 | Confounder strata (MSI/TP53/lineage/consequence) explicitly tested | |
| 4 | Potency vs raw IC50 sign lock verified (if drug screen) | |
| 5 | Two-sided `p_2s`, BH `q_fdr`, bootstrap 95% CI, and LOO (for `n_pos <= 30`) reported | |
| 6 | Composite model ablated vs every single sub-component | |
| 7 | `scripts/check_cohort_stats.py` exited `0` | |
