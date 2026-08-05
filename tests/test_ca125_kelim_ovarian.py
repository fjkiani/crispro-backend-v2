"""Behavioural tests for the corrected KELIM calculator."""

import math

import numpy as np
import pytest

from api.services.ca125_reference import (
    CAT_FAVORABLE,
    CAT_UNFAVORABLE,
    K_REFERENCE,
    MIN_READINGS_FOR_KELIM,
)
from api.services.resistance.biomarkers.therapeutic.ca125_kelim_ovarian import (
    compute_kelim_from_measurements,
)


def trajectory(k, n=6, cadence=21, baseline=5000.0):
    return [
        {"days_from_start": i * cadence, "value": baseline * math.exp(-k * i * cadence)}
        for i in range(n)
    ]


@pytest.mark.parametrize("k_true", [0.005, 0.020, 0.0631, 0.100, 0.150])
def test_k_recovered_exactly_from_noiseless_exponential(k_true):
    out = compute_kelim_from_measurements(trajectory(k_true))
    assert out is not None
    assert out["kelim_k_value"] == pytest.approx(k_true, rel=1e-6)
    assert out["kelim_model_r2"] == pytest.approx(1.0, abs=1e-9)


def test_categories_span_the_physiological_range():
    cats = set()
    for k in (0.005, 0.020, 0.050, 0.0631, 0.100, 0.150):
        out = compute_kelim_from_measurements(trajectory(k))
        assert out is not None
        cats.add(out["kelim_category"])
    assert CAT_FAVORABLE in cats, "favorable branch is unreachable (the original P0)"
    assert CAT_UNFAVORABLE in cats
    assert len(cats) >= 3


def test_complete_responder_is_not_labelled_unfavorable():
    out = compute_kelim_from_measurements(trajectory(0.150))
    assert out["kelim_category"] == CAT_FAVORABLE


def test_raw_k_and_standardised_score_are_distinct_fields():
    out = compute_kelim_from_measurements(trajectory(K_REFERENCE["adjuvant"]))
    assert out["kelim_k_value"] < 1.0
    assert out["kelim_std_score"] == pytest.approx(1.0, rel=1e-4)
    assert out["kelim_reference_k"] == pytest.approx(K_REFERENCE["adjuvant"])


def test_treatment_context_changes_the_verdict_not_the_rate():
    traj = trajectory(0.020)
    adj = compute_kelim_from_measurements(traj, treatment_context="adjuvant")
    parp = compute_kelim_from_measurements(traj, treatment_context="parp_sensitive")
    assert adj["kelim_k_value"] == pytest.approx(parp["kelim_k_value"])
    assert adj["kelim_std_score"] < parp["kelim_std_score"]


def test_blq_readings_are_excluded_and_reported():
    """Floored values flatten the fit and bias K downward."""
    k_true, lloq = 0.10, 2.0
    raw = trajectory(k_true, n=8, cadence=21, baseline=1000.0)
    floored = [{"days_from_start": m["days_from_start"], "value": max(m["value"], lloq)}
               for m in raw]

    out = compute_kelim_from_measurements(floored, lloq=lloq)
    assert out is not None
    assert out["num_blq_excluded"] > 0
    assert out["kelim_k_value"] == pytest.approx(k_true, rel=1e-3)

    # Naive fit that keeps the censored points understates K materially.
    X = np.array([m["days_from_start"] for m in floored], dtype=float)
    Y = np.log(np.array([m["value"] for m in floored], dtype=float))
    naive_k = -float(np.polyfit(X, Y, 1)[0])
    assert naive_k < k_true * 0.95


def test_too_few_readings_returns_none():
    assert compute_kelim_from_measurements(trajectory(0.05, n=MIN_READINGS_FOR_KELIM - 1)) is None
    assert compute_kelim_from_measurements([]) is None
    assert compute_kelim_from_measurements(None) is None


def test_short_time_span_is_rejected():
    """Three draws hours apart cannot support an elimination-rate estimate."""
    same_day = [{"days_from_start": d, "value": v}
                for d, v in ((0, 900.0), (0.25, 880.0), (0.5, 870.0))]
    assert compute_kelim_from_measurements(same_day) is None


def test_malformed_records_are_dropped_and_counted():
    traj = trajectory(0.05)
    traj += [{"days_from_start": "x", "value": 10},
             {"value": 10},
             {"days_from_start": 200, "value": -5}]
    out = compute_kelim_from_measurements(traj)
    assert out is not None
    assert out["num_invalid_dropped"] == 3
    assert out["num_measurements"] == 6


def test_half_life_reported_for_slow_responders():
    """Previously None below K = 0.01, discarding real slow responders."""
    out = compute_kelim_from_measurements(trajectory(0.005, n=8, cadence=28))
    assert out["ca125_time_to_50pct_reduction_days"] == pytest.approx(math.log(2) / 0.005, rel=1e-2)


def test_rising_marker_is_unfavorable_with_no_half_life():
    rising = [{"days_from_start": i * 21, "value": 100.0 * math.exp(0.03 * i * 21)}
              for i in range(6)]
    out = compute_kelim_from_measurements(rising)
    assert out["kelim_k_value"] < 0
    assert out["kelim_category"] == CAT_UNFAVORABLE
    assert out["ca125_time_to_50pct_reduction_days"] is None


def test_unordered_input_gives_the_same_answer():
    traj = trajectory(0.0631)
    shuffled = list(reversed(traj))
    assert (compute_kelim_from_measurements(traj)["kelim_k_value"]
            == pytest.approx(compute_kelim_from_measurements(shuffled)["kelim_k_value"]))
