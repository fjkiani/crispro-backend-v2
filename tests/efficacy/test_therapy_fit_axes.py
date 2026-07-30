"""
Pan-tumor Therapy-Fit axis contract — RUO integrity tests.

These axes extend the SPE / Therapy-Fit contract beyond the ovarian program into
non-ovarian tumor types that authorized comparator-arm data supports. They follow
the same honest-absence discipline as the two mandatory ovarian axes:

  * a first-class, machine-readable key is ALWAYS emitted under provenance.axes;
  * a numeric ``score`` is NEVER fabricated (stays ``None``) until a defined metric
    is calibrated across trials against a frozen, pre-registered holdout;
  * two maturity states are represented and locked here:
      - ``NOT_YET_CALIBRATED``: a metric is defined and a single-trial RUO
        prototype exists (directionally coherent), but no multi-trial calibration
        and no external holdout -> score stays None, prototype evidence carried
        for provenance only;
      - ``NOT_IMPLEMENTED``: data-feasible in the authorized source but no
        prototype built yet -> ``data_needed`` names what unlocks it.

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

# The four pan-tumor Therapy-Fit axes and their locked maturity states.
THERAPY_FIT_AXIS_STATUS = {
    "CRC_CEA_KINETICS": "NOT_YET_CALIBRATED",
    "PROSTATE_PSA_KINETICS": "NOT_IMPLEMENTED",
    "LUNG_LDH_KINETICS": "NOT_IMPLEMENTED",
    "BREAST_MARKER_KINETICS": "NOT_IMPLEMENTED",
}
THERAPY_FIT_AXES_NAMES = tuple(THERAPY_FIT_AXIS_STATUS)
REQUIRED_FIELDS = ("status", "label", "score", "reason", "definition_needed", "data_needed", "ruo")

# Forbidden overclaim language — must never appear in any axis payload.
FORBIDDEN_CLAIMS = (
    "clinically validated",
    "predictive biomarker",
    "validated for platinum",
    "validated predictor",
    "clinically actionable",
    "fda approved",
)


# ── Constant-level invariants ─────────────────────────────────────────────────
@pytest.mark.parametrize("axis", THERAPY_FIT_AXES_NAMES)
def test_therapy_fit_axis_declared(axis):
    assert axis in THERAPY_FIT_AXES, f"{axis} missing from Therapy-Fit contract axes"
    entry = THERAPY_FIT_AXES[axis]
    assert entry["status"] == THERAPY_FIT_AXIS_STATUS[axis]
    # Score MUST be null for BOTH maturity states — a single-trial prototype AUROC
    # is not a calibrated, deployable score and must not be emitted as the value.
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
    """Only the two sanctioned honest-absence states are allowed."""
    allowed = {"NOT_IMPLEMENTED", "NOT_YET_CALIBRATED"}
    for axis, entry in THERAPY_FIT_AXES.items():
        assert entry["status"] in allowed, f"{axis} has unsanctioned status {entry['status']}"


def test_not_yet_calibrated_carries_prototype_but_no_score():
    """A NOT_YET_CALIBRATED axis must carry prototype provenance and still have score=None."""
    entry = THERAPY_FIT_AXES["CRC_CEA_KINETICS"]
    assert entry["status"] == "NOT_YET_CALIBRATED"
    assert entry["score"] is None
    proto = entry.get("prototype")
    assert isinstance(proto, dict) and proto, "NOT_YET_CALIBRATED axis must carry a prototype block"
    # Prototype evidence is provenance only and must be explicitly labeled non-validation.
    assert "spec_sha256" in proto and proto["spec_sha256"]
    assert "single_trial_auroc_oof" in proto
    assert "evidence_class" in proto and "NOT a validation" in proto["evidence_class"]


def test_not_implemented_therapy_fit_axes_have_no_prototype_and_no_score():
    """NOT_IMPLEMENTED axes must not carry a prototype score and must name data_needed."""
    for axis, entry in THERAPY_FIT_AXES.items():
        if entry["status"] != "NOT_IMPLEMENTED":
            continue
        assert entry["score"] is None
        # A bare NOT_IMPLEMENTED axis has no computed prototype AUROC.
        proto = entry.get("prototype")
        assert not proto, f"{axis} is NOT_IMPLEMENTED and must not carry prototype results"
        assert entry["data_needed"].strip(), f"{axis} must name what data unlocks it"


def test_copy_isolation_does_not_leak_into_therapy_fit_constant():
    """Per-response mutation (including nested) must never corrupt the module constant."""
    c = _not_implemented_axes()
    c["CRC_CEA_KINETICS"]["status"] = "MUTATED"
    c["CRC_CEA_KINETICS"]["score"] = 0.99
    c["CRC_CEA_KINETICS"]["prototype"]["single_trial_auroc_oof"] = 1.23
    c["PROSTATE_PSA_KINETICS"]["score"] = 0.42
    assert THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["status"] == "NOT_YET_CALIBRATED"
    assert THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["score"] is None
    assert THERAPY_FIT_AXES["CRC_CEA_KINETICS"]["prototype"]["single_trial_auroc_oof"] == 0.747
    assert THERAPY_FIT_AXES["PROSTATE_PSA_KINETICS"]["score"] is None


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
    # New pan-tumor axes present with locked states and null scores.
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
    # Also assert the specific NOT_YET_CALIBRATED axis never calls itself validated/predictive.
    crc = str(THERAPY_FIT_AXES["CRC_CEA_KINETICS"]).lower()
    assert "not a validation" in crc
    assert "predictive" not in crc.replace("purely predictive", "").replace(
        "before any predictive", ""
    ), "CRC axis must not assert it is predictive"
