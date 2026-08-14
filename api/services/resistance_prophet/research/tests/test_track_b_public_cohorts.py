"""Pin the committed Track B public-cohort dataset: denominators and checksums.

These tests are deliberately about the *data contract*, not about any model. They pin:

  - the accession -> package-object mapping and the pinned upstream source
  - every per-cohort denominator, event count and exclusion tally
  - the GSE49997 204 -> 194 -> 193 reconciliation, by named sample
  - that the documented Track B v3 518/52 pooled set is recorded as NOT_RECONCILED
  - sha256 of every committed file
  - the 14-gene panel, its contractual order, and the frozen five
  - the endpoint vocabulary, units and its independence from model output

No model is fitted and no gate or grade is asserted to have changed.
"""
from __future__ import annotations

import hashlib
import json
import pathlib

import pytest

pq = pytest.importorskip("pyarrow.parquet")

REPO = pathlib.Path(__file__).resolve().parents[5]
DATA = REPO / "data" / "track_b_public_v1"

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
FROZEN_FIVE = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
PANEL_14 = FROZEN_FIVE + [
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]

# accession -> (geo, package, annotated, analysis_set, events, strict_set, strict_events)
EXPECTED = {
    "GSE17260": (110, 110, 110, 110, 17, 110, 17),
    "GSE26193": (107, 107, 107, 107, 9, 0, 0),
    "GSE30161": (58, 58, 58, 53, 9, 53, 9),
    "GSE49997": (204, 204, 194, 193, 13, 0, 0),
    "GSE9891": (285, 285, 285, 231, 15, 219, 14),
}
EXPECTED_EXCLUSIONS = {
    "GSE17260": {},
    "GSE26193": {},
    "GSE30161": {"EXCLUDED_ENDPOINT_INDETERMINATE": 5},
    "GSE49997": {"EXCLUDED_ENDPOINT_INDETERMINATE": 11},
    "GSE9891": {
        "EXCLUDED_SPECIMEN_NOT_INVASIVE_TUMOR": 18,
        "EXCLUDED_NEOADJUVANT_TREATED_SPECIMEN": 18,
        "EXCLUDED_ENDPOINT_INDETERMINATE": 18,
    },
}
GSE49997_UNANNOTATED = [
    "GSM1211542", "GSM1211545", "GSM1211562", "GSM1211568", "GSM1211629",
    "GSM1211636", "GSM1211642", "GSM1211682", "GSM1211731", "GSM1211738",
]
UPSTREAM_SHA256 = "692394c66d501b0630678ce9a1ea54e4a6d0c5e8947efa807f65d61876d88036"
UPSTREAM_BYTES = 400072625

pytestmark = pytest.mark.skipif(
    not DATA.exists(), reason="Track B public dataset not present in this checkout"
)


