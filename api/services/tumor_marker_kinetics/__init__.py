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
* ``reference_cdf`` — the frozen VENICE PSA ``k_day`` reference distribution
  (n=446 week-15 survivors), checksum- and version-pinned.
* ``prognostic_index`` — the externally OS-associated **relative** prognostic
  index for the prostate PSA axis. Relative hazard only: no absolute survival
  probability, no treatment-benefit estimate, no therapy recommendation.

Standard library only. No calibrated score is produced anywhere in this package.
"""
from api.services.tumor_marker_kinetics.models import (  # noqa: F401
    ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES,
    CALIBRATED_AXIS_STATUSES,
    FAIL_CLOSED_KEYS,
    FORBIDDEN_PROGNOSTIC_LABELS,
    MIN_DISTINCT_EARLY_OBSERVATIONS,
    MODEL_EQUATION,
    MODEL_FAMILY,
    PROGNOSTIC_BLOCK_METADATA_KEYS,
    PROGNOSTIC_INDEX_AXIS_STATUSES,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    RELATIVE_PROGNOSTIC_BAND_LOWER,
    RELATIVE_PROGNOSTIC_BAND_UPPER,
    TREATMENT_PREDICTIVE_AXIS_STATUSES,
    TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
    AxisContract,
    AxisStatus,
    DecayFit,
    FitStatus,
    PrognosticIneligibilityReason,
    RelativePrognosticBand,
    RelativePrognosticIndex,
)
from api.services.tumor_marker_kinetics.prognostic_index import (  # noqa: F401
    PROSTATE_AXIS_ID,
    PROSTATE_MARKER_ID,
    PrognosticDirectionError,
    compute_relative_prognostic_index,
    direction_certificate,
    normal_ppf,
    relative_prognostic_band,
    released_prognostic_payload,
)
from api.services.tumor_marker_kinetics.reference_cdf import (  # noqa: F401
    ARTIFACT_FILENAME,
    ARTIFACT_VERSION,
    EXPECTED_N_EVENTS_REFERENCE,
    EXPECTED_N_REFERENCE,
    VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256,
    VENICE_PSA_REFERENCE_CDF_FILE_SHA256,
    ReferenceCDF,
    ReferenceCDFError,
    load_reference_cdf,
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
    assert_capability_separation,
    assert_no_forbidden_prognostic_labels,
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
    "ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES",
    "AXIS_CONTRACTS",
    "AXIS_IDS",
    "AXIS_STATUS",
    "AxisContract",
    "AxisStatus",
    "CALIBRATED_AXIS_STATUSES",
    "CohortParserSpec",
    "DecayFit",
    "FAIL_CLOSED_KEYS",
    "FORBIDDEN_PROGNOSTIC_LABELS",
    "FitStatus",
    "MARKERS",
    "MARKER_BY_ID",
    "PINNED_RECEIPT_PATHS",
    "MIN_DISTINCT_EARLY_OBSERVATIONS",
    "MODEL_EQUATION",
    "MODEL_FAMILY",
    "PROGNOSTIC_BLOCK_METADATA_KEYS",
    "PROGNOSTIC_INDEX_AXIS_STATUSES",
    "PROGNOSTIC_INDEX_DISCLOSURE",
    "PROSTATE_AXIS_ID",
    "PROSTATE_MARKER_ID",
    "PROSTATE_PROGNOSTIC_BLOCK_KEYS",
    "PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS",
    "PROSTATE_PSA_COX_BETA",
    "PROSTATE_PSA_COX_SE",
    "PrognosticDirectionError",
    "PrognosticIneligibilityReason",
    "ARTIFACT_FILENAME",
    "ARTIFACT_VERSION",
    "EXPECTED_N_EVENTS_REFERENCE",
    "EXPECTED_N_REFERENCE",
    "RELATIVE_PROGNOSTIC_BAND_LOWER",
    "RELATIVE_PROGNOSTIC_BAND_UPPER",
    "ReferenceCDF",
    "ReferenceCDFError",
    "RelativePrognosticBand",
    "RelativePrognosticIndex",
    "SerializationSafetyError",
    "TREATMENT_PREDICTIVE_AXIS_STATUSES",
    "TUMOR_MARKER_KINETICS_CONTRACT_VERSION",
    "VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256",
    "VENICE_PSA_REFERENCE_CDF_FILE_SHA256",
    "assert_capability_separation",
    "assert_no_forbidden_prognostic_labels",
    "axis_contract",
    "compute_relative_prognostic_index",
    "direction_certificate",
    "fit_first_order_decay",
    "group_by_patient",
    "legacy_crc_landmark_rate",
    "load_reference_cdf",
    "normal_ppf",
    "normalize_marker_frame",
    "relative_prognostic_band",
    "released_prognostic_payload",
    "resolve_marker",
    "serialize_axis",
    "serialize_axis_contract",
    "serialize_fit",
    "summarize_fit_results",
]
