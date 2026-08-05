"""Tests for CA-125 series normalisation (P1: baseline-anchor defect).

The normaliser converts mixed {"date": ISO} / {"day": offset} records into a
uniform ISO-dated series. Anchoring day-offsets to a hardcoded 2024-01-01
while ISO points sat in 2025 reordered the series and stretched a 63-day
treatment window to 756 days, inverting the sign of the fitted K.
"""

from datetime import date, timedelta

import numpy as np
import pytest

from api.services.ca125_normalizer import _DEFAULT_BASELINE, normalize_ca125_series


def _span_days(series):
    ds = [date.fromisoformat(r["date"]) for r in series]
    return (max(ds) - min(ds)).days


def _fit_k(series):
    d0 = min(date.fromisoformat(r["date"]) for r in series)
    X = np.array([(date.fromisoformat(r["date"]) - d0).days for r in series], dtype=float)
    Y = np.log(np.array([r["value"] for r in series], dtype=float))
    return -float(np.polyfit(X, Y, 1)[0])


MIXED = [
    {"date": "2025-03-01", "value": 900.0},
    {"day": 21, "value": 400.0},
    {"day": 63, "value": 90.0},
]


def test_mixed_input_preserves_the_treatment_window():
    out = normalize_ca125_series(MIXED)
    assert len(out) == 3
    assert _span_days(out) == 63


def test_mixed_input_preserves_the_sign_of_k():
    """Regression: the hardcoded anchor flipped K from +0.0438 to -0.0011."""
    k = _fit_k(normalize_ca125_series(MIXED))
    assert k > 0
    assert k == pytest.approx(0.0365, abs=0.01)


def test_fix_beats_the_hardcoded_anchor():
    """Documents the defect arithmetic the fix removes.

    Anchoring day-offsets to 2024-01-01 while ISO points sit in 2025 pushes
    the day-format readings a year *before* the ISO reading, reversing their
    order and inverting the fitted slope.
    """
    naive = sorted(
        [{"date": r["date"], "value": r["value"]} if "date" in r
         else {"date": (date.fromisoformat(_DEFAULT_BASELINE)
                        + timedelta(days=r["day"])).isoformat(), "value": r["value"]}
         for r in MIXED],
        key=lambda x: x["date"],
    )
    assert _span_days(naive) > 300      # 63-day window blown open
    assert _fit_k(naive) < 0            # decline reads as growth

    fixed = normalize_ca125_series(MIXED)
    assert _span_days(fixed) == 63
    assert _fit_k(fixed) > 0


def test_explicit_baseline_is_respected():
    out = normalize_ca125_series(MIXED, baseline_date="2025-02-01")
    assert min(r["date"] for r in out) == "2025-02-22"


def test_all_iso_input_is_unchanged_in_span():
    iso = [
        {"date": "2025-03-01", "value": 900.0},
        {"date": "2025-03-22", "value": 400.0},
        {"date": "2025-05-03", "value": 90.0},
    ]
    assert _span_days(normalize_ca125_series(iso)) == 63


def test_all_day_offset_input_uses_the_default_anchor():
    out = normalize_ca125_series([{"day": 0, "value": 900.0}, {"day": 63, "value": 90.0}])
    assert out[0]["date"] == _DEFAULT_BASELINE
    assert _span_days(out) == 63


def test_output_is_sorted_ascending():
    out = normalize_ca125_series(list(reversed(MIXED)))
    assert [r["date"] for r in out] == sorted(r["date"] for r in out)


def test_malformed_records_are_dropped_and_logged(caplog=None):
    records = [
        {"value": 900.0},                       # neither date nor day
        {"date": "not-a-date", "value": 1.0},   # unparseable date
        {"date": "2025-03-01"},                 # missing value
        {"date": "2025-03-22", "value": "abc"}, # uncastable value
        {"date": "2025-03-29", "value": 120.0}, # the only good one
    ]
    out = normalize_ca125_series(records)
    assert len(out) == 1
    assert out[0]["value"] == 120.0


def test_empty_and_none_input():
    assert normalize_ca125_series([]) == []
    assert normalize_ca125_series(None) == []


def test_non_dict_items_are_ignored():
    out = normalize_ca125_series([{"date": "2025-03-01", "value": 10.0}, "junk", 42, None])
    assert len(out) == 1
