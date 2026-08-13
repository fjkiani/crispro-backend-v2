"""Runtime semantics of the prostate PSA RELATIVE prognostic index.

Three things are under test, in order of consequence:

1. **Released surface.** Exactly 13 authorized outputs plus 8 explicitly named
   metadata keys — 21 in an emitted block. Neither an extra field nor a silent
   omission may ship, and no released name may collide with a fail-closed key.
2. **Arithmetic.** The locked transform
   ``multiplier = exp(beta * ppf(F(k_day)))`` with the CI ordered *after*
   multiplication, reproducing the frozen evidence receipt's hazard-ratio
   interval at ``z_rank = 1``.
3. **Fail-closed behaviour.** All 11 typed ineligibility reasons are reachable,
   their precedence is deterministic, and no reason ever coexists with a
   substituted number. Zero, the reference median, a cohort mean and a default
   percentile are all prohibited substitutions.

Three near-exactness facts are asserted with tolerance *by design* rather than
engineered away, and each is disclosed in the implementation receipt:

* ``normal_ppf(0.975) = 1.9599639845400536`` differs from the pinned literal
  ``1.959963984540054`` by 4.4e-16. The pinned literal — not ``normal_ppf`` — is
  what builds the CI, so the receipt reproduces bitwise.
* the mandated ``exp(beta + z*SE)`` gives ``0.9403600722668989`` while the
  receipt recorded ``exp(beta)*exp(z*SE) = 0.9403600722668988`` (1 ulp).
* the interpolated reference median lands on ``0.4999999999999999``, one ulp
  below 0.5, because n is even with no ties.
"""
from __future__ import annotations

import inspect
import math

import pytest

from api.services.tumor_marker_kinetics import prognostic_index as pi
from api.services.tumor_marker_kinetics import reference_cdf as rc
from api.services.tumor_marker_kinetics.models import (
    FAIL_CLOSED_KEYS,
    NORMAL_QUANTILE_97_5,
    PROGNOSTIC_BLOCK_METADATA_KEYS,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROGNOSTIC_LANDMARK_DAY,
    PROGNOSTIC_LANDMARK_WEEKS,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    FitStatus,
    PrognosticIneligibilityReason,
    RelativePrognosticBand,
)

# ── Frozen evidence receipt values (fjkiani/Brenus kelim_multicohort_rank_cox) ─
RECEIPT_BETA = -0.17278419421744848
RECEIPT_SE = 0.05678256010479415
RECEIPT_HAZARD_RATIO = 0.8413191567940249
RECEIPT_HR_CI_LOW = 0.7527094614749995
RECEIPT_HR_CI_HIGH = 0.9403600722668988  # exp(beta)*exp(z*SE); 1 ulp below ours

# ── Verified worked anchor (canonical fitter input) ───────────────────────────
ANCHOR_K_DAY = 0.03833793027167849
ANCHOR_PERCENTILE = 0.9539617085054027
ANCHOR_Z_RANK = 1.6845440026314946
ANCHOR_LOG_HAZARD = -0.2910625781185182
ANCHOR_MULTIPLIER = 0.7474689013570107
ANCHOR_CI = (0.6196884256974424, 0.9015978600327157)

SLOWEST_K_DAY = 8.691943994773028e-05
SLOWEST_MULTIPLIER = 1.6956237647139498
FASTEST_K_DAY = 0.08947089486936483
FASTEST_MULTIPLIER = 0.5897534705576014

NUMERIC_OUTPUTS = (
    "reference_percentile",
    "z_rank",
    "prognostic_log_hazard_index",
    "relative_hazard_multiplier",
    "relative_hazard_multiplier_ci",
    "relative_prognostic_band",
)

ALL_REASONS = tuple(r.value for r in PrognosticIneligibilityReason)


