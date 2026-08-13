"""Fail-closed contract and serializer safety for the v4 kinetics engine.

The single non-negotiable invariant of this release: **nothing in this package
may emit a numeric score or probability.** No axis is separately calibrated, so
``CALIBRATED_AXIS_STATUSES`` is empty and the serializer forces every
fail-closed key to ``None`` on every path.

What IS released for a non-calibrated axis is the raw ``k_day`` together with its
model family, observation count, early window, canonical unit, eligibility, QC
counters, evidence-receipt checksums and RUO scope.
"""
from __future__ import annotations

import re

import pytest

from api.services.tumor_marker_kinetics.models import (
    CALIBRATED_AXIS_STATUSES,
    FAIL_CLOSED_KEYS,
    IDENTIFIER_KEYS,
    RUO_DISCLAIMER,
    TUMOR_MARKER_KINETICS_CONTRACT_VERSION,
    AxisStatus,
)
from api.services.tumor_marker_kinetics.registry import (
    AXIS_CONTRACTS,
    AXIS_IDS,
    AXIS_STATUS,
    LEGACY_AXIS_SUPERSESSION,
    PINNED_RECEIPT_PATHS,
    PROHIBITED_CLAIM_TOKENS,
    axis_contract,
)
from api.services.tumor_marker_kinetics.serializer import (
    SerializationSafetyError,
    assert_no_identifier_keys,
    assert_no_prohibited_claims,
    enforce_fail_closed,
    serialize_axis,
    serialize_axis_contract,
    serialize_fit,
)
from api.services.tumor_marker_kinetics.universal_decay_fitter import (
    fit_first_order_decay,
)

EXPECTED_AXIS_STATUS = {
    "CRC_CEA_KINETICS": "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED",
    "PROSTATE_PSA_KINETICS": "EXTERNALLY_OS_ASSOCIATED",
    "BREAST_CA153_KINETICS": "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER",
    "LUNG_CYFRA_KINETICS": "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER",
}


@pytest.fixture(scope="module")
def contract():
    return serialize_axis_contract()


def _eligible_fit():
    return fit_first_order_decay(
        [0, 14, 28, 42], [100, 60, 35, 20], early_window_end_day=56.0, positive_floor=0.0
    )


