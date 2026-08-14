"""Typed primitives for the universal tumor-marker kinetics engine.

Design constraints (deliberate, do not relax without a governance decision):

* **Standard library only.** This package must import cleanly in any deployment
  of the backend regardless of whether numpy / pandas / scipy are present. The
  numerical results are proven equivalent to the validated numpy/pandas
  evidence-side implementation by
  ``tests/unit/test_tumor_marker_kinetics_equivalence.py``.
* **Fail-closed by construction.** ``CALIBRATED_AXIS_STATUSES`` is deliberately
  empty. No axis in this release is separately calibrated, so every axis is
  forced through the null-score path by the serializer.
* **No patient identifiers leave this package.** ``IDENTIFIER_KEYS`` is the
  denylist enforced by the serializer over every emitted mapping.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Tuple

# refusal_schema is stdlib-only and imports nothing from this package, so this
# direction is safe. The boundary statement is defined there, next to the
# machinery that enforces it, rather than duplicated here.
from api.services.tumor_marker_kinetics.refusal_schema import (
    REFUSAL_BOUNDARY_STATEMENT,
)

# ---------------------------------------------------------------------------
# Model identity
# ---------------------------------------------------------------------------
MODEL_FAMILY = "FIRST_ORDER_LOG_LINEAR_OLS"
MODEL_EQUATION = "log(marker_t) = intercept - k_day * t_day"
LOG_BASE = "natural"
PLATEAU = "fixed_at_zero"
K_DAY_UNIT = "day^-1"
LEGACY_CRC_RATE_UNIT = "week^-1"
MIN_DISTINCT_EARLY_OBSERVATIONS = 3

#: Contract version for the additive tumor-marker-kinetics block. The enclosing
#: Therapy-Fit bundle ``contract_version`` is intentionally NOT bumped so that
#: existing consumers pinned to ``v2.0`` keep validating.
TUMOR_MARKER_KINETICS_CONTRACT_VERSION = "v4.0"

RUO_DISCLAIMER = (
    "Research use only. Not validated for clinical decision-making. "
    "No calibrated score or probability is emitted by this axis."
)


# ---------------------------------------------------------------------------
# Axis maturity states
# ---------------------------------------------------------------------------
class AxisStatus(str, Enum):
    """Evidence-safe axis maturity states registered in this release."""

    MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED = (
        "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED"
    )
    EXTERNALLY_OS_ASSOCIATED = "EXTERNALLY_OS_ASSOCIATED"
    NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER = (
        "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER"
    )


#: Statuses that would permit a numeric score/probability to be serialized.
#: DELIBERATELY EMPTY. Adding a member here requires a separate calibration
#: receipt clearing a pre-registered gate; ``test_tumor_marker_kinetics_contract``
#: asserts this set stays empty.
CALIBRATED_AXIS_STATUSES: frozenset = frozenset()

#: Statuses that would permit an **absolute** risk / survival probability to be
#: serialized. DELIBERATELY EMPTY. ``EXTERNALLY_OS_ASSOCIATED`` is deliberately
#: NOT a member: an externally replicated prognostic association is not
#: absolute-risk calibration. Populating this set requires a frozen
#: transportability receipt (a fully frozen discovery-trial model, baseline
#: cumulative hazard included, evaluated in an external cohort without
#: refitting) clearing a pre-registered calibration gate, plus separate
#: authorization.
ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES: frozenset = frozenset()

#: Statuses that would permit a treatment-benefit / treatment-recommendation
#: field to be serialized. DELIBERATELY EMPTY. Establishing treatment prediction
#: requires randomized experimental-arm individual patient data and a
#: pre-specified treatment x kinetics interaction. Every released cohort behind
#: the registered axes is a comparator/control arm, so a comparator-only
#: prognostic association can never license a member here.
TREATMENT_PREDICTIVE_AXIS_STATUSES: frozenset = frozenset()

#: Statuses permitted to emit a **relative** prognostic index: an externally
#: OS-associated log-hazard index and relative hazard multiplier expressed
#: against a reference patient at ``z_rank = 0``. This is a strictly weaker
#: capability than either set above and authorizes no probability, no absolute
#: risk, no Therapy-Fit score and no recommendation.
PROGNOSTIC_INDEX_AXIS_STATUSES: frozenset = frozenset(
    {AxisStatus.EXTERNALLY_OS_ASSOCIATED.value}
)

#: Any of these keys is forced to ``None`` whenever the axis status is not in
#: ``CALIBRATED_AXIS_STATUSES``.
FAIL_CLOSED_KEYS: Tuple[str, ...] = (
    "score",
    "therapy_fit_score",
    "probability",
    "calibrated_probability",
    "calibrated_survival_probability",
    "calibrated_response_probability",
    "risk_score",
    "treatment_recommendation",
    "treatment_priority",
    "predicted_treatment_benefit",
)

#: Keys that must never appear in any serialized payload or log line.
IDENTIFIER_KEYS: frozenset = frozenset(
    {
        "patient_id",
        "patientid",
        "subject_id",
        "subjid",
        "usubjid",
        "rusubjid",
        "subjectid",
        "mrn",
        "name",
        "dob",
        "date_of_birth",
        "dateofbirth",
    }
)


# ---------------------------------------------------------------------------
# Fitting states
# ---------------------------------------------------------------------------
class FitStatus(str, Enum):
    FIT_ELIGIBLE = "FIT_ELIGIBLE"
    NONDECLINING = "NONDECLINING"
    INSUFFICIENT_OBSERVATIONS = "INSUFFICIENT_OBSERVATIONS"
    INVALID_INPUT = "INVALID_INPUT"


class TimeKind(str, Enum):
    DAY = "day"
    WEEK = "week"


# ---------------------------------------------------------------------------
# Data carriers
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MarkerObservation:
    """One normalized, de-identified marker measurement.

    ``patient_key`` is a caller-scoped opaque grouping token. It is used only to
    group rows within a single request and is never serialized.
    """

    elapsed_day: float
    marker_value: float
    canonical_unit: str
    marker_id: str
    patient_key: Optional[str] = None


@dataclass(frozen=True)
class RejectionCounts:
    missing_patient: int = 0
    analyte_mismatch: int = 0
    missing_unit: int = 0
    unsupported_unit: int = 0
    invalid_value: int = 0
    at_or_below_floor: int = 0
    invalid_time: int = 0

    def to_dict(self) -> Dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class NormalizedSeries:
    """Normalization output: accepted observations plus an aggregate QC receipt."""

    observations: Tuple[MarkerObservation, ...]
    marker_id: str
    canonical_unit: str
    time_kind: str
    n_rows_input: int
    n_rows_normalized_before_duplicate_collapse: int
    n_duplicate_rows_collapsed: int
    n_patients_normalized: int
    rejections: RejectionCounts = field(default_factory=RejectionCounts)

    def qc_receipt(self) -> Dict[str, Any]:
        return {
            "marker_id": self.marker_id,
            "canonical_unit": self.canonical_unit,
            "time_kind": self.time_kind,
            "n_rows_input": self.n_rows_input,
            "n_rows_normalized_before_duplicate_collapse": (
                self.n_rows_normalized_before_duplicate_collapse
            ),
            "n_rows_normalized": len(self.observations),
            "n_duplicate_rows_collapsed": self.n_duplicate_rows_collapsed,
            "n_patients_normalized": self.n_patients_normalized,
            "rejections": self.rejections.to_dict(),
            "patient_identifiers_persisted_in_receipt": False,
        }


@dataclass(frozen=True)
class DecayFit:
    """Result of one first-order log-linear OLS fit."""

    model_family: str
    model_equation: str
    log_base: str
    plateau: str
    status: str
    eligible_primary_population: bool
    status_reason: str
    intercept_log_marker: Optional[float]
    k_day: Optional[float]
    k_day_unit: str
    slope_log_marker_per_day: Optional[float]
    early_window_start_day: float
    early_window_end_day: float
    n_rows_input: int
    n_observations: int
    n_distinct_times: int
    n_duplicate_rows_collapsed: int
    n_rejected_nonfinite_time: int
    n_rejected_nonfinite_value: int
    n_rejected_at_or_below_floor: int
    n_rejected_outside_window: int
    positive_floor: float
    r_squared: Optional[float]
    residual_standard_error_log_scale: Optional[float]
    k_standard_error_day: Optional[float]
    k_relative_standard_error: Optional[float]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvidenceReceiptRef:
    """Pointer to the frozen evidence artifact that justifies an axis status."""

    receipt_id: str
    sha256: str
    repository: str
    path: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AxisContract:
    """A registered Therapy-Fit tumor-marker-kinetics axis."""

    axis_id: str
    label: str
    tumor: str
    marker_id: Optional[str]
    status: AxisStatus
    reason: str
    released_outputs: Tuple[str, ...]
    definition_needed: str
    data_needed: str
    evidence_receipts: Tuple[EvidenceReceiptRef, ...] = ()
    label_qualifiers: Tuple[str, ...] = ()
    status_derivation: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_calibrated(self) -> bool:
        return self.status in CALIBRATED_AXIS_STATUSES

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "axis_id": self.axis_id,
            "status": self.status.value,
            "label": self.label,
            "tumor": self.tumor,
            "biomarker": self.marker_id,
            "score": None,
            "reason": self.reason,
            "released_outputs": list(self.released_outputs),
            "definition_needed": self.definition_needed,
            "data_needed": self.data_needed,
            "evidence_receipts": [r.to_dict() for r in self.evidence_receipts],
            "ruo": True,
            "ruo_scope": RUO_DISCLAIMER,
            "contract_version": TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
        }
        if self.label_qualifiers:
            payload["label_qualifiers"] = list(self.label_qualifiers)
        if self.status_derivation:
            payload["status_derivation"] = self.status_derivation
        for key, value in self.extra.items():
            payload[key] = value
        return payload


# ---------------------------------------------------------------------------
# Relative prognostic index (prostate PSA kinetics)
#
# Locked external Cox coefficient for the within-trial inverse-normal midrank of
# k_day, copied verbatim from the frozen evidence receipt
# ``clinical_validation/kelim/kelim_multicohort_rank_cox.json`` in
# ``fjkiani/Brenus`` at JSON path ``.external_only.terms.z_rank`` (identical to
# ``.trial_specific.VENICE.terms.z_rank``; VENICE is the independent external
# cohort and TAX327 is discovery).
#
# DIRECTION, stated once and enforced by tests: beta is NEGATIVE. A higher
# k_day means faster PSA elimination, which maps to a higher reference
# percentile, a higher z_rank, a LOWER log hazard index and therefore a LOWER
# relative hazard multiplier. The reverse mapping is a scientific error and
# ``tests/unit/test_prognostic_direction_negative.py`` proves it cannot be
# produced by this module.
# ---------------------------------------------------------------------------
PROSTATE_PSA_COX_BETA = -0.17278419421744848
PROSTATE_PSA_COX_SE = 0.05678256010479415

#: Two-sided 97.5th percentile of the standard normal, pinned to the exact value
#: used by the frozen evidence receipt so the emitted CI reproduces it bitwise.
NORMAL_QUANTILE_97_5 = 1.959963984540054

#: The mandated verbatim disclosure. Emitted with the contract, with every
#: prostate axis payload and with every relative prognostic index object.
PROGNOSTIC_INDEX_DISCLOSURE = (
    "Externally associated with overall survival in comparator cohorts. "
    "Relative prognostic index only. Not an absolute survival probability, "
    "treatment-benefit estimate, or therapy recommendation. Validated among "
    "week-15 survivors with positive estimable early PSA decline. "
    "A1-RSE precision gate failed: 66.5% versus 80%. "
    "The categorical band is suppressed because its prespecified stability gate "
    "failed."
)

#: The validated landmark. VENICE eligibility for the locked Cox model was
#: ``os_weeks > 15.0`` — survival strictly beyond day 105 — matching
#: ``clinical_validation/pipeline/kelim_os_cox_validation.py::prepare_landmark``.
#: The comparison is strict ``>``; day 105 exactly is outside scope.
PROGNOSTIC_LANDMARK_WEEKS = 15.0
PROGNOSTIC_LANDMARK_DAY = 105.0

#: The locked early-window and floor of the V1 rate recipe that the frozen
#: reference distribution was built from. Supplied as defaults for the
#: individual-rate resampling so a precision estimate is computed against the
#: same window the reference percentile is defined on.
PROGNOSTIC_EARLY_WINDOW_START_DAY = 0.0
PROGNOSTIC_EARLY_WINDOW_END_DAY = 105.0
PROGNOSTIC_POSITIVE_FLOOR = 0.01

#: Cut points of the quartile mapping. RETAINED FOR EXPLORATORY USE ONLY. The
#: prespecified stability gate for the categorical band FAILED, so no category
#: is rendered from these cuts at runtime; see ``BAND_STABILITY_GATE_*`` below.
RELATIVE_PROGNOSTIC_BAND_UPPER = 0.75
RELATIVE_PROGNOSTIC_BAND_LOWER = 0.25
RELATIVE_PROGNOSTIC_BAND_SEMANTICS = (
    "Exploratory definition only. The prespecified band stability gate failed, "
    "so no categorical band is emitted and none may be reconstructed from "
    "reference_percentile. Retained for audit reproduction of the failed gate."
)

# ---------------------------------------------------------------------------
# Band stability gate (FAILED) and the suppression it forces
#
# The joint bootstrap (B=2000) that evaluated the categorical band measured
# concordance of 0.6662 against a prespecified requirement of 0.90. A failed
# prespecified gate must change runtime behaviour, not merely add a footnote, so
# ``relative_prognostic_band`` is emitted as ``None`` on every code path and the
# observed gate values travel with the payload. The quartile mapping survives
# only as ``exploratory_band_definition``, which is a description of the failed
# candidate rule and not an instruction to render it.
#
# No replacement cut point, exclusion zone or stable-zone rule is defined here.
# Adopting one after seeing the bootstrap result would be the same defect the
# failed gate exposed.
# ---------------------------------------------------------------------------
BAND_STABILITY_GATE_OBSERVED = 0.6662
BAND_STABILITY_GATE_REQUIRED = 0.90
BAND_STABILITY_GATE_PASS = bool(
    BAND_STABILITY_GATE_OBSERVED >= BAND_STABILITY_GATE_REQUIRED
)
BAND_STATUS_UNSTABLE = "UNSTABLE_NOT_FOR_RENDERING"
EXPLORATORY_BAND_DEFINITION_STATUS = "EXPLORATORY_ONLY_NOT_FOR_RENDERING"
BAND_SUPPRESSION_STATEMENT = (
    "The categorical band is suppressed because its prespecified stability gate "
    "failed. No category is emitted, and a category must not be inferred from "
    "reference_percentile, z_rank, prognostic_log_hazard_index or "
    "relative_hazard_multiplier."
)


def exploratory_band_definition() -> Dict[str, Any]:
    """The failed candidate band rule, returned as a fresh mapping.

    Emitted so the failed gate can be reproduced and audited. It is explicitly
    not a rendering instruction: the status field says so, and the runtime never
    evaluates it into a released category.
    """
    return {
        "status": EXPLORATORY_BAND_DEFINITION_STATUS,
        "lower_percentile_cut": RELATIVE_PROGNOSTIC_BAND_LOWER,
        "upper_percentile_cut": RELATIVE_PROGNOSTIC_BAND_UPPER,
        "mapping": {
            "percentile_above_upper_cut": (
                RelativePrognosticBand.LOWER_RELATIVE_HAZARD.value
            ),
            "percentile_between_cuts_inclusive": (
                RelativePrognosticBand.REFERENCE_RANGE_RELATIVE_HAZARD.value
            ),
            "percentile_below_lower_cut": (
                RelativePrognosticBand.HIGHER_RELATIVE_HAZARD.value
            ),
        },
        "gate": {
            "observed_concordance": BAND_STABILITY_GATE_OBSERVED,
            "required_concordance": BAND_STABILITY_GATE_REQUIRED,
            "passed": BAND_STABILITY_GATE_PASS,
            "estimator": "joint bootstrap of the reference cohort, B=2000",
        },
        "retained_for": "audit reproduction of the failed gate",
        "must_not_be_used_for": (
            "rendering a category, or inferring a category from any emitted "
            "continuous field"
        ),
    }


# ---------------------------------------------------------------------------
# Interval naming and scope
#
# The interval this service emits propagates the frozen Cox coefficient's
# standard error and nothing else. Its standard deviation on the log scale is
# exactly ``|z_rank| * SE``, which is zero at the reference median: the shipped
# interval was therefore narrowest exactly where the index carries the least
# information. Calling it a patient-level confidence interval was wrong, so the
# field is named for what it actually conditions on.
# ---------------------------------------------------------------------------
COEFFICIENT_INTERVAL_STATEMENT = (
    "This interval propagates Cox coefficient uncertainty only. It does not "
    "include uncertainty in the patient's PSA-rate fit, reference CDF or assay "
    "measurements."
)

# ---------------------------------------------------------------------------
# Individual-rate fit precision (component C of the uncertainty decomposition)
#
# Every value below is fixed by the audit-correction prespecification, which was
# hashed before any of these numbers were computed. The thresholds are inherited
# rather than invented: 0.10 is the complement of the already-prespecified 0.90
# band concordance requirement applied per patient, 0.20 follows from the fixed
# 0.25 / 0.50 / 0.25 geometry of the exploratory cuts, 0.95 is the complement of
# the two-sided 0.05 error rate already used for the coefficient interval, and 4
# distinct days is the point at which a leave-one-day-out refit of a two-
# parameter model still has a residual degree of freedom.
# ---------------------------------------------------------------------------
FIT_PRECISION_BOOTSTRAP_B = 1000
FIT_PRECISION_BOOTSTRAP_SEED = 20260813
FIT_PRECISION_MIN_DISTINCT_DAYS = 4
FIT_PRECISION_MIN_DISTINCT_DAYS_PER_REPLICATE = 2
FIT_PRECISION_MIN_FINITE_REPLICATE_FRACTION = 0.80
FIT_PRECISION_MIN_DECLINE_SIGN_STABILITY = 0.95
FIT_PRECISION_MAX_PERCENTILE_INTERVAL_WIDTH = 0.20
FIT_PRECISION_MAX_BOUNDARY_CROSSING_PROBABILITY = 0.10
FIT_PRECISION_INTERVAL_LOWER_PERCENT = 2.5
FIT_PRECISION_INTERVAL_UPPER_PERCENT = 97.5
FIT_PRECISION_POINT_REPRODUCTION_RELATIVE_TOLERANCE = 1e-12

FIT_PRECISION_SEMANTICS = (
    "fit_precision_status annotates the quality of this patient's rate estimate. "
    "It is an output-quality annotation, not a cohort filter: the frozen "
    "reference population was not filtered on precision and is unchanged. The "
    "uncertainty intervals propagate resampling of this patient's own analysis "
    "days only, holding the frozen coefficient and reference distribution fixed. "
    "They are not a joint interval and not a band activation gate."
)


#: Receipt fields that are reference-CDF-derived or exploratory-band-derived and
#: are therefore withheld from the fit-precision receipt whenever the relative
#: prognostic index itself was refused. ``status_reason`` is on the list because
#: its free text embeds the percentile interval width and the crossing
#: probability as formatted numbers.
FIT_PRECISION_RECEIPT_REDACTED_ON_INELIGIBLE = (
    "percentile_uncertainty_interval",
    "z_rank_uncertainty_interval",
    "multiplier_uncertainty_interval",
    "percentile_interval_width",
    "boundary_crossing_probability",
    "boundary_crossing_probability_unconditional",
    "status_reason",
)

FIT_PRECISION_RECEIPT_SCOPE_STATEMENT = (
    "This receipt is the individual-rate resampling audit trail for one series. "
    "When the relative prognostic index is refused, every reference-CDF-derived "
    "and exploratory-band-derived field listed in redacted_fields is withheld, "
    "so a refused response carries no percentile, z_rank, relative hazard "
    "multiplier or band-crossing number anywhere in its body. Rate-space fields "
    "are retained because k_day and its standard error are released on every "
    "path. This is a release boundary, not an information-theoretic one: a "
    "consumer holding the frozen reference CDF artifact can map any released "
    "rate to a percentile itself, and the service does not claim otherwise."
)


class FitPrecisionStatus(str, Enum):
    """Typed precision annotation for one patient's rate estimate."""

    RELIABLE = "RELIABLE"
    IMPRECISE = "IMPRECISE"
    SIGN_UNSTABLE = "SIGN_UNSTABLE"
    INSUFFICIENT_FOR_UNCERTAINTY = "INSUFFICIENT_FOR_UNCERTAINTY"


