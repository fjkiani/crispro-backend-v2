"""S3 copy-number signature research scorer - precomputed-input contract.

Why precomputed only
--------------------
``score_from_cn_features()`` in the upstream pipeline raises ``NotImplementedError``
*by design*: faithfully recovering the Macintyre s3 exposure from raw CN features
requires their published mixture/NMF signature-fitting model, which is not reproduced
here. Emitting a number from a BAM would be unvalidated. This module therefore accepts
only a provenance-verified **precomputed** s3 value.

Direction (critical)
--------------------
s3 is a BRCA1/2-HRD copy-number signature exposure. HIGH s3 => HR-deficient =>
platinum-**SENSITIVE**. s3 is therefore *protective*, and the resistance ranking is the
REVERSED axis (frozen beta1 < 0). Raw s3 and the resistance-oriented ranking are
returned as separate fields so the reversal can never be silently lost.

No absolute risk
----------------
OOF Brier (0.1529) is worse than the prevalence-only Brier (0.1163), so absolute risk
is not trustworthy. This module returns a monotone ranking score and never a
probability or a confidence percentage.

RESEARCH USE ONLY. Never influences routing, eligibility or recommendations.
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Sequence

SCHEMA_VERSION = "resistance_prophet.research.s3_precomputed.v1"
MODEL_ID = "s3_resistance_oriented"

ARTIFACT_PATH = pathlib.Path(__file__).parent / "artifacts" / "s3_resistance_frozen.json"

#: s3 is one component of a 7-signature exposure simplex (verified: the 7 diagnostic
#: exposures sum to exactly 1.0 across all 98 source rows), so the hard domain is [0, 1].
S3_MIN, S3_MAX = 0.0, 1.0

#: Support actually observed in the n=67 fitting cohort. Values outside this are
#: extrapolation: flagged out-of-distribution, but NOT rejected.
S3_OBSERVED_MIN, S3_OBSERVED_MAX = 0.0, 0.441690

#: The frozen model was fit on s3 exposures measured on the DIAGNOSIS specimen
#: (``s3_diag``). Relapse (``s3_rel``) and delta values are a different axis.
REQUIRED_SPECIMEN_TIMING = "diagnosis"
KNOWN_SPECIMEN_TIMINGS = ("diagnosis", "relapse", "delta", "unknown")

#: Only exposure-fraction units are meaningful for a simplex component.
ALLOWED_UNITS = ("exposure_fraction",)

#: Registry of accepted calculation methods. An unrecognised identifier is rejected
#: rather than assumed compatible.
ALLOWED_CALCULATION_METHODS = ("macintyre_2018_cn_signature_exposure.v1", "macintyre_2018_cn_signature_exposure.python_native.v1")

#: Accepted input schema + checksum contract versions.
SUPPORTED_INPUT_SCHEMA_VERSIONS = ("s3_precomputed_input.v1",)
SUPPORTED_CHECKSUM_VERSIONS = ("sha256.v1",)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class S3Status:
    EVALUATED_SHADOW_RUO = "EVALUATED_SHADOW_RUO"
    REJECTED_MISSING_PROVENANCE = "REJECTED_MISSING_PROVENANCE"
    REJECTED_WRONG_SPECIMEN_TIMING = "REJECTED_WRONG_SPECIMEN_TIMING"
    REJECTED_UNKNOWN_CALCULATION_METHOD = "REJECTED_UNKNOWN_CALCULATION_METHOD"
    REJECTED_VALUE_NON_FINITE = "REJECTED_VALUE_NON_FINITE"
    REJECTED_VALUE_OUT_OF_RANGE = "REJECTED_VALUE_OUT_OF_RANGE"
    REJECTED_SCHEMA_DRIFT = "REJECTED_SCHEMA_DRIFT"
    REJECTED_CHECKSUM_MISMATCH = "REJECTED_CHECKSUM_MISMATCH"
    REJECTED_INVALID_UNITS = "REJECTED_INVALID_UNITS"
    NOT_EVALUABLE_ARTIFACT_UNAVAILABLE = "NOT_EVALUABLE_ARTIFACT_UNAVAILABLE"
    NOT_EVALUABLE_ARTIFACT_PARAMETERS_INVALID = (
        "NOT_EVALUABLE_ARTIFACT_PARAMETERS_INVALID"
    )


@dataclass(frozen=True)
class PrecomputedS3Input:
    """Typed precomputed-S3 input with mandatory provenance.

    All provenance fields are required. There is no permissive default: a value with
    unknown origin cannot be interpreted against a frozen model.
    """

    sample_id: str
    value: float
    units: str
    specimen_timing: str
    calculation_method: str
    source_artifact_sha256: str
    input_schema_version: str = "s3_precomputed_input.v1"
    checksum_version: str = "sha256.v1"
    assay: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, m: Mapping[str, Any]) -> "PrecomputedS3Input":
        known = {
            "sample_id", "value", "units", "specimen_timing", "calculation_method",
            "source_artifact_sha256", "input_schema_version", "checksum_version", "assay",
        }
        kwargs = {k: m[k] for k in known if k in m}
        kwargs.setdefault("sample_id", None)
        kwargs.setdefault("value", None)
        kwargs.setdefault("units", None)
        kwargs.setdefault("specimen_timing", None)
        kwargs.setdefault("calculation_method", None)
        kwargs.setdefault("source_artifact_sha256", None)
        return cls(extra={k: v for k, v in m.items() if k not in known}, **kwargs)


def _rejection(status: str, reasons: Sequence[str], **extra: Any) -> Dict[str, Any]:
    block = {
        "model": MODEL_ID,
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "rejection_reasons": list(reasons),
        "raw_s3": None,
        "resistance_oriented_score": None,
        "research_stratum": None,
        "absolute_risk": None,
        "absolute_risk_suppressed_reason": (
            "Calibration FAILED (OOF Brier worse than prevalence-only baseline); "
            "absolute risk and confidence percentages are never emitted."
        ),
        "influences_routing": False,
    }
    block.update(extra)
    return block


def validate(inp: PrecomputedS3Input) -> Dict[str, Any]:
    """Validate a precomputed S3 input. Returns ``{'ok': True}`` or a rejection dict.

    Checks are ordered so the most fundamental contract violation is reported first.
    """
    # 1. Schema / checksum contract versions.
    if inp.input_schema_version not in SUPPORTED_INPUT_SCHEMA_VERSIONS:
        return _rejection(
            S3Status.REJECTED_SCHEMA_DRIFT,
            ["unsupported_input_schema_version:%r" % (inp.input_schema_version,)],
        )
    if inp.checksum_version not in SUPPORTED_CHECKSUM_VERSIONS:
        return _rejection(
            S3Status.REJECTED_SCHEMA_DRIFT,
            ["unsupported_checksum_version:%r" % (inp.checksum_version,)],
        )
    if inp.extra:
        return _rejection(
            S3Status.REJECTED_SCHEMA_DRIFT,
            ["unexpected_fields:" + ",".join(sorted(inp.extra))],
        )

    # 2. Provenance completeness.
    missing = [
        n for n in ("sample_id", "value", "units", "specimen_timing",
                    "calculation_method", "source_artifact_sha256")
        if getattr(inp, n) in (None, "")
    ]
    if missing:
        return _rejection(
            S3Status.REJECTED_MISSING_PROVENANCE, ["missing:" + ",".join(missing)]
        )

    # 3. Source artifact checksum well-formedness.
    if not isinstance(inp.source_artifact_sha256, str) or not _SHA256_RE.match(
        inp.source_artifact_sha256.lower()
    ):
        return _rejection(
            S3Status.REJECTED_CHECKSUM_MISMATCH,
            ["malformed_source_artifact_sha256"],
        )

    # 4. Units.
    if inp.units not in ALLOWED_UNITS:
        return _rejection(
            S3Status.REJECTED_INVALID_UNITS,
            ["units_not_allowed:%r (allowed=%r)" % (inp.units, list(ALLOWED_UNITS))],
        )

    # 5. Specimen timing - the frozen model is diagnosis-specific.
    if inp.specimen_timing != REQUIRED_SPECIMEN_TIMING:
        return _rejection(
            S3Status.REJECTED_WRONG_SPECIMEN_TIMING,
            [
                "specimen_timing=%r requires %r (frozen model fit on s3_diag)"
                % (inp.specimen_timing, REQUIRED_SPECIMEN_TIMING)
            ],
        )

    # 6. Calculation method registry.
    if inp.calculation_method not in ALLOWED_CALCULATION_METHODS:
        return _rejection(
            S3Status.REJECTED_UNKNOWN_CALCULATION_METHOD,
            [
                "unknown_calculation_method:%r (allowed=%r)"
                % (inp.calculation_method, list(ALLOWED_CALCULATION_METHODS))
            ],
        )

    # 7. Numeric validity. The value must arrive as a real number - a numeric-looking
    #    string is silent type drift on a provenance-critical field and is refused
    #    rather than coerced. ``bool`` is a subclass of ``int`` so it is excluded first.
    if isinstance(inp.value, bool) or not isinstance(inp.value, (int, float)):
        return _rejection(
            S3Status.REJECTED_VALUE_NON_FINITE,
            ["value_not_numeric_type:%s" % (type(inp.value).__name__,)],
        )
    try:
        v = float(inp.value)
    except (TypeError, ValueError):  # pragma: no cover - unreachable after type gate
        return _rejection(S3Status.REJECTED_VALUE_NON_FINITE, ["value_not_numeric"])
    if not math.isfinite(v):
        return _rejection(S3Status.REJECTED_VALUE_NON_FINITE, ["value_non_finite"])
    if not (S3_MIN <= v <= S3_MAX):
        return _rejection(
            S3Status.REJECTED_VALUE_OUT_OF_RANGE,
            ["value=%r outside [%s, %s]" % (v, S3_MIN, S3_MAX)],
        )
    return {"ok": True, "value": v}


class S3ArtifactError(ValueError):
    """Frozen S3 artifact is unusable. ``kind`` distinguishes why."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


