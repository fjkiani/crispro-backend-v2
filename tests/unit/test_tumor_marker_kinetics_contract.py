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
    ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES,
    CALIBRATED_AXIS_STATUSES,
    FAIL_CLOSED_KEYS,
    FORBIDDEN_PROGNOSTIC_LABELS,
    IDENTIFIER_KEYS,
    PROGNOSTIC_INDEX_AXIS_STATUSES,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    RUO_DISCLAIMER,
    TREATMENT_PREDICTIVE_AXIS_STATUSES,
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
    # v4: the prostate axis now also releases the relative prognostic index, so
    # the authorized set is the 13 documented fields -- and nothing else.
    assert psa["released_outputs"] == list(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS)
    assert psa["released_outputs"][:2] == ["k_day", "fit_qc"]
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


# ══════════════════════════════════════════════════════════════════════════════
# ZETA-CORE v4: capability separation, the prognostic block, and label hygiene
#
# The release adds ONE new capability (an externally OS-associated RELATIVE
# prognostic index on the prostate PSA axis) and must make it impossible to
# confuse that with the two capabilities it does NOT have: absolute-risk
# calibration and treatment prediction. The tests below hold the boundary from
# three sides — the contract, the serializer entry point, and the emitted wire
# block.
# ══════════════════════════════════════════════════════════════════════════════
from api.services.tumor_marker_kinetics.models import (  # noqa: E402
    BAND_STABILITY_GATE_OBSERVED,
    BAND_STABILITY_GATE_REQUIRED,
    BAND_STATUS_UNSTABLE,
    BAND_SUPPRESSION_STATEMENT,
    COEFFICIENT_INTERVAL_STATEMENT,
    EXPLORATORY_BAND_DEFINITION_STATUS,
    FIT_PRECISION_SEMANTICS,
    LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED,
    LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED,
    PROGNOSTIC_BLOCK_METADATA_KEYS,
    RELATIVE_PROGNOSTIC_BAND_SEMANTICS,
    exploratory_band_definition,
)
from api.services.tumor_marker_kinetics.prognostic_index import (  # noqa: E402
    compute_relative_prognostic_index,
    exploratory_relative_prognostic_band,
)
from api.services.tumor_marker_kinetics.serializer import (  # noqa: E402
    assert_capability_separation,
    assert_no_forbidden_prognostic_labels,
)

#: Claim-shaped phrasings that must never describe a patient in this release.
#: ``Therapy-Fit`` as an API *surface* name is a separate matter and is asserted
#: explicitly below.
BANNED_CLAIM_PHRASINGS = (
    "calibrated risk",
    "clinical triage",
    "therapy fit",
    "therapy_fit",
    "treatment guidance",
    "triage_band",
)

TIERS = ("relative_prognostic_index", "absolute_risk_calibrated", "treatment_predictive")


def _prognostic_fit(**overrides):
    kwargs = dict(k_day=_eligible_fit().k_day, landmark_confirmed=True)
    kwargs.update(overrides)
    return compute_relative_prognostic_index(**kwargs)


class _OutOfRangeCDF:
    """Minimal stub whose CDF escapes (0, 1) so INVALID_CDF_OUTPUT is reachable.

    Contract A removed the landmark refusal, so this is now the construction used
    to drive the serializer's refused path from the contract tests.
    """

    epsilon = 1e-12
    artifact_version = "v1"
    content_sha256 = "stub"
    validated_population_scope = "stub"

    def __init__(self, value):
        self._value = value

    def percentile(self, _k_day):
        return self._value


def _prostate_payload(**overrides):
    return serialize_fit(
        _eligible_fit(), axis_id="PROSTATE_PSA_KINETICS", prognostic=_prognostic_fit(**overrides)
    )


# ── Capability separation ─────────────────────────────────────────────────────
def test_contract_separates_exactly_three_capability_tiers(contract):
    assert set(contract["capability_separation"]) == set(TIERS)


def test_only_the_relative_prognostic_tier_is_available_in_this_release(contract):
    tiers = contract["capability_separation"]
    assert "status" not in tiers["relative_prognostic_index"]
    for absent in ("absolute_risk_calibrated", "treatment_predictive"):
        assert tiers[absent]["status"] == "NOT_AVAILABLE_IN_THIS_RELEASE"
        assert tiers[absent]["authorized_axis_statuses"] == []
        assert tiers[absent]["blocking_gap"]


