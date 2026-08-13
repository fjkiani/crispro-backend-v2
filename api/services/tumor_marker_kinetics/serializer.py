"""Fail-closed serialization for the tumor-marker kinetics contract.

This is the last line of defence before anything leaves the process. It enforces
three invariants on **every** emitted payload:

1. **Fail-closed numerics.** If an axis status is not in
   ``CALIBRATED_AXIS_STATUSES`` (currently empty), every key in
   ``FAIL_CLOSED_KEYS`` is forced to ``None``. A caller cannot opt out.
2. **No patient identifiers.** Any mapping key matching ``IDENTIFIER_KEYS``
   raises ``SerializationSafetyError``. The transient in-request ``patient_key``
   is never serialized.
3. **No prohibited claim tokens.** The unsupported CRC headline metrics and the
   prohibited ``PATH B`` string are rejected with word-boundary-aware matching,
   so a legitimate value such as ``0.04507`` is not a false positive.

Raw ``k_day`` is permitted for a non-calibrated axis, and is always emitted with
its model family, observation count, early window, canonical unit, eligibility,
QC counters, evidence receipt checksums and RUO scope.
"""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence

from api.services.tumor_marker_kinetics.models import (
    ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES,
    CALIBRATED_AXIS_STATUSES,
    DecayFit,
    FAIL_CLOSED_KEYS,
    FORBIDDEN_PROGNOSTIC_LABELS,
    IDENTIFIER_KEYS,
    PROGNOSTIC_INDEX_AXIS_STATUSES,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    RELATIVE_PROGNOSTIC_BAND_SEMANTICS,
    RUO_DISCLAIMER,
    TREATMENT_PREDICTIVE_AXIS_STATUSES,
    TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
    AxisContract,
    AxisStatus,
    RelativePrognosticIndex,
)
from api.services.tumor_marker_kinetics.prognostic_index import (
    PROSTATE_AXIS_ID,
    released_prognostic_payload,
)
from api.services.tumor_marker_kinetics.registry import (
    AXIS_CONTRACTS,
    AXIS_IDS,
    AXIS_STATUS,
    PROHIBITED_CLAIM_TOKENS,
    axis_contract,
)


class SerializationSafetyError(RuntimeError):
    """Raised when a payload would violate a fail-closed contract invariant."""


_TOKEN_PATTERNS = tuple(
    (token, re.compile(r"(?<![\d.])" + re.escape(token) + r"(?![\d])"))
    if re.fullmatch(r"[\d.,e+-]+", token)
    else (token, re.compile(re.escape(token), re.IGNORECASE))
    for token in PROHIBITED_CLAIM_TOKENS
)


def _normalize_key(key: Any) -> str:
    return "".join(ch for ch in str(key).lower() if ch.isalnum() or ch == "_")


def assert_no_identifier_keys(payload: Any, path: str = "") -> None:
    """Recursively reject any mapping key that names a patient identifier."""
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            normalized = _normalize_key(key)
            if normalized in IDENTIFIER_KEYS:
                raise SerializationSafetyError(
                    f"patient identifier key {key!r} present at {path or '/'}"
                )
            assert_no_identifier_keys(value, f"{path}/{key}")
    elif isinstance(payload, (list, tuple)):
        for index, value in enumerate(payload):
            assert_no_identifier_keys(value, f"{path}[{index}]")


def assert_no_prohibited_claims(payload: Any) -> None:
    """Reject unsupported headline metrics and the prohibited PATH B string."""
    blob = _stringify(payload)
    hits = [token for token, pattern in _TOKEN_PATTERNS if pattern.search(blob)]
    if hits:
        raise SerializationSafetyError(f"payload carries prohibited claim tokens: {hits}")


_FORBIDDEN_LABEL_PATTERNS = tuple(
    (label, re.compile(r"(?<![a-z0-9])" + re.escape(label.lower()) + r"(?![a-z0-9])"))
    for label in FORBIDDEN_PROGNOSTIC_LABELS
)


