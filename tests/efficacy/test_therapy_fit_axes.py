"""
Pan-tumor Therapy-Fit axis contract — RUO integrity tests.

These axes extend the SPE / Therapy-Fit contract beyond the ovarian program into
non-ovarian tumor types that authorized comparator-arm data supports. They follow
the same honest-absence discipline as the two mandatory ovarian axes:

  * a first-class, machine-readable key is ALWAYS emitted under provenance.axes;
  * a numeric ``score`` is NEVER fabricated (stays ``None``) until a defined metric
    is calibrated across trials against a frozen, pre-registered holdout.

ZETA-CORE v4 RELABEL (see api/services/tumor_marker_kinetics/):
The two v3 maturity states were too coarse to describe evidence that replicated
across trials without ever being calibrated. Four evidence-safe states are now
locked here, and the score stays ``None`` under every one of them:

  - ``MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED`` (CRC CEA): the
    early-decline rate replicates as a landmark prognostic association across
    independent comparator arms, but the frozen response-calibration gate FAILS.
    The v3 ``NOT_YET_CALIBRATED`` value is retained as ``legacy_status`` and the
    failed gate is carried verbatim as ``response_calibration_gate_status``.
  - ``EXTERNALLY_OS_ASSOCIATED`` (prostate PSA): externally replicated OS
    association among week-15 landmark survivors with a positive estimable
    ``k_day``. This is deliberately NOT ``ALGORITHM_VALIDATED``; that upstream
    promotion is demoted to provenance under ``superseded_upstream_promotion``.
  - ``NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER`` (breast CA 15-3, NSCLC
    CYFRA 21-1): the marker was not detected as a released longitudinal lab
    value, so activating the axis would require fabricating data.
  - ``NOT_IMPLEMENTED`` (retained v3 ``LUNG_LDH_KINETICS`` /
    ``BREAST_MARKER_KINETICS``): kept for backward compatibility and explicitly
    NOT aliased onto the new analyte-specific axes.

No axis payload may carry validated / predictive / clinical overclaim language.
"""
import pytest

from api.services.synthetic_lethality.v3_contract.translate import (
    NOT_IMPLEMENTED_AXES,
    THERAPY_FIT_AXES,
    _not_implemented_axes,
    translate_to_v2_single,
)
from api.services.synthetic_lethality.models import (
    SyntheticLethalityRequest,
    MutationInput,
)

# The pan-tumor Therapy-Fit axes and their locked maturity states.
THERAPY_FIT_AXIS_STATUS = {
    # Zeta-Core v4 analyte-specific kinetics axes.
    "CRC_CEA_KINETICS": "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED",
    "PROSTATE_PSA_KINETICS": "EXTERNALLY_OS_ASSOCIATED",
    "BREAST_CA153_KINETICS": "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER",
    "LUNG_CYFRA_KINETICS": "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER",
    # Retained v3 pan-tumor axes (distinct analytes, never aliased onto the above).
    "LUNG_LDH_KINETICS": "NOT_IMPLEMENTED",
    "BREAST_MARKER_KINETICS": "NOT_IMPLEMENTED",
}
THERAPY_FIT_AXES_NAMES = tuple(THERAPY_FIT_AXIS_STATUS)

#: The four axes owned by the v4 tumor-marker-kinetics engine.
V4_KINETICS_AXES = (
    "CRC_CEA_KINETICS",
    "PROSTATE_PSA_KINETICS",
    "BREAST_CA153_KINETICS",
    "LUNG_CYFRA_KINETICS",
)

#: Retained v3 axis -> the v4 axis that supersedes its intent (NOT an alias).
LEGACY_SUPERSESSION = {
    "LUNG_LDH_KINETICS": "LUNG_CYFRA_KINETICS",
    "BREAST_MARKER_KINETICS": "BREAST_CA153_KINETICS",
}

REQUIRED_FIELDS = ("status", "label", "score", "reason", "definition_needed", "data_needed", "ruo")

#: Every key that must be null on a non-calibrated axis. Imported rather than
#: re-typed so this suite and the service module can never drift apart; the
#: v4 prognostic release added the three treatment-framing keys.
from api.services.tumor_marker_kinetics.models import (  # noqa: E402
    FAIL_CLOSED_KEYS as _SERVICE_FAIL_CLOSED_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS as _PROSTATE_RELEASED_OUTPUTS,
)