def test_the_absolute_risk_tier_names_the_missing_baseline_hazard(contract):
    gap = contract["capability_separation"]["absolute_risk_calibrated"]["blocking_gap"]
    assert "baseline hazard" in gap and "calibration gate" in gap


def test_the_treatment_predictive_tier_names_the_comparator_arm_limitation(contract):
    gap = contract["capability_separation"]["treatment_predictive"]["blocking_gap"]
    assert "comparator" in gap and "interaction" in gap


def test_the_prognostic_tier_authorizes_only_the_externally_associated_status(contract):
    tier = contract["capability_separation"]["relative_prognostic_index"]
    assert tier["authorized_axis_statuses"] == ["EXTERNALLY_OS_ASSOCIATED"]
    assert PROGNOSTIC_INDEX_AXIS_STATUSES == frozenset({AxisStatus.EXTERNALLY_OS_ASSOCIATED})
    assert tier["released_outputs_prostate_psa"] == list(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS)
    assert tier["disclosure"] == PROGNOSTIC_INDEX_DISCLOSURE
    assert tier["band_semantics"] == RELATIVE_PROGNOSTIC_BAND_SEMANTICS


def test_the_prognostic_tier_describes_a_relative_hazard_not_a_probability(contract):
    meaning = contract["capability_separation"]["relative_prognostic_index"]["meaning"]
    assert "relative to a reference patient at z_rank = 0" in meaning
    assert "probability" not in meaning.lower()


def test_capability_separation_guard_passes_on_the_shipped_configuration():
    assert assert_capability_separation() is None


@pytest.mark.parametrize(
    "attribute",
    ["CALIBRATED_AXIS_STATUSES", "ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES",
     "TREATMENT_PREDICTIVE_AXIS_STATUSES"],
)
def test_capability_separation_guard_fires_if_an_absent_tier_is_populated(
    monkeypatch, attribute
):
    import api.services.tumor_marker_kinetics.serializer as ser

    monkeypatch.setattr(
        ser, attribute, frozenset({AxisStatus.EXTERNALLY_OS_ASSOCIATED}), raising=True
    )
    with pytest.raises(SerializationSafetyError):
        ser.assert_capability_separation()


def test_the_prognostic_tier_cannot_be_widened_to_a_second_axis(monkeypatch):
    """Widening the authorized *status* set still does not authorize a second axis.

    ``assert_capability_separation`` deliberately does not police
    ``PROGNOSTIC_INDEX_AXIS_STATUSES``; that set is legitimately non-empty in this
    release. The defense that matters is the hard-coded axis-identity gate inside
    ``serialize_fit``, which is evaluated *before* the status gate and is not
    reachable from configuration. Proven by widening the status set to admit the
    CRC axis status and showing CRC is still refused, by axis, not by status.
    """
    import api.services.tumor_marker_kinetics.serializer as ser

    crc_status = axis_contract("CRC_CEA_KINETICS").status
    monkeypatch.setattr(
        ser,
        "PROGNOSTIC_INDEX_AXIS_STATUSES",
        frozenset({AxisStatus.EXTERNALLY_OS_ASSOCIATED, crc_status}),
    )
    assert crc_status in ser.PROGNOSTIC_INDEX_AXIS_STATUSES  # the widening took effect
    with pytest.raises(SerializationSafetyError, match="not authorized for CRC_CEA_KINETICS"):
        ser.serialize_fit(
            _eligible_fit(), axis_id="CRC_CEA_KINETICS", prognostic=_prognostic_fit()
        )


def test_the_status_gate_refuses_the_prostate_axis_once_deauthorized(monkeypatch):
    """The second gate is reachable and fires: an empty status set blocks prostate."""
    import api.services.tumor_marker_kinetics.serializer as ser

    monkeypatch.setattr(ser, "PROGNOSTIC_INDEX_AXIS_STATUSES", frozenset())
    with pytest.raises(SerializationSafetyError, match="not authorized to carry"):
        ser.serialize_fit(
            _eligible_fit(), axis_id="PROSTATE_PSA_KINETICS", prognostic=_prognostic_fit()
        )


