"""The reversed clinical direction must be provably impossible.

A reversed mapping — faster PSA elimination reported as a *higher* relative
hazard — would be the single most damaging defect this module could ship, and it
is a one-character edit away (the sign of ``beta``). So the direction is not
merely asserted at one point; it is proven as a property of the whole mapping.

The validated direction, stated once:

    higher k_day  (faster PSA elimination)
      -> higher reference percentile   (the frozen CDF is strictly increasing)
      -> higher z_rank                 (normal_ppf is strictly increasing)
      -> LOWER prognostic log hazard   (beta < 0)
      -> LOWER relative hazard         (exp is strictly increasing)

Each link is monotone, so the composition is strictly decreasing in ``k_day``.
The only way to invert it is to make ``beta`` non-negative, which
``_assert_negative_beta()`` refuses at import time.

This suite is deliberately negative in form: it asserts the *absence* of any
input producing the reversed result, over the full percentile range and the full
committed knot grid, rather than the presence of the correct result at a handful
of convenient points.
"""
from __future__ import annotations

import math

import pytest

from api.services.tumor_marker_kinetics import prognostic_index as pi
from api.services.tumor_marker_kinetics import reference_cdf as rc
from api.services.tumor_marker_kinetics.models import PROSTATE_PSA_COX_BETA

#: Percentile sweep mandated by the plan: 0.001 ... 0.999.
SWEEP = tuple(i / 1000.0 for i in range(1, 1000))


@pytest.fixture(scope="module")
def cdf():
    return rc.load_reference_cdf()


@pytest.fixture(scope="module")
def certificate(cdf):
    return pi.direction_certificate(cdf)


# ── The frozen coefficient carries the validated sign ────────────────────────
def test_the_deployed_coefficient_is_negative():
    assert PROSTATE_PSA_COX_BETA < 0.0
    assert math.isfinite(PROSTATE_PSA_COX_BETA)
    assert math.exp(PROSTATE_PSA_COX_BETA) < 1.0


def test_the_negative_beta_guard_accepts_the_deployed_coefficient():
    assert pi._assert_negative_beta() is None
    assert pi._assert_negative_beta(PROSTATE_PSA_COX_BETA) is None


@pytest.mark.parametrize(
    "flipped",
    [
        0.0,
        -0.0,
        0.17278419421744848,      # the sign-flipped coefficient
        1e-300,
        float("nan"),
        float("inf"),
        float("-inf"),
        -1,                        # int, not float
        "-0.17",                   # string
        None,
    ],
)
def test_the_negative_beta_guard_refuses_any_non_negative_or_unusable_coefficient(flipped):
    with pytest.raises(pi.PrognosticDirectionError, match="must be finite and negative"):
        pi._assert_negative_beta(flipped)


def test_the_guard_runs_at_import_so_a_flipped_build_cannot_start():
    import inspect

    source = inspect.getsource(pi)
    body = source.split("def _assert_negative_beta", 1)[1]
    # A bare module-level call sits after the definition and before the first
    # public helper, so importing the module executes the check.
    assert "\n_assert_negative_beta()\n" in body


def test_the_public_entry_point_re_checks_the_sign_on_every_call(monkeypatch):
    monkeypatch.setattr(pi, "PROSTATE_PSA_COX_BETA", 0.17278419421744848)
    with pytest.raises(pi.PrognosticDirectionError):
        pi.compute_relative_prognostic_index(k_day=0.03, landmark_confirmed=True)


# ── The direction certificate ────────────────────────────────────────────────
def test_the_direction_certificate_reports_zero_violations(certificate):
    assert certificate["percentile_monotone_decreasing_violations"] == 0
    assert certificate["z_rank_monotone_increasing_violations"] == 0
    assert certificate["k_day_monotone_nonincreasing_violations"] == 0


def test_the_direction_certificate_declares_the_reverse_mapping_impossible(certificate):
    assert certificate["reverse_mapping_possible"] is False
    assert certificate["beta_is_negative"] is True
    assert certificate["beta"] == PROSTATE_PSA_COX_BETA
    assert certificate["n_grid"] >= 2001


