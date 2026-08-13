"""Tests for the TMB plausibility guard and the assay provenance resolver.

Every assertion is pre-written against a stated expectation.

Two classes of test live here:

  * hand-picked inputs, which can only fail if the code contradicts a written
    contract, and
  * real-data replay over the two committed cohort files, which can fail
    against data rather than against inputs chosen to pass.

There are no ``pytest.skip`` calls in this file. The three that used to guard
the real-data tests are the reason a regression suite could report green while
never touching a cohort file. Missing cohort data is now a hard failure with
the expected path in the message.
"""
import hashlib
import json
import math
import os
from pathlib import Path

import pytest

from api.services.tmb_guard import (CONTRACTS, PLAUSIBLE_MAX_MUT_PER_MB,
                                    cap_biological_tmb,
                                    resolve_assay_provenance)
from api.schemas.tumor_context import TMBMetrics, TumorContext

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Repo-relative by default so the suite runs in CI and in any clone. The env
# override exists only for out-of-tree cohort copies.
DATA = os.environ.get(
    "TMB_COHORT_DIR",
    str(_REPO_ROOT / "biomarker_enriched_cohorts" / "data"))


# ------------------------------------------------------------------ TMB guard
def test_low_burden_passes_unchanged():
    r = cap_biological_tmb(3.5)
    assert r["tmb_out"] == 3.5 and r["flag"] == "TMB_LOW"
    assert r["excluded"] is False and r["capped"] is False


def test_hypermutated_label():
    assert cap_biological_tmb(25.0)["flag"] == "HYPERMUTATED"


def test_ultramutated_is_kept_not_capped():
    """The value the directive would have deleted. 382.633 is the observed max
    in the committed colorectal cohort."""
    r = cap_biological_tmb(382.633)
    assert r["flag"] == "ULTRAMUTATED_PLAUSIBLE"
    assert r["tmb_out"] == 382.633
    assert r["excluded"] is False
    assert r["capped"] is False


def test_boundary_100_is_not_an_exclusion():
    for v in (99.999, 100.0, 100.001):
        r = cap_biological_tmb(v)
        assert r["excluded"] is False, v
        assert r["tmb_out"] == v, v


def test_overflow_above_plausibility_bound_is_non_destructive_by_default():
    """DEFECT 6 REGRESSION.

    The production default must not rewrite the value. It flags the record for
    adjudication and excludes it from pooled use; the reported number survives
    so a human can see what was actually reported.
    """
    r = cap_biological_tmb(1500.0)
    assert r["flag"] == "MUTATIONAL_OVERFLOW_REQUIRES_ADJUDICATION"
    assert r["excluded"] is True
    assert r["tmb_out"] == 1500.0        # not modified by default
    assert r["capped"] is False
    assert r["tmb_original"] == 1500.0


def test_strict_cap_never_hides_the_original():
    """DEFECT 6 REGRESSION, research path. strict_cap is opt-in only."""
    r = cap_biological_tmb(1500.0, strict_cap=True)
    assert r["flag"] == "MUTATIONAL_OVERFLOW_EXCLUDED"
    assert r["capped"] is True
    assert r["tmb_original"] == 1500.0
    assert r["tmb_out"] == PLAUSIBLE_MAX_MUT_PER_MB


def test_arithmetic_impossible():
    r = cap_biological_tmb(2.0e6)
    assert r["flag"] == "ARITHMETIC_IMPOSSIBLE" and r["excluded"] is True


def test_negative_and_nonnumeric_and_missing_are_not_coerced():
    assert cap_biological_tmb(-1.0)["flag"] == "NEGATIVE_IMPOSSIBLE"
    assert cap_biological_tmb(">100")["flag"] == "NON_NUMERIC"
    assert cap_biological_tmb("high")["flag"] == "NON_NUMERIC"
    assert cap_biological_tmb(None)["flag"] == "MISSING"
    assert cap_biological_tmb(None)["tmb_out"] is None
    assert cap_biological_tmb(True)["flag"] == "NON_NUMERIC"