# ── Forbidden label hygiene ───────────────────────────────────────────────────
def test_the_forbidden_label_vocabulary_is_the_locked_ten():
    assert len(FORBIDDEN_PROGNOSTIC_LABELS) == 10
    assert set(FORBIDDEN_PROGNOSTIC_LABELS) == {
        "triage_band", "triage band", "clinical triage", "clinical risk", "low risk",
        "high risk", "favorable prognosis", "treatment priority", "treatment guidance",
        "calibrated risk",
    }


@pytest.mark.parametrize("label", sorted(FORBIDDEN_PROGNOSTIC_LABELS))
def test_the_forbidden_label_scanner_catches_each_banned_phrasing(label):
    with pytest.raises(SerializationSafetyError, match="forbidden"):
        assert_no_forbidden_prognostic_labels({"band": f"prefix {label} suffix"})


@pytest.mark.parametrize("label", sorted(FORBIDDEN_PROGNOSTIC_LABELS))
def test_the_forbidden_label_scanner_catches_a_banned_key_name(label):
    """Keys are scanned, not only values."""
    with pytest.raises(SerializationSafetyError, match="forbidden"):
        assert_no_forbidden_prognostic_labels({label: "x"})


@pytest.mark.parametrize("label", sorted(FORBIDDEN_PROGNOSTIC_LABELS))
@pytest.mark.parametrize("separator", ["_", "-"])
def test_the_scanner_catches_separator_styled_evasions(label, separator):
    """``clinical_risk`` and ``low-risk`` must not pass on styling alone.

    The second, separator-normalized pass exists precisely so a forbidden phrase
    cannot be smuggled in as an underscored or hyphenated identifier.
    """
    styled = label.replace(" ", separator).replace("_", separator)
    # A styled phrase embedded in surrounding text is a claim and is always
    # caught, including ``treatment_priority``, whose exemption requires an exact
    # whole-string self-reference.
    with pytest.raises(SerializationSafetyError, match="forbidden"):
        assert_no_forbidden_prognostic_labels({"band": f"prefix {styled} suffix"})
    if styled in FAIL_CLOSED_KEYS:
        # The one documented collision: standing alone this names the mandated
        # fail-closed key, so it is exempt by design. Asserted here so the
        # carve-out stays visible instead of looking like a scanner miss.
        assert assert_no_forbidden_prognostic_labels({styled: None}) is None
        return
    with pytest.raises(SerializationSafetyError, match="forbidden"):
        assert_no_forbidden_prognostic_labels({styled: "x"})


@pytest.mark.parametrize("key", sorted(FAIL_CLOSED_KEYS))
def test_the_scanner_exempts_the_mandated_fail_closed_key_names(key):
    """Every fail-closed key must survive the scan as a null placeholder.

    ``treatment_priority`` is simultaneously a forbidden *phrase* and a mandated
    fail-closed *key*. The separator-normalized pass exempts exact fail-closed key
    tokens, so the null placeholder that proves the capability is refused does not
    itself trip the guard. Without this carve-out no payload could serialize.
    """
    assert assert_no_forbidden_prognostic_labels({key: None}) is None


def test_the_fail_closed_exemption_is_scoped_to_exact_key_tokens():
    """The exemption must not become a blanket bypass for the phrase."""
    with pytest.raises(SerializationSafetyError, match="treatment priority"):
        assert_no_forbidden_prognostic_labels({"note": "treatment priority is high"})
    with pytest.raises(SerializationSafetyError, match="treatment priority"):
        assert_no_forbidden_prognostic_labels({"treatment_priority_band": "x"})
    # Exact self-reference is exempt in BOTH positions: the null key placeholder
    # and the ``fail_closed_keys`` manifest entry that names the refused key.
    assert assert_no_forbidden_prognostic_labels({"treatment_priority": None}) is None
    assert (
        assert_no_forbidden_prognostic_labels({"fail_closed_keys": ["treatment_priority"]})
        is None
    )
    # Any surrounding text turns naming into claiming.
    for claim in ("treatment_priority high", "the treatment-priority is high"):
        with pytest.raises(SerializationSafetyError, match="treatment priority"):
            assert_no_forbidden_prognostic_labels({"note": claim})


