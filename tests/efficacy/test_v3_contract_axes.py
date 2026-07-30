"""
v3 contract first-class axis fields — RUO integrity tests.

The Tumor Board contract must always emit IMMUNE_ACCESS ("TME Access Index") and
PLATINUM_WINDOW ("Platinum Window") as first-class keys under provenance.axes.
As of this contract version NO engine computes either score, so both must be
present with an explicit machine-readable NOT_IMPLEMENTED status and a null score
-- never omitted (UI cannot distinguish a missing key from a bug) and never a
fabricated placeholder number.

Promotion of either axis to a real numeric value requires a defined metric plus a
validated cohort clearing frozen thresholds (see
docs/audits/TARGET_TO_CLINICAL_ROADMAP.md). Until then these tests lock the
honest-absence contract.
"""
import pytest

from api.services.synthetic_lethality.v3_contract.translate import (
    NOT_IMPLEMENTED_AXES,
    _not_implemented_axes,
    translate_to_v2_single,
)
from api.services.synthetic_lethality.models import (
    SyntheticLethalityRequest,
    MutationInput,
)

REQUIRED_AXES = ("IMMUNE_ACCESS", "PLATINUM_WINDOW")
REQUIRED_FIELDS = ("status", "label", "score", "reason", "definition_needed", "data_needed", "ruo")


# ── Constant-level invariants ─────────────────────────────────────────────────
@pytest.mark.parametrize("axis", REQUIRED_AXES)
def test_axis_declared_not_implemented(axis):
    assert axis in NOT_IMPLEMENTED_AXES, f"{axis} missing from contract axes"
    entry = NOT_IMPLEMENTED_AXES[axis]
    assert entry["status"] == "NOT_IMPLEMENTED"
    # Score MUST be null -- a fabricated number here is a contract violation.
    assert entry["score"] is None, f"{axis} must not carry a fabricated score"
    assert entry["ruo"] is True


@pytest.mark.parametrize("axis", REQUIRED_AXES)
def test_axis_has_all_required_fields(axis):
    entry = NOT_IMPLEMENTED_AXES[axis]
    for field in REQUIRED_FIELDS:
        assert field in entry, f"{axis} missing required field '{field}'"
        if field in ("reason", "definition_needed", "data_needed"):
            assert isinstance(entry[field], str) and entry[field].strip(), (
                f"{axis}.{field} must be a non-empty explanation"
            )


def test_copy_isolation_does_not_leak_into_constant():
    """Per-response mutation must never corrupt the module-level constant."""
    c = _not_implemented_axes()
    c["IMMUNE_ACCESS"]["status"] = "MUTATED"
    c["PLATINUM_WINDOW"]["score"] = 0.99
    assert NOT_IMPLEMENTED_AXES["IMMUNE_ACCESS"]["status"] == "NOT_IMPLEMENTED"
    assert NOT_IMPLEMENTED_AXES["PLATINUM_WINDOW"]["score"] is None


# ── End-to-end: fields present in a real translate() output ───────────────────
def _minimal_request():
    return SyntheticLethalityRequest(
        patient_id="TEST-AXES-001",
        mutations=[MutationInput(gene="BRCA1")],
    )


def test_translate_output_always_carries_axes():
    """Even with an empty engine dict, provenance.axes must carry both axes."""
    result = translate_to_v2_single(
        r_dict={},
        request=_minimal_request(),
        primary_gene="BRCA1",
        cancer_type="ovarian",
        elapsed_ms=1,
    )
    axes = result.provenance.get("axes")
    assert axes is not None, "provenance.axes must always be present"
    for axis in REQUIRED_AXES:
        assert axis in axes, f"provenance.axes missing {axis}"
        assert axes[axis]["status"] == "NOT_IMPLEMENTED"
        assert axes[axis]["score"] is None
    # RUO framing preserved on the parent provenance.
    assert result.provenance.get("ruo") is True
    assert "Research use only" in result.provenance.get("disclaimer", "")


def test_translate_axes_do_not_claim_validation():
    """No forbidden overclaim language may appear in the axis payloads."""
    result = translate_to_v2_single(
        r_dict={},
        request=_minimal_request(),
        primary_gene="BRCA1",
        cancer_type="ovarian",
        elapsed_ms=1,
    )
    blob = str(result.provenance.get("axes")).lower()
    for forbidden in ("clinically validated", "predictive biomarker", "validated for platinum"):
        assert forbidden not in blob, f"axis payload leaked forbidden claim: {forbidden}"
