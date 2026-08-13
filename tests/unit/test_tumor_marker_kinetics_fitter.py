"""First-order decay fitter behaviour for the v4 kinetics engine.

The locked primary model is::

    log(marker_t) = intercept - k_day * t_day

natural log, plateau fixed at zero, at least three DISTINCT in-window
observations, duplicates collapsed by median, and a positive estimable ``k_day``
defining the primary early-decline population.

The legacy CRC two-point landmark rate is a different quantity in different
units (``week^-1``). These tests assert it stays separate and is never named
``k_day``.
"""
from __future__ import annotations

import math

import pytest

from api.services.tumor_marker_kinetics.models import (
    K_DAY_UNIT,
    LEGACY_CRC_RATE_UNIT,
    LOG_BASE,
    MIN_DISTINCT_EARLY_OBSERVATIONS,
    MODEL_EQUATION,
    MODEL_FAMILY,
    PLATEAU,
)
from api.services.tumor_marker_kinetics.universal_decay_fitter import (
    fit_first_order_decay,
    legacy_crc_landmark_rate,
    summarize_fit_results,
)


def _fit(times, values, **kwargs):
    params = dict(early_window_end_day=56.0, positive_floor=0.0)
    params.update(kwargs)
    return fit_first_order_decay(times, values, **params)


# ── Model identity ────────────────────────────────────────────────────────────
def test_model_identity_is_locked():
    assert MODEL_FAMILY == "FIRST_ORDER_LOG_LINEAR_OLS"
    assert MODEL_EQUATION == "log(marker_t) = intercept - k_day * t_day"
    assert LOG_BASE == "natural"
    assert PLATEAU == "fixed_at_zero"
    assert MIN_DISTINCT_EARLY_OBSERVATIONS == 3
    assert K_DAY_UNIT == "day^-1"
    assert LEGACY_CRC_RATE_UNIT == "week^-1"


def test_fit_reports_its_own_model_identity():
    fit = _fit([0, 14, 28], [100, 60, 35])
    assert fit.model_family == MODEL_FAMILY
    assert fit.model_equation == MODEL_EQUATION
    assert fit.log_base == LOG_BASE
    assert fit.plateau == PLATEAU
    assert fit.k_day_unit == K_DAY_UNIT


# ── Estimation ────────────────────────────────────────────────────────────────
def test_noiseless_exponential_decay_recovers_the_true_rate():
    true_k = 0.05
    times = [0.0, 7.0, 14.0, 21.0, 28.0]
    values = [100.0 * math.exp(-true_k * t) for t in times]
    fit = _fit(times, values)
    assert fit.status == "FIT_ELIGIBLE"
    assert fit.k_day == pytest.approx(true_k, rel=1e-12)
    assert fit.intercept_log_marker == pytest.approx(math.log(100.0), rel=1e-12)
    assert fit.r_squared == pytest.approx(1.0, abs=1e-12)
    assert fit.residual_standard_error_log_scale == pytest.approx(0.0, abs=1e-12)


def test_slope_is_the_negative_of_k_day():
    fit = _fit([0, 14, 28, 42], [100, 60, 35, 20])
    assert fit.slope_log_marker_per_day == pytest.approx(-fit.k_day, rel=1e-15)


def test_positive_estimable_k_day_defines_the_primary_population():
    fit = _fit([0, 14, 28], [100, 60, 35])
    assert fit.k_day > 0
    assert fit.eligible_primary_population is True
    assert fit.status_reason == "positive estimable early decline"


# ── Non-declining ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "values",
    [
        [10.0, 20.0, 40.0, 80.0],  # strictly rising
        [50.0, 50.0, 50.0],  # flat -> k_day == 0, not > 0
    ],
)
def test_nondeclining_series_are_excluded_from_the_primary_population(values):
    fit = _fit([0, 14, 28, 42][: len(values)], values)
    assert fit.status == "NONDECLINING"
    assert fit.eligible_primary_population is False
    assert fit.k_day is not None and fit.k_day <= 0
    assert "excluded from primary early-decline population" in fit.status_reason


def test_flat_series_reports_zero_variance_r_squared_as_one():
    fit = _fit([0, 14, 28], [50.0, 50.0, 50.0])
    assert fit.k_day == pytest.approx(0.0, abs=1e-15)
    assert fit.r_squared == 1.0


# ── Minimum observation rule ──────────────────────────────────────────────────
@pytest.mark.parametrize("n", [0, 1, 2])
def test_fewer_than_three_distinct_times_is_insufficient(n):
    times = [0.0, 14.0][:n]
    values = [100.0, 60.0][:n]
    fit = _fit(times, values)
    assert fit.status == "INSUFFICIENT_OBSERVATIONS"
    assert fit.eligible_primary_population is False
    assert fit.k_day is None
    assert fit.r_squared is None
    assert f">= {MIN_DISTINCT_EARLY_OBSERVATIONS} distinct in-window times" in fit.status_reason


