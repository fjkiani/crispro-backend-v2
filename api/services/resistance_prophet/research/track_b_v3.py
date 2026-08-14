"""Track B v3 ovarian resistance classifier - research shadow scorer (fail-closed).

Status
------
The frozen Track B v3 receipt (``model_53_v3.json`` ->
``track_B_parsimonious_resistance_classifier``) records only an evidence summary:

    feature_set, n_cohorts, n_events, raw_epv, oof_auc, oof_auc_ci, brier,
    permutation_p, locked_threshold, ci_excludes_0.5, verdict

It contains NO coefficients, NO intercept and NO normalization parameters. (Track A
in the same receipt *does* carry ``locked_coefficients``; Track B does not.) The model
therefore cannot be evaluated on a patient, and this scorer fails closed with
``NOT_EVALUABLE_ARTIFACT_INCOMPLETE``.

Coefficients are deliberately NOT substituted from the ``model_53_v2_comparator``
receipt: that is a different (14-feature) model with its own, separately demoted
verdict. Inventing or borrowing parameters would fabricate a scorer.

The published evidence is still surfaced, with its calibration claim corrected from
``CALIBRATED_RUO`` to ``DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED``.

RESEARCH USE ONLY. Never influences routing, eligibility or recommendations.
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib
from typing import Any, Dict, Mapping, Optional, Sequence

from api.services.resistance_prophet.research.evidence import (
    CalibrationStatus,
    EvidenceGrade,
    assess_calibration,
    assign_evidence_grade,
    guard_serialization,
)

SCHEMA_VERSION = "resistance_prophet.research.track_b_v3.v1"
MODEL_ID = "track_b_v3"

#: Exact feature order from the frozen receipt. Order is part of the contract:
#: any linear model is only meaningful against a fixed feature ordering.
FEATURE_ORDER: Sequence[str] = ("MFAP4", "KRAS", "CCNE1", "NF1", "PTEN")

#: Parameters required before this model could ever be evaluated.
REQUIRED_DEPLOYABLE_PARAMS: Sequence[str] = ("coefficients", "intercept", "normalization")

ARTIFACT_PATH = pathlib.Path(__file__).parent / "artifacts" / "track_b_v3_evidence.json"


class TrackBStatus:
    EVALUATED_SHADOW_RUO = "EVALUATED_SHADOW_RUO"
    NOT_EVALUABLE_ARTIFACT_INCOMPLETE = "NOT_EVALUABLE_ARTIFACT_INCOMPLETE"
    NOT_EVALUABLE_ARTIFACT_CHECKSUM_MISMATCH = "NOT_EVALUABLE_ARTIFACT_CHECKSUM_MISMATCH"
    NOT_EVALUABLE_MISSING_EXPRESSION = "NOT_EVALUABLE_MISSING_EXPRESSION"
    NOT_EVALUABLE_INPUT_INVALID = "NOT_EVALUABLE_INPUT_INVALID"


class ArtifactError(Exception):
    """Raised when the evidence artifact is absent or fails integrity checks."""


def _canonical_payload_bytes(payload: Mapping[str, Any]) -> bytes:
    """Deterministic serialization used for the artifact self-checksum."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def payload_checksum(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_payload_bytes(payload)).hexdigest()


def load_artifact(path: Optional[pathlib.Path] = None, verify: bool = True) -> Dict[str, Any]:
    """Load and integrity-check the Track B evidence artifact.

    The artifact stores ``payload`` plus ``payload_sha256``. Any edit to ``payload``
    that does not also update the checksum is rejected - this is the tamper check.
    """
    p = pathlib.Path(path) if path is not None else ARTIFACT_PATH
    if not p.exists():
        raise ArtifactError("Track B evidence artifact not found: %s" % (p,))
    doc = json.loads(p.read_text())
    if verify:
        expected = doc.get("payload_sha256")
        actual = payload_checksum(doc.get("payload", {}))
        if expected != actual:
            raise ArtifactError(
                "Track B artifact checksum mismatch: expected %r computed %r" % (expected, actual)
            )
    return doc


def artifact_completeness(doc: Mapping[str, Any]) -> Dict[str, Any]:
    """Report which deployable parameters are present in the frozen artifact."""
    params = (doc.get("payload", {}) or {}).get("deployable_parameters", {}) or {}
    missing = [k for k in REQUIRED_DEPLOYABLE_PARAMS if not params.get(k)]
    return {
        "required": list(REQUIRED_DEPLOYABLE_PARAMS),
        "present": [k for k in REQUIRED_DEPLOYABLE_PARAMS if params.get(k)],
        "missing_parameters": missing,
        "complete": not missing,
    }


