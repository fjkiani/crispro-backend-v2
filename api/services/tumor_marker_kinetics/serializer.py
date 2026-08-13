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
from typing import Any, Dict, List, Mapping, Optional, Sequence

from api.services.tumor_marker_kinetics.models import (
    CALIBRATED_AXIS_STATUSES,
    DecayFit,
    FAIL_CLOSED_KEYS,
    IDENTIFIER_KEYS,
    RUO_DISCLAIMER,
    TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
    AxisContract,
    AxisStatus,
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
        "fail_closed_keys": list(FAIL_CLOSED_KEYS),
        "axes": axes,
    }
    assert_no_identifier_keys(payload)
    assert_no_prohibited_claims(payload)
    return payload


def serialize_fit(
    fit: DecayFit,
    *,
    axis_id: str,
    eligibility_scope: Optional[Sequence[str]] = None,
    qc_receipt: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Serialize one decay fit under an axis, fail-closed.

    Raw ``k_day`` is released with its model family, observation count, early
    window, canonical unit, eligibility, QC counters, evidence receipts and RUO
    scope. No score and no probability are ever emitted.
    """
    axis = axis_contract(axis_id)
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
    for key in FAIL_CLOSED_KEYS:
        payload[key] = None
    enforce_fail_closed(payload, axis.status.value)
    assert_no_identifier_keys(payload, f"/{axis.axis_id}")
    assert_no_prohibited_claims(payload)
    for key in FAIL_CLOSED_KEYS:
        if payload.get(key) is not None:
            raise SerializationSafetyError(
                f"{axis.axis_id} leaked a non-null {key} under status {axis.status.value}"
            )
    return payload