FAIL_CLOSED_KEYS = tuple(sorted(_SERVICE_FAIL_CLOSED_KEYS))

EXPECTED_FAIL_CLOSED_KEYS = (
    "calibrated_probability",
    "calibrated_response_probability",
    "calibrated_survival_probability",
    "predicted_treatment_benefit",
    "probability",
    "risk_score",
    "score",
    "therapy_fit_score",
    "treatment_priority",
    "treatment_recommendation",
)

# Forbidden overclaim language — must never appear in any axis payload.
FORBIDDEN_CLAIMS = (
    "clinically validated",
    "predictive biomarker",
    "validated for platinum",
    "validated predictor",
    "clinically actionable",
    "fda approved",
)

#: Unsupported CRC headline metrics that were circulated but are backed by no
#: receipt, plus the prohibited formula-path string.
PROHIBITED_CLAIM_TOKENS = ("0.726", "2.7e-50", "1,554", "path b")


# ── Constant-level invariants ─────────────────────────────────────────────────
def test_the_imported_fail_closed_key_set_is_the_expected_ten():
    """Pin the imported set so it cannot silently shrink.

    ``FAIL_CLOSED_KEYS`` is imported from the service rather than re-typed, which
    keeps this suite from drifting — but it also means a key deleted upstream
    would quietly stop being asserted anywhere below. This node is the tripwire:
    every parametrized fail-closed test derives from the imported tuple, so the
    tuple itself must be pinned against the expected ten.
    """
    assert FAIL_CLOSED_KEYS == EXPECTED_FAIL_CLOSED_KEYS
    assert len(FAIL_CLOSED_KEYS) == 10
    assert len(set(FAIL_CLOSED_KEYS)) == 10
    assert FAIL_CLOSED_KEYS == tuple(sorted(FAIL_CLOSED_KEYS))
    # the three treatment-framing keys added by the v4 prognostic release
    for added in (
        "predicted_treatment_benefit",
        "treatment_priority",
        "treatment_recommendation",
    ):
        assert added in FAIL_CLOSED_KEYS


@pytest.mark.parametrize("axis", THERAPY_FIT_AXES_NAMES)
def test_therapy_fit_axis_declared(axis):
    assert axis in THERAPY_FIT_AXES, f"{axis} missing from Therapy-Fit contract axes"
    entry = THERAPY_FIT_AXES[axis]
    assert entry["status"] == THERAPY_FIT_AXIS_STATUS[axis]
    # Score MUST be null under EVERY maturity state. Neither a single-trial
    # prototype AUROC, a replicated prognostic HR, nor an external OS association
    # is a calibrated, deployable score.
    assert entry["score"] is None, f"{axis} must not carry a fabricated score"
    assert entry["ruo"] is True


@pytest.mark.parametrize("axis", THERAPY_FIT_AXES_NAMES)
def test_therapy_fit_axis_has_all_required_fields(axis):
    entry = THERAPY_FIT_AXES[axis]
    for field in REQUIRED_FIELDS:
        assert field in entry, f"{axis} missing required field '{field}'"
        if field in ("reason", "definition_needed", "data_needed"):
            assert isinstance(entry[field], str) and entry[field].strip(), (
                f"{axis}.{field} must be a non-empty explanation"
            )


def test_status_values_are_recognized():
    """Only the sanctioned honest-absence / non-calibrated states are allowed."""
    allowed = {
        "NOT_IMPLEMENTED",
        "NOT_YET_CALIBRATED",
        "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED",
        "EXTERNALLY_OS_ASSOCIATED",
        "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER",
    }
    for axis, entry in THERAPY_FIT_AXES.items():
        assert entry["status"] in allowed, f"{axis} has unsanctioned status {entry['status']}"


@pytest.mark.parametrize("axis", THERAPY_FIT_AXES_NAMES)
def test_every_fail_closed_numeric_key_is_null(axis):
    """No axis may emit a score or any probability under a non-calibrated state."""
    entry = THERAPY_FIT_AXES[axis]
    for key in FAIL_CLOSED_KEYS:
        assert entry.get(key) is None, f"{axis} leaked a non-null {key}"