def test_missing_and_nonnumeric_never_become_zero():
    """MUST-NOT-REGRESS: absence is not a low burden."""
    for v in (None, "high", ">100", "", "NA"):
        r = cap_biological_tmb(v)
        assert r["tmb_out"] is None, v
        assert r["tmb_out"] != 0.0, v


def test_numeric_string_is_accepted():
    assert cap_biological_tmb("12.5")["tmb_out"] == 12.5


def test_unit_confusion_is_flagged_not_divided():
    """1400 on a 2.0 Mb panel is over the plausibility bound as a density, but
    1400/2.0 = 700 mut/Mb would be plausible if the input were a raw count.
    The guard must flag the ambiguity, not silently divide.

    (First version of this test used panel_size_mb=1.1, where 1400/1.1 = 1272
    is still above the bound, so the branch never fired. The test was wrong,
    not the code.)"""
    r = cap_biological_tmb(1400.0, panel_size_mb=2.0)
    assert r["flag"] == "UNIT_SUSPECT_RAW_COUNT"
    assert r["excluded"] is True
    assert r["tmb_out"] == 1400.0
    assert r["warnings"]


def test_unit_confusion_undetectable_inside_the_plausible_range():
    """Stated limit: a raw count of 400 on a 40 Mb exome is truly 10 mut/Mb but
    arrives as 400, which is plausible. No threshold can catch it."""
    r = cap_biological_tmb(400.0, panel_size_mb=40.0)
    assert r["flag"] == "ULTRAMUTATED_PLAUSIBLE"
    assert r["excluded"] is False


def test_resolution_floor_is_a_separate_axis_from_the_burden_class():
    r = cap_biological_tmb(0.3, panel_size_mb=1.1)
    assert r["below_assay_resolution"] is True
    assert r["flag"] == "TMB_LOW"       # burden class is unaffected
    assert r["excluded"] is False
    assert r["warnings"]


def test_determinism():
    a = cap_biological_tmb(382.633, panel_size_mb=1.1, sample_id="S1")
    b = cap_biological_tmb(382.633, panel_size_mb=1.1, sample_id="S1")
    assert a == b


# ------------------------------------------------- defect 5: panel_size_mb
_BAD_PANELS = [
    ("1.1", "NON_NUMERIC"),        # numeric string, previously a TypeError
    ("abc", "NON_NUMERIC"),
    (True, "NON_NUMERIC"),         # bool is not a measurement
    (-2, "NON_POSITIVE"),
    (0, "NON_POSITIVE"),
    (0.0, "NON_POSITIVE"),
    (float("nan"), "NOT_FINITE"),
    (float("inf"), "NOT_FINITE"),
    (float("-inf"), "NOT_FINITE"),
]


@pytest.mark.parametrize("bad,reason", _BAD_PANELS)
def test_malformed_panel_size_is_a_typed_result_not_an_exception(bad, reason):
    """DEFECT 5 REGRESSION.

    A malformed panel size previously raised (a 500) for the string case and
    was silently ignored for -2 / 0 / nan / inf. It must now produce a typed
    excluded result and must never raise.
    """
    r = cap_biological_tmb(10.0, panel_size_mb=bad)
    assert r["flag"] == "PANEL_SIZE_INVALID"
    assert r["panel_size_invalid_reason"] == reason
    assert r["excluded"] is True
    assert r["below_assay_resolution"] is None
    assert r["classification"] == "UNRESOLVED_PANEL"
    assert r["panel_size_mb_in"] == bad or r["panel_size_mb_in"] is bad \
        or (isinstance(bad, float) and math.isnan(bad))


def test_no_malformed_panel_size_raises():
    """Stated as an absence: pytest.raises must NOT trigger for any input."""
    for bad, _reason in _BAD_PANELS:
        try:
            cap_biological_tmb(10.0, panel_size_mb=bad)
        except Exception as exc:                      # pragma: no cover
            pytest.fail("panel_size_mb=%r raised %s: %s"
                        % (bad, type(exc).__name__, exc))


def test_valid_panel_size_still_works():
    r = cap_biological_tmb(10.0, panel_size_mb=1.1)
    assert r["flag"] != "PANEL_SIZE_INVALID"
    assert r["panel_size_invalid_reason"] is None
    assert r["excluded"] is False