#: Landmark scope provenance. A caller's assertion is an attestation, never a
#: verification, and the two are named differently so a downstream consumer
#: cannot read one as the other.
LANDMARK_SCOPE_SOURCE_DERIVED_FROM_DATES = "DERIVED_FROM_DATES"
LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED = "CALLER_ATTESTED"
LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED = "NOT_ESTABLISHED"
LANDMARK_SCOPE_ATTESTATION_STATEMENT = (
    "Caller-attested landmark scope is unverified. The service received an "
    "assertion, not treatment-start and last-known-alive or event dates, so it "
    "could not check the landmark itself. Unverified scope must not be described "
    "as validated scope."
)

#: ---------------------------------------------------------------------------
#: Release contract (prespecification v2 addendum, item 2).
#: ---------------------------------------------------------------------------
#: The service released ``k_day`` while redacting ``reference_percentile``. The
#: percentile is a deterministic function of ``k_day`` and the COMMITTED,
#: content-addressed reference CDF artifact, so that redaction withheld nothing
#: and misrepresented the guarantee. Contract A retires the pretence.
RELEASE_CONTRACT_DECISION = "CONTRACT_A_RUO_SCIENTIFIC_WITHHOLDING"
RELEASE_CONTRACT_REJECTED_ALTERNATIVE = "CONTRACT_B_STRICT_INDEX_WITHHOLDING"