def test_no_forbidden_label_appears_anywhere_in_the_shipped_contract(contract):
    assert assert_no_forbidden_prognostic_labels(contract) is None


def test_no_banned_claim_phrasing_appears_in_a_prognostic_payload():
    """The only ``therapy_fit`` token in the payload is the mandated null key.

    ``therapy_fit_score`` must be present-and-``None`` (that is the fail-closed
    proof), so the claim scan is run over everything *except* the fail-closed key
    names, and separately over the prognostic block itself.
    """
    payload = _prostate_payload()
    for key in FAIL_CLOSED_KEYS:
        assert key in payload and payload[key] is None
    scanned = {k: v for k, v in payload.items() if k not in FAIL_CLOSED_KEYS}
    text = str(scanned).lower()
    assert [p for p in BANNED_CLAIM_PHRASINGS if p in text] == []
    block_text = str(payload["relative_prognostic_index"]).lower()
    assert [p for p in BANNED_CLAIM_PHRASINGS if p in block_text] == []


def test_therapy_fit_survives_only_as_a_surface_name_and_an_explicit_negation(contract):
    """``Therapy-Fit`` is the pre-existing API namespace, never a patient claim."""
    hits = []
    for path, value in _walk_values(contract):
        if isinstance(value, str) and "therapy-fit" in value.lower():
            hits.append((path, value))
    assert hits, "the pre-existing Therapy-Fit surface labels disappeared"
    for path, value in hits:
        assert path.endswith("/label") or "no therapy-fit score" in value.lower(), (
            path,
            value,
        )


# ── The emitted prognostic block ──────────────────────────────────────────────
def test_the_prostate_fit_payload_carries_the_forty_three_key_prognostic_block():
    block = _prostate_payload()["relative_prognostic_index"]
    assert set(block) == set(PROSTATE_PROGNOSTIC_BLOCK_KEYS)
    assert len(block) == 43
    assert len(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) == 26
    assert len(PROGNOSTIC_BLOCK_METADATA_KEYS) == 17
    # CONTRACT A additions are on the wire, so a consumer can read which
    # contract produced the response instead of inferring it.
    for added in (
        "landmark_scope_annotation",
        "release_contract",
        "refusal_boundary_statement",
        "three_observation_disclosure",
    ):
        assert added in block, added
    assert block["release_contract"] == "CONTRACT_A_RUO_SCIENTIFIC_WITHHOLDING"
    assert set(PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS) < set(block)
    assert set(PROGNOSTIC_BLOCK_METADATA_KEYS) < set(block)
    # D3: the retired patient-level-sounding name is gone from the wire entirely.
    assert "relative_hazard_multiplier_ci" not in block
    # D2/D3/D5/D8: every v4 addition is actually on the wire.
    for added in (
        "coefficient_conditional_relative_hazard_interval",
        "band_status",
        "band_gate_observed",
        "band_gate_required",
        "band_gate_pass",
        "exploratory_band_definition",
        "band_suppression_statement",
        "interval_semantics",
        "fit_precision_status",
        "fit_precision_semantics",
        "fit_precision_design",
        "k_day_uncertainty_interval",
        "percentile_uncertainty_interval",
        "multiplier_uncertainty_interval",
        "decline_sign_stability",
        "boundary_crossing_probability",
        "landmark_scope_source",
        "landmark_scope_verified",
        "landmark_scope_statement",
    ):
        assert added in block, added