# ------------------------------------------------------------- provenance
def test_guardant_name_with_false_metadata_is_a_recorded_contradiction():
    """DEFECT 7 REGRESSION.

    On contradiction the canonical flag must be withheld. Both candidate
    derivations are preserved so an adjudicator can see the disagreement
    rather than a silently chosen winner.
    """
    r = resolve_assay_provenance("Guardant360 Liquid CDx",
                                 metadata_is_guardant=False)
    assert r["name_matches_guardant"] is True
    assert r["verdict"] == "PROVENANCE_CONTRADICTION"
    assert r["requires_adjudication"] is True
    assert r["metadata_is_guardant"] is False      # original retained
    # canonical values withheld
    assert r["vendor"] is None
    assert r["specimen"] == "UNRESOLVED"
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["eligible_for_pooled_tmb"] is False
    # both candidate sets preserved
    assert r["name_derived_vendor"] == "GUARDANT"
    assert r["metadata_derived_vendor"] == "NOT_GUARDANT"
    assert r["name_derived_specimen"] == "PLASMA"


def test_guardant_tissue_assay_resolves_ptmb_to_false():
    """The case the requested regex rule would have got wrong."""
    r = resolve_assay_provenance("Guardant360 TissueNext",
                                 metadata_is_guardant=True)
    assert r["vendor"] == "GUARDANT"
    assert r["specimen"] == "TISSUE"
    assert r["tmb_measurand"] == "tTMB_TISSUE"
    assert r["IS_GUARDANT_PTMB"] is False
    assert r["ptmb_flag_resolved"] is True
    assert r["requires_adjudication"] is False
    # two shipped gene panels agree on every axis the flag depends on
    assert r["product_version"] == "AMBIGUOUS"


def test_guardant_plasma_assay_resolves_ptmb_to_true():
    r = resolve_assay_provenance("GuardantOMNI", metadata_is_guardant=True)
    assert r["IS_GUARDANT_PTMB"] is True
    assert r["ptmb_flag_resolved"] is True
    assert r["eligible_for_pooled_tmb"] is True
    assert r["tmb_measurand"] == "bTMB_PLASMA"
    assert r["panel_footprint_mb"] == 2.145


def test_explicit_specimen_field_overrides_the_product_name():
    r = resolve_assay_provenance("Guardant360", metadata_is_guardant=True,
                                 specimen_type="tissue")
    assert r["specimen"] == "TISSUE"
    assert r["specimen_source"] == "specimen_type_field"
    assert r["IS_GUARDANT_PTMB"] is False


def test_unknown_guardant_product_stays_unresolved_and_is_not_pooled():
    r = resolve_assay_provenance("Guardant Experimental Panel v9",
                                 metadata_is_guardant=True)
    assert r["specimen"] == "UNRESOLVED"
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["requires_adjudication"] is True
    assert r["eligible_for_pooled_tmb"] is False


def test_metadata_true_but_name_absent_is_also_a_contradiction():
    r = resolve_assay_provenance("FoundationOne CDx",
                                 metadata_is_guardant=True)
    assert r["verdict"] == "PROVENANCE_CONTRADICTION"
    assert r["requires_adjudication"] is True


def test_non_guardant_resolves_cleanly():
    r = resolve_assay_provenance("FoundationOne CDx",
                                 metadata_is_guardant=False)
    assert r["verdict"] == "NOT_GUARDANT"
    assert r["IS_GUARDANT_PTMB"] is False
    assert r["requires_adjudication"] is False


def test_case_insensitive_and_none_safe():
    assert resolve_assay_provenance("guardant360 liquid")["vendor"] == "GUARDANT"
    assert resolve_assay_provenance(None)["verdict"] == "NOT_GUARDANT"


# ------------------------------------------------- defect 1: token matching
def test_defect_1a_foundationone_is_never_read_as_guardant_plasma():
    """DEFECT 1a REGRESSION.

    A bare ``CDX`` substring used to make FoundationOne CDx resolve to
    GUARDANT / PLASMA / pTMB=True. The name must now derive Foundation
    Medicine and tissue, and the contradicting metadata must withhold the
    canonical flag rather than pick a side.
    """
    r = resolve_assay_provenance("FoundationOne CDx",
                                 metadata_is_guardant=True)
    assert r["name_derived_vendor"] == "FOUNDATION_MEDICINE"
    assert r["name_derived_specimen"] == "TISSUE"
    assert r["name_matches_guardant"] is False
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["requires_adjudication"] is True
    assert r["eligible_for_pooled_tmb"] is False


