"""Lock numerical equivalence with the validated numpy/pandas evidence-side fitter.

The production service package is standard library only so that it imports in any
deployment of this backend. That is only safe if it reproduces the *validated*
implementation bit-for-bit within floating-point noise.

``tests/fixtures/tumor_marker_kinetics_reference_fits.json`` freezes 301
deterministic cases whose expected outputs were produced by
``fjkiani/Brenus`` ``clinical_validation/universal_kinetics/
universal_decay_fitter.py`` (numpy + pandas). Regenerate it with
``tests/fixtures/generate_tumor_marker_kinetics_reference.py``.

Discrete outputs (status, eligibility, every rejection counter) must match
EXACTLY. Continuous estimates are compared with a tolerance far tighter than any
scientifically meaningful difference; the residual gap is last-ulp noise between
``numpy.linalg.lstsq`` and the closed-form normal equations.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List

import pytest

from api.services.tumor_marker_kinetics.universal_decay_fitter import (
    fit_first_order_decay,
)

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "tumor_marker_kinetics_reference_fits.json"
)

#: Exact-match keys. Any drift here is a semantic divergence, not rounding.
DISCRETE_KEYS = (
    "model_family",
    "status",
    "eligible_primary_population",
    "status_reason",
    "n_rows_input",
    "n_observations",
    "n_distinct_times",
    "n_duplicate_rows_collapsed",
    "n_rejected_nonfinite_time",
    "n_rejected_nonfinite_value",
    "n_rejected_at_or_below_floor",
    "n_rejected_outside_window",
    "early_window_start_day",
    "early_window_end_day",
    "positive_floor",
)

#: Tolerance-compared keys.
CONTINUOUS_KEYS = (
    "intercept_log_marker",
    "k_day",
    "slope_log_marker_per_day",
    "r_squared",
    "residual_standard_error_log_scale",
    "k_standard_error_day",
    "k_relative_standard_error",
)

REL_TOL = 1e-12
ABS_TOL = 1e-15


def _load() -> Dict[str, Any]:
    return json.loads(FIXTURE.read_text())


@pytest.fixture(scope="module")
def payload() -> Dict[str, Any]:
    return _load()


def test_fixture_is_present_and_describes_its_reference(payload):
    assert payload["schema"] == "tumor_marker_kinetics_reference_fits_v1"
    assert "universal_decay_fitter.py" in payload["reference_implementation"]
    assert len(payload["reference_module_sha256"]) == 64
    assert payload["model_equation"] == "log(marker_t) = intercept - k_day * t_day"
    assert payload["n_cases"] == len(payload["records"])
    assert payload["n_cases"] >= 300


def test_fixture_exercises_every_reachable_fit_branch(payload):
    """A green equivalence test is only meaningful if the grid hits the branches."""
    statuses = {r["expected"]["status"] for r in payload["records"]}
    assert {"FIT_ELIGIBLE", "NONDECLINING", "INSUFFICIENT_OBSERVATIONS"} <= statuses
    for counter in (
        "n_duplicate_rows_collapsed",
        "n_rejected_nonfinite_time",
        "n_rejected_nonfinite_value",
        "n_rejected_at_or_below_floor",
        "n_rejected_outside_window",
    ):
        assert any(r["expected"][counter] > 0 for r in payload["records"]), (
            f"reference grid never exercises {counter}"
        )


def test_stdlib_fitter_matches_numpy_reference_on_every_case(payload):
    deltas: Dict[str, float] = {key: 0.0 for key in CONTINUOUS_KEYS}
    mismatches: List[str] = []

    for record in payload["records"]:
        case = record["case"]
        expected = record["expected"]
        got = fit_first_order_decay(
            case["time_days"],
            case["marker_values"],
            early_window_start_day=case["early_window_start_day"],
            early_window_end_day=case["early_window_end_day"],
            positive_floor=case["positive_floor"],
        ).to_dict()

        for key in DISCRETE_KEYS:
            if got[key] != expected[key]:
                mismatches.append(
                    f"{case['case_id']}.{key}: got {got[key]!r}, expected {expected[key]!r}"
                )

        for key in CONTINUOUS_KEYS:
            reference = expected[key]
            observed = got[key]
            if reference is None or observed is None:
                if reference is not observed:
                    mismatches.append(
                        f"{case['case_id']}.{key}: null-ness differs "
                        f"(got {observed!r}, expected {reference!r})"
                    )
                continue
            if not math.isclose(observed, reference, rel_tol=REL_TOL, abs_tol=ABS_TOL):
                mismatches.append(
                    f"{case['case_id']}.{key}: got {observed!r}, expected {reference!r}"
                )
            deltas[key] = max(deltas[key], abs(observed - reference))

    assert not mismatches, "stdlib fitter diverged from the validated reference:\n" + "\n".join(
        mismatches[:20]
    )
    # Guard the tolerance itself: the observed gap must stay in last-ulp territory.
    for key, delta in deltas.items():
        assert delta < 1e-11, f"{key} drifted by {delta}, beyond floating-point noise"


def test_canonical_case_reproduces_the_documented_estimate(payload):
    """A human-checkable anchor so the fixture cannot be silently regenerated wrong."""
    record = next(
        r for r in payload["records"] if r["case"]["case_id"] == "canonical_reference"
    )
    fit = fit_first_order_decay(
        [0, 14, 28, 42],
        [100, 60, 35, 20],
        early_window_end_day=56.0,
        positive_floor=0.0,
    )
    assert fit.status == "FIT_ELIGIBLE"
    assert fit.eligible_primary_population is True
    assert fit.n_observations == 4
    assert fit.k_day == pytest.approx(0.03833793027167849, rel=1e-12)
    assert fit.k_day == pytest.approx(record["expected"]["k_day"], rel=REL_TOL)
    assert fit.r_squared == pytest.approx(0.9995850299799071, rel=1e-12)
    # k_day is a per-day rate; the legacy CRC landmark rate is per-week and separate.
    assert fit.k_day_unit == "day^-1"
    assert fit.slope_log_marker_per_day == pytest.approx(-fit.k_day, rel=1e-15)


@pytest.mark.skipif(
    not (
        Path("/workspace/Brenus")
        / "clinical_validation"
        / "universal_kinetics"
        / "universal_decay_fitter.py"
    ).is_file(),
    reason="Brenus evidence checkout not present; the frozen fixture is authoritative",
)
def test_fixture_still_matches_a_live_brenus_checkout():
    """Optional cross-check: the fixture has not drifted from the live reference."""
    import sys

    reference_dir = (
        Path("/workspace/Brenus") / "clinical_validation" / "universal_kinetics"
    )
    sys.path.insert(0, str(reference_dir))
    try:
        from universal_decay_fitter import (  # type: ignore
            fit_first_order_decay as reference_fit,
        )
    except ImportError:  # pragma: no cover - numpy/pandas absent
        pytest.skip("evidence-side fitter requires numpy/pandas")
    finally:
        sys.path.remove(str(reference_dir))

    payload = _load()
    for record in payload["records"][:50]:
        case = record["case"]
        live = reference_fit(
            case["time_days"],
            case["marker_values"],
            early_window_start_day=case["early_window_start_day"],
            early_window_end_day=case["early_window_end_day"],
            positive_floor=case["positive_floor"],
        ).to_dict()
        for key in DISCRETE_KEYS:
            assert live[key] == record["expected"][key], f"{case['case_id']}.{key}"