def test_the_certificate_anchors_bracket_unity_in_the_validated_direction(certificate):
    slow = certificate["slowest_elimination"]
    fast = certificate["fastest_elimination"]
    assert slow["k_day"] < fast["k_day"]
    assert slow["percentile"] < fast["percentile"]
    assert slow["z_rank"] < 0.0 < fast["z_rank"]
    assert slow["relative_hazard_multiplier"] > 1.0 > fast["relative_hazard_multiplier"]


def test_the_certificate_states_the_direction_in_words(certificate):
    statement = certificate["statement"]
    assert "Higher k_day" in statement
    assert "lower relative hazard multiplier" in statement
    assert "reverse mapping is structurally impossible" in statement


# ── Negative properties over the mandated percentile sweep ───────────────────
def test_no_upper_band_percentile_can_report_a_higher_relative_hazard():
    offenders = [
        p
        for p in SWEEP
        if p > 0.75
        and (
            pi.exploratory_relative_prognostic_band(p) == "HIGHER_RELATIVE_HAZARD"
            or pi.relative_hazard_multiplier_from_percentile(p) > 1.0
        )
    ]
    assert offenders == []


def test_no_lower_band_percentile_can_report_a_lower_relative_hazard():
    offenders = [
        p
        for p in SWEEP
        if p < 0.25
        and (
            pi.exploratory_relative_prognostic_band(p) == "LOWER_RELATIVE_HAZARD"
            or pi.relative_hazard_multiplier_from_percentile(p) < 1.0
        )
    ]
    assert offenders == []


def test_the_band_and_the_multiplier_never_disagree_across_the_sweep():
    disagreements = [
        p
        for p in SWEEP
        if (pi.exploratory_relative_prognostic_band(p) == "LOWER_RELATIVE_HAZARD")
        != (p > 0.75 and pi.relative_hazard_multiplier_from_percentile(p) < 1.0)
    ]
    assert disagreements == []


def test_the_multiplier_is_strictly_decreasing_in_the_percentile():
    values = [pi.relative_hazard_multiplier_from_percentile(p) for p in SWEEP]
    assert [i for i in range(1, len(values)) if not values[i - 1] > values[i]] == []


def test_the_z_rank_is_strictly_increasing_in_the_percentile():
    values = [pi.normal_ppf(p) for p in SWEEP]
    assert [i for i in range(1, len(values)) if not values[i - 1] < values[i]] == []


def test_the_log_hazard_index_is_strictly_decreasing_in_the_percentile():
    values = [PROSTATE_PSA_COX_BETA * pi.normal_ppf(p) for p in SWEEP]
    assert [i for i in range(1, len(values)) if not values[i - 1] > values[i]] == []


def test_the_multiplier_crosses_unity_exactly_at_the_reference_median():
    assert pi.relative_hazard_multiplier_from_percentile(0.5) == 1.0
    assert all(pi.relative_hazard_multiplier_from_percentile(p) > 1.0 for p in SWEEP if p < 0.5)
    assert all(pi.relative_hazard_multiplier_from_percentile(p) < 1.0 for p in SWEEP if p > 0.5)


def test_the_confidence_interval_never_straddles_unity_in_the_wrong_direction():
    for p in SWEEP:
        z = pi.normal_ppf(p)
        low, high = pi.coefficient_conditional_interval_from_z(z)
        if p > 0.5:
            assert high < 1.0, p
        elif p < 0.5:
            assert low > 1.0, p
        else:
            assert (low, high) == (1.0, 1.0)


# ── Negative properties over the committed knot grid ─────────────────────────
def test_the_percentile_is_nondecreasing_across_the_whole_knot_grid(cdf):
    values = [cdf.percentile(k) for k in cdf.knots]
    assert [i for i in range(1, len(values)) if values[i - 1] > values[i]] == []


