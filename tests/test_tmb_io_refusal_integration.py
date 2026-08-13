"""End-to-end IO-gate refusal tests.

These run the real ``TumorContext -> apply_io_boost`` path and assert the
independent-candidate model:

  * an overflow TMB cannot buy a boost,
  * a provenance contradiction cannot buy a boost,
  * unresolved provenance cannot buy a boost,
  * an independently valid MSI-H still can, in every one of those cases.

The MSI-H cases are matched positive controls. Without them the refusals
above would be indistinguishable from a blanket kill switch, which is not what
was ordered: an invalid TMB withholds the TMB signal only.

This file is deliberately separate from ``test_tmb_guard_and_provenance.py``.
``io_pathway_gates`` imports pandas and the io_engine package at module scope,
so keeping it apart confines that import closure to the ``tmb-io-integration``
CI job; a dependency break there cannot mask the pure-unit guard job.
"""
import pytest

from api.schemas.tumor_context import TumorContext
from api.services.efficacy_orchestrator.io_pathway_gates import apply_io_boost


def ctx(**kw):
    base = dict(level="L1", completeness_score=0.5)
    base.update(kw)
    return TumorContext(**base).model_dump()


def _boost(context):
    boost, rationale = apply_io_boost(context)
    return boost, rationale


# ------------------------------------------------ A. overflow cannot boost
@pytest.mark.parametrize("tmb", [1500.0, 5000.0])
def test_overflow_tmb_survives_the_schema_and_still_buys_no_boost(tmb):
    c = ctx(tmb=tmb)
    assert c["tmb"] == tmb, "the reported value must survive the schema intact"

    boost, r = _boost(c)
    assert boost == 1.0
    assert r["io_boost"] == 1.0
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "TMB_GUARD_EXCLUDED"
    assert r["warnings"], "a withheld signal must be announced, not silent"


# ---------------------------------- B. matched positive control (targeted)
@pytest.mark.parametrize("tmb", [1500.0, 5000.0])
def test_withheld_tmb_does_not_suppress_an_independently_valid_msi_high(tmb):
    """The refusal is targeted, not a blanket kill. MSI-H is measured by a
    different assay and is unaffected by an implausible TMB."""
    boost, r = _boost(ctx(tmb=tmb, msi_status="MSI-H"))
    assert boost == 1.30
    assert r["io_boost_source"] == "MSI_H"
    assert r["independent_msi_status"] == "MSI_H"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "TMB_GUARD_EXCLUDED"


# ------------------------------ C. provenance contradiction cannot boost
def test_provenance_contradiction_withholds_the_tmb_signal():
    c = ctx(tmb=45.0, assay_name="FoundationOne CDx",
            metadata_is_guardant=True)
    boost, r = _boost(c)
    assert boost == 1.0
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "PROVENANCE_REQUIRES_ADJUDICATION"
    assert r["assay_provenance_verdict"] == "PROVENANCE_CONTRADICTION"


def test_provenance_contradiction_still_allows_msi_high():
    c = ctx(tmb=45.0, assay_name="FoundationOne CDx",
            metadata_is_guardant=True, msi_status="MSI-H")
    boost, r = _boost(c)
    assert boost == 1.30
    assert r["io_boost_source"] == "MSI_H"
    assert r["tmb_signal_status"] == "WITHHELD"


# ------------------------------- D. unresolved provenance cannot boost
def test_bare_guardant360_withholds_the_tmb_signal():
    """Deviation from the plan text, recorded rather than hidden.

    The plan predicted ``NOT_ELIGIBLE_FOR_POOLED_TMB`` here. The implemented
    reason order checks adjudication first, so a bare family string reports
    ``PROVENANCE_REQUIRES_ADJUDICATION``. Both statements are true of this
    record; the second names the action a human must take. The refusal itself
    is identical. The test asserts the reason the code actually emits.
    """
    boost, r = _boost(ctx(tmb=45.0, assay_name="Guardant360"))
    assert boost == 1.0
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "PROVENANCE_REQUIRES_ADJUDICATION"
    assert r["assay_provenance_verdict"] == "PRODUCT_UNRESOLVED"


def test_bare_guardant360_still_allows_msi_high():
    boost, r = _boost(ctx(tmb=45.0, assay_name="Guardant360",
                          msi_status="MSI-H"))
    assert boost == 1.30
    assert r["io_boost_source"] == "MSI_H"


