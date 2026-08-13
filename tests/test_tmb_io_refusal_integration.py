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
from api.services.tmb_guard.assay_provenance import resolve_assay_provenance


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
# v0.4: a TMB signal is only VALID with complete eligible provenance, so these
# cases now supply it. The precedence being asserted is unchanged; what changed
# is that reaching VALID requires naming the assay.
_TISSUE = dict(assay_name="Guardant360 TissueNext", metadata_is_guardant=True)


@pytest.mark.parametrize("kwargs,want_boost,want_source", [
    (dict(tmb=45.0, msi_status="MSI-H", **_TISSUE), 1.35, "TMB"),
    (dict(tmb=45.0, **_TISSUE), 1.35, "TMB"),
    (dict(tmb=12.0, **_TISSUE), 1.25, "TMB"),
    (dict(tmb=5.0, msi_status="MSI-H", **_TISSUE), 1.30, "MSI_H"),
    (dict(tmb=382.633, **_TISSUE), 1.35, "TMB"),   # COADREAD observed maximum
    (dict(tmb=5.0, msi_status="MSS", **_TISSUE), 1.0, "NONE"),
])
def test_valid_candidate_precedence_is_unchanged(kwargs, want_boost,
                                                 want_source):
    boost, r = _boost(ctx(**kwargs))
    assert boost == want_boost
    assert r["io_boost_source"] == want_source
    assert r["tmb_signal_status"] == "VALID"
    assert r["tmb_withheld_reason"] is None
    assert r["tmb_measurand"] == "tTMB_TISSUE"
    assert r["tmb_threshold_basis"] == "tissue_tTMB"


@pytest.mark.parametrize("kwargs", [
    dict(tmb=45.0, msi_status="MSI-H"),
    dict(tmb=45.0),
    dict(tmb=12.0),
    dict(tmb=382.633),
    dict(tmb=5.0, msi_status="MSS"),
])
def test_the_same_cases_without_provenance_are_all_withheld(kwargs):
    """The counterpart of the case above. Identical values, no assay named:
    every one is withheld and none of them yields a TMB boost."""
    _boost_val, r = _boost(ctx(**kwargs))
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "ASSAY_PROVENANCE_MISSING"
    assert r["io_boost_source"] != "TMB"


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
    # v0.4: a bare raw dict names no assay, so it is withheld, not VALID.
    ({"tmb": 25.0, "msi_status": None}, 1.0, "NONE", "WITHHELD",
     "ASSAY_PROVENANCE_MISSING"),
    # Same raw-dict bypass, but carrying provenance produced by the real
    # resolver: inline guarding still permits the boost.
    ({"tmb": 25.0, "msi_status": None,
      "assay_provenance": resolve_assay_provenance(
          assay_name="Guardant360 TissueNext", metadata_is_guardant=True)},
     1.35, "TMB", "VALID", None),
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


# =====================================================================
# H. ORDERED TESTS -- absent-provenance fail-open closed (v0.4)
# =====================================================================
# One test per ordered requirement, numbered to match the order. Each asserts
# the emitted contract, not a restatement of the implementation.

def test_ordered_1_tmb_without_provenance_gets_no_boost():
    """(1) tmb=45, no provenance -> no TMB boost, ASSAY_PROVENANCE_MISSING."""
    boost, r = _boost(ctx(tmb=45.0))
    assert boost == 1.0
    assert r["io_boost_source"] == "NONE"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "ASSAY_PROVENANCE_MISSING"
    # No threshold was authorised, so none is reported.
    assert r["tmb_measurand"] is None
    assert r["tmb_threshold_basis"] is None
    # The refusal is stated, not silent.
    assert any("TMB_SIGNAL_WITHHELD" in w for w in r["warnings"])


def test_ordered_2_msi_high_still_boosts_when_tmb_provenance_is_missing():
    """(2) Same case with MSI-H -> 1.30 from MSI_H, never TMB."""
    boost, r = _boost(ctx(tmb=45.0, msi_status="MSI-H"))
    assert boost == 1.30
    assert r["io_boost_source"] == "MSI_H"
    assert r["io_boost_source"] != "TMB"
    assert r["independent_msi_status"] == "MSI_H"
    # Withholding TMB did not suppress the independent biomarker...
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "ASSAY_PROVENANCE_MISSING"
    # ...and the 45 mut/Mb value did not leak into the boost it did receive.
    assert r["boost"] == 1.30