def test_a_faster_rate_never_yields_a_higher_relative_hazard_on_the_knot_grid(cdf):
    multipliers = [
        pi.relative_hazard_multiplier_from_percentile(cdf.percentile(k)) for k in cdf.knots
    ]
    assert [i for i in range(1, len(multipliers)) if multipliers[i] > multipliers[i - 1]] == []


def test_every_adjacent_knot_pair_moves_the_index_in_the_validated_direction(cdf):
    violations = []
    for i in range(1, len(cdf.knots)):
        slower = pi.compute_relative_prognostic_index(
            k_day=cdf.knots[i - 1], landmark_confirmed=True
        )
        faster = pi.compute_relative_prognostic_index(k_day=cdf.knots[i], landmark_confirmed=True)
        if not (
            faster.reference_percentile > slower.reference_percentile
            and faster.z_rank > slower.z_rank
            and faster.prognostic_log_hazard_index < slower.prognostic_log_hazard_index
            and faster.relative_hazard_multiplier < slower.relative_hazard_multiplier
        ):
            violations.append(i)
    assert violations == []


def test_the_extrapolated_tails_keep_the_validated_direction(cdf):
    below = pi.compute_relative_prognostic_index(
        k_day=cdf.knots[0] * 1e-6, landmark_confirmed=True
    )
    above = pi.compute_relative_prognostic_index(
        k_day=cdf.knots[-1] * 1e6, landmark_confirmed=True
    )
    assert below.relative_hazard_multiplier > 1.0 > above.relative_hazard_multiplier
    # The band is suppressed on both tails. The direction is asserted on the
    # continuous multiplier, which is what the service actually releases, and on
    # the retained exploratory definition, which is not on the wire.
    assert below.relative_prognostic_band is None
    assert above.relative_prognostic_band is None
    assert (
        pi.exploratory_relative_prognostic_band(below.reference_percentile)
        == "HIGHER_RELATIVE_HAZARD"
    )
    assert (
        pi.exploratory_relative_prognostic_band(above.reference_percentile)
        == "LOWER_RELATIVE_HAZARD"
    )
    assert math.isfinite(below.z_rank) and math.isfinite(above.z_rank)


def test_no_eligible_index_on_the_knot_grid_reports_a_contradictory_band(cdf):
    """Two claims over the whole frozen knot grid.

    First, no index carries a band at all, on any of the 446 knots. Second, the
    exploratory definition that was retained still agrees with the continuous
    multiplier, so suppression removed the category without silently inverting
    the mapping behind it.
    """
    emitted_bands = []
    contradictions = []
    for k in cdf.knots:
        index = pi.compute_relative_prognostic_index(k_day=k, landmark_confirmed=True)
        if index.relative_prognostic_band is not None:
            emitted_bands.append((k, index.relative_prognostic_band))
        band = pi.exploratory_relative_prognostic_band(index.reference_percentile)
        multiplier = index.relative_hazard_multiplier
        if band == "LOWER_RELATIVE_HAZARD" and multiplier >= 1.0:
            contradictions.append((k, band, multiplier))
        if band == "HIGHER_RELATIVE_HAZARD" and multiplier <= 1.0:
            contradictions.append((k, band, multiplier))
    assert emitted_bands == []
    assert contradictions == []


def test_the_full_public_path_reproduces_the_direction_for_the_reference_quartiles(cdf):
    q1 = pi.compute_relative_prognostic_index(
        k_day=cdf.knot_at_percentile(0.25), landmark_confirmed=True
    )
    median = pi.compute_relative_prognostic_index(
        k_day=cdf.reference_median, landmark_confirmed=True
    )
    q3 = pi.compute_relative_prognostic_index(
        k_day=cdf.knot_at_percentile(0.75), landmark_confirmed=True
    )
    assert q1.relative_hazard_multiplier > 1.0
    assert median.relative_hazard_multiplier == pytest.approx(1.0, abs=1e-15)
    assert q3.relative_hazard_multiplier < 1.0
    assert (
        q1.relative_hazard_multiplier
        > median.relative_hazard_multiplier
        > q3.relative_hazard_multiplier
    )