def test_defect_1b_bare_guardant360_resolves_to_the_exact_adjudication_contract():
    """DEFECT 1b REGRESSION.

    A bare vendor-family string is ambiguous across products that differ in
    BOTH specimen class and TMB-reporting capability. Nothing may be inferred
    from it. This is the exact seven-field contract that was ordered.
    """
    r = resolve_assay_provenance("Guardant360")
    assert r["vendor"] == "GUARDANT"
    assert r["product"] == "UNRESOLVED"
    assert r["specimen"] == "UNRESOLVED"
    assert r["reports_tmb"] == "UNRESOLVED"
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["requires_adjudication"] is True
    assert r["eligible_for_pooled_tmb"] is False
    assert r["verdict"] == "PRODUCT_UNRESOLVED"


def test_defect_1b_explicit_product_fields_still_resolve_a_bare_family_string():
    """The escape hatch: structured product fields resolve the exact product.
    They do not globally reinterpret the bare family string."""
    r = resolve_assay_provenance("Guardant360",
                                 product="Guardant360 TissueNext",
                                 product_version="v2_498gene")
    assert r["specimen"] == "TISSUE"
    assert r["tmb_measurand"] == "tTMB_TISSUE"
    assert r["eligible_for_pooled_tmb"] is True
    assert r["IS_GUARDANT_PTMB"] is False


def test_defect_1b_word_boundary_fix_did_not_reintroduce_the_false_negative():
    """Control. GuardantOMNI is the assay the broken regex was widened for."""
    r = resolve_assay_provenance("GuardantOMNI")
    assert r["vendor"] == "GUARDANT"
    assert r["specimen"] == "PLASMA"
    assert r["IS_GUARDANT_PTMB"] is True
    assert r["eligible_for_pooled_tmb"] is True


# ---------------------------------------------- defect 2: strict bool typing
@pytest.mark.parametrize("bad", ["false", "true", "False", "True", "",
                                 0, 1, 0.0, 1.0, [], {}])
def test_defect_2_non_bool_metadata_is_typed_invalid_never_agree(bad):
    """DEFECT 2 REGRESSION.

    ``metadata_is_guardant`` is exactly ``bool | None``. An identity check
    against ``False`` let the string "false" and the int 0 pass through as a
    silent agreement. Any non-bool must be rejected before any inference.
    """
    r = resolve_assay_provenance("GuardantOMNI", metadata_is_guardant=bad)
    assert r["verdict"] == "METADATA_TYPE_INVALID"
    assert r["verdict"] != "AGREE"
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["requires_adjudication"] is True
    assert r["eligible_for_pooled_tmb"] is False


@pytest.mark.parametrize("good,expected_verdict", [
    (True, "AGREE"),
    (False, "PROVENANCE_CONTRADICTION"),
    (None, "METADATA_ABSENT_NAME_USED"),
])
def test_defect_2_the_three_legal_values_are_accepted(good, expected_verdict):
    r = resolve_assay_provenance("GuardantOMNI", metadata_is_guardant=good)
    assert r["verdict"] == expected_verdict


# ------------------------------------------ defect 3: tolerant specimen text
@pytest.mark.parametrize("text,expected", [
    ("plasma EDTA", "PLASMA"),
    ("Plasma (Streck)", "PLASMA"),
    ("whole blood", "PLASMA"),
    ("cfDNA, peripheral blood", "PLASMA"),
    ("FFPE block", "TISSUE"),
    ("fresh frozen tissue", "TISSUE"),
    ("core needle biopsy", "TISSUE"),
])
def test_defect_3_free_text_specimen_is_parsed_not_exact_matched(text, expected):
    """DEFECT 3 REGRESSION. Exact-match-only parsing sent every realistic
    specimen string to UNRESOLVED."""
    r = resolve_assay_provenance("Guardant360", metadata_is_guardant=True,
                                 specimen_type=text)
    assert r["specimen"] == expected, text
    assert r["specimen_source"] == "specimen_type_field"