def test_an_assay_that_does_not_report_tmb_cannot_contribute_a_tmb_boost():
    """Guardant Reveal is plasma, is Guardant, and reports no TMB. A number
    arriving in the TMB field of such a record did not come from that assay."""
    boost, r = _boost(ctx(tmb=45.0, assay_name="Guardant Reveal"))
    assert boost == 1.0
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "NOT_ELIGIBLE_FOR_POOLED_TMB"


# ------------------------- E. precedence among valid candidates unchanged
@pytest.mark.parametrize("kwargs,want_boost,want_source", [
    (dict(tmb=45.0, msi_status="MSI-H"), 1.35, "TMB"),
    (dict(tmb=45.0), 1.35, "TMB"),
    (dict(tmb=12.0), 1.25, "TMB"),
    (dict(tmb=5.0, msi_status="MSI-H"), 1.30, "MSI_H"),
    (dict(tmb=382.633), 1.35, "TMB"),          # COADREAD observed maximum
    (dict(tmb=5.0, msi_status="MSS"), 1.0, "NONE"),
])
def test_valid_candidate_precedence_is_unchanged(kwargs, want_boost,
                                                 want_source):
    boost, r = _boost(ctx(**kwargs))
    assert boost == want_boost
    assert r["io_boost_source"] == want_source
    assert r["tmb_signal_status"] == "VALID"
    assert r["tmb_withheld_reason"] is None


@pytest.mark.parametrize("kwargs,want_boost,want_source", [
    (dict(msi_status="MSI-H"), 1.30, "MSI_H"),
    (dict(), 1.0, "NONE"),
])
def test_absent_tmb_is_absent_not_withheld(kwargs, want_boost, want_source):
    boost, r = _boost(ctx(**kwargs))
    assert boost == want_boost
    assert r["io_boost_source"] == want_source
    assert r["tmb_signal_status"] == "ABSENT"
    assert r["tmb_withheld_reason"] is None


# --------------------- F. plain dicts that never met the schema are guarded
@pytest.mark.parametrize("raw,want_boost,want_source,want_status,want_reason", [
    ({"tmb": 5000.0, "msi_status": None}, 1.0, "NONE", "WITHHELD",
     "TMB_GUARD_EXCLUDED"),
    ({"tmb": 5000.0, "msi_status": "MSI-H"}, 1.30, "MSI_H", "WITHHELD",
     "TMB_GUARD_EXCLUDED"),
    ({"tmb": 25.0, "msi_status": None}, 1.35, "TMB", "VALID", None),
    ({"tmb": "high", "msi_status": None}, 1.0, "NONE", "WITHHELD",
     "TMB_NON_NUMERIC"),
])
def test_raw_dict_bypass_is_guarded_inline(raw, want_boost, want_source,
                                           want_status, want_reason):
    """The production caller in ``sporadic_gates`` passes a plain dict, which
    never goes through the schema validator. The gate guards it inline instead
    of trusting the field."""
    boost, r = _boost(raw)
    assert boost == want_boost
    assert r["io_boost_source"] == want_source
    assert r["tmb_signal_status"] == want_status
    assert r["tmb_withheld_reason"] == want_reason
    assert r["tmb_guard_source"] == "computed_inline"


def test_non_numeric_tmb_does_not_raise():
    for bad in ("high", ">100", "", [], {}):
        try:
            boost, _r = apply_io_boost({"tmb": bad, "msi_status": None})
        except Exception as exc:                      # pragma: no cover
            pytest.fail("tmb=%r raised %s: %s" % (bad, type(exc).__name__, exc))
        assert boost == 1.0, bad


# ------------------------ G. hypermutator flag fires but grants no boost
def test_withheld_tmb_with_a_pole_mutation_flags_but_does_not_boost():
    boost, r = apply_io_boost({"tmb": 5000.0, "msi_status": None,
                               "mutations": [{"gene": "POLE"}]})
    assert boost == 1.0
    assert r["gate"] == "IO_HYPERMUTATOR_FLAG"
    assert r["action"] == "MEASURE_TMB_MSI"
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"


def test_the_rationale_always_carries_the_five_audit_fields():
    for c in (ctx(), ctx(tmb=45.0), ctx(tmb=5000.0),
              ctx(tmb=45.0, assay_name="Guardant360"),
              ctx(tmb=5.0, msi_status="MSI-H")):
        _boost_value, r = _boost(c)
        for field in ("io_boost", "io_boost_source", "tmb_signal_status",
                      "tmb_withheld_reason", "independent_msi_status"):
            assert field in r, field
        assert r["io_boost"] == r["boost"], \
            "io_boost and the legacy boost key must never disagree"
