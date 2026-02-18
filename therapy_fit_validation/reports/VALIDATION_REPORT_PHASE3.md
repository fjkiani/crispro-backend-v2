# Validation Report: Phase 3 (Therapy Fit)

**Date**: 2026-02-03
**Scope**: Logic Auditing using Ground Truth Datasets (MSK-Spectrum, Trial-Aggregate)
**Status**: 🔴 **CRITICAL GAPS** (Calibration gap + Escape wiring/coverage gap)

## 1. Trial-Aggregate Validation (SOLO-1 / PAOLA-1)
We tested whether the engine preserves **directionality** consistent with published subgroup outcomes (trial-aggregate truth).

**Important**: This is **not** patient-level validation. It checks qualitative alignment (e.g., HRD/BRCAm benefit > HRP benefit), not clinical utility.

| Metric | Condition | Ground Truth (HR) | Engine Score | Result |
|--------|-----------|-------------------|--------------|--------|
| **Directionality** | BRCAm Score > HRP Score | 0.30 vs 1.00 | 0.49 vs 0.00 | ✅ **PASS** |
| **Calibration** | BRCAm Score Magnitude | High Efficacy (>0.8) | **0.49** (Low) | 🔴 **FAIL** |
| **Control** | HRP Score Magnitude | Low Efficacy (<0.4) | 0.00 | ✅ **PASS** |

**Finding (grounded)**:
- ✅ The engine preserves **relative** benefit (biology directionality is correct).
- 🔴 The engine’s **absolute score scale is not clinically calibrated**. “>0.8” is a product expectation, not a validated mapping today.

**Actionable interpretation**:
- We should introduce an explicit, versioned **calibration layer** for “clinical preference banding” (e.g., percentile/band labels) rather than forcing raw `efficacy_score` to match trial HR magnitude.

## 2. Escape Logic Validation (MSK-Spectrum)
We attempted to replay MSK-Spectrum ground-truth episodes to test “escape warning” generation.

Ground truth availability:
- **Total ground-truth episodes available**: 538 (see `msk_spectrum_episode_features.csv`)

Observed replay limitations:
- **Episodes actually evaluated through the API**: 35 (subset due to connection failures)
- **Episodes with observed escape in evaluated subset**: 0
- **Detected warnings**: 0

**Conclusion**: Escape warning sensitivity is **NOT MEASURABLE** from this run (no positive examples in the evaluated subset + failed batch connectivity). Reporting “0% sensitivity” would be misleading.

**Finding (most likely root cause)**:
- The escape warning output appears **not wired** to the computed mechanism delta outputs (or the validator did not pass the expected inputs).
- Ground truth encodes longitudinal signals as `ctdna_rise_flag` / `ca125_rebound_flag`, not `ctdna_status: RISING`, so the validator must adapt schema explicitly (no implicit translation).

## 3. System Stability
- **API Reliability**: Poor. The validation script encountered >90% connection failures during batch processing.
- **Latency**: High variance.

## 4. Recommendations
1. **Calibration (non-breaking)**: Add a versioned calibration/banding layer (e.g., “clinical preference band”) instead of boosting raw scores to a hardcoded target.
2. **Wire 7D escape warnings (v1)**: Ensure escape warnings are computed from baseline vs current mechanism vectors using minimal drug→axis mapping + fallback to drift warnings (RUO; mechanism-level).
3. **Stabilize batch execution**: Fix timeouts/connection failures and/or provide an offline replay mode that consumes `msk_spectrum_episode_features.csv` directly (no HTTP dependency).

## 5. Provenance
- **Trial Ground Truth**: `data/MSK-Spectrum/ground_truth/trial_aggregate_parp_vegf.csv`
- **MSK Ground Truth**: `data/MSK-Spectrum/ground_truth/msk_spectrum_episode_features.csv`
- **Validation Scripts (actual repo paths)**:
  - `therapy_fit_validation/scripts/validation/validate_therapy_fit_outcomes.py`
  - `therapy_fit_validation/scripts/validation/validate_therapy_fit_metrics.py`
  - (escape replay script name/path should be updated to the actual file used for this run)