class _OutOfRangeCDF:
    """Minimal stub whose CDF escapes (0, 1) so INVALID_CDF_OUTPUT is reachable."""

    epsilon = 1e-12
    artifact_version = "v1"
    content_sha256 = "stub"
    validated_population_scope = "stub"

    def __init__(self, value):
        self._value = value

    def percentile(self, _k_day):
        return self._value


def _raising_loader(reason):
    def _loader(*_args, **_kwargs):
        raise rc.ReferenceCDFError(reason, "injected fault")

    return _loader


def _eligible(**overrides):
    kwargs = dict(k_day=ANCHOR_K_DAY, landmark_confirmed=True)
    kwargs.update(overrides)
    return pi.compute_relative_prognostic_index(**kwargs)


def _index_for_reason(reason, monkeypatch):
    """Return an ineligible index whose typed reason is exactly ``reason``."""
    R = PrognosticIneligibilityReason
    if reason == R.MARKER_AXIS_MISMATCH.value:
        return _eligible(axis_id="CRC_CEA_KINETICS")
    if reason == R.INCOMPATIBLE_RATE_UNIT.value:
        return _eligible(rate_unit="week^-1")
    if reason == R.INSUFFICIENT_DISTINCT_OBSERVATIONS.value:
        return _eligible(fit_status=FitStatus.INSUFFICIENT_OBSERVATIONS.value)
    if reason == R.NONPOSITIVE_DECLINE_RATE.value:
        return _eligible(k_day=-0.01)
    if reason == R.FIT_QC_FAILED.value:
        return _eligible(fit_status=FitStatus.INVALID_INPUT.value)
    if reason == R.INVALID_MARKER_VALUE.value:
        return _eligible(k_day=None)
    if reason == R.OUTSIDE_VALIDATED_LANDMARK_SCOPE.value:
        return _eligible(landmark_confirmed=None)
    if reason in {
        R.REFERENCE_ARTIFACT_MISSING.value,
        R.REFERENCE_CHECKSUM_MISMATCH.value,
        R.REFERENCE_VERSION_UNSUPPORTED.value,
    }:
        monkeypatch.setattr(
            pi, "load_reference_cdf", _raising_loader(PrognosticIneligibilityReason(reason))
        )
        return _eligible()
    if reason == R.INVALID_CDF_OUTPUT.value:
        return _eligible(reference=_OutOfRangeCDF(1.5))
    raise AssertionError(f"no construction registered for {reason}")


@pytest.fixture(scope="module")
def cdf():
    return rc.load_reference_cdf()


# ── Released surface ─────────────────────────────────────────────────────────
def test_released_output_set_is_exactly_the_thirteen_authorized_fields():
    assert len(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) == 13
    assert PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS == (
        "k_day",
        "fit_qc",
        "reference_percentile",
        "z_rank",
        "prognostic_log_hazard_index",
        "relative_hazard_multiplier",
        "relative_hazard_multiplier_ci",
        "relative_prognostic_band",
        "reference_artifact_version",
        "reference_artifact_sha256",
        "validated_population_scope",
        "evidence_status",
        "limitations",
    )


def test_released_payload_emits_exactly_the_authorized_keys_in_order():
    payload = pi.released_prognostic_payload(_eligible(), k_day=ANCHOR_K_DAY, fit_qc={"r": 1.0})
    assert tuple(payload) == PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS


def test_block_key_set_is_the_thirteen_outputs_plus_eight_metadata_keys():
    assert len(PROGNOSTIC_BLOCK_METADATA_KEYS) == 8
    assert len(PROSTATE_PROGNOSTIC_BLOCK_KEYS) == 21
    assert set(PROSTATE_PROGNOSTIC_BLOCK_KEYS) == set(
        PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    ) | set(PROGNOSTIC_BLOCK_METADATA_KEYS)


def test_released_outputs_and_metadata_keys_are_disjoint():
    assert not set(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) & set(PROGNOSTIC_BLOCK_METADATA_KEYS)


def test_no_released_or_metadata_key_collides_with_a_fail_closed_key():
    assert not set(PROSTATE_PROGNOSTIC_BLOCK_KEYS) & set(FAIL_CLOSED_KEYS)


