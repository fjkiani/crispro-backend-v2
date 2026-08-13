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
    "A1-RSE precision gate failed: 66.5% versus 80%."
)

#: The validated landmark. VENICE eligibility for the locked Cox model was
#: ``os_weeks > 15.0`` — survival strictly beyond day 105 — matching
#: ``clinical_validation/pipeline/kelim_os_cox_validation.py::prepare_landmark``.
#: The comparison is strict ``>``; day 105 exactly is outside scope.
PROGNOSTIC_LANDMARK_WEEKS = 15.0
PROGNOSTIC_LANDMARK_DAY = 105.0

#: Descriptive UI band thresholds. These are deterministic display categories on
#: the reference percentile. They are NOT clinically validated decision
#: thresholds and no decision rule was fitted at these cut points.
RELATIVE_PROGNOSTIC_BAND_UPPER = 0.75
RELATIVE_PROGNOSTIC_BAND_LOWER = 0.25
RELATIVE_PROGNOSTIC_BAND_SEMANTICS = (
    "Deterministic UI display categories on the frozen reference percentile. "
    "Not clinically validated decision thresholds."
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
    FIT_QC_FAILED = "FIT_QC_FAILED"
    OUTSIDE_VALIDATED_LANDMARK_SCOPE = "OUTSIDE_VALIDATED_LANDMARK_SCOPE"
    INCOMPATIBLE_RATE_UNIT = "INCOMPATIBLE_RATE_UNIT"
    MARKER_AXIS_MISMATCH = "MARKER_AXIS_MISMATCH"
    REFERENCE_ARTIFACT_MISSING = "REFERENCE_ARTIFACT_MISSING"
    REFERENCE_CHECKSUM_MISMATCH = "REFERENCE_CHECKSUM_MISMATCH"
    REFERENCE_VERSION_UNSUPPORTED = "REFERENCE_VERSION_UNSUPPORTED"
    INVALID_CDF_OUTPUT = "INVALID_CDF_OUTPUT"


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
    "relative_hazard_multiplier_ci",
    "relative_prognostic_band",
    "reference_artifact_version",
    "reference_artifact_sha256",
    "validated_population_scope",
    "evidence_status",
    "limitations",
)


#: Control and disclosure metadata emitted alongside the 13 released outputs.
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
    relative_hazard_multiplier_ci: Optional[Tuple[float, float]]
    relative_prognostic_band: Optional[str]
    reference_artifact_version: Optional[str]
    reference_artifact_sha256: Optional[str]
    validated_population_scope: Optional[str]
    evidence_status: str
    limitations: Tuple[str, ...]
    beta: float = PROSTATE_PSA_COX_BETA
    beta_standard_error: float = PROSTATE_PSA_COX_SE
    reference_z_rank: float = 0.0
    interpretation: str = (
        "Hazard ratio relative to a reference patient at z_rank = 0 (frozen "
        "VENICE reference median), holding the Cox adjustment covariates "
        "(age >= 65, ECOG) constant. Not an individual survival probability."
    )
    band_semantics: str = RELATIVE_PROGNOSTIC_BAND_SEMANTICS
    disclosure: str = PROGNOSTIC_INDEX_DISCLOSURE

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        ci = payload.get("relative_hazard_multiplier_ci")
        if ci is not None:
            payload["relative_hazard_multiplier_ci"] = list(ci)
        payload["limitations"] = list(self.limitations)
        return payload