#: Fail-closed key names are exempt from the separator-normalized scan below.
#: ``treatment_priority`` is simultaneously a mandated fail-closed key (emitted as
#: ``None`` to prove the capability is refused) and a forbidden claim phrasing, so
#: without this exemption every payload would refuse to serialize.
_LABEL_SCAN_EXEMPT_TOKENS = frozenset(FAIL_CLOSED_KEYS)

_SEPARATOR_RUN = re.compile(r"[_\-]+")


def _separator_normalized_blob(payload: Any) -> str:
    """Flatten a payload with ``_``/``-`` collapsed to spaces, minus exempt keys.

    Catches styling evasions such as a key named ``clinical_risk`` that the
    literal spaced patterns would otherwise walk straight past.

    The exemption is scoped to *exact self-references* to a fail-closed key: a
    mapping key that is exactly a fail-closed key (the mandated ``None``
    placeholder), and a string value that is exactly a fail-closed key name (the
    self-declaring ``fail_closed_keys`` manifest). Both merely name a refused
    capability. Anything else is scanned, so ``treatment priority is high``,
    ``treatment_priority_band`` and any phrase with surrounding text are caught.
    """
    parts: List[str] = []

    def exempt(token: Any) -> bool:
        return _normalize_key(token) in _LABEL_SCAN_EXEMPT_TOKENS

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if not exempt(key):
                    parts.append(str(key))
                walk(value)
        elif isinstance(node, (list, tuple, set)):
            for value in node:
                walk(value)
        elif isinstance(node, float):
            parts.append(repr(node))
        elif isinstance(node, str):
            if not exempt(node):
                parts.append(node)
        else:
            parts.append(str(node))

    walk(payload)
    return _SEPARATOR_RUN.sub(" ", " ".join(parts).lower())


def assert_no_forbidden_prognostic_labels(payload: Any) -> None:
    """Reject clinical-decision framing anywhere in an emitted payload.

    A relative prognostic index must never be dressed up as triage, clinical
    risk, a favorable-prognosis verdict or treatment guidance. Matching is
    word-boundary aware so the legitimate fail-closed key ``risk_score`` and the
    band value ``HIGHER_RELATIVE_HAZARD`` are not false positives.

    Two passes run. The first matches the literal vocabulary. The second repeats
    the scan with ``_`` and ``-`` collapsed to spaces, so ``clinical_risk``,
    ``low-risk`` and ``favorable_prognosis`` cannot slip through on styling
    alone; fail-closed key names are exempted from that pass because they are
    mandated null placeholders, not claims.
    """
    blob = _stringify(payload).lower()
    hits = [label for label, pattern in _FORBIDDEN_LABEL_PATTERNS if pattern.search(blob)]
    normalized = _separator_normalized_blob(payload)
    hits.extend(
        label
        for label, pattern in _FORBIDDEN_LABEL_PATTERNS
        if label not in hits and pattern.search(normalized)
    )
    if hits:
        raise SerializationSafetyError(
            f"payload carries forbidden clinical-decision framing: {hits}"
        )


def assert_capability_separation() -> None:
    """Refuse to serialize if a capability set was widened.

    ``ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES`` and
    ``TREATMENT_PREDICTIVE_AXIS_STATUSES`` are empty in this release. If either
    ever becomes non-empty without new evidence, serialization stops rather than
    silently promoting a relative index into an absolute-risk or
    treatment-predictive claim.
    """
    if ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES:
        raise SerializationSafetyError(
            "ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES is non-empty; no axis in this "
            "release is absolute-risk calibrated"
        )
    if TREATMENT_PREDICTIVE_AXIS_STATUSES:
        raise SerializationSafetyError(
            "TREATMENT_PREDICTIVE_AXIS_STATUSES is non-empty; no axis in this "
            "release is treatment-predictive"
        )
    if CALIBRATED_AXIS_STATUSES:
        raise SerializationSafetyError(
            "CALIBRATED_AXIS_STATUSES is non-empty; the fail-closed numerics would "
            "stop being enforced"
        )


