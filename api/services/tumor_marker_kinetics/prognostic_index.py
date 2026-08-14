"""Runtime relative prognostic index for the prostate PSA kinetics axis.

Stdlib only, consistent with the rest of this package.

WHAT THIS IS. A RELATIVE prognostic index: a hazard ratio for overall survival
relative to a reference patient at ``z_rank = 0`` (the frozen VENICE reference
median), holding the Cox adjustment covariates (age >= 65, ECOG) constant.

WHAT THIS IS NOT. Not an absolute survival probability. Not a calibrated risk.
Not a treatment-benefit estimate. Not a therapy recommendation. No baseline
hazard is transported, so no absolute risk can be produced by this module and
none is.

THE LOCKED TRANSFORM (order is load-bearing)::

    percentile   = frozen_reference_cdf(k_day)        # bounded, never 0 or 1
    p_clamped    = clamp(percentile, eps, 1 - eps)    # defensive; cannot bind
    z_rank       = normal_ppf(p_clamped)
    beta_low     = beta - 1.959963984540054 * SE
    beta_high    = beta + 1.959963984540054 * SE
    log_hazard   = beta * z_rank
    multiplier   = exp(log_hazard)
    candidates   = [beta_low * z_rank, beta_high * z_rank]
    multiplier_ci = [exp(min(candidates)), exp(max(candidates))]

The CI is ordered AFTER multiplication because ``z_rank`` is signed. For
``z_rank > 0`` both products are negative and ``min`` is ``beta_low * z_rank``;
for ``z_rank < 0`` both are positive and ``min`` is ``beta_high * z_rank``.
Ordering the two beta bounds first and then exponentiating would emit an
inverted interval for one sign of ``z_rank``.

DIRECTION, AND WHY THE REVERSE IS STRUCTURALLY IMPOSSIBLE. ``beta`` is negative.
The frozen CDF is strictly increasing, ``normal_ppf`` is strictly increasing, and
``exp`` is strictly increasing, so ``multiplier(k) = exp(beta * ppf(F(k)))`` is a
strictly DECREASING function of ``k_day``:

    faster PSA elimination -> higher percentile -> higher z_rank
                           -> LOWER log hazard index -> LOWER relative hazard.

``_assert_negative_beta()`` runs at import and raises if the sign is ever
flipped, so a build carrying the reversed mapping cannot start.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from api.services.tumor_marker_kinetics.models import (
    BAND_STABILITY_GATE_OBSERVED,
    BAND_STABILITY_GATE_PASS,
    BAND_STABILITY_GATE_REQUIRED,
    BAND_STATUS_UNSTABLE,
    LANDMARK_SCOPE_ATTESTATION_STATEMENT,
    LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED,
    LANDMARK_SCOPE_SOURCE_DERIVED_FROM_DATES,
    LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED,
    LANDMARK_SCOPE_UNVERIFIED_ANNOTATION,
    LANDMARK_SCOPE_VERIFIED_ANNOTATION,
    THREE_OBSERVATION_DISCLOSURES,
    NORMAL_QUANTILE_97_5,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROGNOSTIC_LANDMARK_DAY,
    PROGNOSTIC_LANDMARK_WEEKS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    RELATIVE_PROGNOSTIC_BAND_LOWER,
    RELATIVE_PROGNOSTIC_BAND_UPPER,
    AxisStatus,
    FitPrecisionReport,
    FitPrecisionStatus,
    FitStatus,
    PrognosticIneligibilityReason,
    RelativePrognosticBand,
    RelativePrognosticIndex,
    exploratory_band_definition,
)
from api.services.tumor_marker_kinetics.reference_cdf import (
    ReferenceCDF,
    ReferenceCDFError,
    load_reference_cdf,
)

# ---------------------------------------------------------------------------
# Scope of this module
# ---------------------------------------------------------------------------
PROSTATE_AXIS_ID = "PROSTATE_PSA_KINETICS"
PROSTATE_MARKER_ID = "PSA"

#: The only rate units the frozen reference distribution is defined on. The
#: legacy CRC landmark rate is ``week^-1`` and is deliberately absent, so it
#: fails closed with ``INCOMPATIBLE_RATE_UNIT`` instead of being rescaled into a
#: distribution it was never part of.
SUPPORTED_RATE_UNITS: Tuple[str, ...] = ("day^-1", "days^-1")

BETA_CI_LOW = PROSTATE_PSA_COX_BETA - NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE
BETA_CI_HIGH = PROSTATE_PSA_COX_BETA + NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE

EVIDENCE_STATUS = AxisStatus.EXTERNALLY_OS_ASSOCIATED.value

#: Emitted with every eligible index. Deliberately includes the failed precision
#: gate and the band-stability result from the joint bootstrap.
PROGNOSTIC_LIMITATIONS: Tuple[str, ...] = (
    "Relative prognostic index only; not an absolute survival probability.",
    "Not a treatment-benefit estimate and not a therapy recommendation.",
    "No absolute-risk calibration exists; no baseline hazard is transported.",
    "Derived from comparator/control arms only, so no treatment-by-kinetics "
    "interaction is estimable and treatment prediction is out of scope.",
    "A1-RSE precision gate failed: 66.5% versus 80% with RSE<0.5.",
    "Defined only among week-15 survivors with a positive estimable early PSA "
    "decline; other patients fail closed with a typed reason.",
    "The prespecified band stability gate FAILED: quartile-knot concordance "
    "0.6662 against a required 0.90 in the B6 joint bootstrap (B=2000). The "
    "same bootstrap gave concordance 0.9456 on the full knot grid and 96.7% "
    "population-wide, but only 49-51% for values sitting exactly on the "
    "0.25 / 0.75 cut points; the prespecified evaluation is the quartile-knot "
    "one, and the higher figures do not replace it. relative_prognostic_band is "
    "therefore null on every code path and no category may be inferred from any "
    "emitted continuous field.",
    "coefficient_conditional_relative_hazard_interval propagates Cox "
    "coefficient uncertainty only. It does not include uncertainty in the "
    "patient's PSA-rate fit, reference CDF or assay measurements, and it is not "
    "a patient-level confidence interval. Its width is proportional to "
    "|z_rank|, so it approaches zero at the reference median.",
    "percentile_uncertainty_interval, k_day_uncertainty_interval and "
    "multiplier_uncertainty_interval propagate resampling of this patient's own "
    "analysis days only, holding the frozen coefficient and reference "
    "distribution fixed. Neither interval emitted by this service is a joint "
    "interval over all three uncertainty components.",
    "In the frozen reference cohort the individual-rate component was the "
    "widest of the three components for 292 of 412 patients with estimable "
    "uncertainty, and the median joint interval was about twice the width of "
    "the coefficient-only interval.",
    "fit_precision_status is an output-quality annotation, not a cohort filter. "
    "The n=446 frozen reference population is unchanged and was not filtered on "
    "fit precision. In that population only 12.6% of patients were RELIABLE.",
    "An unstable resampled decline sign fails closed with reason "
    "UNSTABLE_DECLINE_SIGN. Fewer than four distinct analysis days yields "
    "fit_precision_status INSUFFICIENT_FOR_UNCERTAINTY, in which case the point "
    "index is still served and every uncertainty field is null.",
    "The reference distribution is a single external trial (VENICE); "
    "portability of a within-trial rank transform to other populations is "
    "untested.",
)

_STATUS_TO_REASON: Dict[str, str] = {
    FitStatus.INSUFFICIENT_OBSERVATIONS.value: (
        PrognosticIneligibilityReason.INSUFFICIENT_DISTINCT_OBSERVATIONS.value
    ),
    FitStatus.NONDECLINING.value: (
        PrognosticIneligibilityReason.NONPOSITIVE_DECLINE_RATE.value
    ),
    FitStatus.INVALID_INPUT.value: PrognosticIneligibilityReason.FIT_QC_FAILED.value,
}


class PrognosticDirectionError(RuntimeError):
    """Raised when the deployed coefficient does not carry the validated sign."""


#: Sentinel so the no-argument call reads the *live* module global rather than a
#: definition-time default. This matters: the arithmetic below resolves
#: ``PROSTATE_PSA_COX_BETA`` as a global on every call, so the guard must resolve
#: it the same way or it would validate a value the arithmetic no longer uses.
_UNSET = object()


def _assert_negative_beta(beta: Any = _UNSET) -> None:
    """Refuse to operate with a non-negative coefficient.

    The external VENICE model has ``beta < 0``. A build in which the sign has
    been flipped would invert the clinical direction, so it must not start.

    Called with no argument, this validates the coefficient that the transform
    will actually use at this moment, not the one captured at import.
    """
    if beta is _UNSET:
        beta = PROSTATE_PSA_COX_BETA
    if not (isinstance(beta, float) and math.isfinite(beta) and beta < 0.0):
        raise PrognosticDirectionError(
            f"prostate PSA z_rank coefficient must be finite and negative; got {beta!r}. "
            "Higher k_day must map to a LOWER relative hazard."
        )


_assert_negative_beta()


# ---------------------------------------------------------------------------
# Inverse standard normal CDF (Wichura AS241 / PPND16), stdlib only
# ---------------------------------------------------------------------------
_A = (
    3.3871328727963666080e0,
    1.3314166789178437745e2,
    1.9715909503065514427e3,
    1.3731693765509461125e4,
    4.5921953931549871457e4,
    6.7265770927008700853e4,
    3.3430575583588128105e4,
    2.5090809287301226727e3,
)
_B = (
    1.0,
    4.2313330701600911252e1,
    6.8718700749205790830e2,
    5.3941960214247511077e3,
    2.1213794301586595867e4,
    3.9307895800092710610e4,
    2.8729085735721942674e4,
    5.2264952788528545610e3,
)
_C = (
    1.42343711074968357734e0,
    4.63033784615654529590e0,
    5.76949722146069140550e0,
    3.64784832476320460504e0,
    1.27045825245236838258e0,
    2.41780725177450611770e-1,
    2.27238449892691845833e-2,
    7.74545014278341407640e-4,
)
_D = (
    1.0,
    2.05319162663775882187e0,
    1.67638483018380384940e0,
    6.89767334985100004550e-1,
    1.48103976427480074590e-1,
    1.51986665636164571966e-2,
    5.47593808499534494600e-4,
    1.05075007164441684324e-9,
)
_E = (
    6.65790464350110377720e0,
    5.46378491116411436990e0,
    1.78482653991729133580e0,
    2.96560571828504891230e-1,
    2.65321895265761230930e-2,
    1.24266094738807843860e-3,
    2.71155556874348757815e-5,
    2.01033439929228813265e-7,
)
_F = (
    1.0,
    5.99832206555887937690e-1,
    1.36929880922735805310e-1,
    1.48753612908506148525e-2,
    7.86869131145613259100e-4,
    1.84631831751005468180e-5,
    1.42151175831644588870e-7,
    2.04426310338993978564e-15,
)


def _poly(coefficients: Sequence[float], x: float) -> float:
    total = 0.0
    for coefficient in reversed(coefficients):
        total = total * x + coefficient
    return total


def normal_ppf(p: float) -> float:
    """Inverse standard normal CDF, AS241 double-precision branch.

    Accurate to about 1e-16 relative over the whole open unit interval; a unit
    test pins it against ``scipy.stats.norm.ppf``. ``p`` must lie strictly
    inside (0, 1) -- the caller clamps first, so an infinite ``z_rank`` cannot
    be produced.
    """
    value = float(p)
    if not math.isfinite(value) or value <= 0.0 or value >= 1.0:
        raise ValueError(f"normal_ppf requires 0 < p < 1; got {p!r}")
    q = value - 0.5
    if abs(q) <= 0.425:
        r = 0.180625 - q * q
        return q * _poly(_A, r) / _poly(_B, r)
    r = value if q < 0.0 else 1.0 - value
    r = math.sqrt(-math.log(r))
    if r <= 5.0:
        r -= 1.6
        result = _poly(_C, r) / _poly(_D, r)
    else:
        r -= 5.0
        result = _poly(_E, r) / _poly(_F, r)
    return -result if q < 0.0 else result


# ---------------------------------------------------------------------------
# Band assignment and the multiplier
# ---------------------------------------------------------------------------
def exploratory_relative_prognostic_band(percentile: float) -> str:
    """The FAILED candidate band rule. Exploratory reproduction only.

    Retained so the failed stability gate can be reproduced and so the
    individual-rate resampling can count how often a replicate would have
    landed in a different category. It is deliberately NOT called on any
    released code path: ``compute_relative_prognostic_index`` emits
    ``relative_prognostic_band = None`` unconditionally, and
    ``RelativePrognosticIndex.__post_init__`` refuses to construct an index that
    carries a category at all.

    Boundaries 0.25 and 0.75 fall in the middle category.
    """
    value = float(percentile)
    if value > RELATIVE_PROGNOSTIC_BAND_UPPER:
        return RelativePrognosticBand.LOWER_RELATIVE_HAZARD.value
    if value < RELATIVE_PROGNOSTIC_BAND_LOWER:
        return RelativePrognosticBand.HIGHER_RELATIVE_HAZARD.value
    return RelativePrognosticBand.REFERENCE_RANGE_RELATIVE_HAZARD.value


def coefficient_conditional_interval_from_z(z_rank: float) -> Tuple[float, float]:
    """Coefficient-conditional interval, ordered AFTER multiplication.

    Propagates the frozen coefficient's standard error and nothing else. On the
    log scale its standard deviation is exactly ``|z_rank| * SE``, so it
    collapses toward zero width at the reference median. It is not a
    patient-level confidence interval and must never be labelled as one.
    """
    log_candidates = (BETA_CI_LOW * z_rank, BETA_CI_HIGH * z_rank)
    return (math.exp(min(log_candidates)), math.exp(max(log_candidates)))


def relative_hazard_multiplier_from_percentile(percentile: float) -> float:
    """Strictly decreasing in ``percentile`` because ``beta < 0``."""
    return math.exp(PROSTATE_PSA_COX_BETA * normal_ppf(percentile))


def clamp_percentile(percentile: float, epsilon: float) -> float:
    return min(max(float(percentile), epsilon), 1.0 - epsilon)


# ---------------------------------------------------------------------------
# Landmark scope attestation
# ---------------------------------------------------------------------------
def _parse_iso_date(value: Any) -> Tuple[Optional[date], Optional[str]]:
    """Parse an ISO-8601 calendar date, returning the failure reason if any."""
    if value is None:
        return None, None
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    try:
        return date.fromisoformat(str(value).strip()), None
    except (TypeError, ValueError):
        return None, f"{value!r} is not an ISO-8601 calendar date"


def landmark_attestation(
    *,
    landmark_confirmed: Optional[bool] = None,
    survived_through_landmark_day: Optional[float] = None,
    treatment_start_date: Any = None,
    last_known_alive_or_event_date: Any = None,
) -> Dict[str, Any]:
    """Establish week-15 scope, preferring dates the service can check itself.

    The validated population is week-15 *survivors*: the locked Cox model was
    fitted on ``os_weeks > 15.0``, i.e. survival strictly beyond day 105.

    Two provenances are distinguished and never conflated.

    ``DERIVED_FROM_DATES`` — both a treatment-start date and a last-known-alive
    or event date were supplied and parsed, so the service computed the interval
    itself and ``landmark_scope_verified`` is ``True``. A caller's boolean
    assertion cannot override this computation: if the dates say the landmark
    was not reached, the result is *not attested* even when
    ``landmark_confirmed`` is ``True``, and the contradiction is recorded.

    ``CALLER_ATTESTED`` — no usable dates were supplied, so the service has only
    the caller's assertion. ``landmark_scope_verified`` is ``False``. This is an
    attestation, not a validated scope, and the emitted statement says so.

    Silence, ``False`` and an inconsistent pair are all treated as *not
    attested* — never as eligibility.
    """
    start_date, start_error = _parse_iso_date(treatment_start_date)
    end_date, end_error = _parse_iso_date(last_known_alive_or_event_date)
    date_errors = [e for e in (start_error, end_error) if e]
    derived_interval_days: Optional[int] = None
    if start_date is not None and end_date is not None:
        derived_interval_days = (end_date - start_date).days
        if derived_interval_days < 0:
            date_errors.append(
                "last_known_alive_or_event_date precedes treatment_start_date"
            )
            derived_interval_days = None

    if derived_interval_days is not None:
        derived_attested = bool(derived_interval_days > PROGNOSTIC_LANDMARK_DAY)
        contradiction = (
            landmark_confirmed is True and not derived_attested
        ) or (landmark_confirmed is False and derived_attested)
        why_derived = None
        if not derived_attested:
            why_derived = (
                f"derived interval {derived_interval_days} days is not strictly "
                f"greater than day {PROGNOSTIC_LANDMARK_DAY} "
                f"(week {PROGNOSTIC_LANDMARK_WEEKS})"
            )
        if contradiction:
            why_derived = (
                f"{why_derived + '; ' if why_derived else ''}"
                f"landmark_confirmed={landmark_confirmed!r} contradicts the dates "
                f"supplied; the computed interval governs"
            )
        return {
            "attested": derived_attested,
            "landmark_weeks": PROGNOSTIC_LANDMARK_WEEKS,
            "landmark_day": PROGNOSTIC_LANDMARK_DAY,
            "comparison": "strictly_greater_than",
            "landmark_confirmed_input": landmark_confirmed,
            "survived_through_landmark_day_input": None,
            "landmark_scope_source": LANDMARK_SCOPE_SOURCE_DERIVED_FROM_DATES,
            "landmark_scope_verified": True,
            "derived_landmark_interval_days": derived_interval_days,
            "date_inputs_present": True,
            "date_parse_errors": date_errors or None,
            "caller_assertion_contradicted_dates": bool(contradiction),
            "not_attested_because": why_derived,
            # CONTRACT A: an unverified scope is an annotation, not a refusal.
            # The key is retained for parse stability; its value now names the
            # annotation a consumer will actually receive.
            "consequence_if_not_attested": LANDMARK_SCOPE_UNVERIFIED_ANNOTATION,
            "consequence_if_not_attested_is_a_refusal": False,
            "scope_statement": (
                "Landmark scope computed by this service from the supplied "
                "treatment-start and last-known-alive or event dates."
            ),
        }

    day: Optional[float]
    try:
        day = None if survived_through_landmark_day is None else float(
            survived_through_landmark_day
        )
    except (TypeError, ValueError):
        day = None
        survived_through_landmark_day = None

    if landmark_confirmed is not True:
        attested, why = False, (
            "landmark_confirmed was not explicitly True; silence is never treated "
            "as eligibility"
        )
    elif day is None:
        attested, why = False, (
            "landmark_confirmed was True but survived_through_landmark_day was "
            "missing or non-numeric; the attestation is incomplete"
        )
    elif not math.isfinite(day):
        attested, why = False, "survived_through_landmark_day was not finite"
    elif not day > PROGNOSTIC_LANDMARK_DAY:
        attested, why = False, (
            f"survived_through_landmark_day {day} is not strictly greater than "
            f"day {PROGNOSTIC_LANDMARK_DAY} (week {PROGNOSTIC_LANDMARK_WEEKS})"
        )
    else:
        attested, why = True, None

    return {
        "attested": attested,
        "landmark_weeks": PROGNOSTIC_LANDMARK_WEEKS,
        "landmark_day": PROGNOSTIC_LANDMARK_DAY,
        "comparison": "strictly_greater_than",
        "landmark_confirmed_input": landmark_confirmed,
        "survived_through_landmark_day_input": day,
        "landmark_scope_source": (
            LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED
            if attested
            else LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED
        ),
        "landmark_scope_verified": False,
        "derived_landmark_interval_days": None,
        "date_inputs_present": bool(
            treatment_start_date is not None or last_known_alive_or_event_date is not None
        ),
        "date_parse_errors": date_errors or None,
        "caller_assertion_contradicted_dates": False,
        "not_attested_because": why,
        # CONTRACT A: see the derived-scope branch above.
        "consequence_if_not_attested": LANDMARK_SCOPE_UNVERIFIED_ANNOTATION,
        "consequence_if_not_attested_is_a_refusal": False,
        "scope_statement": LANDMARK_SCOPE_ATTESTATION_STATEMENT,
    }


# ---------------------------------------------------------------------------
# The runtime entry point
# ---------------------------------------------------------------------------
def _landmark_annotation(landmark_scope_verified: Optional[bool]) -> str:
    """The contract-A landmark annotation matching this request's scope state."""
    return (
        LANDMARK_SCOPE_VERIFIED_ANNOTATION
        if landmark_scope_verified is True
        else LANDMARK_SCOPE_UNVERIFIED_ANNOTATION
    )


