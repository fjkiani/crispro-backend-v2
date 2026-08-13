"""Universal tumor-marker kinetics engine (Zeta-Core v4).

Public surface:

* ``registry`` — disjoint marker definitions and the four registered Therapy-Fit
  kinetics axes with their evidence-safe maturity states.
* ``universal_kinetics_parser`` — source-agnostic normalization to elapsed days
  and canonical units.
* ``universal_decay_fitter`` — ``log(marker_t) = intercept - k_day * t_day`` OLS,
  plus the deliberately separate legacy CRC two-point landmark rate.
* ``serializer`` — fail-closed emission: no score, no probability, no patient
  identifier, no prohibited claim token.

Standard library only. No calibrated score is produced anywhere in this package.
"""
from api.services.tumor_marker_kinetics.models import (  # noqa: F401
    CALIBRATED_AXIS_STATUSES,
    FAIL_CLOSED_KEYS,
    MIN_DISTINCT_EARLY_OBSERVATIONS,
    MODEL_EQUATION,
    MODEL_FAMILY,
    TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
    AxisContract,
    AxisStatus,
    DecayFit,
    FitStatus,
)
from api.services.tumor_marker_kinetics.registry import (  # noqa: F401
    AXIS_CONTRACTS,
    AXIS_IDS,
    AXIS_STATUS,
    MARKERS,
    MARKER_BY_ID,
    PINNED_RECEIPT_PATHS,
    axis_contract,
    resolve_marker,
)
from api.services.tumor_marker_kinetics.serializer import (  # noqa: F401
    SerializationSafetyError,
    serialize_axis,
    serialize_axis_contract,
    serialize_fit,
)
from api.services.tumor_marker_kinetics.universal_decay_fitter import (  # noqa: F401
    fit_first_order_decay,
    legacy_crc_landmark_rate,
    summarize_fit_results,
)
from api.services.tumor_marker_kinetics.universal_kinetics_parser import (  # noqa: F401
    CohortParserSpec,
    group_by_patient,
    normalize_marker_frame,
)

__all__ = [
    "AXIS_CONTRACTS",
    "AXIS_IDS",
    "AXIS_STATUS",
    "AxisContract",
    "AxisStatus",
    "CALIBRATED_AXIS_STATUSES",
    "CohortParserSpec",
    "DecayFit",
    "FAIL_CLOSED_KEYS",
    "FitStatus",
    "MARKERS",
    "MARKER_BY_ID",
    "PINNED_RECEIPT_PATHS",
    "MIN_DISTINCT_EARLY_OBSERVATIONS",
    "MODEL_EQUATION",
    "MODEL_FAMILY",
    "SerializationSafetyError",
    "TUMOR_MARKER_KINETICS_CONTRACT_VERSION",
    "axis_contract",
    "fit_first_order_decay",
    "group_by_patient",
    "legacy_crc_landmark_rate",
    "normalize_marker_frame",
    "resolve_marker",
    "serialize_axis",
    "serialize_axis_contract",
    "serialize_fit",
    "summarize_fit_results",
]
