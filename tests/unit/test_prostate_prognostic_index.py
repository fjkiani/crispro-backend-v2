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
    ACTIVE_PROGNOSTIC_INELIGIBILITY_REASONS,
    FAIL_CLOSED_KEYS,
    LANDMARK_SCOPE_UNVERIFIED_ANNOTATION,
    LOO_SIGN_ESTABLISHMENT_RULE_NAME,
    RETIRED_PROGNOSTIC_INELIGIBILITY_REASONS,
    NORMAL_QUANTILE_97_5,
    PROGNOSTIC_BLOCK_METADATA_KEYS,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROGNOSTIC_LANDMARK_DAY,
    PROGNOSTIC_LANDMARK_WEEKS,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    BAND_STABILITY_GATE_OBSERVED,
    BAND_STABILITY_GATE_REQUIRED,
    BAND_STATUS_UNSTABLE,
    COEFFICIENT_INTERVAL_STATEMENT,
    EXPLORATORY_BAND_DEFINITION_STATUS,
    FitPrecisionReport,
    FitPrecisionStatus,
    FitStatus,
    PrognosticIneligibilityReason,
    RelativePrognosticBand,
    exploratory_band_definition,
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
    "coefficient_conditional_relative_hazard_interval",
    "relative_prognostic_band",
)

# The six individual-rate fields added by the audit correction. They are null on
# every ineligible path for the same reason the index itself is: an uncertainty
# interval around a refused point value is still a statement about that point.
PRECISION_OUTPUTS = (
    "fit_precision_status",
    "k_day_uncertainty_interval",
    "percentile_uncertainty_interval",
    "multiplier_uncertainty_interval",
    "decline_sign_stability",
    "boundary_crossing_probability",
)


def _precision(**overrides):
    """A fully specified precision report, so a test can vary exactly one field."""
    kwargs = dict(
        status=FitPrecisionStatus.RELIABLE.value,
        k_day_uncertainty_interval=(0.0300, 0.0460),
        percentile_uncertainty_interval=(0.9300, 0.9700),
        multiplier_uncertainty_interval=(0.7200, 0.7800),
        decline_sign_stability=1.0,
        boundary_crossing_probability=0.0,
        n_distinct_days=5,
        n_observations_in_window=5,
        n_replicates=1000,
        n_usable_replicates=1000,
        n_positive_finite_replicates=1000,
        finite_replicate_fraction=1.0,
        percentile_interval_width=0.0400,
        z_rank_uncertainty_interval=(1.4800, 1.8800),
        k_day_bootstrap_sd=0.0040,
        boundary_crossing_probability_unconditional=0.0,
        point_k_day_reproduced=True,
        point_k_day_reproduced_bitwise=True,
        status_reason=None,
    )
    kwargs.update(overrides)
    return FitPrecisionReport(**kwargs)

ALL_REASONS = tuple(r.value for r in PrognosticIneligibilityReason)
#: Contract A retired one member of the vocabulary without deleting it. Only the
#: active reasons are required to be reachable; the retired one is required to be
#: UNREACHABLE, which is a strictly stronger statement than deletion because it
#: is checked against every registered construction.
ACTIVE_REASONS = ACTIVE_PROGNOSTIC_INELIGIBILITY_REASONS
RETIRED_REASONS = RETIRED_PROGNOSTIC_INELIGIBILITY_REASONS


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
    # CONTRACT A: there is no landmark construction any more. The landmark is an
    # annotation, so ``_eligible(landmark_confirmed=None)`` is ELIGIBLE.
    # Exactly three distinct days whose leave-one-out slopes do not all decline:
    # the bootstrap sign statistic is undefined at n = 3, so the prespecified
    # deterministic LOO rule arbitrates and fails closed when it cannot establish
    # the sign independently of the point fit.
    if reason == R.DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED.value:
        return _eligible(
            fit_precision=_precision(
                status=FitPrecisionStatus.INSUFFICIENT_FOR_UNCERTAINTY.value,
                n_distinct_days=3,
                decline_sign_stability=None,
                percentile_uncertainty_interval=None,
                multiplier_uncertainty_interval=None,
                k_day_uncertainty_interval=None,
                loo_sign_established=False,
                loo_sign_rule=LOO_SIGN_ESTABLISHMENT_RULE_NAME,
                loo_negative_slope_count=2,
            )
        )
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
    # FULL fail-closed on an unstable decline sign: if the resampled sign is not
    # stable the patient may not be a decliner, so the index is as undefined for
    # them as it is for k_day <= 0.
    if reason == R.UNSTABLE_DECLINE_SIGN.value:
        return _eligible(
            fit_precision=_precision(
                status=FitPrecisionStatus.SIGN_UNSTABLE.value,
                decline_sign_stability=0.66,
            )
        )
    # FULL fail-closed when the resampling estimator did not reproduce the served
    # point: the spread would then describe a different estimator than the one
    # whose value is on the wire.
    if reason == R.FIT_PRECISION_UNVERIFIABLE.value:
        return _eligible(fit_precision=_precision(point_k_day_reproduced=False))
    raise AssertionError(f"no construction registered for {reason}")


