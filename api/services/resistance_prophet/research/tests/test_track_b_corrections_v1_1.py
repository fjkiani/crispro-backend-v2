"""Pin the Track B v1.1 corrective layer: population, endpoint and platform contracts.

These tests are about the *corrected data contract*, not about any model. They are the
pytest-visible counterpart of ``scripts/track_b_data/07_validate_corrections.py`` and
cover the twelve required proof categories:

   1. all 26 canonical blacklist members are flagged
   2. both population definitions reproduce their declared denominators
   3. duplicate-audit scope cannot serialize as package-wide
   4. endpoint variants reproduce their declared counts
   5. boundary samples change labels as expected
   6. early recurrence is flagged and kept separate
   7. cohort prevalence heterogeneity is preserved
   8. random pooled CV is rejected
   9. composite probes cannot enter the unique-symbol matrix
  10. raw and rescaled matrices cannot be confused
  11. GSE26193 source precision is retained
  12. regeneration remains deterministic (checksum + manifest integrity)

Plus two contracts specific to the correction commit: the frozen v1.0 layer is still
byte-identical to commit 88a0195, and every superseded statement carries a replacement.

No model is fitted, no v2/v3 coefficient is referenced, and no gate or grade is asserted
to have changed. RESEARCH USE ONLY.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib

import pytest

pq = pytest.importorskip("pyarrow.parquet")

REPO = pathlib.Path(__file__).resolve().parents[5]
V1 = REPO / "data" / "track_b_public_v1"
V11 = REPO / "data" / "track_b_public_v1_1"

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
FROZEN_FIVE = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
PANEL_14 = FROZEN_FIVE + [
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]

PRE_CORRECTION_PARENT = "88a019555300f9eaa1d2bd06f363c239da0c1a89"
CANONICAL_CONFIG_SHA256 = (
    "20a93c1ecde6a1bb5f9819853a2cb090acf5f53433ad8997a57a4080b84c9b75"
)
RAW_SHA256 = "18a4ff856bd2abff0b54b737e1ce5d78714efdcf1879a6284f79dda11e613b1c"
RESCALED_SHA256 = "27f359856ac3307877a877c8663fe26b438972660a3f8e29b442bca3e8172828"

# The 26 GSE17260 samples in curatedOvarianData's canonical `duplicates` removal list.
BLACKLIST_26 = [
    "GSM432225", "GSM432234", "GSM432235", "GSM432259", "GSM432265", "GSM432274",
    "GSM432277", "GSM432284", "GSM432287", "GSM432290", "GSM432291", "GSM432293",
    "GSM432296", "GSM432298", "GSM432301", "GSM432303", "GSM432305", "GSM432308",
    "GSM432311", "GSM432313", "GSM432314", "GSM432315", "GSM432318", "GSM432319",
    "GSM432322", "GSM432328",
]

POP_INTERNAL = "FIVE_COHORT_INTERNAL"
POP_CANONICAL = "CURATED_OVARIAN_CANONICAL_COMPATIBLE"
DENOM_STATUS = "TRACK_B_DENOMINATOR_NOT_RECONCILED"
CV_PROHIBITION = "RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING"

THRESHOLDS = [91.25, 152.5, 183.0, 213.5, 365.25]
PRIMARY = 183.0
# threshold -> (RESISTANT, SENSITIVE, INDETERMINATE) over all 764 package rows
EXPECTED_VARIANT_COUNTS = {
    91.25: (27, 706, 31),
    152.5: (48, 680, 36),
    183.0: (67, 660, 37),
    213.5: (83, 642, 39),
    365.25: (229, 482, 53),
}
# cohort -> total package rows shipped (all rows, before inclusion gates)
EXPECTED_COHORT_TOTAL_ROWS = {
    "GSE17260": 110,
    "GSE26193": 107,
    "GSE30161": 58,
    "GSE49997": 204,
    "GSE9891": 285,
}
# cohort -> (analysis n, resistant events)
EXPECTED_COHORT_PREVALENCE = {
    "GSE17260": (110, 17),
    "GSE26193": (107, 9),
    "GSE30161": (53, 9),
    "GSE49997": (193, 13),
    "GSE9891": (231, 15),
}

pytestmark = pytest.mark.skipif(
    not V11.exists(), reason="Track B v1.1 corrective layer not present in this checkout"
)


def _sha256(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _load(name: str) -> dict:
    return json.loads((V11 / name).read_text())


@pytest.fixture(scope="module")
def man() -> dict:
    return pq.read_table(V11 / "cohort_sample_manifest_v1_1.parquet").to_pydict()


@pytest.fixture(scope="module")
def phen() -> dict:
    return pq.read_table(V11 / "track_b_phenotypes_v1_1.parquet").to_pydict()


@pytest.fixture(scope="module")
def ids(man: dict) -> list[str]:
    return man["public_sample_id"]


# ---------------------------------------------------------------------------
# 0. the frozen pre-correction layer is untouched
# ---------------------------------------------------------------------------

def test_frozen_v1_0_files_still_match_the_pre_correction_commit() -> None:
    notice = _load("CORRECTION_NOTICE.json")
    assert notice["pre_correction_parent_commit"] == PRE_CORRECTION_PARENT
    pinned = notice["pre_correction_file_hashes"]
    assert len(pinned) == 9
    for fname, ent in pinned.items():
        p = V1 / fname
        assert p.exists(), fname
        assert _sha256(p) == ent["sha256"], fname
        assert p.stat().st_size == ent["bytes"], fname


def test_correction_layer_does_not_live_inside_the_frozen_directory() -> None:
    generated = {p.name for p in V11.iterdir() if p.is_file()}
    frozen = {p.name for p in V1.iterdir() if p.is_file()}
    # the only new file inside the frozen directory is the pointer banner
    committed_hashes = {
        name: entry["sha256"]
        for name, entry in json.loads((V1 / "MANIFEST.json").read_text())[
            "committed_files"
        ].items()
    }
    committed = set(committed_hashes)
    # MANIFEST.json is excluded from its own committed_files list by construction.
    assert frozen - committed - {"MANIFEST.json"} == {"SUPERSEDED_BY_V1_1.md"}
    assert len(committed) == 9
    # Each layer ships its own README.md; that is the ONLY permitted filename
    # collision, and the two files must not be confusable.
    assert (generated & frozen) == {"README.md"}
    frozen_readme = (V1 / "README.md").read_bytes()
    v11_readme = (V11 / "README.md").read_bytes()
    assert frozen_readme != v11_readme
    # the frozen README must still hash to the value recorded at commit 88a0195
    assert hashlib.sha256(frozen_readme).hexdigest() == committed_hashes["README.md"]
    # no v1.1 correction artifact may shadow a frozen v1.0 artifact name
    assert not ({n for n in generated if n != "README.md"} & set(committed_hashes))


# ---------------------------------------------------------------------------
# 1. all 26 canonical blacklist members are flagged
# ---------------------------------------------------------------------------

def test_canonical_config_is_versioned_with_its_hash_and_rules() -> None:
    cps = _load("canonical_patient_selection.json")
    src = cps["source"]
    assert src["sha256"] == CANONICAL_CONFIG_SHA256
    assert src["path_within_package"] == (
        "curatedOvarianData/extdata/patientselection.config"
    )
    assert src["package_version"] == "1.44.0"
    rem = cps["removal_list"]
    assert rem["total_sample_ids"] == 292
    assert rem["n_studies_referenced"] == 11
    assert rem["by_study_counts"]["GSE17260_eset"] == 26
    assert len(rem["by_study_ids"]["GSE17260_eset"]) == 26
    assert sum(rem["by_study_counts"].values()) == 292
    # rule semantics are carried verbatim from the config plus an ordered reading
    verbatim = cps["settings_verbatim"]
    assert verbatim["probes.not.mapped.uniquely"] == '"drop"'
    assert verbatim["rescale"] == "TRUE"
    assert verbatim["remove.subsets"] == "TRUE"
    ordered = cps["rule_semantics_ordered"]
    assert len(ordered) == 11
    assert ordered[0]["order"] == 1
    assert ordered[0]["rule"].startswith("probes.not.mapped.uniquely")
    for entry in ordered:
        assert {"order", "rule", "effect", "applied_here"} <= set(entry)


def test_all_26_blacklist_members_are_flagged_and_none_deleted(
    man: dict, ids: list[str]
) -> None:
    flagged = {ids[i] for i in range(len(ids)) if man["canonical_blacklist_member"][i]}
    assert flagged == set(BLACKLIST_26)
    assert len(flagged) == 26
    # every flagged sample is still a row: flagging must never delete
    assert set(BLACKLIST_26) <= set(ids)
    assert len(ids) == 764


def test_blacklist_source_is_recorded_on_exactly_the_flagged_rows(
    man: dict, ids: list[str]
) -> None:
    for i in range(len(ids)):
        if man["canonical_blacklist_member"][i]:
            assert "patientselection.config" in man["canonical_blacklist_source"][i]
            assert "duplicates" in man["canonical_blacklist_source"][i]
            assert man["cohort_accession"][i] == "GSE17260"
        else:
            assert man["canonical_blacklist_source"][i] == ""


def test_the_five_cohort_dataset_never_applies_the_blacklist(man: dict) -> None:
    assert not any(man["canonical_blacklist_applied"])


def test_duplicate_counterparts_are_declared_not_identifiable() -> None:
    cps = _load("canonical_patient_selection.json")
    ci = cps["counterpart_identifiability"]
    assert ci["answer"].startswith("NO")
    # all three attempted tests must be recorded as negative
    test_keys = sorted(k for k in ci if k.startswith("test_"))
    assert len(test_keys) == 3
    results = [ci[k]["result"] for k in test_keys]
    for r in results:
        assert r in ("NOT_IDENTIFIABLE", "NO_SEPARATION")
    assert results.count("NOT_IDENTIFIABLE") == 2
    assert results.count("NO_SEPARATION") == 1
    assert "authority" in ci["consequence_for_populations"].lower()


# ---------------------------------------------------------------------------
# 2. both population definitions reproduce their declared denominators
# ---------------------------------------------------------------------------

def test_population_definitions_declare_694_63_and_668_62() -> None:
    pops = _load("population_definitions.json")
    assert pops[POP_INTERNAL]["n"] == 694
    assert pops[POP_INTERNAL]["events"] == 63
    assert pops[POP_CANONICAL]["n"] == 668
    assert pops[POP_CANONICAL]["events"] == 62
    assert pops[POP_INTERNAL]["canonical_blacklist_applied"] is False
    assert pops[POP_CANONICAL]["canonical_blacklist_applied"] is True
    # neither population is privileged -- carried by the status token and by the
    # counterpart-identifiability consequence statement
    assert pops["status"] == "TWO_PRESPECIFIED_POPULATIONS_PUBLISHED_NEITHER_PRIVILEGED"
    conseq = _load("canonical_patient_selection.json")["counterpart_identifiability"][
        "consequence_for_populations"
    ]
    assert "NEITHER published population is privileged" in conseq
    assert pops["delta"]["n"] == 26
    assert pops["delta"]["events"] == 1


def test_population_membership_columns_reproduce_those_denominators(
    man: dict, ids: list[str]
) -> None:
    n = len(ids)
    internal = [i for i in range(n) if man[f"in_population_{POP_INTERNAL.lower()}"][i]]
    canonical = [i for i in range(n) if man[f"in_population_{POP_CANONICAL.lower()}"][i]]
    assert len(internal) == 694
    assert len(canonical) == 668
    assert sum(1 for i in internal if man["endpoint_resistance_class"][i] == "RESISTANT") == 63
    assert sum(1 for i in canonical if man["endpoint_resistance_class"][i] == "RESISTANT") == 62
    # the canonical population is the internal one minus exactly the flagged members
    assert set(canonical) < set(internal)
    removed = {ids[i] for i in set(internal) - set(canonical)}
    assert removed <= set(BLACKLIST_26)
    assert len(removed) == 26


def test_the_delta_between_populations_is_one_event_from_gse17260(
    man: dict, ids: list[str]
) -> None:
    n = len(ids)
    removed = [
        i for i in range(n)
        if man[f"in_population_{POP_INTERNAL.lower()}"][i]
        and not man[f"in_population_{POP_CANONICAL.lower()}"][i]
    ]
    assert {man["cohort_accession"][i] for i in removed} == {"GSE17260"}
    assert sum(1 for i in removed if man["endpoint_resistance_class"][i] == "RESISTANT") == 1


def test_the_internal_population_equals_the_frozen_v1_0_analysis_set(man: dict) -> None:
    # v1.1 must not silently redefine the v1.0 analysis set
    internal = man[f"in_population_{POP_INTERNAL.lower()}"]
    assert internal == man["included_in_analysis_set"]


# ---------------------------------------------------------------------------
# 3. duplicate-audit scope cannot serialize as package-wide
# ---------------------------------------------------------------------------

def test_duplicate_audit_scope_is_five_cohort_only(man: dict) -> None:
    daud = _load("duplicate_audit_v1_1.json")
    assert daud["scope"] == "SELECTED_FIVE_COHORTS_ONLY"
    assert "package-wide" not in daud["scope"]
    assert daud["scope_is_package_wide"] is False
    assert set(man["duplicate_audit_scope"]) == {"SELECTED_FIVE_COHORTS_ONLY"}


def test_the_zero_duplicate_claim_is_explicitly_rescoped() -> None:
    daud = _load("duplicate_audit_v1_1.json")
    assert "zero duplicates" in daud["superseded_claim"]
    assert "within the selected five cohorts" in daud["replacement_claim"]
    why = daud["package_wide_blacklist"]["why_undetectable_within_scope"]
    assert why
    assert daud["package_wide_blacklist"]["counterpart_study_identifiable"] is False
    assert daud["package_wide_blacklist"]["n_ids_total"] == 292
    assert daud["package_wide_blacklist"]["n_ids_intersecting_selected_cohorts"] == 26


@pytest.mark.parametrize("fname", sorted(
    p.name for p in (V11.iterdir() if V11.exists() else [])
    if p.suffix in (".json", ".md", ".sha256")
))
def test_no_v1_1_text_asserts_package_wide_duplicate_freedom(fname: str) -> None:
    import re
    # markdown emphasis must not hide a negation ("**not** model-ready")
    low = re.sub(r"[*_`]+", "", (V11 / fname).read_text(errors="replace").lower())
    qualifiers = (
        "within the selected five", "not ", "never", "superseded", "withdrawn",
        "must not", "cannot", "no substitute", "is false", "not_", "must never",
    )
    for phrase in ("zero duplicates", "model-ready", "model ready"):
        for m in re.finditer(re.escape(phrase), low):
            ctx = low[max(0, m.start() - 90):m.end() + 90]
            assert any(q in ctx for q in qualifiers), f"{fname}: unqualified '{phrase}'"


# ---------------------------------------------------------------------------
# 4. endpoint variants reproduce their declared counts
# ---------------------------------------------------------------------------

def test_endpoint_is_not_declared_equivalent_to_a_platinum_free_interval() -> None:
    endp = _load("endpoint_variants.json")
    schema = _load("schema_v1_1.json")
    assert schema["endpoint_is_platinum_free_interval"] is False
    assert "NOT" in endp["not_equivalent_to_platinum_free_interval"]
    assert "NOT since last platinum dose" in endp["reference_timepoint"]


def test_the_primary_cut_is_unchanged_at_183_days() -> None:
    endp = _load("endpoint_variants.json")
    assert endp["primary_cut_days"] == PRIMARY
    assert endp["primary_is_unchanged_from_v1_0"] is True
    assert endp["thresholds_days"] == THRESHOLDS


@pytest.mark.parametrize("cut", THRESHOLDS)
def test_each_endpoint_variant_reproduces_its_declared_counts(man: dict, cut: float) -> None:
    key = f"d{cut:g}".replace(".", "_")
    col = man[f"endpoint_class_{key}"]
    res, sens, indet = EXPECTED_VARIANT_COUNTS[cut]
    assert sum(1 for v in col if v == "RESISTANT") == res
    assert sum(1 for v in col if v == "SENSITIVE") == sens
    assert sum(1 for v in col if v == "INDETERMINATE") == indet
    assert len(col) == 764


def test_the_primary_variant_column_equals_the_frozen_v1_0_class(man: dict) -> None:
    assert man["endpoint_class_d183"] == man["endpoint_resistance_class"]


def test_one_month_shift_moves_resistant_events_by_minus_19_or_plus_16() -> None:
    endp = _load("endpoint_variants.json")
    pin = endp["pinned_sensitivity"]
    assert pin["delta_minus_one_month"] == -19
    assert pin["delta_plus_one_month"] == 16
    got = EXPECTED_VARIANT_COUNTS
    assert got[152.5][0] - got[183.0][0] == -19
    assert got[213.5][0] - got[183.0][0] == 16


def test_label_transition_matrices_are_published_for_all_scopes_and_cohorts() -> None:
    endp = _load("endpoint_variants.json")
    tm = endp["transition_matrices_from_primary"]
    assert "scope_all_rows" in tm
    assert "scope_five_cohort_internal" in tm
    cuts = ("d183_to_d91_25", "d183_to_d152_5", "d183_to_d213_5", "d183_to_d365_25")
    for key in cuts:
        assert key in tm["scope_all_rows"]
        assert key in tm["scope_five_cohort_internal"]
    for acc in ACCESSIONS:
        assert acc in tm["scope_by_cohort_all_rows"]
        for key in cuts:
            assert key in tm["scope_by_cohort_all_rows"][acc]
    # every matrix must conserve its own scope's row count
    for key, cell in tm["scope_all_rows"].items():
        assert sum(cell.values()) == 764, key
    for key, cell in tm["scope_five_cohort_internal"].items():
        assert sum(cell.values()) == 694, key
    for acc, want in EXPECTED_COHORT_TOTAL_ROWS.items():
        for key, cell in tm["scope_by_cohort_all_rows"][acc].items():
            assert sum(cell.values()) == want, (acc, key)


# ---------------------------------------------------------------------------
# 5. boundary samples change labels as expected
# ---------------------------------------------------------------------------

def test_recurrences_between_183_and_213_5_flip_sensitive_to_resistant(
    man: dict, phen: dict
) -> None:
    n = len(man["public_sample_id"])
    flips = 0
    for i in range(n):
        d = phen["days_to_tumor_recurrence"][i]
        if (phen["recurrence_status"][i] or "").strip() != "recurrence" or d is None:
            continue
        if PRIMARY < d <= 213.5:
            assert man["endpoint_class_d183"][i] == "SENSITIVE"
            assert man["endpoint_class_d213_5"][i] == "RESISTANT"
            flips += 1
    assert flips == 16


def test_recurrences_between_152_5_and_183_lose_resistant_at_the_lower_cut(
    man: dict, phen: dict
) -> None:
    n = len(man["public_sample_id"])
    lost = 0
    for i in range(n):
        d = phen["days_to_tumor_recurrence"][i]
        if (phen["recurrence_status"][i] or "").strip() != "recurrence" or d is None:
            continue
        if 152.5 < d <= PRIMARY:
            assert man["endpoint_class_d183"][i] == "RESISTANT"
            assert man["endpoint_class_d152_5"][i] == "SENSITIVE"
            lost += 1
    assert lost == 19


def test_the_two_boundary_channels_are_separate_disjoint_and_summed(man: dict) -> None:
    n = len(man["public_sample_id"])
    assert sum(man["flag_within_30d_of_183"]) == 35
    assert sum(man["flag_within_60d_of_183"]) == 60
    assert sum(man["flag_censoring_within_30d_of_183"]) == 5
    assert sum(man["flag_censoring_within_60d_of_183"]) == 11
    assert sum(man["flag_observation_within_30d_of_183"]) == 40
    assert sum(man["flag_observation_within_60d_of_183"]) == 71
    for i in range(n):
        assert not (
            man["flag_within_60d_of_183"][i]
            and man["flag_censoring_within_60d_of_183"][i]
        )
    assert (
        sum(man["flag_observation_within_60d_of_183"])
        == sum(man["flag_within_60d_of_183"])
        + sum(man["flag_censoring_within_60d_of_183"])
    )


@pytest.mark.parametrize("prefix", ["flag_", "flag_censoring_", "flag_observation_"])
def test_the_60_day_radius_is_a_superset_of_the_30_day_radius(
    man: dict, prefix: str
) -> None:
    lo, hi = f"{prefix}within_30d_of_183", f"{prefix}within_60d_of_183"
    n = len(man["public_sample_id"])
    assert all((not man[lo][i]) or man[hi][i] for i in range(n))


def test_each_boundary_flag_matches_its_own_declared_rule(man: dict, phen: dict) -> None:
    n = len(man["public_sample_id"])
    for i in range(n):
        d = phen["days_to_tumor_recurrence"][i]
        near30 = d is not None and abs(d - PRIMARY) <= 30.0
        near60 = d is not None and abs(d - PRIMARY) <= 60.0
        isrec = (phen["recurrence_status"][i] or "").strip() == "recurrence"
        assert bool(man["flag_within_30d_of_183"][i]) == bool(near30 and isrec)
        assert bool(man["flag_within_60d_of_183"][i]) == bool(near60 and isrec)
        assert bool(man["flag_censoring_within_30d_of_183"][i]) == bool(near30 and not isrec)
        assert bool(man["flag_censoring_within_60d_of_183"][i]) == bool(near60 and not isrec)
        assert bool(man["flag_observation_within_30d_of_183"][i]) == bool(near30)
        assert bool(man["flag_observation_within_60d_of_183"][i]) == bool(near60)


def test_the_censoring_channel_carries_the_sensitive_to_indeterminate_fragility() -> None:
    endp = _load("endpoint_variants.json")
    f30 = endp["flags"]["flag_censoring_within_30d_of_183"]
    assert f30["n"] == 5
    assert f30["fragility_channel"] == "SENSITIVE <-> INDETERMINATE"
    assert len(f30["sample_ids"]) == 5
    assert endp["flags"]["flag_within_30d_of_183"]["fragility_channel"] == (
        "RESISTANT <-> SENSITIVE"
    )


def test_a_sample_without_a_recurrence_time_cannot_change_label_between_cuts(
    man: dict, phen: dict
) -> None:
    n = len(man["public_sample_id"])
    for i in range(n):
        if phen["days_to_tumor_recurrence"][i] is not None:
            continue
        labels = {
            man[f"endpoint_class_d{t:g}".replace(".", "_")][i] for t in THRESHOLDS
        }
        assert labels == {"INDETERMINATE"}


# ---------------------------------------------------------------------------
# 6. early recurrence is flagged and kept separate
# ---------------------------------------------------------------------------

def test_eleven_samples_are_flagged_with_recurrence_at_or_before_30_days(
    man: dict, phen: dict
) -> None:
    n = len(man["public_sample_id"])
    early = [i for i in range(n) if man["flag_recurrence_within_30d"][i]]
    assert len(early) == 11
    for i in early:
        assert (phen["recurrence_status"][i] or "").strip() == "recurrence"
        assert phen["days_to_tumor_recurrence"][i] <= 30.0


def test_early_recurrence_is_not_merged_into_ordinary_resistant_recurrence(
    man: dict
) -> None:
    n = len(man["public_sample_id"])
    refract = [i for i in range(n) if man["possible_refractory_or_persistent_disease"][i]]
    assert len(refract) == 11
    for i in refract:
        assert man["endpoint_detail_v1_1"][i] == "POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE"
        # the frozen class column is untouched so v1.0 denominators still reproduce
        assert man["endpoint_resistance_class"][i] == "RESISTANT"
        assert man["endpoint_detail"][i] == "PRIMARY_RESISTANT"
    # and no non-refractory resistant sample got the refractory detail
    for i in range(n):
        if man["endpoint_detail_v1_1"][i] == "POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE":
            assert man["possible_refractory_or_persistent_disease"][i]


def test_primary_refractory_is_declared_structurally_unpopulatable(man: dict) -> None:
    endp = _load("endpoint_variants.json")
    assert "PRIMARY_REFRACTORY" in endp["structurally_unpopulatable"]
    assert "PRIMARY_REFRACTORY" not in set(man["endpoint_detail_v1_1"])


def test_death_before_183_without_recurrence_is_declared_not_imputed(man: dict) -> None:
    endp = _load("endpoint_variants.json")
    f = endp["flags"]["flag_death_before_183_no_recurrence"]
    assert f["n"] == 2
    assert "not imputed" in f["handling"]
    n = len(man["public_sample_id"])
    for i in range(n):
        if man["flag_death_before_183_no_recurrence"][i]:
            assert man["endpoint_resistance_class"][i] == "INDETERMINATE"


def test_unknown_platinum_treatment_is_flagged_for_314_samples(man: dict) -> None:
    endp = _load("endpoint_variants.json")
    f = endp["flags"]["flag_platinum_unknown"]
    assert f["n"] == 314
    assert sum(man["flag_platinum_unknown"]) == 314
    assert f["by_cohort"]["GSE26193"] == 107
    assert f["by_cohort"]["GSE49997"] == 204
    assert f["by_cohort"]["GSE9891"] == 3


# ---------------------------------------------------------------------------
# 7. cohort prevalence heterogeneity is preserved
# ---------------------------------------------------------------------------

def test_cohort_prevalence_heterogeneity_is_recorded_with_its_test_statistic() -> None:
    conf = _load("cohort_platform_confounding.json")
    het = conf["heterogeneity_test"]
    assert het["dof"] == 4
    assert math.isclose(het["chi2"], 12.639567, rel_tol=0, abs_tol=1e-6)
    assert math.isclose(het["p_value"], 0.013178, rel_tol=0, abs_tol=1e-6)
    assert math.isclose(conf["prevalence_ratio_max_over_min"], 2.615094,
                        rel_tol=0, abs_tol=1e-6)
    assert het["p_value"] < 0.05
    assert het["significant_at_0_05"] is True
    assert conf["highest_prevalence_cohort"] == "GSE30161"
    assert conf["lowest_prevalence_cohort"] == "GSE9891"


def test_per_cohort_prevalence_reproduces_from_the_manifest(man: dict) -> None:
    conf = _load("cohort_platform_confounding.json")
    n = len(man["public_sample_id"])
    for acc, (want_n, want_e) in EXPECTED_COHORT_PREVALENCE.items():
        rows = [
            i for i in range(n)
            if man["cohort_accession"][i] == acc
            and man[f"in_population_{POP_INTERNAL.lower()}"][i]
        ]
        events = sum(
            1 for i in rows if man["endpoint_resistance_class"][i] == "RESISTANT"
        )
        assert len(rows) == want_n, acc
        assert events == want_e, acc
        ent = conf["per_cohort"][acc]
        assert ent["analysis_set_n"] == want_n
        assert ent["analysis_set_events"] == want_e
        assert math.isclose(
            ent["analysis_set_prevalence"], want_e / want_n, rel_tol=0, abs_tol=1e-12
        )
        assert math.isclose(
            conf["cohort_prevalence"][acc], want_e / want_n, rel_tol=0, abs_tol=1e-12
        )


def test_platform_scale_and_negative_values_are_recorded_per_cohort() -> None:
    conf = _load("cohort_platform_confounding.json")
    two_colour = {"GSE17260", "GSE49997"}
    for acc in ACCESSIONS:
        ent = conf["per_cohort"][acc]
        assert ent["geo_platform_id"].startswith("GPL")
        assert ent["has_negative_values"] is (acc in two_colour)
        assert ent["source_expression_scale"] == (
            "log_ratio_two_color" if acc in two_colour else "log2_single_channel"
        )
        assert "n_batch_annotated" in ent


def test_batch_annotation_availability_is_recorded_and_partial() -> None:
    conf = _load("cohort_platform_confounding.json")
    total = sum(conf["per_cohort"][a]["n_batch_annotated"] for a in ACCESSIONS)
    assert total == 450
    assert conf["batch_annotation_total"] == 450
    # the two-colour cohorts carry no batch annotation at all
    assert conf["per_cohort"]["GSE17260"]["n_batch_annotated"] == 0
    assert conf["per_cohort"]["GSE49997"]["n_batch_annotated"] == 0
    assert conf["per_cohort"]["GSE17260"]["batch_annotation_complete"] is False
    assert conf["per_cohort"]["GSE49997"]["batch_annotation_complete"] is False


# ---------------------------------------------------------------------------
# 8. random pooled CV is rejected
# ---------------------------------------------------------------------------

def test_random_pooled_cv_is_prohibited_by_token_and_by_list() -> None:
    conf = _load("cohort_platform_confounding.json")
    schema = _load("schema_v1_1.json")
    assert conf["status"] == CV_PROHIBITION
    assert schema["validation_strategy"]["status_token"] == CV_PROHIBITION
    assert conf["mandatory_validation_strategy"] == "leave_one_cohort_out"
    assert schema["validation_strategy"]["mandatory"] == "leave_one_cohort_out"
    assert set(conf["mandatory_baselines_in_every_comparison"]) == {
        "cohort_identity_only", "platform_identity_only", "prevalence_only",
    }
    prohibited = set(conf["prohibited_validation_strategies"])
    assert "random_pooled_cv" in prohibited
    assert "stratified_random_pooled_cv" in prohibited
    assert "any_fold_assignment_ignoring_cohort" in prohibited


def test_leave_one_cohort_out_is_mandatory_and_baselines_are_required() -> None:
    conf = _load("cohort_platform_confounding.json")
    assert conf["mandatory_validation_strategy"] == "leave_one_cohort_out"
    baselines = set(conf["mandatory_baselines_in_every_comparison"])
    assert {"cohort_identity_only", "platform_identity_only", "prevalence_only"} <= baselines


def test_the_prohibition_survives_a_json_round_trip() -> None:
    # the token must be a literal string value, not assembled at read time
    raw = (V11 / "cohort_platform_confounding.json").read_text()
    assert CV_PROHIBITION in raw
    assert json.loads(raw)["status"] == CV_PROHIBITION


# ---------------------------------------------------------------------------
# 9. composite probes cannot enter the unique-symbol matrix
# ---------------------------------------------------------------------------

def test_feature_mapping_records_unique_and_composite_rows() -> None:
    fmap = pq.read_table(V11 / "feature_mapping.parquet").to_pydict()
    assert len(fmap["cohort_accession"]) == 76
    status = fmap["mapping_status"]
    assert sum(1 for s in status if s == "UNIQUE") == 70
    assert sum(1 for s in status if s.startswith("COMPOSITE")) == 6
    required = {
        "cohort_accession", "original_feature_identifier", "mapped_symbol",
        "mapping_status", "inclusion_status", "inclusion_exclusion_reason",
        "source_expression_scale", "canonical_per_study_rescaling_applied",
    }
    assert required <= set(fmap)


def test_every_composite_row_is_excluded_with_the_canonical_reason() -> None:
    fmap = pq.read_table(V11 / "feature_mapping.parquet").to_pydict()
    seen = 0
    for i, s in enumerate(fmap["mapping_status"]):
        if not s.startswith("COMPOSITE"):
            continue
        seen += 1
        assert fmap["inclusion_status"][i] == "EXCLUDED"
        assert "not.mapped.uniquely" in fmap["inclusion_exclusion_reason"][i]
        assert "///" in fmap["original_feature_identifier"][i]
    assert seen == 6


def test_no_expression_column_is_a_composite_identifier() -> None:
    for name in ("track_b_14gene_expression.parquet",):
        cols = pq.read_schema(V1 / name).names
        assert not any("///" in c for c in cols)
    cols = pq.read_schema(V11 / "track_b_14gene_expression_canonical_rescaled.parquet").names
    assert not any("///" in c for c in cols)
    for g in PANEL_14:
        assert g in cols


def test_composites_carrying_panel_genes_are_documented_per_cohort() -> None:
    upst = _load("upstream_processing.json")
    comps = upst["probe_to_symbol_mapping"]["composites_carrying_panel_genes"]
    assert comps["GSE17260"] == ["BRAF///BRAFP1", "PTEN///PTENP1", "SLC31A1P1///SLC31A1"]
    for acc in ("GSE26193", "GSE30161", "GSE9891"):
        assert comps[acc] == ["PTEN///PTENP1"]
    assert comps.get("GSE49997", []) == []


# ---------------------------------------------------------------------------
# 10. raw and rescaled matrices cannot be confused
# ---------------------------------------------------------------------------

def test_raw_and_rescaled_matrices_have_different_hashes() -> None:
    raw = _sha256(V1 / "track_b_14gene_expression.parquet")
    res = _sha256(V11 / "track_b_14gene_expression_canonical_rescaled.parquet")
    assert raw == RAW_SHA256
    assert res == RESCALED_SHA256
    assert raw != res


def test_the_raw_matrix_is_never_overwritten_and_keeps_its_scale(man: dict) -> None:
    raw = pq.read_table(V1 / "track_b_14gene_expression.parquet").to_pydict()
    n = len(man["public_sample_id"])
    # two-colour cohorts must still carry negative values in the raw export
    for acc in ("GSE17260", "GSE49997"):
        vals = [
            raw[g][i] for g in PANEL_14 for i in range(n)
            if man["cohort_accession"][i] == acc and raw[g][i] is not None
        ]
        assert min(vals) < 0, acc
    for acc in ("GSE26193", "GSE30161", "GSE9891"):
        vals = [
            raw[g][i] for g in PANEL_14 for i in range(n)
            if man["cohort_accession"][i] == acc and raw[g][i] is not None
        ]
        assert min(vals) > 0, acc


def test_the_rescaled_view_is_per_study_zero_mean_unit_sd(man: dict) -> None:
    import statistics
    res = pq.read_table(
        V11 / "track_b_14gene_expression_canonical_rescaled.parquet"
    ).to_pydict()
    n = len(man["public_sample_id"])
    for acc in ACCESSIONS:
        idx = [i for i in range(n) if man["cohort_accession"][i] == acc]
        for g in PANEL_14:
            vals = [res[g][i] for i in idx]
            assert all(v is not None for v in vals), (acc, g)
            assert abs(statistics.fmean(vals)) < 1e-9, (acc, g)
            assert abs(statistics.stdev(vals) - 1.0) < 1e-9, (acc, g)


def test_the_rescaling_rule_is_the_package_documented_one() -> None:
    upst = _load("upstream_processing.json")
    resc = upst["per_study_rescaling"]
    assert "t(scale(t(exprs(eset))))" in resc["exact_r_expression"]
    assert resc["canonical_setting"] == "rescale = TRUE"
    assert resc["reproduced_here"] is True
    # applied in the derived view only; the raw v1.0 file is untouched
    assert resc["reproduced_in_file"] == (
        "track_b_14gene_expression_canonical_rescaled.parquet"
    )
    assert "byte-identical" in resc["raw_file_untouched"]
    assert "track_b_14gene_expression.parquet" in resc["raw_file_untouched"]
    assert "NOT model-ready" in resc["warning"]
    assert "fold-contained" in resc["warning"]


def test_the_rescaled_view_is_not_declared_a_substitute_for_fold_normalization() -> None:
    schema = _load("schema_v1_1.json")
    assert schema["raw_expression_file"]["model_ready"] is False
    assert schema["raw_expression_file"]["canonical_per_study_rescaling_applied"] is False
    assert schema["rescaled_expression_file"]["model_ready"] is False
    assert schema["rescaled_expression_file"][
        "canonical_per_study_rescaling_applied"
    ] is True
    assert "not a substitute for fold-contained normalization" in (
        schema["rescaled_expression_file"]["note"]
    )
    assert schema["raw_expression_file"]["path"].startswith("../track_b_public_v1/")


# ---------------------------------------------------------------------------
# 11. GSE26193 source precision is retained
# ---------------------------------------------------------------------------

def test_the_gse26193_non_integer_count_is_published_at_both_tolerances() -> None:
    prec = _load("upstream_processing.json")["recurrence_day_precision"]
    assert prec["non_integer_counts_by_cohort_exact"]["GSE26193"] == 107
    assert prec["non_integer_counts_by_cohort_tolerance_1e_6"]["GSE26193"] == 106
    for acc in ACCESSIONS:
        if acc == "GSE26193":
            continue
        assert prec["non_integer_counts_by_cohort_exact"][acc] == 0
        assert prec["non_integer_counts_by_cohort_tolerance_1e_6"][acc] == 0
    stated = prec["non_integer_count_is_tolerance_dependent"]
    assert "107" in stated and "106" in stated and "tolerance" in stated.lower()


def test_the_exact_double_is_preserved_and_round_trips(man: dict, phen: dict) -> None:
    n = len(man["public_sample_id"])
    for i in range(n):
        d = phen["days_to_tumor_recurrence"][i]
        if d is None:
            assert phen["days_to_tumor_recurrence_exact_repr"][i] == ""
            continue
        assert phen["days_to_tumor_recurrence_exact_repr"][i] == f"{d:.17g}"
        assert float(phen["days_to_tumor_recurrence_exact_repr"][i]) == d


def test_nothing_was_rounded_in_place_for_gse26193(man: dict, phen: dict) -> None:
    n = len(man["public_sample_id"])
    stored = [
        phen["days_to_tumor_recurrence"][i] for i in range(n)
        if man["cohort_accession"][i] == "GSE26193"
        and phen["days_to_tumor_recurrence"][i] is not None
    ]
    assert len(stored) == 107
    assert all(abs(v - round(v)) > 0 for v in stored)
    prec = _load("upstream_processing.json")["recurrence_day_precision"]
    assert "rounded in place" in prec["retention_policy"]


def test_integer_recovery_is_published_with_its_deviation_and_never_suppressed(
    man: dict, phen: dict
) -> None:
    n = len(man["public_sample_id"])
    above = 0
    for i in range(n):
        d = phen["days_to_tumor_recurrence"][i]
        if d is None:
            assert phen["days_to_tumor_recurrence_integer_days"][i] is None
            assert phen["days_to_tumor_recurrence_integer_deviation_days"][i] is None
            continue
        assert phen["days_to_tumor_recurrence_integer_days"][i] == round(d)
        dev = phen["days_to_tumor_recurrence_integer_deviation_days"][i]
        assert dev == abs(d - round(d))
        above += int(dev > 1e-3)
    rec = _load("upstream_processing.json")["recurrence_day_precision"]["integer_recovery"]
    assert rec["documented_tolerance_days"] == 1e-3
    assert rec["n_values_with_deviation_above_tolerance"] == above == 33
    assert math.isclose(rec["max_deviation_days"], 0.012450000000171713,
                        rel_tol=0, abs_tol=0)


def test_sub_day_noise_cannot_move_a_gse26193_label(man: dict, phen: dict) -> None:
    n = len(man["public_sample_id"])
    for i in range(n):
        if man["cohort_accession"][i] != "GSE26193":
            continue
        d = phen["days_to_tumor_recurrence"][i]
        st = (phen["recurrence_status"][i] or "").strip()
        rounded = None if d is None else float(round(d))
        if st == "recurrence" and rounded is not None:
            want = "RESISTANT" if rounded <= PRIMARY else "SENSITIVE"
        elif st == "norecurrence" and rounded is not None:
            want = "SENSITIVE" if rounded >= PRIMARY else "INDETERMINATE"
        else:
            want = "INDETERMINATE"
        assert man["endpoint_class_d183"][i] == want


def test_the_source_unit_is_concluded_not_asserted() -> None:
    prec = _load("upstream_processing.json")["recurrence_day_precision"]
    concl = prec["source_units_conclusion"].lower()
    assert "integer" in concl
    assert "not asserted" in concl


# ---------------------------------------------------------------------------
# 12. regeneration remains deterministic
# ---------------------------------------------------------------------------

def test_every_checksummed_v1_1_file_matches_on_disk() -> None:
    lines = (V11 / "SOURCE_CHECKSUMS_v1_1.sha256").read_text().splitlines()
    n_checked = 0
    for line in lines:
        if line.startswith("#") or not line.strip():
            continue
        digest, fname = line.split(None, 1)
        fname = fname.strip()
        if fname.startswith("curatedOvarianData/"):
            continue  # pinned package config, verified by the standalone validator
        p = V11 / fname
        assert p.exists(), fname
        assert _sha256(p) == digest, fname
        n_checked += 1
    assert n_checked == 23


def test_the_manifest_pins_the_pre_correction_parent_and_every_committed_file() -> None:
    mf = _load("MANIFEST_v1_1.json")
    assert mf["pre_correction_parent_commit"] == PRE_CORRECTION_PARENT
    assert mf["supersedes"] == "track_b_public_v1"
    assert mf["canonical_config"]["sha256"] == CANONICAL_CONFIG_SHA256
    for fname, ent in mf["committed_files"].items():
        p = V11 / fname
        assert p.exists(), fname
        assert p.stat().st_size == ent["bytes"], fname
        assert _sha256(p) == ent["sha256"], fname
    assert mf["banner_in_frozen_layer"]["path"] == (
        "data/track_b_public_v1/SUPERSEDED_BY_V1_1.md"
    )
    assert "RESEARCH USE ONLY" in mf["research_use_only"]


def test_every_committed_v1_1_file_stays_git_safe() -> None:
    for p in sorted(V11.iterdir()):
        if p.is_file():
            assert p.stat().st_size < 5 * 1024 * 1024, p.name


def test_the_regeneration_command_is_recorded() -> None:
    mf = _load("MANIFEST_v1_1.json")
    assert "06_build_corrections.py" in mf["regeneration"]
    assert "07_validate_corrections.py" in mf["regeneration"]


# ---------------------------------------------------------------------------
# correction notice and denominator contracts
# ---------------------------------------------------------------------------

def test_the_denominator_is_declared_not_reconciled() -> None:
    dens = _load("denominator_variants.json")
    assert dens["status"] == DENOM_STATUS
    ecc = dens["event_count_coincidence"]
    assert ecc["n_variants_evaluated"] == 18
    assert len(dens["variants"]) == 18
    assert len(ecc["variants_matching_n_total_518"]) == 0
    assert len(ecc["variants_matching_both"]) == 0
    assert ecc["n_variants_matching_52"] >= 2
    assert len(ecc["variants_matching_n_events_52"]) == ecc["n_variants_matching_52"]
    assert "COINCIDENT" in ecc["interpretation"].upper()
    assert "574" in dens["withdrawn_statement"]
    assert "WITHDRAWN" in dens["withdrawn_statement"]
    assert "MUST NOT be tuned to hit 518" in dens["filter_optimisation_prohibited"]
    assert dens["documented_target"]["n_total"] == 518
    assert dens["documented_target"]["n_events"] == 52
    assert dens["documented_target"]["n_total_provenance"].startswith("INFERRED")


def test_every_denominator_variant_declares_its_removal_accounting() -> None:
    dens = _load("denominator_variants.json")
    for vid, v in dens["variants"].items():
        assert v["n"] > 0, vid
        assert v["events"] >= 0, vid
        assert math.isclose(
            v["prevalence"], v["events"] / v["n"], rel_tol=0, abs_tol=1e-12
        ), vid
        assert "removal_reason" in v
        assert "removed_sample_ids" in v
        assert "cohort_distribution" in v
        assert set(v["cohort_distribution"]) <= set(ACCESSIONS)
        # the blacklist-applied twin of every base variant removes exactly the 26
        if vid.endswith("__canonical_blacklist_applied"):
            assert v["canonical_blacklist_applied"] is True
            assert len(v["removed_sample_ids"]) == 26
            assert sorted(v["removed_sample_ids"]) == BLACKLIST_26
            assert v["removal_reason"] == "REMOVED_CANONICAL_DUPLICATE_BLACKLIST"
            base = dens["variants"][vid.replace("__canonical_blacklist_applied", "")]
            assert v["n"] == base["n"] - 26
        else:
            assert v["canonical_blacklist_applied"] is False
            assert v["removed_sample_ids"] == []
            assert v["removal_reason"] is None


def test_the_serous_late_stage_variant_is_574_52_and_stays_unreconciled() -> None:
    dens = _load("denominator_variants.json")
    v = dens["variants"]["analysis_set_serous_late_stage"]
    assert (v["n"], v["events"]) == (574, 52)
    assert dens["status"] == DENOM_STATUS
    # 574 is 56 samples away from the documented 518 and must not be called close
    assert v["n"] - dens["documented_target"]["n_total"] == 56


def test_the_correction_notice_maps_every_superseded_statement() -> None:
    notice = _load("CORRECTION_NOTICE.json")
    assert notice["n_corrections"] == len(notice["corrections"]) == 9
    assert notice["n_material"] == 7
    ids_seen = {c["id"] for c in notice["corrections"]}
    assert ids_seen == {f"C{i}" for i in range(1, 10)}
    for c in notice["corrections"]:
        assert c["superseded_statement"]
        assert c["replacement_statement"]
        assert c["superseded_in"]
        assert c["replaced_in"]
        assert c["severity"] in ("MATERIAL", "CLARIFYING")
    topics = {c["topic"] for c in notice["corrections"]}
    assert {"duplicate audit scope", "dataset readiness", "validation scope"} <= topics
    assert DENOM_STATUS in notice["status_tokens_established"]
    assert CV_PROHIBITION in notice["status_tokens_established"]


def test_the_v1_0_check_count_is_corrected_to_67() -> None:
    vscope = _load("validation_scope.json")
    assert vscope["v1_0_result"].startswith("67 checks")
    assert "off-by-one" in vscope["v1_0_result_count_correction"]
    assert "C9" in vscope["v1_0_result_count_correction"]
    notice = _load("CORRECTION_NOTICE.json")
    c9 = {c["id"]: c for c in notice["corrections"]}["C9"]
    assert c9["severity"] == "MATERIAL"
    assert "67" in c9["replacement_statement"]
    assert "68" in c9["superseded_statement"]


def test_the_validation_scope_states_what_was_not_established() -> None:
    vscope = _load("validation_scope.json")
    joined = " ".join(vscope["v1_0_did_not_establish"]).lower()
    assert "package-wide duplicate freedom" in joined
    assert "threshold" in joined
    assert "cross-cohort" in joined or "cross-platform" in joined
    assert "platinum-free interval" in joined
    assert "model" in joined


def test_no_v2_coefficient_value_leaks_into_the_correction_layer() -> None:
    # the correction layer is a data contract; no fitted model number may appear
    for p in sorted(V11.iterdir()):
        if p.suffix not in (".json", ".md", ".sha256"):
            continue
        text = p.read_text(errors="replace").lower()
        for banned in ("coef_", "intercept_", "logit(", "model_53_v2 coefficient"):
            assert banned not in text, f"{p.name}: {banned}"


def test_research_use_only_is_declared_across_the_layer() -> None:
    mf = _load("MANIFEST_v1_1.json")
    schema = _load("schema_v1_1.json")
    assert "RESEARCH USE ONLY" in mf["research_use_only"]
    assert "RESEARCH USE ONLY" in json.dumps(schema)
    assert "RESEARCH USE ONLY" in (V11 / "README.md").read_text()