def _stringify(payload: Any) -> str:
    parts: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                parts.append(str(key))
                walk(value)
        elif isinstance(node, (list, tuple, set)):
            for value in node:
                walk(value)
        elif isinstance(node, float):
            parts.append(repr(node))
        else:
            parts.append(str(node))

    walk(payload)
    return " ".join(parts)


def enforce_fail_closed(payload: Dict[str, Any], status: str) -> Dict[str, Any]:
    """Force every fail-closed numeric key to ``None`` for a non-calibrated axis.

    ``CALIBRATED_AXIS_STATUSES`` is empty in this release, so this always applies.
    """
    calibrated = status in {
        s.value if isinstance(s, AxisStatus) else str(s) for s in CALIBRATED_AXIS_STATUSES
    }
    if calibrated:
        return payload
    _force_null(payload)
    return payload


def _force_null(node: Any) -> None:
    if isinstance(node, dict):
        for key in list(node.keys()):
            if _normalize_key(key) in FAIL_CLOSED_KEYS:
                node[key] = None
            else:
                _force_null(node[key])
    elif isinstance(node, list):
        for value in node:
            _force_null(value)


def serialize_axis(axis: AxisContract) -> Dict[str, Any]:
    """Serialize one axis contract entry, fail-closed."""
    payload = axis.to_dict()
    for key in FAIL_CLOSED_KEYS:
        payload.setdefault(key, None)
    enforce_fail_closed(payload, axis.status.value)
    assert_no_identifier_keys(payload, f"/{axis.axis_id}")
    assert_no_prohibited_claims(payload)
    if payload["status"] != AXIS_STATUS[axis.axis_id]:
        raise SerializationSafetyError(
            f"{axis.axis_id} status drifted from the locked contract value"
        )
    for key in FAIL_CLOSED_KEYS:
        if payload.get(key) is not None:
            raise SerializationSafetyError(
                f"{axis.axis_id} leaked a non-null {key} under status {payload['status']}"
            )
    return payload


def serialize_axis_contract() -> Dict[str, Any]:
    """Serialize the full four-axis Therapy-Fit kinetics contract, fail-closed."""
    assert_capability_separation()
    axes = {axis_id: serialize_axis(AXIS_CONTRACTS[axis_id]) for axis_id in AXIS_IDS}
    payload: Dict[str, Any] = {
        "contract_version": TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
        "engine": "zeta_core_v4_universal_tumor_marker_kinetics",
        "ruo": True,
        "ruo_scope": RUO_DISCLAIMER,
        "calibrated_axis_statuses": sorted(
            s.value if isinstance(s, AxisStatus) else str(s)
            for s in CALIBRATED_AXIS_STATUSES
        ),
        "capability_separation": _capability_separation_block(),
        "fail_closed_keys": list(FAIL_CLOSED_KEYS),
        "axes": axes,
    }
    assert_no_identifier_keys(payload)
    assert_no_prohibited_claims(payload)
    assert_no_forbidden_prognostic_labels(payload)
    return payload


def _capability_separation_block() -> Dict[str, Any]:
    """Three explicitly separated capability tiers, so none can be conflated."""
    return {
        "relative_prognostic_index": {
            "authorized_axis_statuses": sorted(
                s.value if isinstance(s, AxisStatus) else str(s)
                for s in PROGNOSTIC_INDEX_AXIS_STATUSES
            ),
            "meaning": (
                "Hazard ratio relative to a reference patient at z_rank = 0, from a "
                "frozen external Cox coefficient and a frozen reference distribution."
            ),
            "released_outputs_prostate_psa": list(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS),
            "disclosure": PROGNOSTIC_INDEX_DISCLOSURE,
            "band_semantics": RELATIVE_PROGNOSTIC_BAND_SEMANTICS,
        },
        "absolute_risk_calibrated": {
            "authorized_axis_statuses": sorted(
                s.value if isinstance(s, AxisStatus) else str(s)
                for s in ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES
            ),
            "meaning": (
                "An absolute survival or response probability. Requires a transported "
                "baseline hazard and a passing calibration gate."
            ),
            "status": "NOT_AVAILABLE_IN_THIS_RELEASE",
            "blocking_gap": (
                "No baseline hazard is transported and no calibration gate has passed."
            ),
        },
        "treatment_predictive": {
            "authorized_axis_statuses": sorted(
                s.value if isinstance(s, AxisStatus) else str(s)
                for s in TREATMENT_PREDICTIVE_AXIS_STATUSES
            ),
            "meaning": (
                "A treatment-by-marker interaction supporting a therapy choice."
            ),
            "status": "NOT_AVAILABLE_IN_THIS_RELEASE",
            "blocking_gap": (
                "All released prostate cohorts are comparator/control arms, so no "
                "treatment-by-kinetics interaction is estimable."
            ),
        },
    }