@pytest.mark.parametrize("assay,meta", [
    ("Guardant360 TissueNext", True),
    ("FoundationOne CDx", None),
])
@pytest.mark.parametrize("tmb,want_boost,want_source", [
    (45.0, 1.35, "TMB"),
    (20.0, 1.35, "TMB"),
    (12.0, 1.25, "TMB"),
    (10.0, 1.25, "TMB"),
    (9.9, 1.0, "NONE"),
    (382.633, 1.35, "TMB"),
])
def test_ordered_3_complete_eligible_tissue_provenance_keeps_existing_behaviour(
        assay, meta, tmb, want_boost, want_source):
    """(3) Complete eligible tissue-TMB provenance -> existing behaviour."""
    kw = dict(tmb=tmb, assay_name=assay)
    if meta is not None:
        kw["metadata_is_guardant"] = meta
    boost, r = _boost(ctx(**kw))
    assert boost == want_boost
    assert r["io_boost_source"] == want_source
    assert r["tmb_signal_status"] == "VALID"
    assert r["tmb_withheld_reason"] is None
    assert r["tmb_measurand"] == "tTMB_TISSUE"
    assert r["tmb_threshold_basis"] == "tissue_tTMB"


@pytest.mark.parametrize("tmb", [10.0, 12.0, 20.0, 25.0, 28.0, 45.0, 382.633])
def test_ordered_4_eligible_plasma_tmb_does_not_reuse_tissue_thresholds(tmb):
    """(4) Complete eligible plasma-TMB provenance -> product-specific policy
    only; no tissue threshold reuse.

    GuardantOMNI resolves cleanly: vendor GUARDANT, specimen PLASMA, measurand
    bTMB_PLASMA, eligible_for_pooled_tmb True, requires_adjudication False. So
    this is NOT a provenance failure -- the provenance is complete and eligible.
    It is withheld because no plasma cutoff for this product is sourced in the
    gate, and the tissue 20/10 cutoffs are tTMB cutoffs that do not transfer to
    a different measurand on a different panel footprint.

    Values 20.0 and 25.0 are the load-bearing cases: both clear the tissue
    high threshold, and neither may be boosted on that basis.
    """
    boost, r = _boost(ctx(tmb=tmb, assay_name="GuardantOMNI",
                          metadata_is_guardant=True))
    assert r["assay_provenance_verdict"] == "AGREE"
    assert r["tmb_measurand"] == "bTMB_PLASMA"
    assert r["tmb_signal_status"] == "WITHHELD"
    assert r["tmb_withheld_reason"] == "PLASMA_TMB_THRESHOLD_NOT_SOURCED"
    assert boost == 1.0
    assert r["io_boost_source"] == "NONE"
    # No tissue threshold was applied to a plasma measurand.
    assert r["tmb_threshold_basis"] != "tissue_tTMB"


def test_ordered_4b_plasma_withholding_still_permits_independent_msi_h():
    """(4, matched positive control) The plasma refusal is measurand-scoped,
    not a kill switch."""
    boost, r = _boost(ctx(tmb=45.0, assay_name="GuardantOMNI",
                          metadata_is_guardant=True, msi_status="MSI-H"))
    assert boost == 1.30
    assert r["io_boost_source"] == "MSI_H"
    assert r["tmb_withheld_reason"] == "PLASMA_TMB_THRESHOLD_NOT_SOURCED"


def test_ordered_4c_the_plasma_policy_table_is_empty_and_that_is_deliberate():
    """No generic plasma entry may be added without a disease key. Sourced
    cutoffs for one vendor and one measurand already disagree across diseases
    (GuardantOMNI: >=20 mut/Mb in MYSTIC/NSCLC vs >=28 mut/Mb in CO.26/CRC),
    and classify_tmb_signal receives no disease context to choose between them.
    """
    from api.services.efficacy_orchestrator import io_pathway_gates as g
    for key, policy in g._PLASMA_TMB_POLICY.items():
        assert "disease" in policy or "evidence" in policy, (
            "plasma policy entry %r must carry a disease key or sourced "
            "evidence; a bare global cutoff is not admissible" % (key,))


