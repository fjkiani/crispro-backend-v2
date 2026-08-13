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