def test_released_payload_refuses_to_drift_from_the_authorized_set(monkeypatch):
    monkeypatch.setattr(
        pi,
        "PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS",
        PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS + ("therapy_fit_score",),
    )
    with pytest.raises(RuntimeError, match="drifted from the authorized set"):
        pi.released_prognostic_payload(_eligible(), k_day=ANCHOR_K_DAY)


def test_released_payload_keeps_k_day_and_fit_qc_informational():
    index = _eligible()
    with_qc = pi.released_prognostic_payload(
        index, k_day=ANCHOR_K_DAY, fit_qc={"k_relative_standard_error": 0.9}
    )
    without_qc = pi.released_prognostic_payload(index, k_day=ANCHOR_K_DAY, fit_qc=None)
    # A poor RSE is reported, never used to gate: there is no runtime RSE filter
    # because the n=446 reference population was not filtered on fit precision.
    assert with_qc["fit_qc"] == {"k_relative_standard_error": 0.9}
    assert without_qc["fit_qc"] is None
    assert with_qc["relative_hazard_multiplier"] == without_qc["relative_hazard_multiplier"]


# ── Frozen coefficient ───────────────────────────────────────────────────────
def test_beta_and_standard_error_are_the_frozen_receipt_values():
    assert PROSTATE_PSA_COX_BETA == RECEIPT_BETA
    assert PROSTATE_PSA_COX_SE == RECEIPT_SE
    assert math.exp(PROSTATE_PSA_COX_BETA) == RECEIPT_HAZARD_RATIO


def test_beta_confidence_bounds_derive_from_the_pinned_normal_quantile():
    assert NORMAL_QUANTILE_97_5 == 1.959963984540054
    assert pi.BETA_CI_LOW == PROSTATE_PSA_COX_BETA - NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE
    assert pi.BETA_CI_HIGH == PROSTATE_PSA_COX_BETA + NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE
    assert pi.BETA_CI_LOW < PROSTATE_PSA_COX_BETA < pi.BETA_CI_HIGH < 0.0


def test_exponentiated_beta_bounds_reproduce_the_receipt_hazard_ratio_interval():
    assert math.exp(pi.BETA_CI_LOW) == RECEIPT_HR_CI_LOW
    # 1 ulp: the receipt recorded exp(beta)*exp(z*SE), the mandated formula is
    # exp(beta + z*SE). Asserted with tolerance and disclosed, not reconciled.
    assert math.exp(pi.BETA_CI_HIGH) == pytest.approx(RECEIPT_HR_CI_HIGH, rel=1e-15)
    assert RECEIPT_HR_CI_LOW < RECEIPT_HAZARD_RATIO < RECEIPT_HR_CI_HIGH < 1.0


def test_evidence_status_is_the_externally_associated_state():
    assert pi.EVIDENCE_STATUS == "EXTERNALLY_OS_ASSOCIATED"


# ── normal_ppf ───────────────────────────────────────────────────────────────
def test_normal_ppf_is_exactly_zero_at_the_median():
    assert pi.normal_ppf(0.5) == 0.0


def test_normal_ppf_matches_the_pinned_two_sided_quantile_within_one_ulp():
    assert pi.normal_ppf(0.975) == pytest.approx(NORMAL_QUANTILE_97_5, rel=1e-15)
    assert pi.normal_ppf(0.975) != NORMAL_QUANTILE_97_5  # documented 4.4e-16 gap


@pytest.mark.parametrize("p", [0.001, 0.01, 0.1, 0.25, 0.4, 0.45])
def test_normal_ppf_is_antisymmetric_about_the_median(p):
    assert pi.normal_ppf(p) == pytest.approx(-pi.normal_ppf(1.0 - p), rel=1e-14)