#: Landmark scope is an ANNOTATION under contract A, not a refusal trigger. This
#: reverses the previous behaviour, in which a missing landmark attestation
#: produced ``OUTSIDE_VALIDATED_LANDMARK_SCOPE`` and nulled every numeric.
LANDMARK_SCOPE_UNVERIFIED_ANNOTATION = (
    "Landmark scope for this request is UNVERIFIED and is reported as an "
    "annotation, not as a refusal. The overall-survival association was "
    "estimated only in the week-15 landmark cohort (n = 446 patients, 296 "
    "events); membership of this request in that cohort has not been "
    "established. The continuous research-use index is still released because "
    "it is a deterministic function of the released rate and the committed "
    "reference artifact, so withholding it would withhold nothing. Absolute "
    "survival probability and treatment benefit remain unavailable on every "
    "path."
)
LANDMARK_SCOPE_VERIFIED_ANNOTATION = (
    "Landmark scope was derived and verified by this service from the supplied "
    "treatment-start and last-known-alive or event dates. This request falls "
    "inside the week-15 landmark window in which the overall-survival "
    "association was estimated (n = 446 patients, 296 events)."
)
LANDMARK_SCOPE_RECLASSIFICATION_IS_A_REVERSAL = True

#: ---------------------------------------------------------------------------
#: Three-observation rule (prespecification v2 addendum, item 3).
#: ---------------------------------------------------------------------------
#: At exactly three distinct analysis days the day-level bootstrap cannot decide
#: the sign of the decline: v1 sets ``min_distinct_days_for_uncertainty = 4``, so
#: ``decline_sign_stability`` is undefined there. A deterministic
#: leave-one-out rule decides instead, and it was frozen BEFORE evaluation on
#: VENICE so it cannot be accused of being fitted to the cohort.
THREE_OBSERVATION_TRIGGER_DISTINCT_DAYS = 3
LOO_SIGN_ESTABLISHMENT_RULE_NAME = "LOO_SIGN_ESTABLISHMENT"
LOO_SIGN_ESTABLISHMENT_DEFINITION = (
    "Median-collapse per analysis day, take the natural log of the floored "
    "value, and form all three leave-one-out two-point ordinary-least-squares "
    "slopes. The decline sign is INDEPENDENTLY ESTABLISHED if and only if every "
    "leave-one-out slope is strictly negative in log space, equivalently every "
    "leave-one-out k is strictly positive. Otherwise the request fails closed."
)

