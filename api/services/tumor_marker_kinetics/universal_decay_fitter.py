"""First-order tumor-marker decay fitting (stdlib only).

Primary model, identical to the validated evidence-side implementation:

    log(marker_t) = intercept - k_day * t_day

* natural log, plateau fixed at zero;
* at least ``MIN_DISTINCT_EARLY_OBSERVATIONS`` (3) distinct in-window times;
* duplicate elapsed days collapsed by median before fitting;
* a positive, estimable ``k_day`` defines the primary early-decline population;
* ``k_day <= 0`` returns ``NONDECLINING`` and is excluded from that population.

Bi-exponential fitting is deliberately absent from the production path: it is an
exploratory sensitivity analysis only.

The legacy CRC two-point landmark rate is kept as a separate function and is
returned in ``week^-1``. It is deliberately not named ``k_day`` and must not be
pooled with the day-scale OLS estimate.

Numerical equivalence with the numpy/pandas evidence-side fitter is proven by
``tests/unit/test_tumor_marker_kinetics_equivalence.py``.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from api.services.tumor_marker_kinetics.models import (
    DecayFit,
    FitStatus,
    K_DAY_UNIT,
    LEGACY_CRC_RATE_UNIT,
    LOG_BASE,
    MIN_DISTINCT_EARLY_OBSERVATIONS,
    MODEL_EQUATION,
    MODEL_FAMILY,
    PLATEAU,
)

_EPS = 2.220446049250313e-16  # numpy.finfo(float).eps


def _finite_or_none(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _to_float(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return float("nan")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return float("nan")
    try:
        return float(text)
    except ValueError:
        return float("nan")


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2.0)


def fit_first_order_decay(
    time_days: Iterable[Any],
    marker_values: Iterable[Any],
    *,
    early_window_end_day: float,
    positive_floor: float,
    early_window_start_day: float = 0.0,
    min_distinct_times: int = MIN_DISTINCT_EARLY_OBSERVATIONS,
) -> DecayFit:
    """Fit ``log(marker_t) = intercept - k_day * t_day`` by ordinary least squares."""
    times = [_to_float(t) for t in time_days]
    values = [_to_float(v) for v in marker_values]
    if len(times) != len(values):
        raise ValueError("time_days and marker_values must have equal length")
    if not math.isfinite(positive_floor) or positive_floor < 0:
        raise ValueError("positive_floor must be finite and >= 0")
    if not math.isfinite(early_window_start_day) or not math.isfinite(early_window_end_day):
        raise ValueError("early-window bounds must be finite")
    if early_window_end_day < early_window_start_day:
        raise ValueError("early_window_end_day must be >= early_window_start_day")
    if min_distinct_times < MIN_DISTINCT_EARLY_OBSERVATIONS:
        raise ValueError("the primary first-order model requires at least 3 distinct times")

    n_rows_input = len(times)
    n_rejected_nonfinite_time = 0
    n_rejected_nonfinite_value = 0
    n_rejected_at_or_below_floor = 0
    n_rejected_outside_window = 0
    kept: List[Tuple[float, float]] = []

    for t, v in zip(times, values):
        finite_time = math.isfinite(t)
        finite_value = math.isfinite(v)
        above_floor = finite_value and v > positive_floor
        inside_window = (
            finite_time
            and t >= early_window_start_day
            and t <= early_window_end_day
        )
        if not finite_time:
            n_rejected_nonfinite_time += 1
            continue
        if not finite_value:
            n_rejected_nonfinite_value += 1
            continue
        if not above_floor:
            n_rejected_at_or_below_floor += 1
            continue
        if not inside_window:
            n_rejected_outside_window += 1
            continue
        kept.append((t, v))

    grouped: Dict[float, List[float]] = {}
    for t, v in kept:
        grouped.setdefault(t, []).append(v)
    collapsed: List[Tuple[float, float]] = [
        (t, _median(grouped[t])) for t in sorted(grouped)
    ]
    n_observations = len(collapsed)
    n_duplicate_rows_collapsed = len(kept) - n_observations

    base: Dict[str, Any] = dict(
        model_family=MODEL_FAMILY,
        model_equation=MODEL_EQUATION,
        log_base=LOG_BASE,
        plateau=PLATEAU,
        k_day_unit=K_DAY_UNIT,
        early_window_start_day=float(early_window_start_day),
        early_window_end_day=float(early_window_end_day),
        n_rows_input=n_rows_input,
        n_observations=n_observations,
        n_distinct_times=n_observations,
        n_duplicate_rows_collapsed=n_duplicate_rows_collapsed,
        n_rejected_nonfinite_time=n_rejected_nonfinite_time,
        n_rejected_nonfinite_value=n_rejected_nonfinite_value,
        n_rejected_at_or_below_floor=n_rejected_at_or_below_floor,
        n_rejected_outside_window=n_rejected_outside_window,
        positive_floor=float(positive_floor),
    )
    null_estimates: Dict[str, Any] = dict(
        intercept_log_marker=None,
        k_day=None,
        slope_log_marker_per_day=None,
        r_squared=None,
        residual_standard_error_log_scale=None,
        k_standard_error_day=None,
        k_relative_standard_error=None,
    )

    if n_observations < min_distinct_times:
        return DecayFit(
            status=FitStatus.INSUFFICIENT_OBSERVATIONS.value,
            eligible_primary_population=False,
            status_reason=(
                f"requires >= {min_distinct_times} distinct in-window times; "
                f"observed {n_observations}"
            ),
            **null_estimates,
            **base,
        )

    x = [t for t, _ in collapsed]
    y = [math.log(v) for _, v in collapsed]

    x_mean = sum(x) / n_observations
    y_mean = sum(y) / n_observations
    sxx = sum((xi - x_mean) ** 2 for xi in x)
    if sxx <= 0.0:
        return DecayFit(
            status=FitStatus.INVALID_INPUT.value,
            eligible_primary_population=False,
            status_reason="design matrix is rank deficient",
            **null_estimates,
            **base,
        )

    sxy = sum((xi - x_mean) * (yi - y_mean) for xi, yi in zip(x, y))
    slope = sxy / sxx
    intercept = y_mean - slope * x_mean

    residuals = [yi - (intercept + slope * xi) for xi, yi in zip(x, y)]
    sse = sum(r * r for r in residuals)
    sst = sum((yi - y_mean) ** 2 for yi in y)
    if sst <= _EPS and sse <= _EPS:
        r_squared: Optional[float] = 1.0
    elif sst <= _EPS:
        r_squared = 0.0
    else:
        r_squared = 1.0 - sse / sst

    dof = n_observations - 2
    residual_se: Optional[float] = None
    k_se: Optional[float] = None
    if dof > 0:
        residual_se = math.sqrt(max(sse, 0.0) / dof)
        # var(slope) = sigma^2 / Sxx  (equals sigma^2 * inv(X'X)[1,1])
        k_se = math.sqrt(max((residual_se ** 2) / sxx, 0.0))

    k_day = -slope
    k_rse = (k_se / abs(k_day)) if (k_se is not None and k_day != 0) else None
    eligible = bool(k_day > 0)

    return DecayFit(
        status=(FitStatus.FIT_ELIGIBLE if eligible else FitStatus.NONDECLINING).value,
        eligible_primary_population=eligible,
        status_reason=(
            "positive estimable early decline"
            if eligible
            else "estimated k_day <= 0; excluded from primary early-decline population"
        ),
        intercept_log_marker=_finite_or_none(intercept),
        k_day=_finite_or_none(k_day),
        slope_log_marker_per_day=_finite_or_none(slope),
        r_squared=_finite_or_none(r_squared),
        residual_standard_error_log_scale=_finite_or_none(residual_se),
        k_standard_error_day=_finite_or_none(k_se),
        k_relative_standard_error=_finite_or_none(k_rse),
        **base,
    )


def summarize_fit_results(results: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """De-identified cohort aggregate suitable for a receipt. No identifiers."""
    rows = list(results)
    if not rows:
        return {
            "n_patients_fit_attempted": 0,
            "n_fit_eligible": 0,
            "n_nondeclining": 0,
            "n_insufficient_observations": 0,
            "n_invalid_input": 0,
            "k_day_distribution_eligible": None,
        }
    statuses = [str(r.get("status")) for r in rows]
    eligible_k = [
        float(r["k_day"])
        for r in rows
        if str(r.get("status")) == FitStatus.FIT_ELIGIBLE.value
        and r.get("k_day") is not None
        and math.isfinite(float(r["k_day"]))
    ]
    distribution = None
    if eligible_k:
        distribution = {
            "min": min(eligible_k),
            "q25": _quantile(eligible_k, 0.25),
            "median": _quantile(eligible_k, 0.5),
            "q75": _quantile(eligible_k, 0.75),
            "max": max(eligible_k),
        }
    return {
        "n_patients_fit_attempted": len(rows),
        "n_fit_eligible": statuses.count(FitStatus.FIT_ELIGIBLE.value),
        "n_nondeclining": statuses.count(FitStatus.NONDECLINING.value),
        "n_insufficient_observations": statuses.count(
            FitStatus.INSUFFICIENT_OBSERVATIONS.value
        ),
        "n_invalid_input": statuses.count(FitStatus.INVALID_INPUT.value),
        "k_day_distribution_eligible": distribution,
    }


def _quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile matching numpy/pandas default (type 7)."""
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    if n == 1:
        return ordered[0]
    pos = (n - 1) * q
    lower = math.floor(pos)
    upper = math.ceil(pos)
    if lower == upper:
        return ordered[int(pos)]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (pos - lower)


def legacy_crc_landmark_rate(
    baseline_value: float,
    landmark_value: float,
    weeks_to_landmark: float,
    *,
    positive_floor: float,
) -> float:
    """Legacy CRC two-point landmark rate in ``week^-1``.

    Kept explicit and separate from the >=3-observation day-scale OLS estimate.
    Deliberately not named ``k_day``.
    """
    values = (baseline_value, landmark_value, weeks_to_landmark, positive_floor)
    if not all(math.isfinite(float(v)) for v in values):
        raise ValueError("legacy landmark inputs must be finite")
    if positive_floor < 0:
        raise ValueError("positive_floor must be >= 0")
    if baseline_value <= positive_floor or landmark_value <= positive_floor:
        raise ValueError("baseline and landmark values must exceed positive_floor")
    if weeks_to_landmark <= 0:
        raise ValueError("weeks_to_landmark must be > 0")
    return float(-math.log(landmark_value / baseline_value) / weeks_to_landmark)


LEGACY_CRC_RATE_UNIT_NAME = LEGACY_CRC_RATE_UNIT