def _ineligible(
    reason: str,
    *,
    landmark_scope_source: Optional[str] = None,
    landmark_scope_verified: Optional[bool] = None,
) -> RelativePrognosticIndex:
    """Fail closed. Every numeric output is ``None``; nothing is substituted.

    The six individual-precision fields are nulled too. A refused index must not
    ship a spread for a value it refused to emit, and the typed reason already
    carries why it was refused.
    """
    return RelativePrognosticIndex(
        eligible=False,
        ineligible_reason=reason,
        reference_percentile=None,
        z_rank=None,
        prognostic_log_hazard_index=None,
        relative_hazard_multiplier=None,
        coefficient_conditional_relative_hazard_interval=None,
        relative_prognostic_band=None,
        reference_artifact_version=None,
        reference_artifact_sha256=None,
        validated_population_scope=None,
        evidence_status=EVIDENCE_STATUS,
        limitations=PROGNOSTIC_LIMITATIONS,
        fit_precision_status=None,
        k_day_uncertainty_interval=None,
        percentile_uncertainty_interval=None,
        multiplier_uncertainty_interval=None,
        decline_sign_stability=None,
        boundary_crossing_probability=None,
        landmark_scope_source=landmark_scope_source,
        landmark_scope_verified=landmark_scope_verified,
        landmark_scope_annotation=_landmark_annotation(landmark_scope_verified),
        # A refused response never carries the three-observation disclosure. The
        # disclosure describes a RELEASED point estimate; attaching it to a
        # refusal would imply a value was served.
        three_observation_disclosure=None,
    )