def _walk_values(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk_values(value, f"{path}/{key}")
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _walk_values(value, f"{path}[{index}]")
    else:
        yield path, node


# ── Registered axes ───────────────────────────────────────────────────────────
def test_exactly_the_four_mandated_axes_are_registered():
    assert set(AXIS_IDS) == set(EXPECTED_AXIS_STATUS)
    assert set(AXIS_CONTRACTS) == set(EXPECTED_AXIS_STATUS)
    assert AXIS_STATUS == EXPECTED_AXIS_STATUS


@pytest.mark.parametrize("axis_id,status", sorted(EXPECTED_AXIS_STATUS.items()))
def test_axis_status_is_locked(axis_id, status):
    assert AXIS_CONTRACTS[axis_id].status.value == status
    assert serialize_axis(AXIS_CONTRACTS[axis_id])["status"] == status


def test_axis_status_enum_carries_only_evidence_safe_states():
    assert {s.value for s in AxisStatus} == set(EXPECTED_AXIS_STATUS.values())


def test_axis_contract_lookup_rejects_unknown_ids():
    with pytest.raises(KeyError, match="unknown tumor-marker kinetics axis"):
        axis_contract("OVARIAN_CA125_KINETICS")


def test_legacy_axes_map_to_successors_without_being_aliased():
    assert LEGACY_AXIS_SUPERSESSION == {
        "LUNG_LDH_KINETICS": "LUNG_CYFRA_KINETICS",
        "BREAST_MARKER_KINETICS": "BREAST_CA153_KINETICS",
    }
    # The legacy ids are NOT registered as v4 axes.
    for legacy_id in LEGACY_AXIS_SUPERSESSION:
        assert legacy_id not in AXIS_CONTRACTS


# ── Fail-closed core ──────────────────────────────────────────────────────────
def test_no_axis_status_is_calibrated():
    """The whole fail-closed guarantee rests on this set being empty."""
    assert CALIBRATED_AXIS_STATUSES == frozenset()
    for axis in AXIS_CONTRACTS.values():
        assert axis.is_calibrated is False


def test_contract_advertises_an_empty_calibrated_set(contract):
    assert contract["calibrated_axis_statuses"] == []
    assert contract["fail_closed_keys"] == list(FAIL_CLOSED_KEYS)
    assert contract["contract_version"] == TUMOR_MARKER_KINETICS_CONTRACT_VERSION == "v4.0"
    assert contract["ruo"] is True
    assert contract["ruo_scope"] == RUO_DISCLAIMER


@pytest.mark.parametrize("axis_id", sorted(EXPECTED_AXIS_STATUS))
@pytest.mark.parametrize("key", FAIL_CLOSED_KEYS)
def test_every_fail_closed_key_is_null_on_every_axis(contract, axis_id, key):
    assert contract["axes"][axis_id][key] is None


@pytest.mark.parametrize("key", FAIL_CLOSED_KEYS)
def test_every_fail_closed_key_is_null_on_a_fit_payload(key):
    payload = serialize_fit(_eligible_fit(), axis_id="PROSTATE_PSA_KINETICS")
    assert payload[key] is None


def test_enforce_fail_closed_nulls_nested_injected_scores():
    payload = {
        "score": 0.9,
        "nested": {"probability": 0.5, "deeper": [{"risk_score": 1.0}]},
        "k_day": 0.038,
    }
    enforce_fail_closed(payload, "EXTERNALLY_OS_ASSOCIATED")
    assert payload["score"] is None
    assert payload["nested"]["probability"] is None
    assert payload["nested"]["deeper"][0]["risk_score"] is None
    # A legitimate non-score numeric survives.
    assert payload["k_day"] == 0.038


def test_serializer_cannot_be_talked_into_releasing_a_score():
    """Even a caller that pre-populates a score gets a null back."""
    axis = AXIS_CONTRACTS["CRC_CEA_KINETICS"]
    injected = type(axis)(
        axis_id=axis.axis_id,
        label=axis.label,
        tumor=axis.tumor,
        marker_id=axis.marker_id,
        status=axis.status,
        reason=axis.reason,
        released_outputs=axis.released_outputs,
        definition_needed=axis.definition_needed,
        data_needed=axis.data_needed,
        evidence_receipts=axis.evidence_receipts,
        extra={"score": 0.87, "calibrated_probability": 0.61},
    )
    payload = serialize_axis(injected)
    assert payload["score"] is None
    assert payload["calibrated_probability"] is None


def test_serialize_axis_detects_status_drift():
    axis = AXIS_CONTRACTS["BREAST_CA153_KINETICS"]
    drifted = type(axis)(
        axis_id=axis.axis_id,
        label=axis.label,
        tumor=axis.tumor,
        marker_id=axis.marker_id,
        status=AxisStatus.EXTERNALLY_OS_ASSOCIATED,
        reason=axis.reason,
        released_outputs=axis.released_outputs,
        definition_needed=axis.definition_needed,
        data_needed=axis.data_needed,
    )
    with pytest.raises(SerializationSafetyError, match="status drifted"):
        serialize_axis(drifted)


# ── What IS released ──────────────────────────────────────────────────────────
def test_fit_payload_releases_k_day_with_its_full_interpretive_context():
    fit = _eligible_fit()
    payload = serialize_fit(fit, axis_id="PROSTATE_PSA_KINETICS")

    assert payload["kinetics"]["k_day"] == pytest.approx(0.03833793027167849, rel=1e-12)
    assert payload["kinetics"]["k_day_unit"] == "day^-1"
    assert payload["model"]["model_family"] == "FIRST_ORDER_LOG_LINEAR_OLS"
    assert payload["model"]["model_equation"] == "log(marker_t) = intercept - k_day * t_day"
    assert payload["model"]["log_base"] == "natural"
    assert payload["model"]["plateau"] == "fixed_at_zero"
    assert payload["observations"]["n_observations"] == 4
    assert payload["observations"]["minimum_distinct_early_observations"] == 3
    assert payload["early_window"] == {
        "start_day": 0.0,
        "end_day": 56.0,
        "positive_floor": 0.0,
    }
    assert payload["eligibility"]["status"] == "FIT_ELIGIBLE"
    assert payload["eligibility"]["eligible_primary_population"] is True
    assert payload["eligibility"]["scope"] == [
        "positive estimable k_day",
        "survived through the week-15 landmark",
        "complete age and ECOG covariates",
        "TAX327 and VENICE OS anchor",
    ]
    assert payload["qc"]["r_squared"] == pytest.approx(0.9995850299799071, rel=1e-12)
    assert set(payload["qc"]["rejections"]) == {
        "nonfinite_time",
        "nonfinite_value",
        "at_or_below_floor",
        "outside_window",
    }
    assert payload["evidence_receipts"]
    assert payload["ruo"] is True
    assert payload["ruo_scope"] == RUO_DISCLAIMER
    assert payload["patient_identifiers_persisted"] is False
    assert payload["credentials_persisted"] is False
    assert payload["axis_status"] == "EXTERNALLY_OS_ASSOCIATED"


def test_nondeclining_fit_serializes_with_null_estimates_and_no_score():
    fit = fit_first_order_decay(
        [0, 14, 28], [10, 20, 40], early_window_end_day=56.0, positive_floor=0.0
    )
    payload = serialize_fit(fit, axis_id="CRC_CEA_KINETICS")
    assert payload["eligibility"]["status"] == "NONDECLINING"
    assert payload["eligibility"]["eligible_primary_population"] is False
    assert payload["kinetics"]["k_day"] <= 0
    assert payload["score"] is None


def test_qc_receipt_is_attached_when_supplied():
    payload = serialize_fit(
        _eligible_fit(),
        axis_id="CRC_CEA_KINETICS",
        qc_receipt={"n_rows_input": 4, "n_rows_normalized": 4},
    )
    assert payload["qc"]["normalization_receipt"]["n_rows_input"] == 4


# ── Evidence pinning ──────────────────────────────────────────────────────────
def test_every_axis_pins_the_shared_axis_evidence_state_receipt(contract):
    for axis_id in AXIS_IDS:
        receipts = contract["axes"][axis_id]["evidence_receipts"]
        assert receipts, f"{axis_id} has no evidence receipts"
        ids = {r["receipt_id"] for r in receipts}
        assert "zeta_core_v4_axis_evidence_state_v1" in ids
        for receipt in receipts:
            assert re.fullmatch(r"[0-9a-f]{64}", receipt["sha256"]), receipt
            assert receipt["repository"] == "fjkiani/Brenus"


def test_axis_evidence_state_receipt_checksum_is_the_frozen_value(contract):
    receipt = next(
        r
        for r in contract["axes"]["CRC_CEA_KINETICS"]["evidence_receipts"]
        if r["receipt_id"] == "zeta_core_v4_axis_evidence_state_v1"
    )
    assert receipt["sha256"] == (
        "c538e5408b25c3935fa6d93745e86514a1d69fc5ed93e7e95526998fec21a286"
    )


# ── CRC: prognostic association, failed calibration gate ──────────────────────
def test_crc_reports_the_failed_response_calibration_gate_alongside_the_association(
    contract,
):
    crc = contract["axes"]["CRC_CEA_KINETICS"]
    assert crc["status"] == "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED"
    assert crc["response_calibration_gate_status"] == "NOT_YET_CALIBRATED"
    assert crc["response_calibration_gate_pass"] is False
    assert crc["implementation_state"] == "VALIDATION_FIT_QC_ONLY"
    assert crc["released_outputs"] == ["k_day", "fit_qc"]
    assert crc["biomarker"] == "CEA"


def test_crc_legacy_two_point_mode_is_declared_separate_and_in_weeks(contract):
    legacy = contract["axes"]["CRC_CEA_KINETICS"]["legacy_two_point_mode"]
    assert legacy["separate_from_primary_model"] is True
    assert legacy["rate_unit"] == "week^-1"
    assert "not named k_day" in legacy["note"]


# ── Prostate: externally OS-associated, NOT algorithm-validated ───────────────
def test_prostate_label_is_externally_os_associated_with_four_qualifiers(contract):
    psa = contract["axes"]["PROSTATE_PSA_KINETICS"]
    assert psa["status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert psa["label_qualifiers"] == [
        "prostate PSA early-decline proxy",
        "week-15 landmark population",
        "not a calibrated survival probability",
        "A1-RSE precision gate failed: 66.5% vs 80%",
    ]
    assert psa["implementation_state"] == "OS_ANCHORED_EARLY_DECLINE_PROXY"
    assert psa["released_outputs"] == ["k_day", "fit_qc"]
    assert psa["biomarker"] == "PSA"


def test_prostate_external_effect_estimates_are_preserved_exactly(contract):
    external = contract["axes"]["PROSTATE_PSA_KINETICS"]["external_os_association"]
    assert external["cohort_counts"] == {
        "TAX327": {"n": 166, "events": 77},
        "VENICE": {"n": 446, "events": 296},
    }
    z = external["external_only_z_rank"]
    assert z["HR"] == 0.8413191567940249
    assert z["ci_low"] == 0.7527094614749995
    assert z["ci_high"] == 0.9403600722668988
    assert z["p"] == 0.0023430274966805002
    assert external["effect_scale"] == (
        "per within-trial inverse-normal midrank unit of k_day"
    )


def test_prostate_precision_gate_failure_is_carried_verbatim(contract):
    gate = contract["axes"]["PROSTATE_PSA_KINETICS"]["precision_gate"]
    assert gate == {
        "gate": "A1-RSE",
        "requirement_pct": 80.0,
        "observed_pct": 66.5,
        "passed": False,
        "frozen_boundary_statement": "FAILED at 66.5% with RSE<0.5; unchanged",
    }


def test_prostate_eligibility_restrictions_are_preserved(contract):
    psa = contract["axes"]["PROSTATE_PSA_KINETICS"]
    assert psa["eligibility_scope"] == [
        "positive estimable k_day",
        "survived through the week-15 landmark",
        "complete age and ECOG covariates",
        "TAX327 and VENICE OS anchor",
    ]
    assert "ECOG" in psa["excluded_from_confirmatory_cox"]["TROPIC"]


def test_algorithm_validated_survives_only_inside_the_supersession_block(contract):
    psa = dict(contract["axes"]["PROSTATE_PSA_KINETICS"])
    superseded = psa.pop("superseded_upstream_promotion")
    assert superseded["verdict"] == (
        "ALGORITHM_VALIDATED_PROSTATE_PSA_PROXY_OS_ANCHORED_EARLY_DECLINE"
    )
    assert "ALGORITHM-VALIDATED" in superseded["label"]
    assert "overstates" in superseded["superseded_because"]
    blob = str(psa).upper().replace("-", "_")
    assert "ALGORITHM_VALIDATED" not in blob


def test_no_axis_outside_prostate_supersession_claims_validation(contract):
    for axis_id, axis in contract["axes"].items():
        scrubbed = dict(axis)
        scrubbed.pop("superseded_upstream_promotion", None)
        blob = str(scrubbed).upper().replace("-", "_")
        assert "ALGORITHM_VALIDATED" not in blob, axis_id
        assert "CLINICALLY_VALIDATED" not in blob, axis_id


# ── Breast and lung stay unimplemented ────────────────────────────────────────
@pytest.mark.parametrize("axis_id", ["BREAST_CA153_KINETICS", "LUNG_CYFRA_KINETICS"])
def test_unimplemented_axes_release_nothing(contract, axis_id):
    axis = contract["axes"][axis_id]
    assert axis["status"] == "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER"
    assert axis["released_outputs"] == []
    assert axis["claim_boundary"] == "No numerical activation."
    assert axis["implementation_state"] == "NO_QUALIFYING_RELEASED_DATA"
    assert axis["score"] is None


def test_breast_inventory_names_both_analytes_as_absent(contract):
    axis = contract["axes"]["BREAST_CA153_KINETICS"]
    assert axis["released_inventory_result"] == (
        "Neither CA15-3 nor CA27-29 was detected in the 17 target breast caslibs."
    )
    assert axis["separate_markers_not_aliased"] == ["CA15_3", "CA27_29"]


def test_lung_inventory_names_all_three_analytes_as_absent(contract):
    axis = contract["axes"]["LUNG_CYFRA_KINETICS"]
    assert axis["released_inventory_result"] == (
        "CYFRA 21-1, NSE, and ProGRP were not detected in the 9 NSCLC and 6 SCLC "
        "target caslibs."
    )
    assert axis["separate_markers_not_aliased"] == ["CYFRA21_1", "NSE", "PROGRP"]


# ── Identifier and claim scanners ─────────────────────────────────────────────
def test_no_identifier_key_appears_anywhere_in_the_contract(contract):
    assert_no_identifier_keys(contract)


def test_no_identifier_key_appears_anywhere_in_a_fit_payload():
    payload = serialize_fit(
        _eligible_fit(),
        axis_id="CRC_CEA_KINETICS",
        qc_receipt={"n_rows_input": 4, "n_patients_normalized": 1},
    )
    assert_no_identifier_keys(payload)


@pytest.mark.parametrize("identifier", sorted(IDENTIFIER_KEYS))
def test_identifier_scanner_catches_each_denied_key(identifier):
    with pytest.raises(SerializationSafetyError, match="patient identifier"):
        assert_no_identifier_keys({"outer": [{"inner": {identifier: "X"}}]})


def test_prohibited_claim_scanner_catches_the_unsupported_crc_headline():
    for token in ("0.726", "2.7e-50", "1,554", "0.045"):
        with pytest.raises(SerializationSafetyError, match="prohibited claim"):
            assert_no_prohibited_claims({"headline": f"AUROC {token}"})


def test_prohibited_claim_scanner_catches_path_b_case_insensitively():
    for variant in ("PATH B", "path b", "Path B"):
        with pytest.raises(SerializationSafetyError, match="prohibited claim"):
            assert_no_prohibited_claims({"formula": variant})


def test_prohibited_claim_scanner_does_not_false_positive_on_longer_numbers():
    """0.04507 is a legitimate value and must not trip the 0.045 token."""
    assert_no_prohibited_claims({"ece": 0.04507, "text": "0.04507", "hr": 0.7265432})
    assert_no_prohibited_claims({"n": 11554, "m": "1,5540"})


def test_prohibited_tokens_are_absent_from_the_shipped_contract(contract):
    assert_no_prohibited_claims(contract)
    blob = str(contract)
    for token in PROHIBITED_CLAIM_TOKENS:
        if token == "PATH B":
            assert "PATH B" not in blob.upper()


def test_no_transient_patient_key_leaks_into_a_serialized_fit():
    payload = serialize_fit(_eligible_fit(), axis_id="PROSTATE_PSA_KINETICS")
    for path, value in _walk_values(payload):
        assert "patient_key" not in path
        assert value != "SUBJ-0001"


# ── Structural completeness ───────────────────────────────────────────────────
@pytest.mark.parametrize("axis_id", sorted(EXPECTED_AXIS_STATUS))
def test_each_serialized_axis_carries_the_required_disclosure_fields(contract, axis_id):
    axis = contract["axes"][axis_id]
    for field in (
        "axis_id",
        "status",
        "label",
        "tumor",
        "biomarker",
        "reason",
        "released_outputs",
        "definition_needed",
        "data_needed",
        "evidence_receipts",
        "ruo",
        "ruo_scope",
        "contract_version",
        "status_derivation" if axis_id in ("CRC_CEA_KINETICS", "PROSTATE_PSA_KINETICS") else "reason",
    ):
        assert field in axis, f"{axis_id} missing {field}"
    assert axis["ruo"] is True
    assert axis["contract_version"] == "v4.0"
    assert isinstance(axis["reason"], str) and axis["reason"].strip()


def test_contract_is_json_serializable_and_stable(contract):
    import json

    first = json.dumps(contract, sort_keys=True)
    second = json.dumps(serialize_axis_contract(), sort_keys=True)
    assert first == second
    assert json.loads(first)["axes"].keys() == contract["axes"].keys()


# ---------------------------------------------------------------------------
# Evidence receipt path pinning
#
# A receipt is only a chain of custody if the recorded path actually resolves
# in the evidence repository. A stale path silently breaks auditability while
# every checksum still "matches", so the exact repository-relative path of
# every pinned receipt is locked here.
# ---------------------------------------------------------------------------

EXPECTED_RECEIPT_PATHS = {
    "zeta_core_v4_axis_evidence_state_v1":
        "clinical_validation/universal_kinetics/receipts/"
        "zeta_core_v4_axis_evidence_state_v1.json",
    "crc_cea_adam_landmark_validation":
        "clinical_validation/universal_kinetics/receipts/"
        "crc_cea_adam_landmark_validation.json",
    "crc_cea_legacy_ols_landmark_validation":
        "clinical_validation/universal_kinetics/receipts/"
        "crc_cea_legacy_ols_landmark_validation.json",
    "crc_legacy_reconstruction":
        "clinical_validation/universal_kinetics/receipts/"
        "crc_legacy_reconstruction.json",
    "prostate_cox_anchor_verification":
        "clinical_validation/universal_kinetics/receipts/"
        "prostate_cox_anchor_verification.json",
    "prostate_universal_fitter_bridge":
        "clinical_validation/universal_kinetics/receipts/"
        "prostate_universal_fitter_bridge.json",
    # Frozen upstream Cox receipt; deliberately outside EVIDENCE_DIR.
    "kelim_multicohort_rank_cox":
        "clinical_validation/kelim/kelim_multicohort_rank_cox.json",
}


def test_pinned_receipt_paths_match_the_locked_manifest():
    """Every pinned receipt path is exactly the audited repository path."""
    assert dict(PINNED_RECEIPT_PATHS) == EXPECTED_RECEIPT_PATHS


def test_every_referenced_receipt_appears_in_the_pinned_path_lock():
    """No axis may cite a receipt whose path was never audited."""
    pinned = dict(PINNED_RECEIPT_PATHS)
    for axis_id, contract in AXIS_CONTRACTS.items():
        for ref in contract.evidence_receipts:
            assert ref.receipt_id in pinned, (
                f"{axis_id} cites unpinned receipt {ref.receipt_id!r}"
            )
            assert ref.path == pinned[ref.receipt_id], (
                f"{axis_id} receipt {ref.receipt_id!r} path drifted: "
                f"{ref.path!r} != {pinned[ref.receipt_id]!r}"
            )


def test_pinned_receipt_paths_are_repository_relative_and_well_formed():
    """Paths must be relative, POSIX, .json, and free of traversal."""
    for receipt_id, path in PINNED_RECEIPT_PATHS:
        assert not path.startswith("/"), f"{receipt_id}: path must be relative"
        assert "\\" not in path, f"{receipt_id}: path must use POSIX separators"
        assert ".." not in path.split("/"), f"{receipt_id}: no parent traversal"
        assert path.endswith(".json"), f"{receipt_id}: receipts are JSON"
        assert path == path.strip(), f"{receipt_id}: no surrounding whitespace"


def test_pinned_receipt_ids_and_paths_are_unique():
    """A duplicated id or path would make the audit trail ambiguous."""
    ids = [r for r, _ in PINNED_RECEIPT_PATHS]
    paths = [p for _, p in PINNED_RECEIPT_PATHS]
    assert len(ids) == len(set(ids)), "duplicate pinned receipt id"
    assert len(paths) == len(set(paths)), "duplicate pinned receipt path"