def test_the_prostate_fit_payload_states_eligibility_and_the_frozen_coefficient():
    block = _prostate_payload()["relative_prognostic_index"]
    assert block["eligible"] is True
    assert block["ineligible_reason"] is None
    assert block["beta"] == -0.17278419421744848
    assert block["beta_standard_error"] == 0.05678256010479415
    assert block["reference_z_rank"] == 0.0
    # D2: the categorical band is suppressed on the ELIGIBLE path too. The
    # failed gate is reported as data, and the quartile mapping survives only as
    # a module-level exploratory helper that the payload never applies.
    assert block["relative_prognostic_band"] is None
    assert block["band_status"] == BAND_STATUS_UNSTABLE == "UNSTABLE_NOT_FOR_RENDERING"
    assert block["band_gate_observed"] == BAND_STABILITY_GATE_OBSERVED == 0.6662
    assert block["band_gate_required"] == BAND_STABILITY_GATE_REQUIRED == 0.90
    assert block["band_gate_pass"] is False
    assert block["exploratory_band_definition"] == exploratory_band_definition()
    assert (
        block["exploratory_band_definition"]["status"]
        == EXPLORATORY_BAND_DEFINITION_STATUS
        == "EXPLORATORY_ONLY_NOT_FOR_RENDERING"
    )
    assert (
        exploratory_relative_prognostic_band(block["reference_percentile"])
        == "LOWER_RELATIVE_HAZARD"
    )
    assert block["relative_hazard_multiplier"] < 1.0
    assert block["evidence_status"] == "EXTERNALLY_OS_ASSOCIATED"


def test_the_prognostic_block_repeats_the_disclosure_and_band_semantics():
    payload = _prostate_payload()
    assert payload["prognostic_index_disclosure"] == PROGNOSTIC_INDEX_DISCLOSURE
    assert payload["relative_prognostic_index"]["disclosure"] == PROGNOSTIC_INDEX_DISCLOSURE
    assert (
        payload["relative_prognostic_index"]["band_semantics"]
        == RELATIVE_PROGNOSTIC_BAND_SEMANTICS
    )
    for phrase in (
        "Exploratory definition only",
        "band stability gate failed",
        "no categorical band is emitted",
        "none may be reconstructed from reference_percentile",
    ):
        assert phrase in RELATIVE_PROGNOSTIC_BAND_SEMANTICS, phrase
    block = payload["relative_prognostic_index"]
    assert block["band_suppression_statement"] == BAND_SUPPRESSION_STATEMENT
    assert "suppressed because its prespecified stability gate failed" in (
        block["band_suppression_statement"]
    )
    # D3: the interval carries its coefficient-only scope statement verbatim.
    assert block["interval_semantics"] == COEFFICIENT_INTERVAL_STATEMENT
    assert (
        "propagates Cox coefficient uncertainty only" in block["interval_semantics"]
    )
    assert (
        "does not include uncertainty in the patient's PSA-rate fit, reference "
        "CDF or assay measurements" in block["interval_semantics"]
    )
    assert block["fit_precision_semantics"] == FIT_PRECISION_SEMANTICS


def test_the_prognostic_block_carries_fit_qc_without_gating_on_it():
    block = _prostate_payload()["relative_prognostic_index"]
    assert set(block["fit_qc"]) >= {"r_squared", "k_relative_standard_error", "rejections"}
    # Mutating the copy must not reach back into the payload's own qc section.
    block["fit_qc"]["r_squared"] = None
    assert _prostate_payload()["qc"]["r_squared"] is not None


def test_a_prostate_payload_with_a_prognostic_block_still_nulls_every_fail_closed_key():
    payload = _prostate_payload()
    for key in FAIL_CLOSED_KEYS:
        assert payload[key] is None, key


def test_the_prostate_axis_still_serializes_without_a_prognostic_block():
    payload = serialize_fit(_eligible_fit(), axis_id="PROSTATE_PSA_KINETICS")
    assert "relative_prognostic_index" not in payload
    assert "capability_separation" not in payload
    assert payload["kinetics"]["k_day"] == pytest.approx(0.03833793027167849, rel=1e-12)


@pytest.mark.parametrize(
    "axis_id", ["CRC_CEA_KINETICS", "BREAST_CA153_KINETICS", "LUNG_CYFRA_KINETICS"]
)
def test_no_other_axis_may_carry_a_relative_prognostic_index(axis_id):
    with pytest.raises(SerializationSafetyError, match="not authorized"):
        serialize_fit(_eligible_fit(), axis_id=axis_id, prognostic=_prognostic_fit())


@pytest.mark.parametrize(
    "axis_id", ["CRC_CEA_KINETICS", "BREAST_CA153_KINETICS", "LUNG_CYFRA_KINETICS"]
)
def test_the_non_prostate_payloads_carry_no_prognostic_surface(axis_id):
    payload = serialize_fit(_eligible_fit(), axis_id=axis_id)
    for key in ("relative_prognostic_index", "prognostic_index_disclosure",
                "capability_separation"):
        assert key not in payload