@pytest.fixture(scope="module")
def cdf():
    return rc.load_reference_cdf()


# ── Released surface ─────────────────────────────────────────────────────────
def test_released_output_set_is_exactly_the_twenty_six_authorized_fields():
    """The released set after the audit correction.

    It grew from 13 to 26: the interval was renamed, the band was joined by its
    four gate fields and the retained exploratory definition, the six
    individual-rate precision fields were added, and landmark scope provenance
    became two explicit fields instead of an implicit assumption.
    """
    assert len(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) == 26
    assert PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS == (
        "k_day",
        "fit_qc",
        "reference_percentile",
        "z_rank",
        "prognostic_log_hazard_index",
        "relative_hazard_multiplier",
        "coefficient_conditional_relative_hazard_interval",
        "relative_prognostic_band",
        "band_status",
        "band_gate_observed",
        "band_gate_required",
        "band_gate_pass",
        "exploratory_band_definition",
        "fit_precision_status",
        "k_day_uncertainty_interval",
        "percentile_uncertainty_interval",
        "multiplier_uncertainty_interval",
        "decline_sign_stability",
        "boundary_crossing_probability",
        "landmark_scope_source",
        "landmark_scope_verified",
        "reference_artifact_version",
        "reference_artifact_sha256",
        "validated_population_scope",
        "evidence_status",
        "limitations",
    )


def test_the_old_interval_name_is_gone_from_the_released_surface():
    """The renamed field may not survive anywhere as an alias.

    The old name asserted a patient-level confidence interval that the interval
    never was. An alias would let a consumer keep reading it that way.
    """
    assert "relative_hazard_multiplier_ci" not in PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    assert "relative_hazard_multiplier_ci" not in PROSTATE_PROGNOSTIC_BLOCK_KEYS
    assert not hasattr(pi, "multiplier_ci_from_z")
    assert not hasattr(pi, "relative_prognostic_band")
    index = _eligible()
    assert not hasattr(index, "relative_hazard_multiplier_ci")


def test_released_payload_emits_exactly_the_authorized_keys_in_order():
    payload = pi.released_prognostic_payload(_eligible(), k_day=ANCHOR_K_DAY, fit_qc={"r": 1.0})
    assert tuple(payload) == PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS


def test_block_key_set_is_the_twenty_six_outputs_plus_seventeen_metadata_keys():
    """Contract A added four metadata keys: 13 -> 17, and 39 -> 43.

    ``landmark_scope_annotation`` carries the reclassified landmark,
    ``release_contract`` names the chosen contract on the wire,
    ``refusal_boundary_statement`` states what the refusal does and does not
    guarantee, and ``three_observation_disclosure`` carries the n = 3 caveats.
    """
    assert len(PROGNOSTIC_BLOCK_METADATA_KEYS) == 17
    assert len(PROSTATE_PROGNOSTIC_BLOCK_KEYS) == 43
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
    assert pi.exploratory_relative_prognostic_band(percentile) == band