#: The four disclosures that MUST accompany a released three-day point estimate.
#: Frozen text; emitted verbatim and asserted for equality by the test suite.
THREE_OBSERVATION_DISCLOSURES: Tuple[str, ...] = (
    "Uncertainty is unavailable for this estimate. Three distinct analysis days "
    "are too few for the prespecified resampling estimator, which requires four.",
    "No categorical band is emitted. The band stability gate failed cohort-wide "
    "and a category must not be inferred from any released number.",
    "No patient-level interval is emitted. The rate, percentile and multiplier "
    "uncertainty intervals are all null for this request.",
    "This estimate is not suitable for individual decision-making. It is a "
    "research-use continuous index only.",
)
THREE_OBSERVATION_STATUS_IS_NOT_RELIABLE = (
    "A released three-day point estimate carries fit_precision_status "
    "INSUFFICIENT_FOR_UNCERTAINTY and must never be presented as a "
    "precision-qualified value."
)

#: Names and phrasings that must never be used for the band field or anywhere in
#: a prognostic payload or contract. Enforced by a serializer-level text scan.
FORBIDDEN_PROGNOSTIC_LABELS: Tuple[str, ...] = (
    "triage_band",
    "triage band",
    "clinical triage",
    "clinical risk",
    "low risk",
    "high risk",
    "favorable prognosis",
    "treatment priority",
    "treatment guidance",
    "calibrated risk",
)


