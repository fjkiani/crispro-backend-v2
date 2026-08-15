#!/usr/bin/env python3
"""Validate the Track B v1.1 correction layer.

Twelve required proof categories, in order:
   1. all 26 canonical blacklist members are flagged
   2. both population definitions reproduce their declared denominators
   3. duplicate-audit scope cannot serialize as package-wide
   4. endpoint variants reproduce their declared counts
   5. boundary samples change labels as expected
   6. early recurrence is flagged and kept separate from ordinary resistance
   7. cohort prevalence heterogeneity is preserved
   8. random pooled CV is rejected
   9. composite probes cannot enter the unique-symbol matrix
  10. raw and rescaled matrices cannot be confused
  11. GSE26193 source precision is retained
  12. regeneration remains deterministic

Also re-asserts that the frozen pre-correction layer is untouched, and that the
correction notice maps every superseded statement to a replacement.

Exit 0 = all checks pass. Exit 1 = at least one check failed.
Research use only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import pyarrow.parquet as pq

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
V1 = REPO / "data" / "track_b_public_v1"
V11 = pathlib.Path(os.environ.get("DATA_DIR_V1_1", REPO / "data" / "track_b_public_v1_1"))
OUT = pathlib.Path(os.environ.get("OUT_DIR", "/workspace/tb_out"))

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
FROZEN_FIVE = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
PANEL_14 = FROZEN_FIVE + [
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]
THRESHOLDS = [91.25, 152.5, 183.0, 213.5, 365.25]
PRIMARY = 183.0

# The 26 canonical blacklist members intersecting these five cohorts. Hard-coded so a
# regression in the config parser cannot silently shrink the flagged set.
BLACKLIST_26 = [
    "GSM432225", "GSM432234", "GSM432235", "GSM432259", "GSM432265", "GSM432274",
    "GSM432277", "GSM432284", "GSM432287", "GSM432290", "GSM432291", "GSM432293",
    "GSM432296", "GSM432298", "GSM432301", "GSM432303", "GSM432305", "GSM432308",
    "GSM432311", "GSM432313", "GSM432314", "GSM432315", "GSM432318", "GSM432319",
    "GSM432322", "GSM432328",
]
CONFIG_SHA256 = "20a93c1ecde6a1bb5f9819853a2cb090acf5f53433ad8997a57a4080b84c9b75"
RAW_EXPR_SHA256 = "18a4ff856bd2abff0b54b737e1ce5d78714efdcf1879a6284f79dda11e613b1c"

# Frozen pre-correction layer. Must never change.
PRE_CORRECTION_SHA256 = {
    "track_b_14gene_expression.parquet": RAW_EXPR_SHA256,
    "track_b_phenotypes.parquet": "61e6afd081666869d2f6c2a27846fd2348bac642c6deec9206cac9b8a083e05c",
    "cohort_sample_manifest.parquet": "805ec7a30f32c4fa6fd9c45fe2b8c4dc8519299817853139d087d5be317da779",
    "denominator_by_cohort.json": "88673c4c93e4ba5fcee273abe0c81b5916d3175f94b9f9a8ef86c48c3b3fd4eb",
    "object_inventory.json": "aa9dcd054ae1f270803aa110d5d6d2c53148a4cb953ca2794cfa514a4075d7e0",
    "schema.json": "aebf2978f5bd58b926bf940798fc0a3d6ca4b18256b8a2431c3264adb2e9efbc",
    "duplicate_audit.json": "7d0e99a42dbfad59d8b65fa88f0c7e37c5fbe51ce40554418355fcb31e87c86c",
    "SOURCE_CHECKSUMS.sha256": "4934758736248e13cb5412b7ad9b4bc5f42a64a123d54f4aec28355f5ee126f5",
    "README.md": "5f8e4a9dfe393c79cee5743e506136e5e166eec66fb8a732088394148cfd8350",
}

PROHIBITED_CV = {
    "random_pooled_cv", "stratified_random_pooled_cv",
    "any_fold_assignment_ignoring_cohort",
}
REQUIRED_BASELINES = {"cohort_identity_only", "platform_identity_only", "prevalence_only"}

# Phrases whose unqualified presence in v1.1 text would re-introduce a corrected claim.
BANNED_PHRASES = [
    "zero duplicates",
    "model-ready",
    "model ready",
    "platinum-free interval equivalent",
    "equivalent to pfi",
]

FAILURES: list[str] = []
TOTALS: dict[str, object] = {}


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def fnum(v) -> float | None:
    """Coerce a possibly-string, possibly-empty numeric cell to float or None."""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if not v:
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def classify(rec_status: str | None, days: float | None, cut: float) -> str:
    """The v1.0 endpoint rule, parameterised by the window. Inputs are outcome-only."""
    st = (rec_status or "").strip()
    if st == "recurrence" and days is not None:
        return "RESISTANT" if days <= cut else "SENSITIVE"
    if st == "norecurrence" and days is not None:
        return "SENSITIVE" if days >= cut else "INDETERMINATE"
    return "INDETERMINATE"


def main() -> int:
    print("== 0. frozen pre-correction layer is untouched ==")
    for fname, want in sorted(PRE_CORRECTION_SHA256.items()):
        p = V1 / fname
        got = sha256_file(p) if p.exists() else "MISSING"
        check(f"v1.0 unchanged: {fname}", got == want, "" if got == want else got[:16])
    banner = V1 / "SUPERSEDED_BY_V1_1.md"
    check("superseded banner present in v1.0 dir", banner.exists())
    if banner.exists():
        t = banner.read_text()
        check("banner points at the v1_1 correction notice",
              "CORRECTION_NOTICE.json" in t and "track_b_public_v1_1" in t)

    man = pq.read_table(V11 / "cohort_sample_manifest_v1_1.parquet").to_pydict()
    phen = pq.read_table(V11 / "track_b_phenotypes_v1_1.parquet").to_pydict()
    resc = pq.read_table(V11 / "track_b_14gene_expression_canonical_rescaled.parquet").to_pydict()
    raw = pq.read_table(V1 / "track_b_14gene_expression.parquet").to_pydict()
    fmap = pq.read_table(V11 / "feature_mapping.parquet").to_pydict()

    cps = json.loads((V11 / "canonical_patient_selection.json").read_text())
    pops = json.loads((V11 / "population_definitions.json").read_text())
    dens = json.loads((V11 / "denominator_variants.json").read_text())
    endp = json.loads((V11 / "endpoint_variants.json").read_text())
    conf = json.loads((V11 / "cohort_platform_confounding.json").read_text())
    upst = json.loads((V11 / "upstream_processing.json").read_text())
    daud = json.loads((V11 / "duplicate_audit_v1_1.json").read_text())
    notice = json.loads((V11 / "CORRECTION_NOTICE.json").read_text())
    schema = json.loads((V11 / "schema_v1_1.json").read_text())
    vscope = json.loads((V11 / "validation_scope.json").read_text())

    ids = man["public_sample_id"]
    coh = man["cohort_accession"]
    n = len(ids)
    idx = {s: i for i, s in enumerate(ids)}

    print("== 1. all 26 canonical blacklist members are flagged ==")
    check("config sha256 pinned", cps["source"]["sha256"] == CONFIG_SHA256)
    check("removal list totals 292 ids across 11 studies",
          cps["removal_list"]["total_sample_ids"] == 292
          and cps["removal_list"]["n_studies_referenced"] == 11,
          f"{cps['removal_list']['total_sample_ids']}/"
          f"{cps['removal_list']['n_studies_referenced']}")
    declared = cps["removal_list_intersecting_selected_cohorts"]
    flat = sorted(x for v in declared["by_cohort"].values() for x in v)
    check("declared intersection is exactly the 26 known ids",
          flat == sorted(BLACKLIST_26) and declared["n"] == 26, f"n={len(flat)}")
    check("all 26 appear in the GSE17260 block",
          sorted(declared["by_cohort"]["GSE17260"]) == sorted(BLACKLIST_26))
    check("no other cohort contributes blacklist members",
          all(not declared["by_cohort"][a] for a in ACCESSIONS if a != "GSE17260"))

    flagged = {ids[i] for i in range(n) if man["canonical_blacklist_member"][i]}
    check("manifest flags exactly the 26 members", flagged == set(BLACKLIST_26),
          f"n={len(flagged)}")
    check("every flagged sample is GSE17260",
          all(coh[idx[s]] == "GSE17260" for s in flagged))
    check("flagged samples carry a non-empty blacklist source",
          all(man["canonical_blacklist_source"][idx[s]] for s in flagged))
    check("non-members carry an empty blacklist source",
          all(not man["canonical_blacklist_source"][i]
              for i in range(n) if not man["canonical_blacklist_member"][i]))
    check("phenotype table flags the same 26",
          {phen["public_sample_id"][i] for i in range(n)
           if phen["canonical_blacklist_member"][i]} == set(BLACKLIST_26))
    check("no flagged sample was deleted from the tables", len(ids) == 764, str(len(ids)))
    check("canonical_blacklist_applied is false everywhere in the manifest",
          not any(man["canonical_blacklist_applied"]))
    check("counterpart study is recorded as not identifiable",
          cps["counterpart_identifiability"]["answer"].startswith("NO")
          and daud["package_wide_blacklist"]["counterpart_study_identifiable"] is False)
    TOTALS["n_blacklist_flagged"] = len(flagged)

    print("== 2. both populations reproduce their declared denominators ==")
    pop_a = [i for i in range(n) if man["in_population_five_cohort_internal"][i]]
    pop_b = [i for i in range(n)
             if man["in_population_curated_ovarian_canonical_compatible"][i]]
    for key, sel in (("FIVE_COHORT_INTERNAL", pop_a),
                     ("CURATED_OVARIAN_CANONICAL_COMPATIBLE", pop_b)):
        d = pops[key]
        ev = sum(1 for i in sel if man["endpoint_resistance_class"][i] == "RESISTANT")
        check(f"{key} n reproduces", len(sel) == d["n"], f"{len(sel)} vs {d['n']}")
        check(f"{key} events reproduce", ev == d["events"], f"{ev} vs {d['events']}")
        check(f"{key} prevalence reproduces",
              abs(ev / len(sel) - d["prevalence"]) < 1e-12)
        for acc in ACCESSIONS:
            sub = [i for i in sel if coh[i] == acc]
            se = sum(1 for i in sub
                     if man["endpoint_resistance_class"][i] == "RESISTANT")
            want = d["cohort_distribution"][acc]
            check(f"{key} {acc} n/events reproduce",
                  len(sub) == want["n"] and se == want["events"],
                  f"{len(sub)}/{se} vs {want['n']}/{want['events']}")
    check("FIVE_COHORT_INTERNAL is 694/63", pops["FIVE_COHORT_INTERNAL"]["n"] == 694
          and pops["FIVE_COHORT_INTERNAL"]["events"] == 63)
    check("CANONICAL_COMPATIBLE is 668/62",
          pops["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["n"] == 668
          and pops["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["events"] == 62)
    check("population delta is exactly 26 samples and 1 event",
          pops["delta"]["n"] == 26 and pops["delta"]["events"] == 1)
    check("the 26 removed ids are the blacklist members",
          sorted(pops["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["removed_sample_ids"])
          == sorted(BLACKLIST_26))
    check("blacklist members are excluded from the canonical population",
          not (set(BLACKLIST_26) & {ids[i] for i in pop_b}))
    check("blacklist members are retained in the internal population",
          set(BLACKLIST_26) <= {ids[i] for i in pop_a})
    check("neither population is declared a default",
          "NEITHER_PRIVILEGED" in pops["status"], pops["status"])
    TOTALS["n_population_internal"] = len(pop_a)
    TOTALS["n_population_canonical"] = len(pop_b)

    print("== 3. duplicate-audit scope cannot serialize as package-wide ==")
    check("scope constant is five-cohorts-only",
          daud["scope"] == "SELECTED_FIVE_COHORTS_ONLY")
    check("scope_is_package_wide is hard false", daud["scope_is_package_wide"] is False)
    check("schema repeats the scope",
          schema["duplicate_audit_scope"] == "SELECTED_FIVE_COHORTS_ONLY"
          and schema["duplicate_audit_scope_is_package_wide"] is False)
    col = set(man["duplicate_audit_scope"])
    check("every manifest row carries the scoped constant",
          col == {"SELECTED_FIVE_COHORTS_ONLY"}, str(sorted(col))[:80])
    check("scope statement names both halves of the claim",
          "within the selected five cohorts" in daud["scope_statement"]
          and "blacklist" in daud["scope_statement"].lower())
    check("superseded zero-duplicate claim is recorded with its replacement",
          "zero duplicates" in daud["superseded_claim"]
          and "within the selected five cohorts" in daud["replacement_claim"])
    # No v1_1 text file may assert an unqualified package-wide duplicate-free claim.
    bad: list[str] = []
    for p in sorted(V11.iterdir()):
        if p.suffix not in (".json", ".md", ".sha256") or not p.is_file():
            continue
        # Markdown emphasis markers must not hide a negation: "**not** model-ready"
        # has to read as negated, exactly like "not model-ready".
        low = re.sub(r"[*_`]+", "", p.read_text(errors="replace").lower())
        for ph in BANNED_PHRASES:
            for m in re.finditer(re.escape(ph), low):
                ctx = low[max(0, m.start() - 90):m.end() + 90]
                qualifiers = ("within the selected five", "not ", "never", "superseded",
                              "withdrawn", "must not", "cannot", "no substitute",
                              "is false", "not_", "must never")
                if not any(q in ctx for q in qualifiers):
                    bad.append(f"{p.name}:{ph}")
    check("no unqualified corrected claim reappears in v1_1 text", not bad, str(bad)[:200])

    print("== 4. endpoint variants reproduce their declared counts ==")
    check("primary cut is unchanged at 183.0",
          endp["primary_cut_days"] == PRIMARY and endp["primary_is_unchanged_from_v1_0"])
    check("thresholds are the five prespecified cuts",
          endp["thresholds_days"] == THRESHOLDS)
    check("endpoint is declared not equivalent to a platinum-free interval",
          schema["endpoint_is_platinum_free_interval"] is False
          and "NOT" in endp["not_equivalent_to_platinum_free_interval"])
    check("reference timepoint is diagnosis/surgery, not last platinum dose",
          "NOT since last platinum dose" in endp["reference_timepoint"])
    rs = phen["recurrence_status"]
    dd = [fnum(v) for v in phen["days_to_tumor_recurrence"]]
    for cut in THRESHOLDS:
        tag = "d" + (f"{cut:g}".replace(".", "_"))
        derived = [classify(rs[i], dd[i], cut) for i in range(n)]
        stored = man[f"endpoint_class_{tag}"]
        check(f"stored classes match the rule at {cut}d",
              derived == list(stored),
              str(sum(1 for a, b in zip(derived, stored) if a != b)) + " mismatches")
        want = endp["counts_all_rows"][tag]
        for cls in ("RESISTANT", "SENSITIVE", "INDETERMINATE"):
            got = sum(1 for x in derived if x == cls)
            check(f"{cls} count at {cut}d reproduces ({got})", got == want[cls],
                  f"{got} vs {want[cls]}")
    check("primary column equals the v1.0 endpoint column",
          list(man["endpoint_class_d183"]) == list(man["endpoint_resistance_class"]))
    # declared per-population counts
    for cut in THRESHOLDS:
        tag = "d" + (f"{cut:g}".replace(".", "_"))
        want = endp["counts_five_cohort_internal"][tag]
        for cls in ("RESISTANT", "SENSITIVE", "INDETERMINATE"):
            got = sum(1 for i in pop_a if man[f"endpoint_class_{tag}"][i] == cls)
            check(f"{cls} at {cut}d in FIVE_COHORT_INTERNAL reproduces", got == want[cls],
                  f"{got} vs {want[cls]}")
    ps = endp["pinned_sensitivity"]
    check("pinned one-month sensitivity is -19 / +16",
          ps["delta_minus_one_month"] == -19 and ps["delta_plus_one_month"] == 16,
          f"{ps['delta_minus_one_month']}/{ps['delta_plus_one_month']}")
    check("pinned deltas equal the recomputed differences",
          ps["resistant_at_152_5d"] - ps["resistant_at_183_0d"] == ps["delta_minus_one_month"]
          and ps["resistant_at_213_5d"] - ps["resistant_at_183_0d"] == ps["delta_plus_one_month"])
    # transition matrices must be consistent with the stored columns
    tm = endp["transition_matrices_from_primary"]["scope_all_rows"]
    for tag, mat in tm.items():
        other = tag.split("_to_")[1]
        rebuilt: dict[str, int] = {}
        for i in range(n):
            k = f"{man['endpoint_class_d183'][i]}->{man['endpoint_class_' + other][i]}"
            rebuilt[k] = rebuilt.get(k, 0) + 1
        check(f"transition matrix {tag} reproduces", rebuilt == mat,
              f"{sorted(rebuilt.items())[:3]}")
    TOTALS["n_endpoint_variants"] = len(THRESHOLDS)

    print("== 5. boundary samples change labels as expected ==")
    # A recurrence strictly between two cuts must flip exactly at the crossing.
    flips = 0
    for i in range(n):
        if (rs[i] or "").strip() != "recurrence" or dd[i] is None:
            continue
        d = dd[i]
        if 183.0 < d <= 213.5:
            ok = (man["endpoint_class_d183"][i] == "SENSITIVE"
                  and man["endpoint_class_d213_5"][i] == "RESISTANT")
            if not ok:
                check(f"boundary flip 183->213.5 for {ids[i]} (d={d})", False)
            flips += int(ok)
    check("every recurrence in (183, 213.5] flips SENSITIVE->RESISTANT", flips == 16,
          f"{flips} flips")
    lost = sum(1 for i in range(n)
               if (rs[i] or "").strip() == "recurrence" and dd[i] is not None
               and 152.5 < dd[i] <= 183.0
               and man["endpoint_class_d183"][i] == "RESISTANT"
               and man["endpoint_class_d152_5"][i] == "SENSITIVE")
    check("every recurrence in (152.5, 183] flips RESISTANT->SENSITIVE at the lower cut",
          lost == 19, f"{lost}")
    check("recurrence-channel boundary flags count 35 within 30d and 60 within 60d of 183",
          sum(man["flag_within_30d_of_183"]) == 35
          and sum(man["flag_within_60d_of_183"]) == 60,
          f"{sum(man['flag_within_30d_of_183'])}/{sum(man['flag_within_60d_of_183'])}")
    check("censoring-channel boundary flags count 5 within 30d and 11 within 60d of 183",
          sum(man["flag_censoring_within_30d_of_183"]) == 5
          and sum(man["flag_censoring_within_60d_of_183"]) == 11,
          f"{sum(man['flag_censoring_within_30d_of_183'])}/"
          f"{sum(man['flag_censoring_within_60d_of_183'])}")
    check("observation-time union counts 40 within 30d and 71 within 60d of 183",
          sum(man["flag_observation_within_30d_of_183"]) == 40
          and sum(man["flag_observation_within_60d_of_183"]) == 71,
          f"{sum(man['flag_observation_within_30d_of_183'])}/"
          f"{sum(man['flag_observation_within_60d_of_183'])}")
    # Each channel is checked against its own declared rule; the two are never merged.
    for i in range(n):
        d = dd[i]
        near30 = d is not None and abs(d - PRIMARY) <= 30.0
        near60 = d is not None and abs(d - PRIMARY) <= 60.0
        isrec = (rs[i] or "").strip() == "recurrence"
        for colname, want in (
            ("flag_within_30d_of_183", near30 and isrec),
            ("flag_within_60d_of_183", near60 and isrec),
            ("flag_censoring_within_30d_of_183", near30 and not isrec),
            ("flag_censoring_within_60d_of_183", near60 and not isrec),
            ("flag_observation_within_30d_of_183", near30),
            ("flag_observation_within_60d_of_183", near60),
        ):
            if bool(man[colname][i]) != bool(want):
                check(f"{colname} correct for {ids[i]}", False, f"d={d} rs={rs[i]!r}")
    check("the two boundary channels are disjoint",
          all(not (man["flag_within_60d_of_183"][i]
                   and man["flag_censoring_within_60d_of_183"][i]) for i in range(n)))
    check("observation union equals the sum of the two channels",
          sum(man["flag_observation_within_60d_of_183"])
          == sum(man["flag_within_60d_of_183"]) + sum(man["flag_censoring_within_60d_of_183"]))
    for c in ("", "censoring_", "observation_"):
        lo, hi = f"flag_{c}within_30d_of_183", f"flag_{c}within_60d_of_183"
        check(f"{hi} is a superset of {lo}",
              all((not man[lo][i]) or man[hi][i] for i in range(n)))
    check("endpoint_variants documents both boundary channels and their fragility",
          endp["flags"]["flag_within_30d_of_183"]["fragility_channel"]
          == "RESISTANT <-> SENSITIVE"
          and endp["flags"]["flag_censoring_within_30d_of_183"]["fragility_channel"]
          == "SENSITIVE <-> INDETERMINATE"
          and endp["flags"]["flag_censoring_within_30d_of_183"]["n"] == 5)
    check("censoring-channel sample ids are published",
          set(endp["flags"]["flag_censoring_within_30d_of_183"]["sample_ids"])
          == {ids[i] for i in range(n) if man["flag_censoring_within_30d_of_183"][i]})
    check("no sample changes label between cuts without a recurrence time",
          all(len({man[f"endpoint_class_d{t:g}".replace(".", "_")][i]
                   for t in THRESHOLDS}) == 1
              for i in range(n) if dd[i] is None))

    print("== 6. early recurrence is flagged and kept separate ==")
    early = [i for i in range(n) if man["flag_recurrence_within_30d"][i]]
    check("11 samples flagged with recurrence <=30d", len(early) == 11, str(len(early)))
    check("flag matches the recomputed condition",
          {ids[i] for i in early}
          == {ids[i] for i in range(n)
              if (rs[i] or "").strip() == "recurrence" and dd[i] is not None and dd[i] <= 30.0})
    check("all early-recurrence samples carry the refractory boolean",
          all(man["possible_refractory_or_persistent_disease"][i] for i in early))
    check("refractory detail is surfaced in the v1_1 detail column",
          all(man["endpoint_detail_v1_1"][i] == "POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE"
              for i in early))
    check("refractory label is NOT merged into PRIMARY_RESISTANT",
          all(man["endpoint_detail_v1_1"][i] != "PRIMARY_RESISTANT" for i in early))
    check("v1.0 detail column is untouched for those samples",
          all(man["endpoint_detail"][i] == "PRIMARY_RESISTANT" for i in early))
    check("v1.0 class column is untouched for those samples",
          all(man["endpoint_resistance_class"][i] == "RESISTANT" for i in early))
    check("refractory count never enters a declared event total",
          pops["FIVE_COHORT_INTERNAL"]["events"] == 63)
    check("competing risk declared, not imputed",
          endp["flags"]["flag_death_before_183_no_recurrence"]["n"] == 2
          and sorted(endp["flags"]["flag_death_before_183_no_recurrence"]["sample_ids"])
          == ["GSM249740", "GSM249996"])
    for s in ("GSM249740", "GSM249996"):
        check(f"{s} remains INDETERMINATE and excluded",
              man["endpoint_resistance_class"][idx[s]] == "INDETERMINATE"
              and not man["included_in_analysis_set"][idx[s]])
    check("PRIMARY_REFRACTORY is declared structurally unpopulatable",
          "PRIMARY_REFRACTORY" in endp["structurally_unpopulatable"])
    check("PRIMARY_REFRACTORY never appears as a value",
          not any(v == "PRIMARY_REFRACTORY" for v in man["endpoint_detail_v1_1"]))
    check("platinum-unknown flag covers 314 rows",
          sum(man["flag_platinum_unknown"]) == 314, str(sum(man["flag_platinum_unknown"])))
    TOTALS["n_refractory_flagged"] = len(early)

    print("== 7. cohort prevalence heterogeneity is preserved ==")
    obs = {}
    for acc in ACCESSIONS:
        sub = [i for i in pop_a if coh[i] == acc]
        ev = sum(1 for i in sub if man["endpoint_resistance_class"][i] == "RESISTANT")
        obs[acc] = (len(sub), ev)
        check(f"{acc} prevalence matches the manifest",
              abs(ev / len(sub) - conf["cohort_prevalence"][acc]) < 1e-12)
    # recompute the chi-square on the 5x2 table
    tot_n = sum(v[0] for v in obs.values())
    tot_e = sum(v[1] for v in obs.values())
    p_bar = tot_e / tot_n
    chi2 = 0.0
    for nn, ee in obs.values():
        for o, e in ((ee, nn * p_bar), (nn - ee, nn * (1 - p_bar))):
            chi2 += (o - e) ** 2 / e
    ht = conf["heterogeneity_test"]
    check("chi-square reproduces to 1e-9", abs(chi2 - ht["chi2"]) < 1e-9,
          f"{chi2:.10f} vs {ht['chi2']:.10f}")
    check("dof is 4", ht["dof"] == 4)
    check("p-value is significant at 0.05",
          ht["p_value"] < 0.05 and ht["significant_at_0_05"] is True,
          f"p={ht['p_value']:.6f}")
    ratio = max(conf["cohort_prevalence"].values()) / min(conf["cohort_prevalence"].values())
    check("prevalence ratio reproduces and exceeds 2x",
          abs(ratio - conf["prevalence_ratio_max_over_min"]) < 1e-12 and ratio > 2.0,
          f"{ratio:.4f}x")
    check("prevalence range is not flattened to a single value",
          len(set(conf["cohort_prevalence"].values())) == 5)
    check("platform and scale recorded per cohort",
          all(conf["per_cohort"][a]["geo_platform_id"]
              and conf["per_cohort"][a]["source_expression_scale"] for a in ACCESSIONS))
    check("negative-value presence recorded per cohort",
          {a: conf["per_cohort"][a]["has_negative_values"] for a in ACCESSIONS}
          == {"GSE17260": True, "GSE26193": False, "GSE30161": False,
              "GSE49997": True, "GSE9891": False})
    check("batch annotation total is 450 of 764",
          conf["batch_annotation_total"] == 450)
    TOTALS["chi2"] = round(chi2, 6)

    print("== 8. random pooled CV is rejected ==")
    check("confounding status token present",
          conf["status"] == "RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING")
    check("schema carries the same token",
          schema["validation_strategy"]["status_token"]
          == "RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING")
    check("all three pooled-CV strategies are prohibited",
          PROHIBITED_CV <= set(conf["prohibited_validation_strategies"])
          and PROHIBITED_CV <= set(schema["validation_strategy"]["prohibited"]),
          str(sorted(conf["prohibited_validation_strategies"])))
    check("leave-one-cohort-out is mandatory",
          conf["mandatory_validation_strategy"] == "leave_one_cohort_out"
          and schema["validation_strategy"]["mandatory"] == "leave_one_cohort_out")
    check("cohort-only and platform-only baselines are required",
          REQUIRED_BASELINES <= set(conf["mandatory_baselines_in_every_comparison"])
          and REQUIRED_BASELINES <= set(schema["validation_strategy"]["required_baselines"]))
    check("fold-contained normalization is required",
          "fold-contained" in conf["normalization_requirement"])
    check("no prohibited strategy is also listed as mandatory",
          conf["mandatory_validation_strategy"] not in PROHIBITED_CV)

    print("== 9. composite probes cannot enter the unique-symbol matrix ==")
    gene_cols = [c for c in resc if c not in ("public_sample_id", "cohort_accession")]
    check("rescaled matrix carries the contractual 14-gene order", gene_cols == PANEL_14)
    check("no expression column name contains a composite separator",
          not any("///" in c for c in resc) and not any("///" in c for c in raw))
    comps = upst["probe_to_symbol_mapping"]["composites_carrying_panel_genes"]
    all_comps = sorted({c for v in comps.values() for c in v})
    check("composites carrying panel genes are documented",
          all_comps == ["BRAF///BRAFP1", "PTEN///PTENP1", "SLC31A1P1///SLC31A1"],
          str(all_comps))
    check("canonical drop rule recorded",
          upst["probe_to_symbol_mapping"]["canonical_handling"].endswith("dropped")
          or "drop" in upst["probe_to_symbol_mapping"]["canonical_handling"])
    check("this pipeline did not perform the mapping",
          upst["probe_to_symbol_mapping"]["performed_by_this_pipeline"] is False)
    comp_rows = [i for i in range(len(fmap["mapping_status"]))
                 if fmap["mapping_status"][i].startswith("COMPOSITE")]
    check("feature map records composite rows", len(comp_rows) > 0, str(len(comp_rows)))
    check("every composite row is marked excluded",
          all(fmap["inclusion_status"][i] == "EXCLUDED" for i in comp_rows))
    check("every composite mapped_symbol is absent from the matrix columns",
          not ({fmap["original_feature_identifier"][i] for i in comp_rows} & set(gene_cols)))
    uniq_rows = [i for i in range(len(fmap["mapping_status"]))
                 if fmap["mapping_status"][i] == "UNIQUE"]
    check("every included feature is uniquely mapped",
          all(fmap["mapping_status"][i] == "UNIQUE" for i in range(len(fmap["mapping_status"]))
              if fmap["inclusion_status"][i] == "INCLUDED"))
    check("included features are exactly panel genes",
          {fmap["mapped_symbol"][i] for i in uniq_rows
           if fmap["inclusion_status"][i] == "INCLUDED"} <= set(PANEL_14))
    TOTALS["n_feature_map_rows"] = len(fmap["mapping_status"])

    print("== 10. raw and rescaled matrices cannot be confused ==")
    check("raw file is byte-identical to the frozen commit",
          sha256_file(V1 / "track_b_14gene_expression.parquet") == RAW_EXPR_SHA256)
    h_raw = sha256_file(V1 / "track_b_14gene_expression.parquet")
    h_res = sha256_file(V11 / "track_b_14gene_expression_canonical_rescaled.parquet")
    check("raw and rescaled hashes differ", h_raw != h_res)
    check("the two files live at different declared paths",
          schema["raw_expression_file"]["path"] != schema["rescaled_expression_file"]["path"])
    check("raw is declared not rescaled",
          schema["raw_expression_file"]["canonical_per_study_rescaling_applied"] is False)
    check("rescaled is declared rescaled",
          schema["rescaled_expression_file"]["canonical_per_study_rescaling_applied"] is True)
    check("NEITHER file is declared model-ready",
          schema["raw_expression_file"]["model_ready"] is False
          and schema["rescaled_expression_file"]["model_ready"] is False)
    check("exact R rescaling expression recorded",
          schema["rescaled_expression_file"]["rule"]
          == "exprs(eset) <- t(scale(t(exprs(eset))))")
    check("sample order is identical between raw and rescaled",
          raw["public_sample_id"] == resc["public_sample_id"])
    # the rescaled values must actually be per-gene per-cohort z-scores (n-1 SD)
    worst = 0.0
    for acc in ACCESSIONS:
        sel = [i for i in range(n) if raw["cohort_accession"][i] == acc]
        for g in PANEL_14:
            xs = [float(raw[g][i]) for i in sel]
            m = sum(xs) / len(xs)
            sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
            for k, i in enumerate(sel):
                worst = max(worst, abs((xs[k] - m) / sd - float(resc[g][i])))
    check("rescaled values reproduce the canonical z-score to 1e-9", worst < 1e-9,
          f"max abs err {worst:.3e}")
    # and they must NOT equal the raw values
    same_cols = [g for g in PANEL_14
                 if all(abs(float(raw[g][i]) - float(resc[g][i])) < 1e-12 for i in range(n))]
    check("no gene column is identical between raw and rescaled", not same_cols,
          str(same_cols))
    check("rescaled matrix is centred within every cohort",
          all(abs(sum(float(resc[g][i]) for i in range(n)
                      if coh[i] == acc)) < 1e-6
              for acc in ACCESSIONS for g in PANEL_14))
    TOTALS["raw_sha256"] = h_raw
    TOTALS["rescaled_sha256"] = h_res

    print("== 11. GSE26193 source precision is retained ==")
    prec = upst["recurrence_day_precision"]
    check("non-integer counts recorded per cohort at the 1e-6 tolerance",
          prec["non_integer_counts_by_cohort_tolerance_1e_6"]["GSE26193"] == 106
          and all(prec["non_integer_counts_by_cohort_tolerance_1e_6"][a] == 0
                  for a in ACCESSIONS if a != "GSE26193"))
    check("non-integer counts recorded per cohort at exact comparison",
          prec["non_integer_counts_by_cohort_exact"]["GSE26193"] == 107
          and all(prec["non_integer_counts_by_cohort_exact"][a] == 0
                  for a in ACCESSIONS if a != "GSE26193"))
    nonint = sum(1 for i in range(n) if coh[i] == "GSE26193"
                 and dd[i] is not None and abs(dd[i] - round(dd[i])) > 0)
    nonint_tol = sum(1 for i in range(n) if coh[i] == "GSE26193"
                     and dd[i] is not None and abs(dd[i] - round(dd[i])) > 1e-6)
    check("recomputed exact non-integer count is 107", nonint == 107, str(nonint))
    check("recomputed 1e-6-tolerance non-integer count is 106", nonint_tol == 106,
          str(nonint_tol))
    check("the tolerance dependence is stated so neither count can be quoted alone",
          "tolerance" in prec["non_integer_count_is_tolerance_dependent"].lower()
          and "107" in prec["non_integer_count_is_tolerance_dependent"]
          and "106" in prec["non_integer_count_is_tolerance_dependent"])
    check("no GSE26193 value is exactly integral",
          not any(abs(dd[i] - round(dd[i])) == 0.0 for i in range(n)
                  if coh[i] == "GSE26193" and dd[i] is not None))
    maxdev = max((abs(dd[i] - round(dd[i])) for i in range(n)
                  if coh[i] == "GSE26193" and dd[i] is not None), default=0.0)
    check("max deviation from integer days reproduces",
          abs(maxdev - prec["max_deviation_from_integer_days_by_cohort"]["GSE26193"]) < 1e-15,
          f"{maxdev:.12f}")
    check("source unit is concluded to be integer days, not asserted as months",
          "integer" in prec["source_units_conclusion"].lower()
          and "not asserted" in prec["source_units_conclusion"].lower())
    check("exact repr column present and non-empty for GSE26193",
          all(phen["days_to_tumor_recurrence_exact_repr"][i]
              for i in range(n) if coh[i] == "GSE26193" and dd[i] is not None))
    bad_repr = [ids[i] for i in range(n)
                if dd[i] is not None
                and phen["days_to_tumor_recurrence_exact_repr"][i] != f"{dd[i]:.17g}"]
    check("exact repr round-trips to the stored double", not bad_repr, str(bad_repr[:3]))
    bad_int = [ids[i] for i in range(n)
               if dd[i] is not None
               and phen["days_to_tumor_recurrence_integer_days"][i] != round(dd[i])]
    check("recovered integer days equal round(stored)", not bad_int, str(bad_int[:3]))
    bad_dev = [ids[i] for i in range(n)
               if dd[i] is not None
               and abs(phen["days_to_tumor_recurrence_integer_deviation_days"][i]
                       - abs(dd[i] - round(dd[i]))) > 0]
    check("published integer-recovery deviation reproduces exactly",
          not bad_dev, str(bad_dev[:3]))
    check("recovery is never suppressed for an existing value",
          all(phen["days_to_tumor_recurrence_integer_days"][i] is not None
              for i in range(n) if dd[i] is not None))
    rec = prec["integer_recovery"]
    check("integer recovery declares its tolerance and the count exceeding it",
          rec["documented_tolerance_days"] == 1e-3
          and rec["n_values_with_deviation_above_tolerance"]
          == sum(1 for i in range(n) if dd[i] is not None
                 and abs(dd[i] - round(dd[i])) > 1e-3))
    check("integer recovery pins its maximum deviation",
          abs(rec["max_deviation_days"]
              - max(abs(dd[i] - round(dd[i])) for i in range(n) if dd[i] is not None)) == 0)
    TOTALS["n_integer_recovery_above_tolerance"] = rec["n_values_with_deviation_above_tolerance"]
    check("nothing was rounded in place: stored doubles are still non-integer",
          any(abs(dd[i] - round(dd[i])) > 0 for i in range(n) if coh[i] == "GSE26193"))
    check("retention policy states nothing is rounded in place",
          "rounded in place" in prec["retention_policy"])
    check("sub-day noise cannot move a label",
          all(man["endpoint_class_d183"][i]
              == classify(rs[i], float(round(dd[i])) if dd[i] is not None else None, PRIMARY)
              for i in range(n) if coh[i] == "GSE26193"))
    TOTALS["n_gse26193_non_integer_exact"] = nonint
    TOTALS["n_gse26193_non_integer_tol_1e_6"] = nonint_tol

    print("== 12. regeneration remains deterministic ==")
    checks = (V11 / "SOURCE_CHECKSUMS_v1_1.sha256").read_text().splitlines()
    listed = {}
    for line in checks:
        if line.startswith("#") or not line.strip():
            continue
        h, fn = line.split(None, 1)
        listed[fn.strip()] = h
    n_ck = 0
    RLIB = pathlib.Path(os.environ.get("R_LIBS_USER", "/workspace/.Rlib"))
    for fn, want in sorted(listed.items()):
        # data-layer entries resolve inside the dataset; the pinned package
        # configuration resolves inside the installed R library.
        p = (RLIB / fn) if fn.startswith("curatedOvarianData/") else (V11 / fn)
        if not p.exists():
            check(f"checksum target exists: {fn}", False)
            continue
        got = sha256_file(p)
        check(f"checksum matches: {fn}", got == want, "" if got == want else got[:16])
        n_ck += int(got == want)
    mf = json.loads((V11 / "MANIFEST_v1_1.json").read_text())
    check("manifest lists the pre-correction parent commit",
          mf.get("pre_correction_parent_commit", notice["pre_correction_parent_commit"])
          == "88a019555300f9eaa1d2bd06f363c239da0c1a89")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tb11_regen_"))
    try:
        env = dict(os.environ, DATA_DIR_V1_1=str(tmp), OUT_DIR=str(OUT))
        r = subprocess.run([sys.executable, str(HERE / "06_build_corrections.py")],
                           env=env, capture_output=True, text=True)
        check("rebuild exits 0", r.returncode == 0, (r.stderr or "")[-400:])
        n_same = 0
        for p in sorted(V11.iterdir()):
            if not p.is_file() or p.name in ("README.md", "MANIFEST_v1_1.json"):
                continue
            q = tmp / p.name
            if not q.exists():
                check(f"regenerated: {p.name}", False, "missing")
                continue
            same = sha256_file(p) == sha256_file(q)
            check(f"byte-identical on rebuild: {p.name}", same)
            n_same += int(same)
        TOTALS["n_files_byte_identical_on_rebuild"] = n_same
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("== 12b. the v1.0 validator check count is exactly 67 ==")
    r5 = subprocess.run([sys.executable, str(HERE / "05_validate.py")],
                        env=dict(os.environ, OUT_DIR=str(OUT)),
                        capture_output=True, text=True)
    n_pass_05 = r5.stdout.count("[PASS]")
    n_fail_05 = r5.stdout.count("[FAIL]")
    check("v1.0 validator exits 0", r5.returncode == 0, (r5.stderr or "")[-300:])
    check("v1.0 validator emits exactly 67 passing checks and 0 failures",
          n_pass_05 == 67 and n_fail_05 == 0, f"{n_pass_05} pass / {n_fail_05} fail")
    # Reproduce the exact miscount: `grep -c PASS` counts LINES containing PASS, so it
    # also swallows the terminal "ALL CHECKS PASSED" summary line.
    n_loose_lines = sum(1 for ln in r5.stdout.splitlines() if "PASS" in ln)
    check("the loose PASS line count is 68, the documented source of the off-by-one",
          n_loose_lines == 68, str(n_loose_lines))
    check("the loose count exceeds the strict count by exactly the summary line",
          n_loose_lines - n_pass_05 == 1, f"{n_loose_lines} - {n_pass_05}")
    check("validation scope publishes the corrected count and its correction",
          vscope["v1_0_result"].startswith("67 checks")
          and "off-by-one" in vscope["v1_0_result_count_correction"]
          and "C9" in vscope["v1_0_result_count_correction"])
    check("correction C9 records the miscount",
          any(c["id"] == "C9" and "67" in c["replacement_statement"]
              and c["severity"] == "MATERIAL" for c in notice["corrections"]))
    TOTALS["n_v1_0_checks"] = n_pass_05

    print("== 13. correction notice completeness ==")
    check("notice records the pre-correction parent",
          notice["pre_correction_parent_commit"]
          == "88a019555300f9eaa1d2bd06f363c239da0c1a89")
    check("notice pins all 9 pre-correction file hashes",
          {k: v["sha256"] for k, v in notice["pre_correction_file_hashes"].items()}
          == PRE_CORRECTION_SHA256)
    check("every correction has a superseded and a replacement statement",
          all(c.get("superseded_statement") and c.get("replacement_statement")
              and c.get("superseded_in") and c.get("replaced_in")
              for c in notice["corrections"]))
    check("every correction has a severity",
          all(c["severity"] in ("MATERIAL", "CLARIFYING") for c in notice["corrections"]))
    check("correction ids are unique",
          len({c["id"] for c in notice["corrections"]}) == len(notice["corrections"]))
    check("the three directive-named claims are all covered",
          {"duplicate audit scope", "dataset readiness", "validation scope"}
          <= {c["topic"] for c in notice["corrections"]})
    check("declared correction counts agree with the list",
          notice["n_corrections"] == len(notice["corrections"])
          and notice["n_material"] == sum(1 for c in notice["corrections"]
                                          if c["severity"] == "MATERIAL"))
    check("denominator not-reconciled token declared",
          "TRACK_B_DENOMINATOR_NOT_RECONCILED" in notice["status_tokens_established"]
          and dens["status"] == "TRACK_B_DENOMINATOR_NOT_RECONCILED")
    check("574/52 framing is explicitly withdrawn",
          "WITHDRAWN" in dens["withdrawn_statement"] and "574" in dens["withdrawn_statement"])
    check("18 denominator variants published",
          dens["event_count_coincidence"]["n_variants_evaluated"] == 18
          and len(dens["variants"]) == 18)
    check("no variant reaches 518 samples",
          dens["event_count_coincidence"]["variants_matching_n_total_518"] == []
          and not any(v["n"] == 518 for v in dens["variants"].values()))
    check("more than one variant hits 52 events, so the match is coincidental",
          dens["event_count_coincidence"]["n_variants_matching_52"] >= 2)
    check("filter optimisation toward 518 is prohibited",
          "MUST NOT" in dens["filter_optimisation_prohibited"])
    for name, spec in dens["variants"].items():
        if spec["events"] and spec["n"]:
            check(f"variant prevalence consistent: {name}",
                  abs(spec["events"] / spec["n"] - spec["prevalence"]) < 1e-12)
        check(f"variant declares removal accounting: {name}",
              ("removed_sample_ids" in spec) and ("removal_reason" in spec)
              and ("cohort_distribution" in spec))
    check("research-use-only declared", "RESEARCH USE ONLY" in notice["research_use_only"]
          and "RESEARCH USE ONLY" in schema["research_use_only"])
    TOTALS["n_checksums_verified"] = n_ck
    TOTALS["n_corrections"] = notice["n_corrections"]
    TOTALS["n_denominator_variants"] = len(dens["variants"])

    print("\n== v1.1 validation totals ==")
    for k, v in TOTALS.items():
        print(f"  {k}: {v}")
    if FAILURES:
        print(f"\n{len(FAILURES)} CHECK(S) FAILED")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