@pytest.mark.parametrize("p", [1e-12, 1e-9, 1e-6, 0.5 / 446, 1 - 0.5 / 446, 1 - 1e-9, 1 - 1e-12])
def test_normal_ppf_is_finite_in_the_extreme_tails(p):
    value = pi.normal_ppf(p)
    assert math.isfinite(value)
    assert abs(value) < 10.0


@pytest.mark.parametrize("p", [0.0, 1.0, -0.1, 1.1, float("nan")])
def test_normal_ppf_rejects_arguments_outside_the_open_unit_interval(p):
    with pytest.raises(ValueError):
        pi.normal_ppf(p)


def test_normal_ppf_is_strictly_increasing():
    grid = [i / 1000.0 for i in range(1, 1000)]
    values = [pi.normal_ppf(p) for p in grid]
    assert all(values[i - 1] < values[i] for i in range(1, len(values)))


# ── Band mapping ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "percentile,band",
    [
        (0.9988789237668162, "LOWER_RELATIVE_HAZARD"),
        (0.95, "LOWER_RELATIVE_HAZARD"),
        (0.7500000000000001, "LOWER_RELATIVE_HAZARD"),
        (0.75, "REFERENCE_RANGE_RELATIVE_HAZARD"),
        (0.6, "REFERENCE_RANGE_RELATIVE_HAZARD"),
        (0.5, "REFERENCE_RANGE_RELATIVE_HAZARD"),
        (0.3, "REFERENCE_RANGE_RELATIVE_HAZARD"),
        (0.25, "REFERENCE_RANGE_RELATIVE_HAZARD"),
        (0.2499999999999999, "HIGHER_RELATIVE_HAZARD"),
        (0.05, "HIGHER_RELATIVE_HAZARD"),
        (0.0011210762331838565, "HIGHER_RELATIVE_HAZARD"),
    ],
)
def test_band_mapping_including_the_exact_cut_points(percentile, band):
    assert pi.relative_prognostic_band(percentile) == band


def test_both_cut_points_belong_to_the_middle_band():
    assert pi.relative_prognostic_band(0.25) == pi.relative_prognostic_band(0.75)
    assert (
        pi.relative_prognostic_band(0.25)
        == RelativePrognosticBand.REFERENCE_RANGE_RELATIVE_HAZARD.value
    )


def test_band_vocabulary_is_exactly_the_three_relative_hazard_labels():
    assert {b.value for b in RelativePrognosticBand} == {
        "LOWER_RELATIVE_HAZARD",
        "REFERENCE_RANGE_RELATIVE_HAZARD",
        "HIGHER_RELATIVE_HAZARD",
    }


# ── Confidence interval ordering ─────────────────────────────────────────────
def test_ci_is_ordered_after_multiplication_for_a_positive_z_rank():
    low, high = pi.multiplier_ci_from_z(1.0)
    assert low < high
    assert low == math.exp(pi.BETA_CI_LOW)
    assert high == pytest.approx(RECEIPT_HR_CI_HIGH, rel=1e-15)


def test_ci_is_ordered_after_multiplication_for_a_negative_z_rank():
    low, high = pi.multiplier_ci_from_z(-1.0)
    assert low < high
    assert low == math.exp(-pi.BETA_CI_HIGH)
    assert high == math.exp(-pi.BETA_CI_LOW)
    assert low > 1.0 and high > 1.0


def test_ci_collapses_to_unity_at_the_reference_median():
    assert pi.multiplier_ci_from_z(0.0) == (1.0, 1.0)


@pytest.mark.parametrize("z", [-3.05, -1.5, -0.1, 0.0, 0.1, 1.5, 3.05])
def test_ci_always_brackets_the_point_estimate(z):
    low, high = pi.multiplier_ci_from_z(z)
    point = math.exp(PROSTATE_PSA_COX_BETA * z)
    assert low <= point <= high