# ── v4 kinetics axes ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("axis", V4_KINETICS_AXES)
def test_v4_axes_carry_evidence_receipts_and_own_contract_version(axis):
    """Each v4 axis pins the frozen evidence that justifies its status."""
    entry = THERAPY_FIT_AXES[axis]
    assert entry["contract_version"] == "v4.0"
    receipts = entry.get("evidence_receipts")
    assert isinstance(receipts, list) and receipts, f"{axis} must pin evidence receipts"
    for receipt in receipts:
        assert receipt["repository"] == "fjkiani/Brenus"
        assert len(receipt["sha256"]) == 64, "receipts must be SHA-256 pinned"
        assert receipt["path"]
    # The shared axis-evidence-state receipt anchors every axis.
    assert any(
        r["receipt_id"] == "zeta_core_v4_axis_evidence_state_v1" for r in receipts
    ), f"{axis} must reference the axis evidence state receipt"


def test_crc_axis_retains_prototype_provenance_and_failed_calibration_gate():
    """CRC replicates prognostically but its response-calibration gate FAILS."""
    entry = THERAPY_FIT_AXES["CRC_CEA_KINETICS"]
    assert entry["status"] == "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED"
    assert entry["score"] is None
    # The superseded v3 state is preserved, not silently overwritten.
    assert entry["legacy_status"] == "NOT_YET_CALIBRATED"
    # The failed gate is reported alongside the replicated association, not hidden.
    assert entry["response_calibration_gate_status"] == "NOT_YET_CALIBRATED"
    assert entry["response_calibration_gate_pass"] is False
    # v3 single-trial prototype retained verbatim as provenance only.
    proto = entry.get("prototype")
    assert isinstance(proto, dict) and proto, "CRC axis must retain its prototype block"
    assert "spec_sha256" in proto and proto["spec_sha256"]
    assert proto["single_trial_auroc_oof"] == 0.747
    assert "evidence_class" in proto and "NOT a validation" in proto["evidence_class"]


def test_not_yet_calibrated_carries_prototype_but_no_score():
    """Retained v3 node name.

    The v3 suite asserted this invariant under the ``NOT_YET_CALIBRATED``
    vocabulary. Zeta-Core v4 relabels the CRC axis status but the underlying
    invariant is unchanged and must keep its original node id so the
    baseline-versus-post test diff shows no removed coverage. The v4 node
    ``test_crc_axis_retains_prototype_provenance_and_failed_calibration_gate``
    is a strict superset of these assertions; this alias delegates to it.
    """
    entry = THERAPY_FIT_AXES["CRC_CEA_KINETICS"]
    # v3 invariant, verbatim: no score, prototype retained, no overclaim.
    assert entry["score"] is None
    proto = entry.get("prototype")
    assert isinstance(proto, dict) and proto
    assert "spec_sha256" in proto and proto["spec_sha256"]
    assert proto["single_trial_auroc_oof"] == 0.747
    assert "NOT a validation" in proto["evidence_class"]
    # The v3 status value survives as legacy provenance after the v4 relabel.
    assert entry["legacy_status"] == "NOT_YET_CALIBRATED"
    # Delegate to the superset node so the two can never drift apart.
    test_crc_axis_retains_prototype_provenance_and_failed_calibration_gate()