def test_ordered_5_migration_receipt_counts_legacy_contexts():
    """(5) Legacy contexts without provenance are counted in a migration
    receipt, not silently grandfathered.

    Asserts the committed receipt agrees with the live corpus: the contexts are
    counted, the count is non-trivial, and none of them is quietly exempted.
    """
    import json
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    receipt_path = os.path.join(
        root, "biomarker_enriched_cohorts", "receipts",
        "provenance_failclosed_blast_radius.json")
    assert os.path.exists(receipt_path), (
        "migration receipt is missing; legacy contexts would be "
        "grandfathered without a work list: %s" % receipt_path)
    with open(receipt_path) as fh:
        receipt = json.load(fh)

    br = receipt["blast_radius"]
    for field in ("contexts_with_tmb", "contexts_with_complete_provenance",
                  "contexts_missing_provenance",
                  "contexts_currently_receiving_tmb_boost",
                  "contexts_that_will_lose_tmb_boost",
                  "contexts_recovered_by_independent_msi_h"):
        assert field in br, field
        assert isinstance(br[field], int), field

    # The corpus carries TMB values and none of them carries provenance, so the
    # migration list is exactly the TMB-bearing corpus.
    assert br["contexts_with_tmb"] > 0
    assert br["contexts_missing_provenance"] == br["contexts_with_tmb"]
    assert br["contexts_with_complete_provenance"] == 0
    # Every context that had a TMB boost lost it; none was grandfathered.
    assert (br["contexts_that_will_lose_tmb_boost"]
            == br["contexts_currently_receiving_tmb_boost"])
    assert br["contexts_recovered_by_independent_msi_h"] <= \
        br["contexts_that_will_lose_tmb_boost"]
    # The receipt must name the required upstream work, not just the number.
    assert receipt["required_upstream_backfill"]
    # Both phases must be present, so the delta is measured and not asserted.
    assert receipt["phase_before"]["generated_at_commit"]
    assert receipt["phase_after"]["generated_at_commit"]


# =====================================================================
# I. provenance is resolved inline for dicts that never met the schema
# =====================================================================
# Mirrors section F. The production caller in ``sporadic_gates`` passes a plain
# dict, so if naming an assay had no effect there, the ordered upstream
# backfill would be ineffective on the one production path that exists.

@pytest.mark.parametrize("raw,want_status,want_reason,want_boost", [
    # No assay identifier at all -> genuinely missing.
    ({"tmb": 45.0}, "WITHHELD", "ASSAY_PROVENANCE_MISSING", 1.0),
    # Named tissue assay -> derivable, resolved, boosted.
    ({"tmb": 45.0, "assay_name": "Guardant360 TissueNext",
      "metadata_is_guardant": True}, "VALID", None, 1.35),
    # Named plasma assay -> derivable, resolved, still no tissue reuse.
    ({"tmb": 45.0, "assay_name": "GuardantOMNI",
      "metadata_is_guardant": True}, "WITHHELD",
     "PLASMA_TMB_THRESHOLD_NOT_SOURCED", 1.0),
    # Named but ambiguous -> adjudication, unchanged from v0.3.
    ({"tmb": 45.0, "assay_name": "Guardant360"}, "WITHHELD",
     "PROVENANCE_REQUIRES_ADJUDICATION", 1.0),
    # Named, resolved, reports no TMB -> not poolable, unchanged from v0.3.
    ({"tmb": 45.0, "assay_name": "Guardant Reveal",
      "metadata_is_guardant": True}, "WITHHELD",
     "NOT_ELIGIBLE_FOR_POOLED_TMB", 1.0),
])
def test_raw_dict_provenance_is_resolved_inline(raw, want_status, want_reason,
                                                want_boost):
    boost, r = apply_io_boost(dict(raw))
    assert r["tmb_signal_status"] == want_status
    assert r["tmb_withheld_reason"] == want_reason
    assert boost == want_boost
    if want_reason == "ASSAY_PROVENANCE_MISSING":
        assert r["assay_provenance_source"] is None
    else:
        assert r["assay_provenance_source"] == "computed_inline"


def test_inline_provenance_never_overrides_a_supplied_record():
    """A context that already carries assay_provenance keeps it; the inline
    path is a fallback, not a re-resolution."""
    supplied = resolve_assay_provenance(assay_name="Guardant360 TissueNext",
                                        metadata_is_guardant=True)
    raw = {"tmb": 45.0, "assay_provenance": supplied,
           # Deliberately contradictory bare name: if the inline path re-ran,
           # this would route to adjudication instead of boosting.
           "assay_name": "Guardant360"}
    boost, r = apply_io_boost(raw)
    assert r["assay_provenance_source"] == "context"
    assert r["tmb_signal_status"] == "VALID"
    assert boost == 1.35