def _prognostic_block(
    index: RelativePrognosticIndex,
    *,
    k_day: Optional[float],
    fit_qc: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Build the wire block for a relative prognostic index.

    The block is the 13 authorized released outputs plus a separate, explicitly
    named metadata set (eligibility state, frozen coefficient provenance, the
    interpretation string, band semantics and the mandated disclosure). The key
    set is asserted for exact equality so neither an extra field nor a silent
    omission can ship.
    """
    payload = released_prognostic_payload(index, k_day=k_day, fit_qc=fit_qc)
    payload.update(
        {
            "eligible": index.eligible,
            "ineligible_reason": index.ineligible_reason,
            "beta": index.beta,
            "beta_standard_error": index.beta_standard_error,
            "reference_z_rank": index.reference_z_rank,
            "interpretation": index.interpretation,
            "band_semantics": index.band_semantics,
            "disclosure": index.disclosure,
        }
    )
    extra = set(payload) - set(PROSTATE_PROGNOSTIC_BLOCK_KEYS)
    missing = set(PROSTATE_PROGNOSTIC_BLOCK_KEYS) - set(payload)
    if extra or missing:
        raise SerializationSafetyError(
            f"relative_prognostic_index block drifted from the authorized key set; "
            f"extra={sorted(extra)} missing={sorted(missing)}"
        )
    if index.eligible:
        if index.ineligible_reason is not None:
            raise SerializationSafetyError(
                "an eligible prognostic index carries an ineligibility reason"
            )
    else:
        if index.ineligible_reason is None:
            raise SerializationSafetyError(
                "an ineligible prognostic index carries no typed reason"
            )
        leaked = [
            key
            for key in (
                "reference_percentile",
                "z_rank",
                "prognostic_log_hazard_index",
                "relative_hazard_multiplier",
                "relative_hazard_multiplier_ci",
                "relative_prognostic_band",
            )
            if payload.get(key) is not None
        ]
        if leaked:
            raise SerializationSafetyError(
                f"ineligible prognostic index leaked numeric outputs: {leaked}"
            )
    return payload


def serialize_fit(
    fit: DecayFit,
    *,
    axis_id: str,
    eligibility_scope: Optional[Sequence[str]] = None,
    qc_receipt: Optional[Mapping[str, Any]] = None,
    prognostic: Optional[RelativePrognosticIndex] = None,
) -> Dict[str, Any]:
    """Serialize one decay fit under an axis, fail-closed.

    Raw ``k_day`` is released with its model family, observation count, early
    window, canonical unit, eligibility, QC counters, evidence receipts and RUO
    scope. No score and no probability are ever emitted.

    ``prognostic`` is additive and accepted **only** for the prostate PSA axis;
    supplying it for any other axis raises ``SerializationSafetyError`` so the
    CRC, breast and lung payloads stay byte-identical to the previous release.
    """
    assert_capability_separation()
    axis = axis_contract(axis_id)
    if prognostic is not None and axis.axis_id != PROSTATE_AXIS_ID:
        raise SerializationSafetyError(
            f"a relative prognostic index is not authorized for {axis.axis_id}; "
            f"only {PROSTATE_AXIS_ID} has an externally OS-associated coefficient"
        )
    if prognostic is not None and axis.status.value not in {
        s.value if isinstance(s, AxisStatus) else str(s)
        for s in PROGNOSTIC_INDEX_AXIS_STATUSES
    }:
        raise SerializationSafetyError(
            f"{axis.axis_id} status {axis.status.value} is not authorized to carry a "
            f"relative prognostic index"
        )
    fit_dict = fit.to_dict()
    payload: Dict[str, Any] = {
        "axis_id": axis.axis_id,
        "axis_status": axis.status.value,
        "contract_version": TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
        "marker_id": axis.marker_id,
        "model": {
            "model_family": fit_dict["model_family"],
            "model_equation": fit_dict["model_equation"],
            "log_base": fit_dict["log_base"],
            "plateau": fit_dict["plateau"],
        },
        "kinetics": {
            "k_day": fit_dict["k_day"],
            "k_day_unit": fit_dict["k_day_unit"],
            "intercept_log_marker": fit_dict["intercept_log_marker"],
            "slope_log_marker_per_day": fit_dict["slope_log_marker_per_day"],
        },
        "early_window": {
            "start_day": fit_dict["early_window_start_day"],
            "end_day": fit_dict["early_window_end_day"],
            "positive_floor": fit_dict["positive_floor"],
        },
        "observations": {
            "n_rows_input": fit_dict["n_rows_input"],
            "n_observations": fit_dict["n_observations"],
            "n_distinct_times": fit_dict["n_distinct_times"],
            "n_duplicate_rows_collapsed": fit_dict["n_duplicate_rows_collapsed"],
            "minimum_distinct_early_observations": 3,
        },
        "eligibility": {
            "status": fit_dict["status"],
            "status_reason": fit_dict["status_reason"],
            "eligible_primary_population": fit_dict["eligible_primary_population"],
            "scope": list(eligibility_scope or axis.extra.get("eligibility_scope", [])),
        },
        "qc": {
            "r_squared": fit_dict["r_squared"],
            "residual_standard_error_log_scale": fit_dict[
                "residual_standard_error_log_scale"
            ],
            "k_standard_error_day": fit_dict["k_standard_error_day"],
            "k_relative_standard_error": fit_dict["k_relative_standard_error"],
            "rejections": {
                "nonfinite_time": fit_dict["n_rejected_nonfinite_time"],
                "nonfinite_value": fit_dict["n_rejected_nonfinite_value"],
                "at_or_below_floor": fit_dict["n_rejected_at_or_below_floor"],
                "outside_window": fit_dict["n_rejected_outside_window"],
            },
            "normalization_receipt": dict(qc_receipt) if qc_receipt else None,
        },
        "evidence_receipts": [r.to_dict() for r in axis.evidence_receipts],
        "ruo": True,
        "ruo_scope": RUO_DISCLAIMER,
        "patient_identifiers_persisted": False,
        "credentials_persisted": False,
    }
    if prognostic is not None:
        payload["relative_prognostic_index"] = _prognostic_block(
            prognostic,
            k_day=fit_dict["k_day"],
            fit_qc=deepcopy(payload["qc"]),
        )
        payload["prognostic_index_disclosure"] = PROGNOSTIC_INDEX_DISCLOSURE
        payload["capability_separation"] = _capability_separation_block()
    for key in FAIL_CLOSED_KEYS:
        payload[key] = None
    enforce_fail_closed(payload, axis.status.value)
    assert_no_identifier_keys(payload, f"/{axis.axis_id}")
    assert_no_prohibited_claims(payload)
    assert_no_forbidden_prognostic_labels(payload)
    for key in FAIL_CLOSED_KEYS:
        if payload.get(key) is not None:
            raise SerializationSafetyError(
                f"{axis.axis_id} leaked a non-null {key} under status {axis.status.value}"
            )
    if prognostic is not None:
        emitted = payload["relative_prognostic_index"]
        if set(emitted) != set(PROSTATE_PROGNOSTIC_BLOCK_KEYS):
            raise SerializationSafetyError(
                "the fail-closed pass mutated the relative_prognostic_index key set"
            )
    return payload