def test_three_repeats_of_one_time_are_not_three_distinct_times():
    """Duplicates collapse BEFORE the minimum-count check."""
    fit = _fit([14.0, 14.0, 14.0], [10.0, 12.0, 9.0])
    assert fit.n_observations == 1
    assert fit.n_duplicate_rows_collapsed == 2
    assert fit.status == "INSUFFICIENT_OBSERVATIONS"


def test_exactly_three_distinct_times_is_sufficient():
    fit = _fit([0, 14, 28], [100, 60, 35])
    assert fit.n_distinct_times == 3
    assert fit.status == "FIT_ELIGIBLE"


def test_min_distinct_times_may_be_raised_but_never_lowered_below_three():
    strict = _fit([0, 14, 28], [100, 60, 35], min_distinct_times=4)
    assert strict.status == "INSUFFICIENT_OBSERVATIONS"
    with pytest.raises(ValueError, match="at least 3 distinct times"):
        _fit([0, 14, 28], [100, 60, 35], min_distinct_times=2)


# ── Duplicate collapse ────────────────────────────────────────────────────────
def test_duplicate_times_collapse_by_median_before_fitting():
    fit = _fit([0, 0, 0, 14, 28], [10.0, 20.0, 90.0, 60.0, 35.0])
    reference = _fit([0, 14, 28], [20.0, 60.0, 35.0])
    assert fit.n_duplicate_rows_collapsed == 2
    assert fit.n_observations == 3
    assert fit.k_day == pytest.approx(reference.k_day, rel=1e-15)


# ── Rejection accounting ──────────────────────────────────────────────────────
def test_rejection_counters_are_hierarchical_and_mutually_exclusive():
    """One row raises exactly one counter, in order: time, value, floor, window."""
    fit = _fit(
        [float("nan"), 7.0, 14.0, 200.0, 0.0, 21.0, 28.0],
        [10.0, float("nan"), 0.0, 5.0, 100.0, 60.0, 35.0],
        early_window_end_day=56.0,
        positive_floor=0.0,
    )
    assert fit.n_rows_input == 7
    assert fit.n_rejected_nonfinite_time == 1
    assert fit.n_rejected_nonfinite_value == 1
    assert fit.n_rejected_at_or_below_floor == 1
    assert fit.n_rejected_outside_window == 1
    assert fit.n_observations == 3
    total = (
        fit.n_rejected_nonfinite_time
        + fit.n_rejected_nonfinite_value
        + fit.n_rejected_at_or_below_floor
        + fit.n_rejected_outside_window
    )
    assert total + fit.n_observations + fit.n_duplicate_rows_collapsed == fit.n_rows_input


def test_a_row_failing_several_checks_raises_only_the_first_counter():
    fit = _fit([float("nan")], [float("nan")])
    assert fit.n_rejected_nonfinite_time == 1
    assert fit.n_rejected_nonfinite_value == 0


def test_early_window_is_inclusive_at_both_bounds():
    inside = _fit([0.0, 28.0, 56.0], [100.0, 60.0, 35.0], early_window_end_day=56.0)
    assert inside.n_observations == 3
    assert inside.n_rejected_outside_window == 0
    outside = _fit([0.0, 28.0, 56.1], [100.0, 60.0, 35.0], early_window_end_day=56.0)
    assert outside.n_rejected_outside_window == 1


def test_observations_before_the_window_start_are_rejected():
    fit = _fit(
        [-7.0, 0.0, 14.0, 28.0],
        [120.0, 100.0, 60.0, 35.0],
        early_window_start_day=0.0,
    )
    assert fit.n_rejected_outside_window == 1
    assert fit.n_observations == 3


def test_floor_rejection_is_strict_at_the_boundary():
    fit = _fit([0, 7, 14, 21], [100.0, 0.5, 0.51, 35.0], positive_floor=0.5)
    assert fit.n_rejected_at_or_below_floor == 1
    assert fit.n_observations == 3


# ── Input validation ──────────────────────────────────────────────────────────
def test_mismatched_input_lengths_raise():
    with pytest.raises(ValueError, match="equal length"):
        _fit([0, 14], [100.0])


@pytest.mark.parametrize("floor", [-1.0, float("nan"), float("inf")])
def test_invalid_floor_raises(floor):
    with pytest.raises(ValueError, match="positive_floor"):
        _fit([0, 14, 28], [100, 60, 35], positive_floor=floor)


def test_inverted_or_nonfinite_window_raises():
    with pytest.raises(ValueError, match="early_window_end_day must be >="):
        _fit([0, 14, 28], [100, 60, 35], early_window_start_day=60.0, early_window_end_day=10.0)
    with pytest.raises(ValueError, match="early-window bounds must be finite"):
        _fit([0, 14, 28], [100, 60, 35], early_window_end_day=float("nan"))