def test_naive_bound_ordering_would_invert_the_interval_for_a_negative_z():
    """Why the ordering step exists: exponentiating the beta bounds first fails."""
    z = -1.0
    naive = (math.exp(pi.BETA_CI_LOW * z), math.exp(pi.BETA_CI_HIGH * z))
    assert naive[0] > naive[1]
    assert pi.multiplier_ci_from_z(z) == (naive[1], naive[0])


# ── The locked transform ─────────────────────────────────────────────────────
def test_the_reference_median_maps_to_a_unit_multiplier(cdf):
    index = _eligible(k_day=cdf.reference_median)
    assert index.eligible is True
    assert index.reference_percentile == pytest.approx(0.5, abs=1e-15)
    assert index.z_rank == pytest.approx(0.0, abs=1e-15)
    assert index.relative_hazard_multiplier == pytest.approx(1.0, abs=1e-15)
    assert index.relative_prognostic_band == "REFERENCE_RANGE_RELATIVE_HAZARD"


def test_the_worked_anchor_reproduces_the_recorded_index():
    index = _eligible()
    assert index.eligible is True
    assert index.ineligible_reason is None
    assert index.reference_percentile == pytest.approx(ANCHOR_PERCENTILE, rel=1e-12)
    assert index.z_rank == pytest.approx(ANCHOR_Z_RANK, rel=1e-12)
    assert index.prognostic_log_hazard_index == pytest.approx(ANCHOR_LOG_HAZARD, rel=1e-12)
    assert index.relative_hazard_multiplier == pytest.approx(ANCHOR_MULTIPLIER, rel=1e-12)
    assert index.relative_hazard_multiplier_ci[0] == pytest.approx(ANCHOR_CI[0], rel=1e-12)
    assert index.relative_hazard_multiplier_ci[1] == pytest.approx(ANCHOR_CI[1], rel=1e-12)
    assert index.relative_prognostic_band == "LOWER_RELATIVE_HAZARD"
    assert index.reference_artifact_version == "v1"
    assert index.reference_artifact_sha256.startswith("a1acb23232c13a40")


def test_the_log_hazard_index_is_exactly_beta_times_z_rank():
    index = _eligible()
    assert index.prognostic_log_hazard_index == PROSTATE_PSA_COX_BETA * index.z_rank
    assert index.relative_hazard_multiplier == math.exp(index.prognostic_log_hazard_index)


def test_the_slowest_reference_rate_carries_the_highest_relative_hazard():
    index = _eligible(k_day=SLOWEST_K_DAY)
    assert index.relative_hazard_multiplier == pytest.approx(SLOWEST_MULTIPLIER, rel=1e-12)
    assert index.relative_hazard_multiplier > 1.0
    assert index.relative_prognostic_band == "HIGHER_RELATIVE_HAZARD"


def test_the_fastest_reference_rate_carries_the_lowest_relative_hazard():
    index = _eligible(k_day=FASTEST_K_DAY)
    assert index.relative_hazard_multiplier == pytest.approx(FASTEST_MULTIPLIER, rel=1e-12)
    assert index.relative_hazard_multiplier < 1.0
    assert index.relative_prognostic_band == "LOWER_RELATIVE_HAZARD"


def test_the_defensive_percentile_clamp_cannot_bind(cdf):
    lower, upper = cdf.percentile_bounds
    assert pi.clamp_percentile(lower, cdf.epsilon) == lower
    assert pi.clamp_percentile(upper, cdf.epsilon) == upper
    # It only acts on a value a valid CDF can never produce.
    assert pi.clamp_percentile(0.0, cdf.epsilon) == cdf.epsilon
    assert pi.clamp_percentile(1.0, cdf.epsilon) == 1.0 - cdf.epsilon


@pytest.mark.parametrize("unit", ["day^-1", "days^-1"])
def test_both_canonical_day_rate_units_are_accepted(unit):
    assert _eligible(rate_unit=unit).eligible is True


@pytest.mark.parametrize("unit", ["week^-1", "weeks^-1", "1/day", "", "DAY^-1"])
def test_any_other_rate_unit_fails_closed_instead_of_being_rescaled(unit):
    index = _eligible(rate_unit=unit)
    assert index.eligible is False
    assert index.ineligible_reason == "INCOMPATIBLE_RATE_UNIT"


