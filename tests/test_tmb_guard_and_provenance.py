"""Tests for the TMB plausibility guard and the Guardant provenance resolver.

Every assertion is pre-written against a stated expectation. The two tests at
the end are the ones that can fail against real data rather than against
hand-picked inputs: they replay both committed cohort files through the guard
and assert the exact number of exclusions.
"""
import json
import os
from pathlib import Path

import pytest

from api.services.tmb_guard import (PLAUSIBLE_MAX_MUT_PER_MB,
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


def test_overflow_above_plausibility_bound():
    r = cap_biological_tmb(1500.0)
    assert r["flag"] == "MUTATIONAL_OVERFLOW_EXCLUDED"
    assert r["excluded"] is True
    assert r["tmb_out"] == 1500.0        # not modified by default
    assert r["capped"] is False


def test_strict_cap_never_hides_the_original():
    r = cap_biological_tmb(1500.0, strict_cap=True)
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


# ------------------------------------------------------------- provenance
def test_guardant_name_with_false_metadata_is_a_recorded_contradiction():
    r = resolve_assay_provenance("Guardant360 Liquid CDx",
                                 metadata_is_guardant=False)
    assert r["name_matches_guardant"] is True
    assert r["vendor"] == "GUARDANT"
    assert r["verdict"] == "PROVENANCE_CONTRADICTION"
    assert r["requires_adjudication"] is True
    assert r["metadata_is_guardant"] is False      # original retained
    assert r["IS_GUARDANT_PTMB"] is True           # specimen resolves to plasma
    assert r["eligible_for_pooled_tmb"] is False   # blocked by adjudication


def test_guardant_tissue_assay_resolves_ptmb_to_false():
    """The case the requested regex rule would have got wrong."""
    r = resolve_assay_provenance("Guardant360 TissueNext",
                                 metadata_is_guardant=True)
    assert r["vendor"] == "GUARDANT"
    assert r["specimen"] == "TISSUE"
    assert r["IS_GUARDANT_PTMB"] is False
    assert r["ptmb_flag_resolved"] is True
    assert r["requires_adjudication"] is False


def test_guardant_plasma_assay_resolves_ptmb_to_true():
    r = resolve_assay_provenance("GuardantOMNI", metadata_is_guardant=True)
    assert r["IS_GUARDANT_PTMB"] is True
    assert r["ptmb_flag_resolved"] is True
    assert r["eligible_for_pooled_tmb"] is True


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


# -------------------------------------------- the tests that can actually fail
COHORTS = [("coadread_tcga_pan_can_atlas_2018_enriched_v1.json", 534, 14, 0),
           ("ucec_tcga_pan_can_atlas_2018_enriched_v1.json", 517, 49, 0)]


@pytest.mark.parametrize("fname,n_expected,n_over_100,n_excluded_expected",
                         COHORTS)
def test_real_cohort_exclusion_count(fname, n_expected, n_over_100,
                                     n_excluded_expected):
    """Replay a committed cohort through the guard.

    Pre-written expectation: the guard excludes n_excluded_expected samples,
    while a 100 mut/Mb cap would have altered n_over_100 of them.
    """
    path = os.path.join(DATA, fname)
    if not os.path.exists(path):
        pytest.skip("cohort file not present: %s" % fname)
    recs = json.load(open(path))["cohort"]["patients"]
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


def test_the_directive_cap_would_have_moved_63_samples():
    """One number, stated so it can be checked: how many committed samples a
    100 mut/Mb hard cap changes across both cohorts."""
    total = 0
    for fname, _, _, _ in COHORTS:
        path = os.path.join(DATA, fname)
        if not os.path.exists(path):
            pytest.skip("cohort files not present")
        recs = json.load(open(path))["cohort"]["patients"]
        total += sum(1 for r in recs
                     if r.get("tmb") is not None and float(r["tmb"]) > 100.0)
    assert total == 63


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


def test_schema_caps_at_the_plausibility_bound_and_keeps_the_original():
    c = _ctx(tmb=5000.0)
    assert c.tmb == PLAUSIBLE_MAX_MUT_PER_MB == 1000.0
    assert c.tmb_guard["capped"] is True
    assert c.tmb_guard["tmb_original"] == 5000.0
    assert c.tmb_guard["flag"] == "MUTATIONAL_OVERFLOW_EXCLUDED"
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


def test_schema_resolves_guardant_plasma_products_to_plasma():
    for name in ("Guardant360 Liquid CDx", "GuardantOMNI", "Guardant360 Response"):
        c = _ctx(tmb=12.0, assay_name=name)
        assert c.specimen_class == "PLASMA", name
        assert c.assay_provenance["IS_GUARDANT_PTMB"] is True, name


def test_schema_non_guardant_assay_is_not_flagged_as_ptmb():
    c = _ctx(tmb=12.0, assay_name="FoundationOne CDx")
    assert c.assay_provenance["vendor"] != "GUARDANT"
    assert c.assay_provenance["IS_GUARDANT_PTMB"] is False


def test_guard_is_a_no_op_for_every_real_cohort_value_below_the_bound():
    """Regression: the wiring must not silently alter any committed value."""
    moved = 0
    for fn, _n, _o100, _o1000 in COHORTS:
        path = os.path.join(DATA, fn)
        if not os.path.exists(path):
            pytest.skip("cohort file absent: %s" % fn)
        d = json.load(open(path))
        for p in d["cohort"]["patients"]:
            t = p.get("tmb")
            if t is None:
                continue
            if _ctx(tmb=float(t)).tmb != float(t):
                moved += 1
    assert moved == 0