def test_rank_deficiency_guard_is_unreachable_but_present():
    """Distinct-time collapse makes Sxx>0 whenever n_observations>=3.

    The INVALID_INPUT branch is therefore defensive rather than reachable from
    the public entry point. This test documents that invariant explicitly so a
    future change that removes the collapse step fails loudly here.
    """
    fit = _fit([14.0] * 5, [10.0, 11.0, 9.0, 12.0, 8.0])
    assert fit.n_observations == 1
    assert fit.status == "INSUFFICIENT_OBSERVATIONS"
    assert fit.status != "INVALID_INPUT"


def test_string_numerics_are_coerced_like_the_evidence_side():
    fit = _fit(["0", "14", "28"], ["100", "60", "35"])
    numeric = _fit([0, 14, 28], [100, 60, 35])
    assert fit.status == "FIT_ELIGIBLE"
    assert fit.k_day == pytest.approx(numeric.k_day, rel=1e-15)


def test_booleans_are_not_treated_as_numbers():
    fit = _fit([0, 14, 28], [True, 60, 35])
    assert fit.n_rejected_nonfinite_value == 1


# ── QC statistics ─────────────────────────────────────────────────────────────
def test_standard_errors_require_residual_degrees_of_freedom():
    exact = _fit([0, 14, 28], [100.0, 100.0 * math.exp(-0.7), 100.0 * math.exp(-1.4)])
    assert exact.n_observations == 3
    assert exact.k_standard_error_day is not None
    assert exact.k_standard_error_day == pytest.approx(0.0, abs=1e-12)
    noisy = _fit([0, 14, 28, 42], [100, 55, 38, 18])
    assert noisy.k_standard_error_day > 0
    assert noisy.k_relative_standard_error == pytest.approx(
        noisy.k_standard_error_day / abs(noisy.k_day), rel=1e-15
    )


# ── Cohort summary ────────────────────────────────────────────────────────────
def test_summarize_fit_results_counts_statuses_and_describes_eligible_rates():
    rows = [
        _fit([0, 14, 28], [100, 60, 35]).to_dict(),
        _fit([0, 14, 28], [100, 50, 20]).to_dict(),
        _fit([0, 14, 28, 42], [10, 20, 40, 80]).to_dict(),
        _fit([0], [10]).to_dict(),
    ]
    summary = summarize_fit_results(rows)
    assert summary["n_patients_fit_attempted"] == 4
    assert summary["n_fit_eligible"] == 2
    assert summary["n_nondeclining"] == 1
    assert summary["n_insufficient_observations"] == 1
    assert summary["n_invalid_input"] == 0
    dist = summary["k_day_distribution_eligible"]
    assert dist["min"] <= dist["median"] <= dist["max"]


def test_summarize_fit_results_on_empty_input():
    summary = summarize_fit_results([])
    assert summary["n_patients_fit_attempted"] == 0
    assert summary["k_day_distribution_eligible"] is None


def test_summary_carries_no_patient_identifier_keys():
    rows = [_fit([0, 14, 28], [100, 60, 35]).to_dict()]
    assert "patient_id" not in str(summarize_fit_results(rows))


# ── Legacy CRC two-point mode ─────────────────────────────────────────────────
def test_legacy_crc_landmark_rate_is_per_week_and_separate_from_k_day():
    weekly = legacy_crc_landmark_rate(100.0, 50.0, 8.0, positive_floor=0.0)
    assert weekly == pytest.approx(math.log(2.0) / 8.0, rel=1e-15)
    # The same decay expressed per DAY is 7x smaller. The two must never be pooled.
    daily = _fit([0.0, 56.0, 28.0], [100.0, 50.0, 100.0 * 2 ** -0.5]).k_day
    assert daily == pytest.approx(weekly / 7.0, rel=1e-12)
    assert weekly != pytest.approx(daily)


def test_legacy_crc_landmark_rate_is_not_named_k_day():
    import api.services.tumor_marker_kinetics.universal_decay_fitter as mod

    assert hasattr(mod, "legacy_crc_landmark_rate")
    assert mod.LEGACY_CRC_RATE_UNIT_NAME == "week^-1"
    assert "k_day" not in mod.legacy_crc_landmark_rate.__name__


@pytest.mark.parametrize(
    "args",
    [
        (0.0, 50.0, 8.0),  # baseline at floor
        (100.0, 0.0, 8.0),  # landmark at floor
        (100.0, 50.0, 0.0),  # zero elapsed weeks
        (100.0, 50.0, -1.0),  # negative elapsed weeks
        (float("nan"), 50.0, 8.0),
    ],
)
def test_legacy_crc_landmark_rate_rejects_degenerate_inputs(args):
    with pytest.raises(ValueError):
        legacy_crc_landmark_rate(*args, positive_floor=0.0)


def test_legacy_rate_sign_convention_matches_decline_is_positive():
    declining = legacy_crc_landmark_rate(100.0, 50.0, 8.0, positive_floor=0.0)
    rising = legacy_crc_landmark_rate(50.0, 100.0, 8.0, positive_floor=0.0)
    assert declining > 0
    assert rising < 0