class RelativePrognosticBand(str, Enum):
    """Descriptive display band on the frozen reference percentile."""

    LOWER_RELATIVE_HAZARD = "LOWER_RELATIVE_HAZARD"
    REFERENCE_RANGE_RELATIVE_HAZARD = "REFERENCE_RANGE_RELATIVE_HAZARD"
    HIGHER_RELATIVE_HAZARD = "HIGHER_RELATIVE_HAZARD"


class PrognosticIneligibilityReason(str, Enum):
    """Typed fail-closed reasons. The index is ``None`` whenever one is set.

    No reason is ever accompanied by a substituted percentile. Zero, the
    reference median, a cohort mean and a default percentile are all prohibited
    substitutions and no code path produces them.
    """

    INSUFFICIENT_DISTINCT_OBSERVATIONS = "INSUFFICIENT_DISTINCT_OBSERVATIONS"
    INVALID_MARKER_VALUE = "INVALID_MARKER_VALUE"
    NONPOSITIVE_DECLINE_RATE = "NONPOSITIVE_DECLINE_RATE"
    #: The resampled sign of the decline is not stable, so the patient may not be
    #: a decliner at all and the index is undefined for them. Same category of
    #: defect as ``NONPOSITIVE_DECLINE_RATE``, detected by resampling instead of
    #: by the point estimate.
    UNSTABLE_DECLINE_SIGN = "UNSTABLE_DECLINE_SIGN"
    #: Exactly three distinct analysis days, and the deterministic
    #: ``LOO_SIGN_ESTABLISHMENT`` rule did not establish the decline sign
    #: independently of the point fit. The bootstrap cannot arbitrate at n = 3,
    #: so the prespecified fallback is to fail closed.
    DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED = (
        "DECLINE_SIGN_NOT_INDEPENDENTLY_ESTABLISHED"
    )
    #: The uncertainty estimator did not reproduce the served ``k_day``, so the
    #: service cannot state whose spread it would be reporting.
    FIT_PRECISION_UNVERIFIABLE = "FIT_PRECISION_UNVERIFIABLE"
    FIT_QC_FAILED = "FIT_QC_FAILED"
    #: RETAINED IN THE VOCABULARY BUT RECLASSIFIED and no longer emitted by
    #: ``compute_relative_prognostic_index``. Under contract A an unverified
    #: landmark scope is an annotation, not a refusal. The member is kept so a
    #: consumer that pinned the string still parses, and so the reversal is
    #: visible in the vocabulary rather than silently re-baselined.
    OUTSIDE_VALIDATED_LANDMARK_SCOPE = "OUTSIDE_VALIDATED_LANDMARK_SCOPE"
    INCOMPATIBLE_RATE_UNIT = "INCOMPATIBLE_RATE_UNIT"
    MARKER_AXIS_MISMATCH = "MARKER_AXIS_MISMATCH"
    REFERENCE_ARTIFACT_MISSING = "REFERENCE_ARTIFACT_MISSING"
    REFERENCE_CHECKSUM_MISMATCH = "REFERENCE_CHECKSUM_MISMATCH"
    REFERENCE_VERSION_UNSUPPORTED = "REFERENCE_VERSION_UNSUPPORTED"
    INVALID_CDF_OUTPUT = "INVALID_CDF_OUTPUT"