# ── Fail-closed behaviour ────────────────────────────────────────────────────
def test_the_typed_reason_vocabulary_is_exactly_eleven_states():
    assert len(ALL_REASONS) == 11
    assert set(ALL_REASONS) == {
        "INSUFFICIENT_DISTINCT_OBSERVATIONS",
        "INVALID_MARKER_VALUE",
        "NONPOSITIVE_DECLINE_RATE",
        "FIT_QC_FAILED",
        "OUTSIDE_VALIDATED_LANDMARK_SCOPE",
        "INCOMPATIBLE_RATE_UNIT",
        "MARKER_AXIS_MISMATCH",
        "REFERENCE_ARTIFACT_MISSING",
        "REFERENCE_CHECKSUM_MISMATCH",
        "REFERENCE_VERSION_UNSUPPORTED",
        "INVALID_CDF_OUTPUT",
    }


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_every_typed_reason_is_reachable(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    assert index.eligible is False
    assert index.ineligible_reason == reason


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_no_ineligible_path_emits_a_numeric_output(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    for field in NUMERIC_OUTPUTS:
        assert getattr(index, field) is None, field
    assert index.reference_artifact_version is None
    assert index.reference_artifact_sha256 is None
    assert index.validated_population_scope is None


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_no_ineligible_path_substitutes_a_default_percentile(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    for prohibited in (0.0, 0.5, 1.0):
        assert index.reference_percentile != prohibited
    assert index.relative_hazard_multiplier != 1.0


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_evidence_status_and_limitations_survive_every_ineligible_path(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    assert index.evidence_status == "EXTERNALLY_OS_ASSOCIATED"
    assert index.limitations == pi.PROGNOSTIC_LIMITATIONS
    assert index.disclosure == PROGNOSTIC_INDEX_DISCLOSURE


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_the_released_payload_still_carries_k_day_when_ineligible(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    payload = pi.released_prognostic_payload(index, k_day=ANCHOR_K_DAY)
    assert payload["k_day"] == ANCHOR_K_DAY
    assert tuple(payload) == PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    assert all(payload[f] is None for f in NUMERIC_OUTPUTS)


@pytest.mark.parametrize("bad_k", [None, float("nan"), float("inf"), float("-inf"), "abc", object()])
def test_an_unusable_rate_reports_invalid_marker_value(bad_k):
    index = _eligible(k_day=bad_k)
    assert index.ineligible_reason == "INVALID_MARKER_VALUE"


@pytest.mark.parametrize("bad_k", [0.0, -1e-9, -1.0])
def test_a_nonpositive_rate_reports_nonpositive_decline(bad_k):
    assert _eligible(k_day=bad_k).ineligible_reason == "NONPOSITIVE_DECLINE_RATE"


@pytest.mark.parametrize(
    "status,reason",
    [
        ("INSUFFICIENT_OBSERVATIONS", "INSUFFICIENT_DISTINCT_OBSERVATIONS"),
        ("NONDECLINING", "NONPOSITIVE_DECLINE_RATE"),
        ("INVALID_INPUT", "FIT_QC_FAILED"),
        ("SOMETHING_UNKNOWN", "FIT_QC_FAILED"),
    ],
)
def test_each_fit_status_maps_to_its_typed_reason(status, reason):
    assert _eligible(fit_status=status).ineligible_reason == reason


def test_the_eligible_fit_status_passes_through():
    assert _eligible(fit_status=FitStatus.FIT_ELIGIBLE.value).eligible is True


@pytest.mark.parametrize("axis", ["CRC_CEA_KINETICS", "BREAST_CA153_KINETICS", "", "prostate"])
def test_a_foreign_axis_reports_marker_axis_mismatch(axis):
    assert _eligible(axis_id=axis).ineligible_reason == "MARKER_AXIS_MISMATCH"


@pytest.mark.parametrize("marker", ["CEA", "CA15_3", "psa", ""])
def test_a_foreign_marker_reports_marker_axis_mismatch(marker):
    assert _eligible(marker_id=marker).ineligible_reason == "MARKER_AXIS_MISMATCH"


@pytest.mark.parametrize("value", [1.5, -0.5, 0.0, 1.0, float("nan")])
def test_a_cdf_output_outside_the_open_unit_interval_fails_closed(value):
    index = _eligible(reference=_OutOfRangeCDF(value))
    assert index.ineligible_reason == "INVALID_CDF_OUTPUT"


# ── Fail-closed precedence ───────────────────────────────────────────────────
@pytest.mark.parametrize(
    "kwargs,expected",
    [
        # axis beats everything
        (
            dict(axis_id="CRC_CEA_KINETICS", rate_unit="week^-1", k_day=None,
                 fit_status="NONDECLINING", landmark_confirmed=None),
            "MARKER_AXIS_MISMATCH",
        ),
        # unit beats fit status, rate validity and scope
        (
            dict(rate_unit="week^-1", k_day=None, fit_status="NONDECLINING",
                 landmark_confirmed=None),
            "INCOMPATIBLE_RATE_UNIT",
        ),
        # fit status beats rate validity and scope
        (
            dict(k_day=None, fit_status="INSUFFICIENT_OBSERVATIONS", landmark_confirmed=None),
            "INSUFFICIENT_DISTINCT_OBSERVATIONS",
        ),
        # rate validity beats scope
        (dict(k_day=None, landmark_confirmed=None), "INVALID_MARKER_VALUE"),
        (dict(k_day=-1.0, landmark_confirmed=None), "NONPOSITIVE_DECLINE_RATE"),
        # scope is last of the observation-level checks
        (dict(landmark_confirmed=False), "OUTSIDE_VALIDATED_LANDMARK_SCOPE"),
    ],
)
def test_fail_closed_precedence_is_deterministic(kwargs, expected):
    assert _eligible(**kwargs).ineligible_reason == expected


def test_an_artifact_fault_is_reported_only_after_the_observation_is_valid(monkeypatch):
    monkeypatch.setattr(
        pi,
        "load_reference_cdf",
        _raising_loader(PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING),
    )
    assert _eligible(k_day=None).ineligible_reason == "INVALID_MARKER_VALUE"
    assert _eligible(landmark_confirmed=None).ineligible_reason == (
        "OUTSIDE_VALIDATED_LANDMARK_SCOPE"
    )
    assert _eligible().ineligible_reason == "REFERENCE_ARTIFACT_MISSING"


# ── Landmark scope attestation ───────────────────────────────────────────────
def test_the_validated_landmark_is_week_15_day_105_strict():
    assert PROGNOSTIC_LANDMARK_WEEKS == 15.0
    assert PROGNOSTIC_LANDMARK_DAY == 105.0
    assert PROGNOSTIC_LANDMARK_DAY == PROGNOSTIC_LANDMARK_WEEKS * 7.0
    assert pi.landmark_attestation()["comparison"] == "strictly_greater_than"


@pytest.mark.parametrize(
    "confirmed,day,attested",
    [
        (None, None, False),          # silence
        (None, 200.0, False),         # day without attestation
        (False, 200.0, False),        # explicit denial
        (True, None, False),          # attestation without a day
        (True, "abc", False),         # non-numeric day
        (True, float("nan"), False),  # non-finite day
        (True, float("inf"), False),  # non-finite day
        (True, 104.9, False),         # before the landmark
        (True, 105.0, False),         # exactly at the landmark: strict >
        (True, 105.0000001, True),    # just beyond
        (True, 200.0, True),
        (True, 1000.0, True),
    ],
)
def test_the_landmark_attestation_truth_table(confirmed, day, attested):
    record = pi.landmark_attestation(
        landmark_confirmed=confirmed, survived_through_landmark_day=day
    )
    assert record["attested"] is attested
    if attested:
        assert record["not_attested_because"] is None
    else:
        assert isinstance(record["not_attested_because"], str) and record["not_attested_because"]


def test_a_failed_attestation_names_its_consequence():
    record = pi.landmark_attestation()
    assert record["consequence_if_not_attested"] == "OUTSIDE_VALIDATED_LANDMARK_SCOPE"
    assert record["landmark_weeks"] == 15.0
    assert record["landmark_day"] == 105.0


def test_the_attestation_echoes_exactly_what_was_checked():
    record = pi.landmark_attestation(landmark_confirmed=True, survived_through_landmark_day=180.0)
    assert record["landmark_confirmed_input"] is True
    assert record["survived_through_landmark_day_input"] == 180.0
    assert set(record) == {
        "attested",
        "landmark_weeks",
        "landmark_day",
        "comparison",
        "landmark_confirmed_input",
        "survived_through_landmark_day_input",
        "not_attested_because",
        "consequence_if_not_attested",
    }


@pytest.mark.parametrize("truthy", [1, "true", "yes", [1], 1.0])
def test_only_a_real_boolean_true_attests_the_landmark(truthy):
    record = pi.landmark_attestation(
        landmark_confirmed=truthy, survived_through_landmark_day=200.0
    )
    assert record["attested"] is (truthy is True)


def test_silence_is_never_treated_as_eligibility_end_to_end():
    index = _eligible(landmark_confirmed=pi.landmark_attestation()["attested"])
    assert index.ineligible_reason == "OUTSIDE_VALIDATED_LANDMARK_SCOPE"


# ── Disclosure and limitations ───────────────────────────────────────────────
def test_the_mandated_disclosure_is_emitted_verbatim():
    assert PROGNOSTIC_INDEX_DISCLOSURE == (
        "Externally associated with overall survival in comparator cohorts. "
        "Relative prognostic index only. Not an absolute survival probability, "
        "treatment-benefit estimate, or therapy recommendation. Validated among "
        "week-15 survivors with positive estimable early PSA decline. "
        "A1-RSE precision gate failed: 66.5% versus 80%."
    )


def test_the_limitations_disclose_the_failed_precision_gate_and_band_instability():
    text = " ".join(pi.PROGNOSTIC_LIMITATIONS)
    assert len(pi.PROGNOSTIC_LIMITATIONS) == 9
    assert "A1-RSE precision gate failed: 66.5% versus 80%" in text
    assert "not an absolute survival probability" in text
    assert "not a therapy recommendation" in text
    assert "96.7%" in text and "49-51%" in text  # B6 joint bootstrap result
    assert "0.25 / 0.75 cut points" in text
    assert "week-15 survivors" in text
    assert "VENICE" in text


def test_no_limitation_uses_a_forbidden_clinical_label():
    from api.services.tumor_marker_kinetics.models import FORBIDDEN_PROGNOSTIC_LABELS

    text = " ".join(pi.PROGNOSTIC_LIMITATIONS).lower()
    assert [label for label in FORBIDDEN_PROGNOSTIC_LABELS if label in text] == []


# ── Source-level guarantees ──────────────────────────────────────────────────
def test_the_module_never_substitutes_a_reference_statistic_for_a_missing_value():
    source = inspect.getsource(pi)
    for prohibited in ("reference_median", "cohort_mean", "default_percentile", "or 0.5"):
        assert prohibited not in source, prohibited


def test_the_ineligible_constructor_nulls_every_numeric_field_by_construction():
    source = inspect.getsource(pi._ineligible)
    for field in NUMERIC_OUTPUTS:
        assert f"{field}=None" in source, field


def test_the_module_emits_no_absolute_risk_or_treatment_field():
    source = inspect.getsource(pi)
    for prohibited in FAIL_CLOSED_KEYS:
        assert f'"{prohibited}"' not in source, prohibited