@pytest.mark.parametrize(
    "overrides,reason",
    [
        # CONTRACT A: the two landmark rows are gone; an unverified scope is an
        # annotation. What replaces them is the reference-artifact fault, which
        # is a genuine refusal and reaches the same serializer path.
        (dict(reference=_OutOfRangeCDF(1.5)), "INVALID_CDF_OUTPUT"),
        (dict(k_day=None), "INVALID_MARKER_VALUE"),
        (dict(k_day=-1.0), "NONPOSITIVE_DECLINE_RATE"),
        (dict(rate_unit="week^-1"), "INCOMPATIBLE_RATE_UNIT"),
        (dict(fit_status="NONDECLINING"), "NONPOSITIVE_DECLINE_RATE"),
        (dict(fit_status="INSUFFICIENT_OBSERVATIONS"), "INSUFFICIENT_DISTINCT_OBSERVATIONS"),
    ],
)
def test_an_ineligible_index_serializes_with_a_typed_reason_and_no_numbers(overrides, reason):
    block = _prostate_payload(**overrides)["relative_prognostic_index"]
    assert set(block) == set(PROSTATE_PROGNOSTIC_BLOCK_KEYS)
    assert block["eligible"] is False
    assert block["ineligible_reason"] == reason
    for field in ("reference_percentile", "z_rank", "prognostic_log_hazard_index",
                  "relative_hazard_multiplier",
                  "coefficient_conditional_relative_hazard_interval",
                  "relative_prognostic_band", "reference_artifact_version",
                  "reference_artifact_sha256", "validated_population_scope",
                  "percentile_uncertainty_interval",
                  "multiplier_uncertainty_interval"):
        assert block[field] is None, field
    assert "relative_hazard_multiplier_ci" not in block
    # D2: the failed gate is still reported on a refused path, so a consumer
    # cannot read the absence of band_status as "gate not evaluated".
    assert block["band_status"] == BAND_STATUS_UNSTABLE
    assert block["band_gate_pass"] is False
    assert block["band_gate_observed"] == BAND_STABILITY_GATE_OBSERVED
    assert block["band_suppression_statement"] == BAND_SUPPRESSION_STATEMENT
    assert block["evidence_status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert block["disclosure"] == PROGNOSTIC_INDEX_DISCLOSURE


def test_an_unverified_scope_still_releases_the_raw_rate():
    """CONTRACT A renamed this case: unverified scope, not ineligible index."""
    payload = _prostate_payload(landmark_confirmed=None)
    assert payload["relative_prognostic_index"]["eligible"] is True
    assert payload["kinetics"]["k_day"] == pytest.approx(0.03833793027167849, rel=1e-12)
    assert payload["relative_prognostic_index"]["k_day"] == payload["kinetics"]["k_day"]


def test_the_serializer_rejects_a_block_whose_key_set_drifted(monkeypatch):
    import api.services.tumor_marker_kinetics.serializer as ser

    monkeypatch.setattr(
        ser, "PROSTATE_PROGNOSTIC_BLOCK_KEYS", PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    )
    with pytest.raises(SerializationSafetyError, match="drifted from the authorized key set"):
        _prostate_payload()


def test_the_contract_fail_closed_key_list_now_covers_the_treatment_framing_keys(contract):
    keys = contract["fail_closed_keys"]
    assert len(keys) == 10
    assert set(keys) == set(FAIL_CLOSED_KEYS)
    for added in ("predicted_treatment_benefit", "treatment_priority",
                  "treatment_recommendation"):
        assert added in keys


def test_a_prognostic_payload_is_json_serializable_and_stable():
    import json

    payload = _prostate_payload()
    first = json.dumps(payload, sort_keys=True)
    second = json.dumps(_prostate_payload(), sort_keys=True)
    assert first == second
    assert json.loads(first)["relative_prognostic_index"]["eligible"] is True


def test_no_identifier_key_appears_anywhere_in_a_prognostic_payload():
    assert assert_no_identifier_keys(_prostate_payload()) is None


def test_no_prohibited_claim_token_appears_in_a_prognostic_payload():
    assert assert_no_prohibited_claims(_prostate_payload()) is None