def test_defect_3_unrecognised_specimen_text_is_still_unresolved():
    r = resolve_assay_provenance("Guardant360", metadata_is_guardant=True,
                                 specimen_type="xyzzy")
    assert r["specimen"] == "UNRESOLVED"
    assert r["requires_adjudication"] is True


def test_defect_3_contradictory_specimen_text_is_a_conflict_not_a_guess():
    r = resolve_assay_provenance("GuardantOMNI", metadata_is_guardant=True,
                                 specimen_type="plasma and FFPE tissue")
    assert r["specimen"] == "UNRESOLVED"
    assert r["requires_adjudication"] is True


# --------------------------- defect 4: vendor+plasma is not TMB capability
def test_defect_4_guardant_reveal_reports_no_tmb():
    """DEFECT 4 REGRESSION.

    Reveal is a methylation-based MRD assay on a ~0.5 Mb footprint. It is
    Guardant, it is plasma, and it does not report TMB. Vendor and specimen
    were being conflated with capability.
    """
    r = resolve_assay_provenance("Guardant Reveal", metadata_is_guardant=True)
    assert r["vendor"] == "GUARDANT"
    assert r["specimen"] == "PLASMA"
    assert r["reports_tmb"] == "NO"
    assert r["tmb_measurand"] == "NONE"
    assert r["IS_GUARDANT_PTMB"] is False
    assert r["ptmb_flag_resolved"] is True
    assert r["eligible_for_pooled_tmb"] is False


@pytest.mark.parametrize("name", ["Guardant360 CDx", "Guardant360 Response"])
def test_defect_4_unsourced_tmb_capability_stays_unresolved(name):
    """No retrieved document lists TMB as an output of either product, so
    capability is UNRESOLVED. Not False (that would be an unsourced negative
    claim) and not True (that was the defect)."""
    r = resolve_assay_provenance(name, metadata_is_guardant=True)
    assert r["vendor"] == "GUARDANT"
    assert r["specimen"] == "PLASMA"
    assert r["reports_tmb"] == "UNRESOLVED"
    assert r["IS_GUARDANT_PTMB"] is None
    assert r["ptmb_flag_resolved"] is False
    assert r["eligible_for_pooled_tmb"] is False


# ------------------------------------------------ contract table integrity
def test_contract_table_every_row_carries_evidence():
    for c in CONTRACTS:
        assert c.evidence and c.evidence.strip(), \
            "%s %s has no evidence string" % (c.product, c.product_version)


def test_contract_table_capability_and_measurand_cannot_disagree():
    for c in CONTRACTS:
        if c.reports_tmb is True:
            assert c.tmb_measurand != "UNRESOLVED", \
                "%s claims TMB but the measurand is UNRESOLVED" % c.product
            assert c.tmb_measurand != "NONE", c.product
        if c.reports_tmb is False:
            assert c.tmb_measurand == "NONE", c.product
        if c.reports_tmb is None:
            assert c.tmb_measurand == "UNRESOLVED", c.product


def test_contract_table_has_no_duplicate_product_versions():
    keys = [(c.product, c.product_version) for c in CONTRACTS]
    assert len(keys) == len(set(keys)), "duplicate (product, product_version)"


def test_contract_table_specimen_and_measurand_are_consistent():
    for c in CONTRACTS:
        if c.tmb_measurand == "bTMB_PLASMA":
            assert c.specimen_class == "PLASMA", c.product
        if c.tmb_measurand == "tTMB_TISSUE":
            assert c.specimen_class == "TISSUE", c.product


def test_contract_table_footprints_are_positive_when_supplied():
    for c in CONTRACTS:
        if c.panel_footprint_mb is not None:
            assert isinstance(c.panel_footprint_mb, float), c.product
            assert math.isfinite(c.panel_footprint_mb) and \
                c.panel_footprint_mb > 0, c.product


# ---------------------------------------------------------------------------
# Live-schema wiring. These assert the guard is actually reached through the
# TumorContext choke point, not merely importable.
# ---------------------------------------------------------------------------