#: Reasons retained in the vocabulary for parse stability but no longer emitted
#: on any code path. Contract A reclassified the week-15 landmark from a numeric
#: refusal into a scope annotation; retiring the member instead of deleting it
#: keeps the reversal auditable in the vocabulary itself rather than silently
#: re-baselining it. ``tests/unit/test_prostate_prognostic_index.py`` proves no
#: construction can emit a retired reason.
RETIRED_PROGNOSTIC_INELIGIBILITY_REASONS: Tuple[str, ...] = (
    PrognosticIneligibilityReason.OUTSIDE_VALIDATED_LANDMARK_SCOPE.value,
)

#: The reasons ``compute_relative_prognostic_index`` can actually emit. Every
#: member is proved reachable by a registered construction.
ACTIVE_PROGNOSTIC_INELIGIBILITY_REASONS: Tuple[str, ...] = tuple(
    reason.value
    for reason in PrognosticIneligibilityReason
    if reason.value not in RETIRED_PROGNOSTIC_INELIGIBILITY_REASONS
)


#: Exactly the fields the prostate axis is authorized to release. Asserted for
#: set equality by ``tests/unit/test_prostate_prognostic_index.py`` so neither an
#: extra field nor a silent omission can ship.
PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS: Tuple[str, ...] = (
    "k_day",
    "fit_qc",
    "reference_percentile",
    "z_rank",
    "prognostic_log_hazard_index",
    "relative_hazard_multiplier",
    # Renamed from relative_hazard_multiplier_ci. The old name asserted a
    # patient-level confidence interval; this one names what the interval
    # actually conditions on.
    "coefficient_conditional_relative_hazard_interval",
    # Always None. Retained in the released set so a consumer that pinned the
    # field still receives it and receives it empty, rather than silently losing
    # the key and falling back to a stale cached category.
    "relative_prognostic_band",
    "band_status",
    "band_gate_observed",
    "band_gate_required",
    "band_gate_pass",
    "exploratory_band_definition",
    # Individual-rate precision annotation and the intervals it is based on.
    "fit_precision_status",
    "k_day_uncertainty_interval",
    "percentile_uncertainty_interval",
    "multiplier_uncertainty_interval",
    "decline_sign_stability",
    "boundary_crossing_probability",
    # Landmark scope provenance, so an attestation cannot be read as a check.
    "landmark_scope_source",
    "landmark_scope_verified",
    "reference_artifact_version",
    "reference_artifact_sha256",
    "validated_population_scope",
    "evidence_status",
    "limitations",
)