def _validate_expression(expression: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Validate a 5-gene expression vector against the pinned feature order."""
    if expression is None or (isinstance(expression, Mapping) and len(expression) == 0):
        return {"status": TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION, "reasons": ["expression_absent"]}
    if not isinstance(expression, Mapping):
        return {"status": TrackBStatus.NOT_EVALUABLE_INPUT_INVALID, "reasons": ["expression_not_a_mapping"]}

    reasons = []
    missing = [g for g in FEATURE_ORDER if g not in expression]
    if missing:
        reasons.append("missing_features:" + ",".join(missing))
    for g in FEATURE_ORDER:
        if g in expression:
            v = expression[g]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                reasons.append("non_numeric:%s" % g)
            elif not math.isfinite(float(v)):
                reasons.append("non_finite:%s" % g)
    extra = [k for k in expression if k not in FEATURE_ORDER]
    if extra:
        reasons.append("unexpected_features:" + ",".join(sorted(extra)))

    if reasons:
        status = (
            TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION
            if missing and len(missing) == len(FEATURE_ORDER)
            else TrackBStatus.NOT_EVALUABLE_INPUT_INVALID
        )
        return {"status": status, "reasons": reasons}
    return {"status": "VALID", "reasons": [], "feature_order": list(FEATURE_ORDER)}


def evaluate(
    expression: Optional[Mapping[str, Any]] = None,
    artifact_path: Optional[pathlib.Path] = None,
) -> Dict[str, Any]:
    """Produce the Track B research shadow block.

    Fail-closed by construction. ``discrimination_score``, ``research_probability``
    and ``threshold_result`` are populated only if mathematically supported by the
    frozen artifact - which, today, they are not.
    """
    try:
        doc = load_artifact(artifact_path)
    except ArtifactError as exc:
        return {
            "model": MODEL_ID,
            "schema_version": SCHEMA_VERSION,
            "status": TrackBStatus.NOT_EVALUABLE_ARTIFACT_CHECKSUM_MISMATCH
            if "checksum" in str(exc)
            else TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE,
            "error": str(exc),
            "discrimination_score": None,
            "research_probability": None,
            "threshold_result": None,
            "influences_routing": False,
        }

    payload = doc["payload"]
    ev = payload["published_evidence"]
    completeness = artifact_completeness(doc)

    calib = assess_calibration(
        model_brier=ev["brier"],
        n_events=ev["n_events"],
        n_total=ev["n_total_inferred"],
    )
    grade = assign_evidence_grade(
        discrimination_significant=bool(ev["ci_excludes_null"]) and ev["permutation_p"] < 0.05,
        calibration=calib,
        # The grade describes the PUBLISHED EVIDENCE, which exists independently of
        # whether the artifact carries deployable parameters.
        artifact_complete=True,
    )
    grade = guard_serialization(grade, calib)

    input_validation = _validate_expression(expression)

    # Precedence: input problems are actionable by the caller, so report them first;
    # artifact incompleteness is the terminal blocker otherwise.
    if input_validation["status"] != "VALID":
        status = input_validation["status"]
    elif not completeness["complete"]:
        status = TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    else:  # pragma: no cover - unreachable until parameters are restored
        status = TrackBStatus.EVALUATED_SHADOW_RUO

    block: Dict[str, Any] = {
        "model": MODEL_ID,
        "schema_version": SCHEMA_VERSION,
        "artifact_version": payload["artifact_version"],
        "status": status,
        "missing_parameters": completeness["missing_parameters"],
        # Null because no deployable parameters exist. Never imputed.
        "discrimination_score": None,
        "research_probability": None,
        "threshold_result": None,
        "evidence_grade": grade,
        "calibration_status": calib.status,
        "calibration_assessment": calib.to_dict(),
        "feature_selection_audit": payload["feature_selection_audit"],
        "feature_order": list(FEATURE_ORDER),
        "frozen_research_threshold": ev["locked_threshold"],
        "frozen_research_threshold_note": (
            "Frozen research threshold from the receipt. NOT applied: a threshold on an "
            "uncalibrated probability has no defined operating characteristics."
        ),
        "published_evidence": ev,
        "input_validation": input_validation,
        "intended_use": payload["intended_use"],
        "known_limitations": payload["known_limitations"],
        "influences_routing": False,
        "provenance": payload["provenance"],
    }

    if EvidenceGrade.claims_calibration(block["evidence_grade"]):  # pragma: no cover
        raise AssertionError("Track B must never emit a calibration-claiming grade")
    return block