def validate_parameters(params: Mapping[str, Any]) -> None:
    """Structural sanity check on the frozen scorer parameters.

    A checksum only proves the file is internally consistent - it cannot tell that
    someone recomputed it after flipping a sign. The direction of this axis is the one
    place a silent error is genuinely dangerous: with ``beta1 > 0`` the module would
    keep emitting well-formed strata while labelling platinum-SENSITIVE patients as
    resistance-leaning. So the protective direction is enforced structurally, not
    merely documented.
    """
    for name in ("mu", "sd", "beta0", "beta1"):
        if name not in params:
            raise S3ArtifactError("missing frozen parameter %r" % (name,), kind="parameters")
        raw = params[name]
        # Strict type gate, deliberately not float(raw). A float-coercible *string*
        # ("-2.3") would satisfy every downstream numeric check here and then raise
        # TypeError during `beta0 + beta1 * z`, i.e. crash inside the shadow path
        # instead of failing closed at load. A string-typed parameter also means the
        # artifact was hand-edited or emitted by a different serializer, which is
        # exactly the provenance the checksum exists to reject. bool is excluded
        # explicitly because bool is a subclass of int.
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise S3ArtifactError(
                "frozen parameter %r must be a numeric type, got %s: %r"
                % (name, type(raw).__name__, raw),
                kind="parameters",
            )
        v = float(raw)
        if not math.isfinite(v):
            raise S3ArtifactError(
                "frozen parameter %r is not finite: %r" % (name, v), kind="parameters"
            )
    if float(params["sd"]) <= 0.0:
        raise S3ArtifactError(
            "frozen sd must be > 0, got %r" % (params["sd"],), kind="parameters"
        )
    if not (S3_MIN <= float(params["mu"]) <= S3_MAX):
        raise S3ArtifactError(
            "frozen mu %r outside the s3 simplex range [%s, %s]"
            % (params["mu"], S3_MIN, S3_MAX),
            kind="parameters",
        )
    if float(params["beta1"]) >= 0.0:
        raise S3ArtifactError(
            "AXIS REVERSAL: frozen beta1 must be < 0 (high s3 => platinum-SENSITIVE); "
            "got %r, which would invert every research stratum label"
            % (params["beta1"],),
            kind="parameters",
        )