def _ctx(**kw):
    base = dict(level="L1", completeness_score=0.5)
    base.update(kw)
    return TumorContext(**base)


def test_schema_wires_the_guard_and_does_not_touch_the_mss_ultramutated_tail():
    """382.633 is the observed COADREAD maximum. It must survive intact."""
    c = _ctx(tmb=382.633)
    assert c.tmb == 382.633
    assert c.tmb_guard["flag"] == "ULTRAMUTATED_PLAUSIBLE"
    assert c.tmb_guard["capped"] is False
    assert c.tmb_guard["excluded"] is False


def test_schema_does_not_rewrite_an_overflow_value_in_production():
    """DEFECT 6 REGRESSION at the schema choke point.

    Production runs strict_cap=False. The reported value survives, the record
    is excluded from pooled use, and nothing is silently replaced by 1000.
    """
    c = _ctx(tmb=5000.0)
    assert c.tmb == 5000.0
    assert c.tmb != PLAUSIBLE_MAX_MUT_PER_MB
    assert c.tmb_guard["capped"] is False
    assert c.tmb_guard["tmb_original"] == 5000.0
    assert c.tmb_guard["flag"] == "MUTATIONAL_OVERFLOW_REQUIRES_ADJUDICATION"
    assert c.tmb_guard["excluded"] is True


def test_schema_passes_panel_size_through_to_the_resolution_floor():
    c = _ctx(tmb=0.3, tmb_metrics=TMBMetrics(value=0.3, panel_size_mb=1.1))
    assert c.tmb_guard["below_assay_resolution"] is True
    assert c.tmb == 0.3


def test_schema_absent_tmb_leaves_the_guard_unpopulated():
    c = _ctx()
    assert c.tmb is None and c.tmb_guard is None


def test_schema_resolves_guardant_tissuenext_to_tissue_not_plasma():
    c = _ctx(tmb=12.0, assay_name="Guardant360 TissueNext")
    assert c.specimen_class == "TISSUE"
    assert c.assay_provenance["vendor"] == "GUARDANT"
    assert c.assay_provenance["IS_GUARDANT_PTMB"] is False
    assert c.assay_provenance["ptmb_flag_resolved"] is True


def test_schema_only_guardantomni_of_the_plasma_family_asserts_ptmb():
    """Behaviour change disclosed at review: CDx and Response no longer yield
    a pooled pTMB flag, because no retrieved document sources the capability.
    All three still resolve to plasma."""
    for name in ("Guardant360 Liquid CDx", "GuardantOMNI",
                 "Guardant360 Response"):
        c = _ctx(tmb=12.0, assay_name=name)
        assert c.specimen_class == "PLASMA", name
    assert _ctx(tmb=12.0, assay_name="GuardantOMNI") \
        .assay_provenance["IS_GUARDANT_PTMB"] is True
    for name in ("Guardant360 Liquid CDx", "Guardant360 Response"):
        c = _ctx(tmb=12.0, assay_name=name)
        assert c.assay_provenance["IS_GUARDANT_PTMB"] is None, name
        assert c.assay_provenance["eligible_for_pooled_tmb"] is False, name


def test_schema_non_guardant_assay_is_not_flagged_as_ptmb():
    c = _ctx(tmb=12.0, assay_name="FoundationOne CDx")
    assert c.assay_provenance["vendor"] != "GUARDANT"
    assert c.assay_provenance["IS_GUARDANT_PTMB"] is False