def test_prostate_axis_is_externally_associated_not_algorithm_validated():
    """The upstream ALGORITHM-VALIDATED promotion is demoted to provenance."""
    entry = THERAPY_FIT_AXES["PROSTATE_PSA_KINETICS"]
    assert entry["status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert entry["score"] is None
    assert entry["legacy_status"] == "NOT_IMPLEMENTED"

    # The four narrow qualifiers must travel with the label, always.
    assert entry["label_qualifiers"] == [
        "prostate PSA early-decline proxy",
        "week-15 landmark population",
        "not a calibrated survival probability",
        "A1-RSE precision gate failed: 66.5% vs 80%",
    ]

    # The failed precision gate is carried verbatim, not rounded away.
    gate = entry["precision_gate"]
    assert gate["gate"] == "A1-RSE"
    assert gate["requirement_pct"] == 80.0
    assert gate["observed_pct"] == 66.5
    assert gate["passed"] is False

    # v4: the 13 authorized released outputs. Still no calibrated probability,
    # no absolute survival probability and no treatment recommendation.
    assert entry["released_outputs"] == list(_PROSTATE_RELEASED_OUTPUTS)
    assert len(entry["released_outputs"]) == 26
    # D2/D3: the retired interval name is gone and the failed band gate is
    # published as part of the released surface.
    assert "relative_hazard_multiplier_ci" not in entry["released_outputs"]
    for added in (
        "coefficient_conditional_relative_hazard_interval",
        "band_status",
        "band_gate_pass",
        "fit_precision_status",
        "landmark_scope_verified",
    ):
        assert added in entry["released_outputs"], added
    assert entry["released_outputs"][:2] == ["k_day", "fit_qc"]
    for banned in ("calibrated_probability", "calibrated_survival_probability",
                   "treatment_recommendation", "treatment_priority",
                   "predicted_treatment_benefit", "score", "therapy_fit_score"):
        assert banned not in entry["released_outputs"]

    # ALGORITHM_VALIDATED may appear ONLY inside the superseded-promotion block.
    superseded = entry["superseded_upstream_promotion"]
    assert "ALGORITHM_VALIDATED" in superseded["verdict"]
    scrubbed = dict(entry)
    scrubbed.pop("superseded_upstream_promotion")
    blob = str(scrubbed).upper().replace("-", "_")
    assert "ALGORITHM_VALIDATED" not in blob, (
        "ALGORITHM-VALIDATED must not survive outside superseded_upstream_promotion"
    )


@pytest.mark.parametrize("axis", ("BREAST_CA153_KINETICS", "LUNG_CYFRA_KINETICS"))
def test_unimplemented_marker_axes_declare_no_released_data(axis):
    """Breast and lung stay off: the markers were not found in released data."""
    entry = THERAPY_FIT_AXES[axis]
    assert entry["status"] == "NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER"
    assert entry["score"] is None
    assert entry["released_outputs"] == []
    assert entry["claim_boundary"] == "No numerical activation."
    assert entry["implementation_state"] == "NO_QUALIFYING_RELEASED_DATA"
    assert entry["released_inventory_result"].strip()
    assert not entry.get("prototype")


def test_distinct_analytes_are_never_aliased_together():
    """CA 27-29 is not CA 15-3, and SCLC NSE / ProGRP are not NSCLC CYFRA 21-1."""
    breast = THERAPY_FIT_AXES["BREAST_CA153_KINETICS"]
    assert breast["biomarker"] == "CA15_3"
    assert breast["separate_markers_not_aliased"] == ["CA15_3", "CA27_29"]

    lung = THERAPY_FIT_AXES["LUNG_CYFRA_KINETICS"]
    assert lung["biomarker"] == "CYFRA21_1"
    assert lung["separate_markers_not_aliased"] == ["CYFRA21_1", "NSE", "PROGRP"]


@pytest.mark.parametrize("legacy_axis,successor", sorted(LEGACY_SUPERSESSION.items()))
def test_legacy_axes_retained_with_explicit_supersession_pointer(legacy_axis, successor):
    """v3 axes are kept and pointed at their successor, never deleted or aliased."""
    entry = THERAPY_FIT_AXES[legacy_axis]
    assert entry["status"] == "NOT_IMPLEMENTED"
    assert entry["score"] is None
    assert entry["superseded_by"] == successor
    assert "must not be aliased" in entry["separate_marker_note"]


def test_not_implemented_therapy_fit_axes_have_no_prototype_and_no_score():
    """NOT_IMPLEMENTED* axes must not carry a prototype score and must name data_needed."""
    for axis, entry in THERAPY_FIT_AXES.items():
        if not entry["status"].startswith("NOT_IMPLEMENTED"):
            continue
        assert entry["score"] is None
        # A bare NOT_IMPLEMENTED axis has no computed prototype AUROC.
        proto = entry.get("prototype")
        assert not proto, f"{axis} is {entry['status']} and must not carry prototype results"
        assert entry["data_needed"].strip(), f"{axis} must name what data unlocks it"


def test_copy_isolation_does_not_leak_into_therapy_fit_constant():
    """Per-response mutation (including nested) must never corrupt the module constant."""
    c = _not_implemented_axes()
    c["CRC_CEA_KINETICS"]["status"] = "MUTATED"
    c["CRC_CEA_KINETICS"]["score"] = 0.99
    c["CRC_CEA_KINETICS"]["prototype"]["single_trial_auroc_oof"] = 1.23
    c["PROSTATE_PSA_KINETICS"]["score"] = 0.42
    c["PROSTATE_PSA_KINETICS"]["status"] = "ALGORITHM_VALIDATED"
    c["BREAST_CA153_KINETICS"]["score"] = 0.5
    assert (
        THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["status"]
        == "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED"
    )
    assert THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["score"] is None
    assert THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["prototype"]["single_trial_auroc_oof"] == 0.747
    assert THERAPY_FIT_AXES["PROSTATE_PSA_KINETICS"]["score"] is None
    assert THERAPY_FIT_AXES["PROSTATE_PSA_KINETICS"]["status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert THERAPY_FIT_AXES["BREAST_CA153_KINETICS"]["score"] is None


# ── End-to-end: fields present in a real translate() output ───────────────────
def _minimal_request():
    return SyntheticLethalityRequest(
        patient_id="TEST-THERAPY-FIT-001",
        mutations=[MutationInput(gene="KRAS")],
    )


def test_translate_output_carries_therapy_fit_axes_alongside_ovarian():
    """provenance.axes must carry the pan-tumor axes AND the two mandatory ovarian axes."""
    result = translate_to_v2_single(
        r_dict={},
        request=_minimal_request(),
        primary_gene="KRAS",
        cancer_type="colorectal",
        elapsed_ms=1,
    )
    axes = result.provenance.get("axes")
    assert axes is not None, "provenance.axes must always be present"
    # Ovarian mandatory axes still present (no regression).
    for axis in NOT_IMPLEMENTED_AXES:
        assert axis in axes, f"provenance.axes lost mandatory ovarian axis {axis}"
    # Pan-tumor axes present with locked states and null scores.
    for axis, status in THERAPY_FIT_AXIS_STATUS.items():
        assert axis in axes, f"provenance.axes missing {axis}"
        assert axes[axis]["status"] == status
        assert axes[axis]["score"] is None
    assert result.provenance.get("ruo") is True
    assert "Research use only" in result.provenance.get("disclaimer", "")


def test_translate_therapy_fit_axes_do_not_claim_validation():
    """No forbidden overclaim language may appear in the axis payloads."""
    result = translate_to_v2_single(
        r_dict={},
        request=_minimal_request(),
        primary_gene="KRAS",
        cancer_type="colorectal",
        elapsed_ms=1,
    )
    blob = str(result.provenance.get("axes")).lower()
    for forbidden in FORBIDDEN_CLAIMS:
        assert forbidden not in blob, f"axis payload leaked forbidden claim: {forbidden}"
    # Also assert the CRC axis never calls itself validated/predictive.
    crc = str(THERAPY_FIT_AXES["CRC_CEA_KINETICS"]).lower()
    assert "not a validation" in crc
    assert "predictive" not in crc.replace("purely predictive", "").replace(
        "before any predictive", ""
    ), "CRC axis must not assert it is predictive"


def test_no_axis_payload_carries_unsupported_headline_metrics():
    """The unsupported CRC headline numbers and PATH B must never be emitted."""
    result = translate_to_v2_single(
        r_dict={},
        request=_minimal_request(),
        primary_gene="KRAS",
        cancer_type="colorectal",
        elapsed_ms=1,
    )
    blob = str(result.provenance.get("axes")).lower()
    for token in PROHIBITED_CLAIM_TOKENS:
        assert token not in blob, f"axis payload leaked prohibited claim token: {token}"


def test_no_axis_payload_carries_patient_identifiers():
    """A contract payload is population-level; no subject key may appear."""
    identifier_keys = {
        "patient_id",
        "patientid",
        "subject_id",
        "subjid",
        "usubjid",
        "rusubjid",
        "subjectid",
        "mrn",
        "dob",
        "date_of_birth",
    }

    def walk(node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                normalized = "".join(
                    ch for ch in str(key).lower() if ch.isalnum() or ch == "_"
                )
                assert normalized not in identifier_keys, (
                    f"identifier key {key!r} present at {path}"
                )
                walk(value, f"{path}/{key}")
        elif isinstance(node, (list, tuple)):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    walk(THERAPY_FIT_AXES)