#: Control and disclosure metadata emitted alongside the released outputs.
#: These are deliberately a *separate* named set: they carry eligibility state,
#: the frozen coefficient provenance and the mandated disclosure, and are not
#: data outputs. Keeping them separate is what lets
#: ``PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS`` remain exactly the 13 authorized
#: fields while the wire payload still states whether the index is eligible and
#: what it may not be used for.
PROGNOSTIC_BLOCK_METADATA_KEYS: Tuple[str, ...] = (
    "eligible",
    "ineligible_reason",
    "beta",
    "beta_standard_error",
    "reference_z_rank",
    "interpretation",
    "band_semantics",
    "band_suppression_statement",
    "interval_semantics",
    "fit_precision_semantics",
    "fit_precision_design",
    "landmark_scope_statement",
    # Contract A: the annotation that replaced the landmark refusal, and the
    # statement of what kind of guarantee a refused response actually carries.
    "landmark_scope_annotation",
    "release_contract",
    "refusal_boundary_statement",
    # Populated only when the three-observation rule applies; None otherwise.
    "three_observation_disclosure",
    "disclosure",
)

#: The exact key set of an emitted ``relative_prognostic_index`` block.
PROSTATE_PROGNOSTIC_BLOCK_KEYS: Tuple[str, ...] = (
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS + PROGNOSTIC_BLOCK_METADATA_KEYS
)