def load_artifact(path: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    p = pathlib.Path(path) if path is not None else ARTIFACT_PATH
    if not p.exists():
        raise FileNotFoundError("S3 frozen artifact not found: %s" % (p,))
    doc = json.loads(p.read_text())
    payload = doc["payload"]
    expected = doc.get("payload_sha256")
    actual = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if expected != actual:
        raise S3ArtifactError(
            "S3 artifact checksum mismatch: expected %r computed %r" % (expected, actual),
            kind="checksum",
        )
    validate_parameters(payload["parameters"])
    return payload


def evaluate(
    inp: Any,
    artifact_path: Optional[pathlib.Path] = None,
) -> Dict[str, Any]:
    """Produce the S3 research shadow block from a precomputed s3 value."""
    if isinstance(inp, Mapping):
        inp = PrecomputedS3Input.from_mapping(inp)
    if not isinstance(inp, PrecomputedS3Input):
        return _rejection(S3Status.REJECTED_SCHEMA_DRIFT, ["input_type_not_supported"])

    try:
        payload = load_artifact(artifact_path)
    except S3ArtifactError as exc:
        status = (
            S3Status.NOT_EVALUABLE_ARTIFACT_PARAMETERS_INVALID
            if exc.kind == "parameters"
            else S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE
        )
        return _rejection(status, [str(exc)])
    except (FileNotFoundError, ValueError, KeyError) as exc:
        return _rejection(S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE, [str(exc)])

    v = validate(inp)
    if not v.get("ok"):
        return v  # already a rejection block

    params = payload["parameters"]
    mu, sd = params["mu"], params["sd"]
    beta0, beta1 = params["beta0"], params["beta1"]

    value = float(v["value"])
    z = (value - mu) / sd
    # Monotone resistance-oriented ranking score. beta1 < 0, so this INCREASES as s3
    # DECREASES. It is a linear predictor, deliberately NOT passed through a sigmoid:
    # emitting sigmoid(.) would be an absolute risk, which calibration does not support.
    resistance_linear_predictor = beta0 + beta1 * z

    ood = not (S3_OBSERVED_MIN <= value <= S3_OBSERVED_MAX)

    # Rank/threshold use only: coarse strata from the frozen z-scale.
    if z >= 0.5:
        stratum = "S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"
    elif z <= -0.5:
        stratum = "S3_LOW__PLATINUM_RESISTANT_LEANING"
    else:
        stratum = "S3_INTERMEDIATE"

    ev = payload["published_evidence"]
    return {
        "model": MODEL_ID,
        "schema_version": SCHEMA_VERSION,
        "artifact_version": payload["artifact_version"],
        "status": S3Status.EVALUATED_SHADOW_RUO,
        "sample_id": inp.sample_id,
        # Raw axis and resistance orientation kept strictly separate.
        "raw_s3": value,
        "raw_s3_z": z,
        "raw_axis_direction": "PROTECTIVE: high s3 => HR-deficient => platinum-SENSITIVE",
        "resistance_oriented_score": resistance_linear_predictor,
        "resistance_oriented_score_kind": "monotone_linear_predictor_rank_only",
        "resistance_orientation_note": (
            "Resistance ranking is the REVERSED s3 axis (beta1=%r < 0). Higher score "
            "= more resistance-leaning. This is NOT a probability." % (beta1,)
        ),
        "research_stratum": stratum,
        "absolute_risk": None,
        "absolute_risk_suppressed_reason": (
            "Calibration FAILED: OOF Brier %r vs prevalence-only %r. Absolute risk and "
            "confidence percentages are never emitted." % (ev["brier_oof"], ev["brier_prevalence_only"])
        ),
        "out_of_distribution": ood,
        "out_of_distribution_note": (
            "value outside the observed fitting support [%s, %s]" % (S3_OBSERVED_MIN, S3_OBSERVED_MAX)
        ) if ood else None,
        "evidence": {
            "n": ev["n"],
            "n_resistant_events": ev["n_resistant"],
            "raw_axis_auroc": ev["raw_axis_auroc"],
            "resistance_oriented_auroc": ev["resistance_oriented_auroc"],
            "brier_oof": ev["brier_oof"],
            "brier_prevalence_only": ev["brier_prevalence_only"],
            "calibration_status": payload["calibration_status"],
            "evidence_grade": payload["evidence_grade"],
            "intended_use": payload["intended_use"],
        },
        "known_limitations": payload["known_limitations"],
        "bam_scoring": {
            "supported": False,
            "gate": "S3_BAM_SCORING_NOT_IMPLEMENTED",
            "reason": (
                "score_from_cn_features() raises NotImplementedError by design; faithful s3 "
                "recovery requires Macintyre signature fitting. A precomputed value is required."
            ),
        },
        "provenance": {
            "input": {
                "sample_id": inp.sample_id,
                "assay": inp.assay,
                "units": inp.units,
                "specimen_timing": inp.specimen_timing,
                "calculation_method": inp.calculation_method,
                "source_artifact_sha256": inp.source_artifact_sha256,
                "input_schema_version": inp.input_schema_version,
                "checksum_version": inp.checksum_version,
            },
            "model": payload["provenance"],
        },
        "intended_use": "RESEARCH_STRATIFICATION",
        "influences_routing": False,
    }