def _sha256(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


@pytest.fixture(scope="module")
def den() -> dict:
    return json.loads((DATA / "denominator_by_cohort.json").read_text())


@pytest.fixture(scope="module")
def manifest() -> dict:
    return json.loads((DATA / "MANIFEST.json").read_text())


@pytest.fixture(scope="module")
def phen() -> dict:
    return pq.read_table(DATA / "track_b_phenotypes.parquet").to_pydict()


@pytest.fixture(scope="module")
def expr() -> dict:
    return pq.read_table(DATA / "track_b_14gene_expression.parquet").to_pydict()


# ----------------------------------------------------------------- provenance
def test_upstream_source_is_pinned_to_official_bioconductor(manifest):
    up = manifest["upstream_source"]
    assert up["package"] == "curatedOvarianData"
    assert up["package_version"] == "1.44.0"
    assert up["bioconductor_version"] == "3.20"
    assert up["source_url"].startswith("https://bioconductor.org/packages/3.20/")
    assert up["sha256"] == UPSTREAM_SHA256
    assert up["bytes"] == UPSTREAM_BYTES


def test_accession_to_object_mapping_is_exact(manifest):
    assert manifest["accession_to_object"] == {a: f"{a}_eset" for a in ACCESSIONS}


def test_upstream_tarball_is_not_committed():
    assert not (DATA / "curatedOvarianData_1.44.0.tar.gz").exists()
    line = f"{UPSTREAM_SHA256}  curatedOvarianData_1.44.0.tar.gz"
    assert line in (DATA / "SOURCE_CHECKSUMS.sha256").read_text()


# --------------------------------------------------------------- denominators
@pytest.mark.parametrize("acc", ACCESSIONS)
def test_per_cohort_denominators(den, acc):
    geo, pkg, annot, aset, ev, strict, strict_ev = EXPECTED[acc]
    c = den["cohorts"][acc]
    assert c["n_deposited_in_geo"] == geo
    assert c["n_in_package"] == pkg
    assert c["geo_vs_package_sample_id_check"] == "PASS"
    assert c["n_with_any_clinical_annotation"] == annot
    assert c["n_analysis_set"] == aset
    assert c["n_events_resistant"] == ev
    assert c["n_strict_platinum_set"] == strict
    assert c["n_events_strict_platinum_set"] == strict_ev


@pytest.mark.parametrize("acc", ACCESSIONS)
def test_per_cohort_exclusions(den, acc):
    assert den["cohorts"][acc]["exclusions"] == EXPECTED_EXCLUSIONS[acc]


@pytest.mark.parametrize("acc", ACCESSIONS)
def test_exclusions_sum_to_the_denominator_gap(den, acc):
    c = den["cohorts"][acc]
    gap = c["n_in_package"] - c["n_analysis_set"]
    assert sum(c["exclusions"].values()) == gap


def test_pooled_totals(den):
    p = den["pooled"]
    assert p["n_deposited_in_geo"] == 764
    assert p["n_in_package"] == 764
    assert p["n_analysis_set"] == 694
    assert p["n_events_resistant"] == 63
    assert p["n_strict_platinum_set"] == 382
    assert p["n_events_strict_platinum_set"] == 40


def test_gse49997_204_vs_194_is_reconciled_by_named_samples(den):
    c = den["cohorts"]["GSE49997"]
    assert c["n_deposited_in_geo"] == 204
    assert c["n_in_package"] == 204, "the package ships 204, not 194"
    assert c["n_with_no_clinical_annotation"] == 10
    assert c["public_sample_ids_with_no_clinical_annotation"] == GSE49997_UNANNOTATED
    assert c["n_with_any_clinical_annotation"] == 194
    assert c["n_analysis_set"] == 193
    assert c["n_days_to_tumor_recurrence_recorded"] == 194


def test_gse49997_unannotated_rows_are_retained_not_deleted(phen):
    ids = phen["public_sample_id"]
    idx = [i for i in range(len(ids)) if ids[i] in set(GSE49997_UNANNOTATED)]
    assert len(idx) == 10
    for i in idx:
        assert phen["included_in_analysis_set"][i] is False
        assert phen["endpoint_resistance_class"][i] == "INDETERMINATE"
        assert phen["recurrence_status"][i] is None
        assert phen["days_to_tumor_recurrence"][i] is None


def test_documented_v3_pooled_set_is_recorded_as_not_reconciled(den):
    """518/52 must never be silently claimed as reproduced."""
    r = den["documented_track_b_v3_totals_reconciliation"]
    assert r["documented_n_total"] == 518
    assert r["documented_n_events"] == 52
    assert r["status"] == "NOT_RECONCILED"
    assert r["candidates_matching_both_518_and_52"] == []
    closest = r["candidate_denominators"]["analysis_set_serous_late_stage"]
    assert closest == {"n_total": 574, "n_events": 52}
    assert r["candidates_matching_n_events_52_only"] == ["analysis_set_serous_late_stage"]
    # The event-count agreement must stay labelled as weak evidence.
    assert "weak evidence" in r["finding"]
    assert "NOT modified" in r["consequence"]


def test_platinum_receipt_gap_forces_two_denominators(den):
    for acc in ("GSE26193", "GSE49997"):
        pc = den["cohorts"][acc]["platinum_documented_counts"]
        assert pc["y"] == 0 and pc["unrecorded"] == den["cohorts"][acc]["n_in_package"]
        assert den["cohorts"][acc]["n_strict_platinum_set"] == 0
    assert den["pooled"]["n_strict_platinum_set"] == 382
    assert den["pooled"]["n_analysis_set"] == 694


def test_primary_refractory_is_declared_unpopulatable(den, phen):
    assert "PRIMARY_REFRACTORY" in den["structurally_unpopulatable"]
    assert "PRIMARY_REFRACTORY" not in set(phen["endpoint_detail"])
    assert all(v is None for v in phen["primary_therapy_outcome_success"])


# ------------------------------------------------------------------ checksums
def test_source_checksums_recompute():
    n = 0
    for ln in (DATA / "SOURCE_CHECKSUMS.sha256").read_text().splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        digest, fname = ln.split()
        if fname == "curatedOvarianData_1.44.0.tar.gz":
            continue
        fp = DATA / fname
        assert fp.exists(), fname
        assert _sha256(fp) == digest, fname
        n += 1
    assert n == 7


def test_manifest_sizes_and_hashes_match_disk(manifest):
    for fname, ent in manifest["committed_files"].items():
        fp = DATA / fname
        assert fp.exists(), fname
        assert fp.stat().st_size == ent["bytes"], fname
        assert _sha256(fp) == ent["sha256"], fname


def test_pipeline_scripts_are_hash_pinned(manifest):
    sd = REPO / "scripts" / "track_b_data"
    assert manifest["pipeline_scripts"], "no pipeline scripts recorded"
    for sname, ent in manifest["pipeline_scripts"].items():
        sp = sd / sname
        assert sp.exists(), sname
        assert _sha256(sp) == ent["sha256"], sname


def test_committed_files_stay_git_safe(manifest):
    for fname, ent in manifest["committed_files"].items():
        assert ent["bytes"] < 5_000_000, f"{fname} is too large to commit"


# ------------------------------------------------------------- data contracts
def test_all_three_files_share_one_ordered_sample_index(phen, expr):
    man = pq.read_table(DATA / "cohort_sample_manifest.parquet").to_pydict()
    assert man["public_sample_id"] == expr["public_sample_id"]
    assert man["public_sample_id"] == phen["public_sample_id"]
    assert len(man["public_sample_id"]) == 764
    assert len(set(man["public_sample_id"])) == 764


def test_gene_panel_order_is_contractual_with_frozen_five_first(expr):
    cols = [c for c in expr if c not in ("public_sample_id", "cohort_accession")]
    assert cols == PANEL_14
    assert cols[:5] == FROZEN_FIVE


def test_frozen_five_have_no_missing_values(expr):
    for g in FROZEN_FIVE:
        vals = expr[g]
        assert len(vals) == 764
        assert all(v is not None and v == v for v in vals), g


def test_expression_is_not_pooled_or_renormalised(expr):
    """Two cohorts are log-ratio scales with negative values; three are log2.

    If anything had been z-scored or quantile-pooled across cohorts these
    per-cohort ranges would not survive.
    """
    by_cohort: dict[str, list[float]] = {}
    for i, acc in enumerate(expr["cohort_accession"]):
        for g in PANEL_14:
            by_cohort.setdefault(acc, []).append(expr[g][i])
    assert min(by_cohort["GSE17260"]) < 0.0
    assert min(by_cohort["GSE49997"]) < 0.0
    for acc in ("GSE26193", "GSE30161", "GSE9891"):
        assert min(by_cohort[acc]) > 0.0, acc
    # Cohort means must differ; pooled normalisation would collapse them.
    means = {a: sum(v) / len(v) for a, v in by_cohort.items()}
    assert len({round(m, 6) for m in means.values()}) == 5


def test_endpoint_units_and_vocabulary():
    er = json.loads((DATA / "schema.json").read_text())["endpoint_rule"]
    assert er["rule_id"] == "track_b_public_recurrence_window.v1"
    assert er["window_days"] == 183.0
    assert er["inputs"] == ["recurrence_status", "days_to_tumor_recurrence"]
    assert set(er["classes"]) == {"RESISTANT", "SENSITIVE", "INDETERMINATE"}
    assert "NOT since last platinum dose" in er["units"]
    assert "not from the last platinum dose" in er["reference_timepoint_caveat"]


def test_endpoint_is_independent_of_any_model_output(phen):
    er = json.loads((DATA / "schema.json").read_text())["endpoint_rule"]
    fb = " ".join(er["forbidden_inputs"]).lower()
    assert "model score" in fb and "prophet output" in fb
    forbidden = ("score", "coef", "intercept", "prophet", "signature", "prob", "pred")
    assert not [c for c in phen if any(f in c.lower() for f in forbidden)]


def test_endpoint_rederives_from_the_two_recorded_fields_only(phen):
    n = len(phen["public_sample_id"])
    for i in range(n):
        st, d = phen["recurrence_status"][i], phen["days_to_tumor_recurrence"][i]
        if st is None or d is None:
            want = ("INDETERMINATE", "INDETERMINATE")
        elif st == "recurrence":
            want = (("RESISTANT", "PRIMARY_RESISTANT") if d <= 183.0
                    else ("SENSITIVE", "PLATINUM_SENSITIVE"))
        elif st == "norecurrence":
            want = (("SENSITIVE", "PLATINUM_SENSITIVE") if d >= 183.0
                    else ("INDETERMINATE", "CENSORED_BEFORE_ASSESSMENT"))
        else:
            want = ("INDETERMINATE", "INDETERMINATE")
        got = (phen["endpoint_resistance_class"][i], phen["endpoint_detail"][i])
        assert got == want, phen["public_sample_id"][i]


def test_recurrence_times_are_days_not_months(phen):
    nn = [d for d in phen["days_to_tumor_recurrence"] if d is not None]
    assert len(nn) == 744
    assert min(nn) >= 0.0
    assert max(nn) > 3000.0, "a months-scaled column could not exceed 3000"
    assert max(nn) == pytest.approx(7386.01245)


# ------------------------------------------------------------ duplicate audit
def test_duplicate_audit_found_no_shared_samples():
    a = json.loads((DATA / "duplicate_audit.json").read_text())
    assert a["public_sample_id_collisions"] == 0
    assert a["n_exact_fingerprint_collisions"] == 0
    assert a["near_duplicate_pairs_across_cohorts_r_gt_0.99"] == []
    assert a["near_duplicate_pairs_within_cohort_r_gt_0.99"] == []
    assert a["unique_patient_ID_collisions_across_cohorts"] == {}
    assert a["alt_sample_name_collisions_across_cohorts"] == {}
    assert a["fingerprint_gene_set"]["n_genes"] == 14704


# -------------------------------------------------- no restricted identifiers
def test_only_public_identifiers_are_committed(phen):
    import re

    assert all(re.fullmatch(r"GSM\d+", i) for i in phen["public_sample_id"])
    schema = json.loads((DATA / "schema.json").read_text())
    assert schema["restricted_identifiers"].startswith("None.")


def test_no_credential_shaped_strings_in_committed_text():
    import re

    pats = [
        re.compile(r"gh" + r"[pousr]_[A-Za-z0-9]{20,}"),
        re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ]
    for p in sorted(DATA.iterdir()):
        if not p.is_file() or p.suffix not in (".json", ".md", ".sha256"):
            continue
        t = p.read_text(errors="replace")
        for pat in pats:
            assert not pat.search(t), f"{p.name} matched {pat.pattern[:20]}"


def test_dataset_is_marked_research_use_only():
    readme = (DATA / "README.md").read_text()
    assert "RESEARCH USE ONLY" in readme
    assert "NOT FOR CLINICAL DECISION-MAKING" in readme
    schema = json.loads((DATA / "schema.json").read_text())
    assert "research" in json.dumps(schema["intended_use"]).lower()