def compute_relative_prognostic_index(
    *,
    k_day: Optional[float],
    axis_id: str = PROSTATE_AXIS_ID,
    marker_id: str = PROSTATE_MARKER_ID,
    rate_unit: str = "day^-1",
    fit_status: Optional[str] = None,
    landmark_confirmed: Optional[bool] = None,
    reference: Optional[ReferenceCDF] = None,
    fit_precision: Optional[FitPrecisionReport] = None,
    landmark_scope_source: Optional[str] = None,
    landmark_scope_verified: Optional[bool] = None,
) -> RelativePrognosticIndex:
    """Map one ``k_day`` to the relative prognostic index, or fail closed.

    Precedence of the fail-closed checks is fixed and tested so the emitted
    reason is deterministic when more than one defect is present:

    1. ``MARKER_AXIS_MISMATCH``  - wrong axis or marker
    2. ``INCOMPATIBLE_RATE_UNIT`` - rate not in ``day^-1``
    3. fit status mapping        - ``INSUFFICIENT_DISTINCT_OBSERVATIONS`` /
       ``NONPOSITIVE_DECLINE_RATE`` / ``FIT_QC_FAILED``
    4. ``INVALID_MARKER_VALUE``  - missing or non-finite ``k_day``
    5. ``NONPOSITIVE_DECLINE_RATE`` - ``k_day <= 0``
    6. ``FIT_PRECISION_UNVERIFIABLE`` - the resampling estimator did not
       reproduce the served ``k_day``
    7. ``UNSTABLE_DECLINE_SIGN`` - the resampled sign of the decline is not
       stable at the prespecified level
    8. ``DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED`` - exactly three distinct
       analysis days and the frozen ``LOO_SIGN_ESTABLISHMENT`` rule did not
       establish the decline sign. This slot previously held
       ``OUTSIDE_VALIDATED_LANDMARK_SCOPE``, which contract A reclassified from
       a refusal to an annotation.
    9. reference artifact faults - ``REFERENCE_ARTIFACT_MISSING`` /
       ``REFERENCE_CHECKSUM_MISMATCH`` / ``REFERENCE_VERSION_UNSUPPORTED``
    10. ``INVALID_CDF_OUTPUT``   - percentile not finite and strictly in (0, 1)

    Defects intrinsic to the observation are reported before the scope
    attestation because they are the more specific finding.

    ``fit_precision`` is the individual-rate resampling report. The fail-closed
    response to it is GRADED, because the two failing statuses are not the same
    kind of problem:

    * ``SIGN_UNSTABLE`` is a FULL fail-closed. If the sign of the decline is not
      stable the patient may not be a decliner at all, so the index is undefined
      for them in the same way ``k_day <= 0`` is.
    * ``INSUFFICIENT_FOR_UNCERTAINTY`` is a PARTIAL fail-closed. The point index
      is still served with every uncertainty field null. Patients with exactly
      three distinct analysis days ARE members of the frozen n=446 reference
      population, so refusing them outright would be a post-hoc filter on a
      population that was never filtered that way.

    ``relative_prognostic_band`` is ``None`` on every return path. The band is
    not computed, not passed through and not reconstructible from this function.
    """
    _assert_negative_beta()

    if str(axis_id) != PROSTATE_AXIS_ID or str(marker_id) != PROSTATE_MARKER_ID:
        return _ineligible(PrognosticIneligibilityReason.MARKER_AXIS_MISMATCH.value)

    scope = dict(
        landmark_scope_source=landmark_scope_source,
        landmark_scope_verified=landmark_scope_verified,
    )
    if landmark_scope_source is None:
        scope["landmark_scope_source"] = (
            LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED
            if landmark_confirmed is True
            else LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED
        )
    if landmark_scope_verified is None:
        scope["landmark_scope_verified"] = False

    if str(rate_unit) not in SUPPORTED_RATE_UNITS:
        return _ineligible(
            PrognosticIneligibilityReason.INCOMPATIBLE_RATE_UNIT.value, **scope
        )

    if fit_status is not None:
        status = str(fit_status)
        if status in _STATUS_TO_REASON:
            return _ineligible(_STATUS_TO_REASON[status], **scope)
        if status != FitStatus.FIT_ELIGIBLE.value:
            return _ineligible(
                PrognosticIneligibilityReason.FIT_QC_FAILED.value, **scope
            )

    if k_day is None:
        return _ineligible(
            PrognosticIneligibilityReason.INVALID_MARKER_VALUE.value, **scope
        )
    try:
        rate = float(k_day)
    except (TypeError, ValueError):
        return _ineligible(
            PrognosticIneligibilityReason.INVALID_MARKER_VALUE.value, **scope
        )
    if not math.isfinite(rate):
        return _ineligible(
            PrognosticIneligibilityReason.INVALID_MARKER_VALUE.value, **scope
        )
    if rate <= 0.0:
        return _ineligible(
            PrognosticIneligibilityReason.NONPOSITIVE_DECLINE_RATE.value, **scope
        )

    if fit_precision is not None:
        if fit_precision.point_k_day_reproduced is False:
            return _ineligible(
                PrognosticIneligibilityReason.FIT_PRECISION_UNVERIFIABLE.value, **scope
            )
        if fit_precision.status == FitPrecisionStatus.SIGN_UNSTABLE.value:
            return _ineligible(
                PrognosticIneligibilityReason.UNSTABLE_DECLINE_SIGN.value, **scope
            )
        # Three-observation rule (addendum item 3). The bootstrap cannot decide
        # the sign at three distinct days, so the frozen deterministic
        # leave-one-out rule decides. If it does not establish the sign, fail
        # closed -- the directive is explicit that an unestablished sign is not
        # served with a caveat.
        if fit_precision.loo_sign_established is False:
            return _ineligible(
                PrognosticIneligibilityReason
                .DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED.value,
                **scope,
            )

    # CONTRACT A. The landmark check that used to sit here refused the request
    # and nulled every numeric when week-15 survival was not attested. That
    # refusal was incoherent: the service still released k_day, and
    # reference_percentile is a deterministic function of k_day and the
    # COMMITTED reference CDF artifact, so any consumer could reconstruct the
    # withheld percentile exactly. The check is now an ANNOTATION carried by
    # landmark_scope_source, landmark_scope_verified and
    # landmark_scope_annotation. This is a REVERSAL of prior behaviour and is
    # disclosed as one in the delivery receipt.
    cdf = reference
    if cdf is None:
        try:
            cdf = load_reference_cdf()
        except ReferenceCDFError as error:
            return _ineligible(error.reason, **scope)

    try:
        percentile = cdf.percentile(rate)
    except ReferenceCDFError as error:
        return _ineligible(error.reason, **scope)

    if not (isinstance(percentile, float) and math.isfinite(percentile)):
        return _ineligible(
            PrognosticIneligibilityReason.INVALID_CDF_OUTPUT.value, **scope
        )
    if not (0.0 < percentile < 1.0):
        return _ineligible(
            PrognosticIneligibilityReason.INVALID_CDF_OUTPUT.value, **scope
        )

    p_clamped = clamp_percentile(percentile, cdf.epsilon)
    z_rank = normal_ppf(p_clamped)
    log_hazard_index = PROSTATE_PSA_COX_BETA * z_rank
    multiplier = math.exp(log_hazard_index)
    coefficient_interval = coefficient_conditional_interval_from_z(z_rank)

    precision = fit_precision
    # The three-observation disclosure is attached iff the frozen LOO rule
    # actually fired and passed for this request. Its presence is the signal; a
    # request with four or more distinct days carries None.
    three_obs = (
        THREE_OBSERVATION_DISCLOSURES
        if (precision is not None and precision.loo_sign_established is True)
        else None
    )
    if precision is None:
        precision_status: Optional[str] = (
            FitPrecisionStatus.INSUFFICIENT_FOR_UNCERTAINTY.value
        )
        k_interval = percentile_interval = multiplier_interval = None
        sign_stability = crossing = None
    else:
        precision_status = precision.status
        k_interval = precision.k_day_uncertainty_interval
        percentile_interval = precision.percentile_uncertainty_interval
        multiplier_interval = precision.multiplier_uncertainty_interval
        sign_stability = precision.decline_sign_stability
        crossing = precision.boundary_crossing_probability

    return RelativePrognosticIndex(
        eligible=True,
        ineligible_reason=None,
        reference_percentile=percentile,
        z_rank=z_rank,
        prognostic_log_hazard_index=log_hazard_index,
        relative_hazard_multiplier=multiplier,
        coefficient_conditional_relative_hazard_interval=coefficient_interval,
        relative_prognostic_band=None,
        reference_artifact_version=cdf.artifact_version,
        reference_artifact_sha256=cdf.content_sha256,
        validated_population_scope=cdf.validated_population_scope,
        evidence_status=EVIDENCE_STATUS,
        limitations=PROGNOSTIC_LIMITATIONS,
        fit_precision_status=precision_status,
        k_day_uncertainty_interval=k_interval,
        percentile_uncertainty_interval=percentile_interval,
        multiplier_uncertainty_interval=multiplier_interval,
        decline_sign_stability=sign_stability,
        boundary_crossing_probability=crossing,
        landmark_scope_annotation=_landmark_annotation(
            scope["landmark_scope_verified"]
        ),
        three_observation_disclosure=three_obs,
        **scope,
    )