def test_both_cut_points_belong_to_the_middle_band():
    assert pi.exploratory_relative_prognostic_band(0.25) == pi.exploratory_relative_prognostic_band(0.75)
    assert (
        pi.exploratory_relative_prognostic_band(0.25)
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
    low, high = pi.coefficient_conditional_interval_from_z(1.0)
    assert low < high
    assert low == math.exp(pi.BETA_CI_LOW)
    assert high == pytest.approx(RECEIPT_HR_CI_HIGH, rel=1e-15)


def test_ci_is_ordered_after_multiplication_for_a_negative_z_rank():
    low, high = pi.coefficient_conditional_interval_from_z(-1.0)
    assert low < high
    assert low == math.exp(-pi.BETA_CI_HIGH)
    assert high == math.exp(-pi.BETA_CI_LOW)
    assert low > 1.0 and high > 1.0


def test_ci_collapses_to_unity_at_the_reference_median():
    assert pi.coefficient_conditional_interval_from_z(0.0) == (1.0, 1.0)


@pytest.mark.parametrize("z", [-3.05, -1.5, -0.1, 0.0, 0.1, 1.5, 3.05])
def test_ci_always_brackets_the_point_estimate(z):
    low, high = pi.coefficient_conditional_interval_from_z(z)
    point = math.exp(PROSTATE_PSA_COX_BETA * z)
    assert low <= point <= high


def test_naive_bound_ordering_would_invert_the_interval_for_a_negative_z():
    """Why the ordering step exists: exponentiating the beta bounds first fails."""
    z = -1.0
    naive = (math.exp(pi.BETA_CI_LOW * z), math.exp(pi.BETA_CI_HIGH * z))
    assert naive[0] > naive[1]
    assert pi.coefficient_conditional_interval_from_z(z) == (naive[1], naive[0])


# ── The locked transform ─────────────────────────────────────────────────────
def test_the_reference_median_maps_to_a_unit_multiplier(cdf):
    index = _eligible(k_day=cdf.reference_median)
    assert index.eligible is True
    assert index.reference_percentile == pytest.approx(0.5, abs=1e-15)
    assert index.z_rank == pytest.approx(0.0, abs=1e-15)
    assert index.relative_hazard_multiplier == pytest.approx(1.0, abs=1e-15)
    # The band is suppressed. The exploratory mapping is retained as a
    # definition, so the value it *would* have produced is asserted through the
    # function rather than through the index.
    assert index.relative_prognostic_band is None
    assert (
        pi.exploratory_relative_prognostic_band(index.reference_percentile)
        == "REFERENCE_RANGE_RELATIVE_HAZARD"
    )


def test_the_worked_anchor_reproduces_the_recorded_index():
    index = _eligible()
    assert index.eligible is True
    assert index.ineligible_reason is None
    assert index.reference_percentile == pytest.approx(ANCHOR_PERCENTILE, rel=1e-12)
    assert index.z_rank == pytest.approx(ANCHOR_Z_RANK, rel=1e-12)
    assert index.prognostic_log_hazard_index == pytest.approx(ANCHOR_LOG_HAZARD, rel=1e-12)
    assert index.relative_hazard_multiplier == pytest.approx(ANCHOR_MULTIPLIER, rel=1e-12)
    assert index.coefficient_conditional_relative_hazard_interval[0] == pytest.approx(ANCHOR_CI[0], rel=1e-12)
    assert index.coefficient_conditional_relative_hazard_interval[1] == pytest.approx(ANCHOR_CI[1], rel=1e-12)
    assert index.relative_prognostic_band is None
    assert (
        pi.exploratory_relative_prognostic_band(index.reference_percentile)
        == "LOWER_RELATIVE_HAZARD"
    )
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
    assert index.relative_prognostic_band is None
    assert (
        pi.exploratory_relative_prognostic_band(index.reference_percentile)
        == "HIGHER_RELATIVE_HAZARD"
    )


def test_the_fastest_reference_rate_carries_the_lowest_relative_hazard():
    index = _eligible(k_day=FASTEST_K_DAY)
    assert index.relative_hazard_multiplier == pytest.approx(FASTEST_MULTIPLIER, rel=1e-12)
    assert index.relative_hazard_multiplier < 1.0
    assert index.relative_prognostic_band is None
    assert (
        pi.exploratory_relative_prognostic_band(index.reference_percentile)
        == "LOWER_RELATIVE_HAZARD"
    )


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
def test_the_typed_reason_vocabulary_is_exactly_fourteen_states():
    """Two reasons were added by the audit correction, both fail-closed.

    UNSTABLE_DECLINE_SIGN and FIT_PRECISION_UNVERIFIABLE are the graded
    individual-rate refusals. INSUFFICIENT_FOR_UNCERTAINTY is deliberately NOT
    among them: a patient with three distinct analysis days is a member of the
    frozen n=446 reference population, so refusing them would be a post-hoc
    filter on a population that was never filtered that way.
    """
    assert len(ALL_REASONS) == 14
    assert len(ACTIVE_REASONS) == 13
    assert len(RETIRED_REASONS) == 1
    assert set(ACTIVE_REASONS) | set(RETIRED_REASONS) == set(ALL_REASONS)
    assert not set(ACTIVE_REASONS) & set(RETIRED_REASONS)
    # Contract A retired the landmark refusal and added the n = 3 LOO refusal.
    assert set(RETIRED_REASONS) == {"OUTSIDE_VALIDATED_LANDMARK_SCOPE"}
    assert "DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED" in ACTIVE_REASONS
    assert set(ALL_REASONS) == {
        "DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED",
        "INSUFFICIENT_DISTINCT_OBSERVATIONS",
        "INVALID_MARKER_VALUE",
        "NONPOSITIVE_DECLINE_RATE",
        "UNSTABLE_DECLINE_SIGN",
        "FIT_PRECISION_UNVERIFIABLE",
        "FIT_QC_FAILED",
        "OUTSIDE_VALIDATED_LANDMARK_SCOPE",
        "INCOMPATIBLE_RATE_UNIT",
        "MARKER_AXIS_MISMATCH",
        "REFERENCE_ARTIFACT_MISSING",
        "REFERENCE_CHECKSUM_MISMATCH",
        "REFERENCE_VERSION_UNSUPPORTED",
        "INVALID_CDF_OUTPUT",
    }


@pytest.mark.parametrize("reason", ACTIVE_REASONS)
def test_every_typed_reason_is_reachable(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    assert index.eligible is False
    assert index.ineligible_reason == reason


@pytest.mark.parametrize("reason", RETIRED_REASONS)
def test_no_registered_construction_can_emit_a_retired_reason(reason, monkeypatch):
    """A retired reason must be provably dead, not merely undocumented.

    Deleting the enum member would make this unverifiable; keeping it and proving
    that no construction reaches it is what makes the Contract A reversal
    auditable. ``_index_for_reason`` is the exhaustive construction registry, so
    a retired reason has no construction, and the previously-refusing landmark
    inputs are checked directly.
    """
    with pytest.raises(AssertionError, match="no construction registered"):
        _index_for_reason(reason, monkeypatch)
    for landmark in (None, False, True, 1, "true"):
        index = _eligible(landmark_confirmed=landmark)
        assert index.ineligible_reason != reason, landmark


@pytest.mark.parametrize("reason", ACTIVE_REASONS)
def test_no_ineligible_path_emits_a_numeric_output(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    for field in NUMERIC_OUTPUTS:
        assert getattr(index, field) is None, field
    assert index.reference_artifact_version is None
    assert index.reference_artifact_sha256 is None
    assert index.validated_population_scope is None


@pytest.mark.parametrize("reason", ACTIVE_REASONS)
def test_no_ineligible_path_substitutes_a_default_percentile(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    for prohibited in (0.0, 0.5, 1.0):
        assert index.reference_percentile != prohibited
    assert index.relative_hazard_multiplier != 1.0


@pytest.mark.parametrize("reason", ACTIVE_REASONS)
def test_evidence_status_and_limitations_survive_every_ineligible_path(reason, monkeypatch):
    index = _index_for_reason(reason, monkeypatch)
    assert index.evidence_status == "EXTERNALLY_OS_ASSOCIATED"
    assert index.limitations == pi.PROGNOSTIC_LIMITATIONS
    assert index.disclosure == PROGNOSTIC_INDEX_DISCLOSURE


@pytest.mark.parametrize("reason", ACTIVE_REASONS)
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
        # CONTRACT A: scope is no longer an observation-level check at all, so
        # the last observation-level refusal is now the n = 3 LOO sign rule.
        # The unstable-sign check still precedes it: a SIGN_UNSTABLE bootstrap
        # verdict is a stronger statement than an unestablished LOO sign.
        (
            dict(
                fit_precision=_precision(
                    status=FitPrecisionStatus.SIGN_UNSTABLE.value,
                    decline_sign_stability=0.66,
                    loo_sign_established=False,
                    loo_negative_slope_count=2,
                )
            ),
            "UNSTABLE_DECLINE_SIGN",
        ),
        (
            dict(
                landmark_confirmed=None,
                fit_precision=_precision(
                    status=FitPrecisionStatus.INSUFFICIENT_FOR_UNCERTAINTY.value,
                    n_distinct_days=3,
                    decline_sign_stability=None,
                    percentile_uncertainty_interval=None,
                    multiplier_uncertainty_interval=None,
                    k_day_uncertainty_interval=None,
                    loo_sign_established=False,
                    loo_negative_slope_count=2,
                ),
            ),
            "DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED",
        ),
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
    # CONTRACT A: an unverified landmark scope no longer pre-empts the artifact
    # fault, because it no longer refuses anything. The artifact fault is what
    # the consumer must see.
    assert _eligible(landmark_confirmed=None).ineligible_reason == (
        "REFERENCE_ARTIFACT_MISSING"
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
    """CONTRACT A: the named consequence is an annotation, not a refusal.

    The key is retained so a consumer that pinned the field still parses, but its
    value can no longer say ``OUTSIDE_VALIDATED_LANDMARK_SCOPE``, because that
    reason is retired and nothing emits it. A companion boolean makes the
    non-refusal machine-readable instead of leaving it to prose.
    """
    record = pi.landmark_attestation()
    assert record["consequence_if_not_attested"] == LANDMARK_SCOPE_UNVERIFIED_ANNOTATION
    assert record["consequence_if_not_attested_is_a_refusal"] is False
    assert record["consequence_if_not_attested"] not in RETIRED_REASONS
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
        # CONTRACT A: the reclassification is machine-readable, not just prose.
        "consequence_if_not_attested_is_a_refusal",
        # Added by the audit correction: provenance of the scope claim, and the
        # evidence for it, so an attestation can never read as a verification.
        "landmark_scope_source",
        "landmark_scope_verified",
        "scope_statement",
        "date_inputs_present",
        "date_parse_errors",
        "derived_landmark_interval_days",
        "caller_assertion_contradicted_dates",
    }
    # A caller boolean is an attestation, never a verification.
    assert record["landmark_scope_source"] == "CALLER_ATTESTED"
    assert record["landmark_scope_verified"] is False


@pytest.mark.parametrize("truthy", [1, "true", "yes", [1], 1.0])
def test_only_a_real_boolean_true_attests_the_landmark(truthy):
    record = pi.landmark_attestation(
        landmark_confirmed=truthy, survived_through_landmark_day=200.0
    )
    assert record["attested"] is (truthy is True)


def test_silence_is_never_treated_as_verified_scope_end_to_end():
    """CONTRACT A: silence no longer refuses, but it must never read as verified.

    The previous contract refused the request. That was incoherent while k_day
    and the committed reference CDF were both released, so the refusal was
    withdrawn. What replaces it is an explicit unverified-scope annotation: the
    continuous research-use index is served, and the response says in words that
    cohort membership was not established. Silence must not be laundered into
    verification anywhere on the response.
    """
    attestation = pi.landmark_attestation()
    assert attestation["attested"] is False
    assert attestation["landmark_scope_verified"] is False
    assert attestation["landmark_scope_source"] == "NOT_ESTABLISHED"
    assert attestation["consequence_if_not_attested_is_a_refusal"] is False

    index = _eligible(landmark_confirmed=attestation["attested"])
    assert index.eligible is True
    assert index.ineligible_reason is None
    assert index.landmark_scope_verified is False
    assert index.landmark_scope_annotation == LANDMARK_SCOPE_UNVERIFIED_ANNOTATION
    assert "UNVERIFIED" in index.landmark_scope_annotation
    assert "not as a refusal" in index.landmark_scope_annotation
    # The reclassification does not reactivate anything that was suppressed.
    assert index.relative_prognostic_band is None


# ── Disclosure and limitations ───────────────────────────────────────────────
def test_the_mandated_disclosure_is_emitted_verbatim():
    assert PROGNOSTIC_INDEX_DISCLOSURE == (
        "Externally associated with overall survival in comparator cohorts. "
        "Relative prognostic index only. Not an absolute survival probability, "
        "treatment-benefit estimate, or therapy recommendation. Validated among "
        "week-15 survivors with positive estimable early PSA decline. "
        "A1-RSE precision gate failed: 66.5% versus 80%. "
        "The categorical band is suppressed because its prespecified stability "
        "gate failed."
    )


def test_the_limitations_disclose_the_failed_precision_gate_and_band_instability():
    text = " ".join(pi.PROGNOSTIC_LIMITATIONS)
    assert len(pi.PROGNOSTIC_LIMITATIONS) == 13
    assert "A1-RSE precision gate failed: 66.5% versus 80%" in text
    assert "not an absolute survival probability" in text
    assert "not a therapy recommendation" in text
    # The three B6 concordance figures must all be disclosed, and the one that
    # governs must be named. 0.6662 is the quartile-knot evaluation the
    # prespecification gates on; 0.9456 and 96.7% are the full-grid and
    # population-wide figures, which do not replace it.
    assert "quartile-knot concordance 0.6662 against a required 0.90" in text
    assert "0.9456" in text
    assert "96.7%" in text and "49-51%" in text
    assert "0.25 / 0.75 cut points" in text
    assert "the higher figures do not replace it" in text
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