def test_schema_rejects_a_non_bool_metadata_flag_at_the_boundary():
    """StrictBool. The string "false" must not silently become False."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _ctx(tmb=12.0, assay_name="GuardantOMNI", metadata_is_guardant="false")
    with pytest.raises(ValidationError):
        _ctx(tmb=12.0, assay_name="GuardantOMNI", metadata_is_guardant=0)


def test_schema_free_text_specimen_field_reaches_the_resolver():
    c = _ctx(tmb=12.0, assay_name="Guardant360",
             assay_specimen_text="plasma EDTA")
    assert c.specimen_class == "PLASMA"


# -------------------------------------------- the tests that can actually fail
# Marked `cohort` so CI runs them in a dedicated job after verifying the two
# pinned checksums. There is no skip path: absent data fails.
COHORTS = [("coadread_tcga_pan_can_atlas_2018_enriched_v1.json", 534, 14, 0),
           ("ucec_tcga_pan_can_atlas_2018_enriched_v1.json", 517, 49, 0)]

COHORT_SHA256 = {
    "coadread_tcga_pan_can_atlas_2018_enriched_v1.json":
        "8d78e14e30bccba3697fc2906b54881900015c534d416e88c87d12487274bee1",
    "ucec_tcga_pan_can_atlas_2018_enriched_v1.json":
        "3cf180238e9d78f107c4e8b645489be894c010de7f0e2833fd48bf69aa75f494",
}


def _cohort_path(fname):
    """Hard failure, never a skip. A skipped real-data test is how a suite
    reports green while never touching the data it claims to guard."""
    path = os.path.join(DATA, fname)
    assert os.path.exists(path), (
        "cohort file missing: %s\n"
        "  expected at: %s\n"
        "  Both cohort files are tracked in this repository. Set TMB_COHORT_DIR "
        "only to point at an out-of-tree copy. This is a hard failure by "
        "design: the previous suite skipped here and reported green."
        % (fname, path))
    return path


@pytest.mark.cohort
@pytest.mark.parametrize("fname", sorted(COHORT_SHA256))
def test_cohort_files_match_their_pinned_checksums(fname):
    path = _cohort_path(fname)
    with open(path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    assert digest == COHORT_SHA256[fname], (
        "%s content changed.\n  expected sha256 %s\n  observed sha256 %s\n"
        "  Every count asserted below is pinned to the expected bytes."
        % (fname, COHORT_SHA256[fname], digest))


@pytest.mark.cohort
@pytest.mark.parametrize("fname,n_expected,n_over_100,n_excluded_expected",
                         COHORTS)
def test_real_cohort_exclusion_count(fname, n_expected, n_over_100,
                                     n_excluded_expected):
    """Replay a committed cohort through the guard.

    Pre-written expectation: the guard excludes n_excluded_expected samples,
    while a 100 mut/Mb cap would have altered n_over_100 of them.
    """
    path = _cohort_path(fname)
    with open(path) as fh:
        recs = json.load(fh)["cohort"]["patients"]
    vals = [r["tmb"] for r in recs if r.get("tmb") is not None]
    assert len(vals) == n_expected

    out = [cap_biological_tmb(v) for v in vals]
    excluded = [o for o in out if o["excluded"]]
    assert len(excluded) == n_excluded_expected, \
        "guard excluded %d, expected %d" % (len(excluded), n_excluded_expected)

    would_be_capped = [v for v in vals if float(v) > 100.0]
    assert len(would_be_capped) == n_over_100
    assert all(o["capped"] is False for o in out)
    assert all(o["tmb_out"] == float(v) for o, v in zip(out, vals))


@pytest.mark.cohort
def test_the_directive_cap_would_have_moved_63_samples():
    """One number, stated so it can be checked: how many committed samples a
    100 mut/Mb hard cap changes across both cohorts."""
    total = 0
    for fname, _, _, _ in COHORTS:
        path = _cohort_path(fname)
        with open(path) as fh:
            recs = json.load(fh)["cohort"]["patients"]
        total += sum(1 for r in recs
                     if r.get("tmb") is not None and float(r["tmb"]) > 100.0)
    assert total == 63


@pytest.mark.cohort
def test_guard_is_a_no_op_for_every_real_cohort_value_below_the_bound():
    """Regression: the wiring must not silently alter any committed value."""
    moved = 0
    checked = 0
    for fn, _n, _o100, _o1000 in COHORTS:
        path = _cohort_path(fn)
        with open(path) as fh:
            d = json.load(fh)
        for p in d["cohort"]["patients"]:
            t = p.get("tmb")
            if t is None:
                continue
            checked += 1
            if _ctx(tmb=float(t)).tmb != float(t):
                moved += 1
    assert checked == 1051, "expected 534 + 517 typed values, saw %d" % checked
    assert moved == 0