# ---------------------------------------------------------------------------
# Released payload
# ---------------------------------------------------------------------------
def released_prognostic_payload(
    index: RelativePrognosticIndex,
    *,
    k_day: Optional[float],
    fit_qc: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Exactly the authorized released outputs, in the authorized order.

    ``fit_qc`` is informational. There is deliberately no runtime RSE *gate* on
    the point index: the n=446 reference population was not filtered on fit
    precision, so gating a prospective patient on RSE would map them against a
    distribution built without that filter. Individual fit precision is instead
    released as an explicit annotation (``fit_precision_status`` plus the three
    resampled intervals), with only the two defect statuses acting as gates.

    ``relative_prognostic_band`` is emitted as a literal ``None`` and is
    accompanied on every response by ``band_status``, the observed and required
    gate values and ``band_gate_pass``. The quartile cut points survive only
    inside ``exploratory_band_definition``, which is labelled as not for
    rendering. A consumer therefore cannot obtain a category, and cannot
    reconstruct one from ``reference_percentile`` without contradicting an
    explicit field it was also given.
    """
    interval = index.coefficient_conditional_relative_hazard_interval
    payload: Dict[str, Any] = {
        "k_day": k_day,
        "fit_qc": dict(fit_qc) if fit_qc else None,
        "reference_percentile": index.reference_percentile,
        "z_rank": index.z_rank,
        "prognostic_log_hazard_index": index.prognostic_log_hazard_index,
        "relative_hazard_multiplier": index.relative_hazard_multiplier,
        "coefficient_conditional_relative_hazard_interval": (
            list(interval) if interval is not None else None
        ),
        "relative_prognostic_band": index.relative_prognostic_band,
        "band_status": index.band_status,
        "band_gate_observed": index.band_gate_observed,
        "band_gate_required": index.band_gate_required,
        "band_gate_pass": index.band_gate_pass,
        "exploratory_band_definition": exploratory_band_definition(),
        "fit_precision_status": index.fit_precision_status,
        "k_day_uncertainty_interval": (
            list(index.k_day_uncertainty_interval)
            if index.k_day_uncertainty_interval is not None
            else None
        ),
        "percentile_uncertainty_interval": (
            list(index.percentile_uncertainty_interval)
            if index.percentile_uncertainty_interval is not None
            else None
        ),
        "multiplier_uncertainty_interval": (
            list(index.multiplier_uncertainty_interval)
            if index.multiplier_uncertainty_interval is not None
            else None
        ),
        "decline_sign_stability": index.decline_sign_stability,
        "boundary_crossing_probability": index.boundary_crossing_probability,
        "landmark_scope_source": index.landmark_scope_source,
        "landmark_scope_verified": index.landmark_scope_verified,
        "reference_artifact_version": index.reference_artifact_version,
        "reference_artifact_sha256": index.reference_artifact_sha256,
        "validated_population_scope": index.validated_population_scope,
        "evidence_status": index.evidence_status,
        "limitations": list(index.limitations),
    }
    if payload["relative_prognostic_band"] is not None:
        raise RuntimeError(
            "released prognostic payload carried a categorical band; the "
            "prespecified stability gate failed and the category is suppressed"
        )
    if payload["band_status"] != BAND_STATUS_UNSTABLE or payload["band_gate_pass"]:
        raise RuntimeError(
            "released prognostic payload declared a passing band gate; the "
            f"observed value is {BAND_STABILITY_GATE_OBSERVED} against a "
            f"required {BAND_STABILITY_GATE_REQUIRED}"
        )
    extra = set(payload) - set(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS)
    missing = set(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) - set(payload)
    if extra or missing:
        raise RuntimeError(
            f"released prognostic payload drifted from the authorized set; "
            f"extra={sorted(extra)} missing={sorted(missing)}"
        )
    return payload


# ---------------------------------------------------------------------------
# Direction certificate (used by the negative direction test)
# ---------------------------------------------------------------------------
def direction_certificate(
    reference: Optional[ReferenceCDF] = None, n_grid: int = 2001
) -> Dict[str, Any]:
    """Prove the mapping is strictly monotone in the validated direction.

    Returns observed anchors plus counts of any violation. A non-empty violation
    count is a hard failure: it would mean a build could emit the reversed
    clinical direction.
    """
    cdf = reference if reference is not None else load_reference_cdf()
    lo, hi = cdf.percentile_bounds
    step = (hi - lo) / (n_grid - 1)
    grid = [lo + step * i for i in range(n_grid)]

    multipliers = [relative_hazard_multiplier_from_percentile(p) for p in grid]
    z_values = [normal_ppf(p) for p in grid]

    percentile_violations = sum(
        1 for i in range(len(grid) - 1) if not multipliers[i] > multipliers[i + 1]
    )
    z_violations = sum(1 for i in range(len(grid) - 1) if not z_values[i] < z_values[i + 1])

    rate_grid = [
        cdf.knots[0] + (cdf.knots[-1] - cdf.knots[0]) * i / (n_grid - 1) for i in range(n_grid)
    ]
    rate_multipliers = [
        math.exp(PROSTATE_PSA_COX_BETA * normal_ppf(cdf.percentile(k))) for k in rate_grid
    ]
    rate_violations = sum(
        1
        for i in range(len(rate_grid) - 1)
        if not rate_multipliers[i] >= rate_multipliers[i + 1]
    )

    return {
        "beta": PROSTATE_PSA_COX_BETA,
        "beta_is_negative": PROSTATE_PSA_COX_BETA < 0.0,
        "n_grid": n_grid,
        "percentile_monotone_decreasing_violations": percentile_violations,
        "z_rank_monotone_increasing_violations": z_violations,
        "k_day_monotone_nonincreasing_violations": rate_violations,
        "slowest_elimination": {
            "k_day": cdf.knots[0],
            "percentile": lo,
            "z_rank": z_values[0],
            "relative_hazard_multiplier": multipliers[0],
        },
        "fastest_elimination": {
            "k_day": cdf.knots[-1],
            "percentile": hi,
            "z_rank": z_values[-1],
            "relative_hazard_multiplier": multipliers[-1],
        },
        "reverse_mapping_possible": bool(
            percentile_violations or z_violations or rate_violations
        ),
        "statement": (
            "Higher k_day (faster PSA elimination) maps to a higher reference "
            "percentile, a higher z_rank, a lower prognostic log hazard index "
            "and a lower relative hazard multiplier. The reverse mapping is "
            "structurally impossible while beta < 0."
        ),
        "disclosure": PROGNOSTIC_INDEX_DISCLOSURE,
    }