@dataclass(frozen=True)
class RelativePrognosticIndex:
    """An externally OS-associated **relative** prognostic index.

    ``relative_hazard_multiplier`` is interpreted against a reference patient at
    ``z_rank = 0`` (the frozen VENICE reference median) holding the Cox
    adjustment covariates (age >= 65, ECOG) constant. It is a hazard ratio, not
    an individual survival probability, not an absolute risk and not a
    treatment-benefit estimate.
    """

    eligible: bool
    ineligible_reason: Optional[str]
    reference_percentile: Optional[float]
    z_rank: Optional[float]
    prognostic_log_hazard_index: Optional[float]
    relative_hazard_multiplier: Optional[float]
    coefficient_conditional_relative_hazard_interval: Optional[Tuple[float, float]]
    #: Always ``None``. The prespecified stability gate failed, so no category is
    #: produced by any code path in this package.
    relative_prognostic_band: Optional[str]
    reference_artifact_version: Optional[str]
    reference_artifact_sha256: Optional[str]
    validated_population_scope: Optional[str]
    evidence_status: str
    limitations: Tuple[str, ...]
    fit_precision_status: Optional[str] = None
    k_day_uncertainty_interval: Optional[Tuple[float, float]] = None
    percentile_uncertainty_interval: Optional[Tuple[float, float]] = None
    multiplier_uncertainty_interval: Optional[Tuple[float, float]] = None
    decline_sign_stability: Optional[float] = None
    boundary_crossing_probability: Optional[float] = None
    landmark_scope_source: Optional[str] = None
    landmark_scope_verified: Optional[bool] = None
    band_status: str = BAND_STATUS_UNSTABLE
    band_gate_observed: float = BAND_STABILITY_GATE_OBSERVED
    band_gate_required: float = BAND_STABILITY_GATE_REQUIRED
    band_gate_pass: bool = BAND_STABILITY_GATE_PASS
    beta: float = PROSTATE_PSA_COX_BETA
    beta_standard_error: float = PROSTATE_PSA_COX_SE
    reference_z_rank: float = 0.0
    interpretation: str = (
        "Hazard ratio relative to a reference patient at z_rank = 0 (frozen "
        "VENICE reference median), holding the Cox adjustment covariates "
        "(age >= 65, ECOG) constant. Not an individual survival probability."
    )
    band_semantics: str = RELATIVE_PROGNOSTIC_BAND_SEMANTICS
    band_suppression_statement: str = BAND_SUPPRESSION_STATEMENT
    interval_semantics: str = COEFFICIENT_INTERVAL_STATEMENT
    fit_precision_semantics: str = FIT_PRECISION_SEMANTICS
    landmark_scope_statement: str = LANDMARK_SCOPE_ATTESTATION_STATEMENT
    #: Contract A annotation. Replaces the landmark REFUSAL with a statement of
    #: what the landmark cohort was and whether this request was verified into it.
    landmark_scope_annotation: str = LANDMARK_SCOPE_UNVERIFIED_ANNOTATION
    release_contract: str = RELEASE_CONTRACT_DECISION
    refusal_boundary_statement: str = REFUSAL_BOUNDARY_STATEMENT
    #: The four mandatory disclosures, present ONLY when a three-day point
    #: estimate was released under ``LOO_SIGN_ESTABLISHMENT``. ``None`` otherwise,
    #: so its presence is itself the signal that the rule fired.
    three_observation_disclosure: Optional[Tuple[str, ...]] = None
    disclosure: str = PROGNOSTIC_INDEX_DISCLOSURE

    def __post_init__(self) -> None:
        """A category must not be constructible, not even by a direct caller."""
        if self.relative_prognostic_band is not None:
            raise ValueError(
                "relative_prognostic_band must be None: the prespecified band "
                "stability gate failed and the category is suppressed"
            )

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        for key in (
            "coefficient_conditional_relative_hazard_interval",
            "k_day_uncertainty_interval",
            "percentile_uncertainty_interval",
            "multiplier_uncertainty_interval",
        ):
            value = payload.get(key)
            if value is not None:
                payload[key] = list(value)
        payload["limitations"] = list(self.limitations)
        return payload


@dataclass(frozen=True)
class FitPrecisionReport:
    """Individual-rate uncertainty for one patient, or a typed refusal.

    The first six fields are the released annotation. The remainder are audit
    counters that let a reader reconstruct how the status was reached; they are
    deliberately not on the wire, because they are per-patient resampling detail
    rather than a released output.
    """

    status: str
    k_day_uncertainty_interval: Optional[Tuple[float, float]]
    percentile_uncertainty_interval: Optional[Tuple[float, float]]
    multiplier_uncertainty_interval: Optional[Tuple[float, float]]
    decline_sign_stability: Optional[float]
    boundary_crossing_probability: Optional[float]
    n_distinct_days: int
    n_observations_in_window: int
    n_replicates: int
    n_usable_replicates: int
    n_positive_finite_replicates: int
    finite_replicate_fraction: Optional[float]
    percentile_interval_width: Optional[float]
    z_rank_uncertainty_interval: Optional[Tuple[float, float]]
    k_day_bootstrap_sd: Optional[float]
    boundary_crossing_probability_unconditional: Optional[float]
    point_k_day_reproduced: Optional[bool]
    point_k_day_reproduced_bitwise: Optional[bool]
    status_reason: Optional[str]
    #: ``LOO_SIGN_ESTABLISHMENT`` outcome. Populated ONLY when
    #: ``n_distinct_days == 3``; ``None`` at every other count, because the rule
    #: is defined only at the three-observation trigger and a value elsewhere
    #: would imply a test that was never run.
    loo_sign_established: Optional[bool] = None
    #: Name of the rule that decided ``loo_sign_established``, or ``None``.
    loo_sign_rule: Optional[str] = None
    #: How many of the three leave-one-out two-point log-space slopes were
    #: strictly negative. The rule requires all three.
    loo_negative_slope_count: Optional[int] = None

    def as_kwargs(self) -> Dict[str, Any]:
        """Field values as a mapping, for building a variant of this report."""
        return dict(asdict(self))

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        for key in (
            "k_day_uncertainty_interval",
            "percentile_uncertainty_interval",
            "multiplier_uncertainty_interval",
            "z_rank_uncertainty_interval",
        ):
            value = payload.get(key)
            if value is not None:
                payload[key] = list(value)
        return payload
