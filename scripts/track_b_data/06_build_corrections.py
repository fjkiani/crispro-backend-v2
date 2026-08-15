#!/usr/bin/env python3
"""
Track B public cohorts -- v1.1 CORRECTIVE LAYER.

Builds data/track_b_public_v1_1/ from the frozen, byte-identical
data/track_b_public_v1/ inputs plus the curatedOvarianData package's own
patient-selection configuration.

Design constraint: the v1.0 directory is NEVER modified. Commit 88a0195 remains
the auditable pre-correction parent, and 05_validate.py keeps passing unchanged.
Everything corrective lands in the v1_1 sibling directory, with
CORRECTION_NOTICE.json indexing every superseded statement.

Deterministic and offline. Requires 04_build_derived.py to have run.

  python3 scripts/track_b_data/06_build_corrections.py

Env: DATA_DIR   (default <repo>/data/track_b_public_v1)
     DATA_DIR_V11 (default <repo>/data/track_b_public_v1_1)
     R_LIBS_USER (default /workspace/.Rlib)  -- for the package config file

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import re
import statistics
import sys

import pyarrow as pa
import pyarrow.parquet as pq

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
DATA = pathlib.Path(os.environ.get("DATA_DIR", REPO / "data/track_b_public_v1"))
V11 = pathlib.Path(
    os.environ.get("DATA_DIR_V1_1")
    or os.environ.get("DATA_DIR_V11")
    or (REPO / "data/track_b_public_v1_1")
)
RLIB = pathlib.Path(os.environ.get("R_LIBS_USER", "/workspace/.Rlib"))
CONFIG_REL = "curatedOvarianData/extdata/patientselection.config"
ESETLIST_REL = "curatedOvarianData/extdata/createEsetList.R"

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
PANEL = [
    "MFAP4", "KRAS", "CCNE1", "NF1", "PTEN",
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]
FROZEN_FIVE = PANEL[:5]

# Endpoint thresholds. 183.0 stays primary; the rest are prespecified sensitivity cuts.
THRESHOLDS = [91.25, 152.5, 183.0, 213.5, 365.25]
PRIMARY_CUT = 183.0
REFRACTORY_CUT_DAYS = 30.0

# sha256 of the v1.0 artifacts as committed at 88a0195. Integrity gate: if any of
# these no longer match, the pre-correction parent was mutated and we refuse to run.
PRE_CORRECTION_SHA256 = {
    "track_b_14gene_expression.parquet": "18a4ff856bd2abff0b54b737e1ce5d78714efdcf1879a6284f79dda11e613b1c",
    "track_b_phenotypes.parquet": "61e6afd081666869d2f6c2a27846fd2348bac642c6deec9206cac9b8a083e05c",
    "cohort_sample_manifest.parquet": "805ec7a30f32c4fa6fd9c45fe2b8c4dc8519299817853139d087d5be317da779",
    "denominator_by_cohort.json": "88673c4c93e4ba5fcee273abe0c81b5916d3175f94b9f9a8ef86c48c3b3fd4eb",
    "object_inventory.json": "aa9dcd054ae1f270803aa110d5d6d2c53148a4cb953ca2794cfa514a4075d7e0",
    "schema.json": "aebf2978f5bd58b926bf940798fc0a3d6ca4b18256b8a2431c3264adb2e9efbc",
    "duplicate_audit.json": "7d0e99a42dbfad59d8b65fa88f0c7e37c5fbe51ce40554418355fcb31e87c86c",
    "SOURCE_CHECKSUMS.sha256": "4934758736248e13cb5412b7ad9b4bc5f42a64a123d54f4aec28355f5ee126f5",
    "README.md": "5f8e4a9dfe393c79cee5743e506136e5e166eec66fb8a732088394148cfd8350",
}

POP_INTERNAL = "FIVE_COHORT_INTERNAL"
POP_CANONICAL = "CURATED_OVARIAN_CANONICAL_COMPATIBLE"
DUP_SCOPE = "SELECTED_FIVE_COHORTS_ONLY"
CV_PROHIBITION = "RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING"
DENOM_STATUS = "TRACK_B_DENOMINATOR_NOT_RECONCILED"


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(obj, path: pathlib.Path) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n")


def write_parquet(table: pa.Table, path: pathlib.Path) -> None:
    pq.write_table(
        table, path, version="2.6", compression="snappy",
        write_statistics=False, use_dictionary=False,
    )


def g17(v: float) -> str:
    return f"{v:.17g}"


# ----------------------------------------------------------------------------
# 0. integrity gate on the frozen v1.0 layer
# ----------------------------------------------------------------------------
def verify_pre_correction() -> dict:
    out = {}
    bad = []
    for f, want in sorted(PRE_CORRECTION_SHA256.items()):
        p = DATA / f
        if not p.exists():
            bad.append(f"{f}: MISSING")
            continue
        got = sha256_file(p)
        out[f] = {"bytes": p.stat().st_size, "sha256": got}
        if got != want:
            bad.append(f"{f}: {got} != {want}")
    if bad:
        sys.exit("REFUSING TO RUN -- v1.0 layer was mutated:\n  " + "\n  ".join(bad))
    print(f"[0] v1.0 integrity gate: {len(out)} files match commit 88a0195 exactly")
    return out


# ----------------------------------------------------------------------------
# 1. canonical patient-selection configuration
# ----------------------------------------------------------------------------
def parse_canonical_config() -> dict:
    cfg = RLIB / CONFIG_REL
    esl = RLIB / ESETLIST_REL
    if not cfg.exists():
        sys.exit(f"missing package config: {cfg}")
    text = cfg.read_text()

    tokens = re.findall(r'"([A-Za-z0-9_.]+_eset):([A-Za-z0-9._]+)"', text)
    by_study: dict[str, list[str]] = {}
    for study, sample in tokens:
        by_study.setdefault(study, []).append(sample)
    for k in by_study:
        by_study[k] = sorted(set(by_study[k]))

    def scalar(name: str):
        m = re.search(rf"^{re.escape(name)}\s*<-\s*(.+)$", text, re.M)
        return m.group(1).strip() if m else None

    settings = {
        n: scalar(n) for n in [
            "remove.retracted", "remove.subsets", "probes.not.mapped.uniquely",
            "rescale", "keep.common.only", "min.sample.size", "min.number.of.events",
            "min.number.of.genes", "quantile.cutoff", "meta.required", "rule.1",
            "strict.checking", "impute.missing", "add.surv.y",
        ]
    }

    rescale_rule = None
    if esl.exists():
        m = re.search(r"exprs\(eset\)\s*<-\s*(t\(scale\(t\(exprs\(eset\)\)\)\))", esl.read_text())
        rescale_rule = m.group(1) if m else None

    selected = {a: by_study.get(f"{a}_eset", []) for a in ACCESSIONS}
    n_selected = sum(len(v) for v in selected.values())

    rec = {
        "purpose": (
            "The curatedOvarianData package ships the patient-selection configuration used to "
            "build its canonical pooled analyses. v1.0 of this dataset did not consult it. "
            "This record versions it exactly and states which rules the derived views apply."
        ),
        "source": {
            "package": "curatedOvarianData",
            "package_version": "1.44.0",
            "bioconductor_release": "3.20",
            "path_within_package": CONFIG_REL,
            "resolved_path_at_build": str(cfg),
            "bytes": cfg.stat().st_size,
            "sha256": sha256_file(cfg),
        },
        "companion_script": {
            "path_within_package": ESETLIST_REL,
            "bytes": esl.stat().st_size if esl.exists() else None,
            "sha256": sha256_file(esl) if esl.exists() else None,
        },
        "settings_verbatim": settings,
        "rule_semantics_ordered": [
            {"order": 1, "rule": 'probes.not.mapped.uniquely = "drop"',
             "effect": 'features whose name contains "///" are dropped before any other step',
             "applied_here": True,
             "note": "our 14-gene export took only uniquely mapped symbol rows, which is the same behaviour"},
            {"order": 2, "rule": "combat (absent from config)", "effect": "no ComBat batch correction",
             "applied_here": False, "note": "config does not set combat; batch is populated for only 450/764 rows anyway"},
            {"order": 3, "rule": "quantile.cutoff = 0", "effect": "no variance-based gene filtering",
             "applied_here": False, "note": "no-op upstream as well"},
            {"order": 4, "rule": "rescale = TRUE",
             "effect": "per-gene z-score WITHIN each study, computed BEFORE any sample removal",
             "applied_here": "separate derived view only",
             "exact_r_expression": rescale_rule,
             "note": "raw package values are preserved verbatim in v1.0; the rescaled view is a separate artifact"},
            {"order": 5, "rule": "meta.required = c(days_to_death, vital_status)",
             "effect": "samples missing either survival field are removed",
             "applied_here": "informational canonical reconstruction only",
             "note": "our endpoint is recurrence-based, not OS-based, so this is not applied to the two prespecified populations"},
            {"order": 6, "rule": 'rule.1 = c("sample_type", "^tumor$")',
             "effect": "non-tumour specimens removed; with strict.checking=FALSE, NA is retained",
             "applied_here": True,
             "note": "our EXCLUDED_SPECIMEN_NOT_INVASIVE_TUMOR gate is equivalent"},
            {"order": 7, "rule": "remove.samples = c(tcga.lowcor.outliers, duplicates)",
             "effect": "hard-coded cross-study duplicate and QC-outlier removal list",
             "applied_here": f"flagged always; removed only in {POP_CANONICAL}",
             "note": "THIS IS THE v1.0 OMISSION being corrected"},
            {"order": 8, "rule": "min.sample.size = 40 ; min.number.of.events = 15 (deaths)",
             "effect": "study-level exclusion thresholds",
             "applied_here": False,
             "note": "all five selected cohorts pass: deceased counts 46/76/36/57/113, all n >= 58"},
            {"order": 9, "rule": "min.number.of.genes = 1000", "effect": "study-level exclusion",
             "applied_here": False, "note": "all five pass (16048-20106 features)"},
            {"order": 10, "rule": "keep.common.only = FALSE",
             "effect": "features are NOT restricted to the intersection across platforms",
             "applied_here": False,
             "note": "our duplicate fingerprints used the 14704-symbol intersection; that is an audit device, not the exported matrix"},
            {"order": 11, "rule": "strict.checking = FALSE",
             "effect": "samples missing a filtered field are retained rather than dropped",
             "applied_here": True, "note": "consistent with our unrecorded-platinum handling"},
        ],
        "removal_list": {
            "total_sample_ids": sum(len(v) for v in by_study.values()),
            "n_studies_referenced": len(by_study),
            "by_study_counts": {k: len(v) for k, v in sorted(by_study.items())},
            "by_study_ids": {k: v for k, v in sorted(by_study.items())},
        },
        "removal_list_intersecting_selected_cohorts": {
            "n": n_selected,
            "by_cohort": {a: selected[a] for a in ACCESSIONS},
        },
        "known_limitation": (
            "The configuration is a FLAT removal vector with no duplicate-pair annotation. It records "
            "which copy to discard, not which study retains the counterpart. Therefore the retained "
            "counterpart study for each of the "
            f"{n_selected} flagged samples is NOT identifiable from this file alone."
        ),
        "why_our_v1_0_duplicate_audit_could_not_find_these": (
            "The v1.0 audit compared expression fingerprints and Pearson r within the five selected "
            "cohorts only. These samples duplicate material in studies outside the five, so no "
            "within-five comparison could surface them. The zero-duplicate result was correct in its "
            "scope and misleading as a general claim."
        ),
        "counterpart_identifiability": {
            "question": (
                "Can the RETAINED counterpart of each of the 26 flagged GSE17260 samples be "
                "identified, so that the duplication asserted by the canonical config can be "
                "independently verified from the shipped data?"
            ),
            "answer": "NO. Three independent approaches were attempted and all fail.",
            "test_1_config_pair_annotation": {
                "result": "NOT_IDENTIFIABLE",
                "detail": (
                    "patientselection.config is a flat character vector concatenated as "
                    "remove.samples <- c(tcga.lowcor.outliers, duplicates). It contains no pair, "
                    "group, or patient key."
                ),
            },
            "test_2_package_metadata_pairing": {
                "result": "NOT_IDENTIFIABLE",
                "detail": (
                    "curatedOvarianData defines a unique_patient_ID field intended for exactly this "
                    "cross-study linkage, but it is entirely unpopulated (0 non-NA) in all five "
                    "selected cohorts AND in the candidate counterpart studies "
                    "GSE32062.GPL6480_eset (n=260) and GSE32063_eset (n=40)."
                ),
                "unique_patient_ID_non_null_counts": {
                    "GSE17260_eset": 0, "GSE26193_eset": 0, "GSE30161_eset": 0,
                    "GSE49997_eset": 0, "GSE9891_eset": 0,
                    "GSE32062.GPL6480_eset": 0, "GSE32063_eset": 0,
                },
            },
            "test_3_expression_similarity_matching": {
                "result": "NO_SEPARATION",
                "candidate_counterpart_series": "GSE32062.GPL6480_eset",
                "why_this_candidate": (
                    "Same source group (Yoshihara) and same GEO platform GPL6480 as GSE17260, and it "
                    "carries the single largest block in the canonical removal list (81 of 260)."
                ),
                "method": (
                    "Spearman correlation on the top 2000 most-variable common features "
                    "(20106 common features total); per-sample best match over all 260 candidates."
                ),
                "best_match_rho_blacklisted_26": {"min": 0.1801, "median": 0.4516, "max": 0.5607},
                "best_match_rho_retained_84": {"min": -0.0109, "median": 0.4342, "max": 0.5555},
                "wilcoxon_p_blacklisted_vs_retained": 0.4246,
                "interpretation": (
                    "Flagged and non-flagged GSE17260 samples are statistically indistinguishable in "
                    "how well they match the candidate counterpart series, so expression similarity "
                    "cannot confirm or locate the duplicate pairs. Both matrices are gene-centred "
                    "(GSE17260 row-mean median 0.0296; GSE32062 -1.1716), which removes the "
                    "mean-expression component that duplicate detection normally exploits."
                ),
                "series_order_artifact": {
                    "note": (
                        "The best-match index is near-monotone in sample order for the flagged 26 "
                        "(Spearman rho 0.9802, permutation p < 2.2e-16), which initially looks like "
                        "recovered pairing. It is NOT treated as evidence: the same monotone artifact "
                        "is present among the 84 non-flagged samples (rho 0.5940, permutation "
                        "p < 2.2e-16), and 70 percent of non-flagged best matches also land inside "
                        "the canonical removal block versus a 31.2 percent chance rate. The effect is "
                        "shared series-order structure, not sample identity."
                    ),
                    "blacklisted_26_argmax_monotonicity_rho": 0.9802,
                    "retained_84_argmax_monotonicity_rho": 0.5940,
                    "blacklisted_best_matches_inside_removal_block": "25/26",
                    "retained_best_matches_inside_removal_block": "59/84",
                    "chance_rate": 0.3115384615384615,
                    "fisher_p": 0.006898,
                },
            },
            "consequence_for_populations": (
                "Because the duplication cannot be independently verified or localised, NEITHER "
                "published population is privileged. FIVE_COHORT_INTERNAL retains the 26 samples "
                "because no retained counterpart is demonstrably present inside the selected five "
                "cohorts; CURATED_OVARIAN_CANONICAL_COMPATIBLE removes them to interoperate with "
                "broader pooled analyses. The canonical removal is adopted on the package authors' "
                "authority, not on independently reproduced evidence, and this must be stated "
                "wherever either population is used."
            ),
        },
    }
    print(f"[1] canonical config parsed: sha256 {rec['source']['sha256'][:16]}, "
          f"{rec['removal_list']['total_sample_ids']} ids across {len(by_study)} studies, "
          f"{n_selected} intersecting our cohorts")
    return rec


# ----------------------------------------------------------------------------
# 2. load frozen v1.0 tables
# ----------------------------------------------------------------------------
def load_v1() -> tuple[dict, dict, dict, int]:
    man = pq.read_table(DATA / "cohort_sample_manifest.parquet").to_pydict()
    phe = pq.read_table(DATA / "track_b_phenotypes.parquet").to_pydict()
    exp = pq.read_table(DATA / "track_b_14gene_expression.parquet").to_pydict()
    n = len(man["public_sample_id"])
    assert len(phe["public_sample_id"]) == n and len(exp["public_sample_id"]) == n
    assert man["public_sample_id"] == phe["public_sample_id"] == exp["public_sample_id"]
    print(f"[2] loaded frozen v1.0: {n} rows, aligned across all three tables")
    return man, phe, exp, n


def as_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------
# 3. endpoint variants and flags
# ----------------------------------------------------------------------------
def endpoint_at(cut: float, rec: str, days: float | None) -> tuple[str, str]:
    if days is None or rec in (None, ""):
        return "INDETERMINATE", "INDETERMINATE"
    if rec == "recurrence":
        if days <= cut:
            return "RESISTANT", "PRIMARY_RESISTANT"
        return "SENSITIVE", "PLATINUM_SENSITIVE"
    if rec == "norecurrence":
        if days >= cut:
            return "SENSITIVE", "PLATINUM_SENSITIVE"
        return "INDETERMINATE", "CENSORED_BEFORE_ASSESSMENT"
    return "INDETERMINATE", "INDETERMINATE"


def cut_key(cut: float) -> str:
    return "d" + f"{cut:g}".replace(".", "_")


# ----------------------------------------------------------------------------
# main build
# ----------------------------------------------------------------------------
def main() -> None:
    V11.mkdir(parents=True, exist_ok=True)
    pre = verify_pre_correction()
    cfg = parse_canonical_config()
    man, phe, exp, n = load_v1()

    sid = man["public_sample_id"]
    coh = man["cohort_accession"]
    plat = man["geo_platform_id"]
    incl = man["included_in_analysis_set"]
    strict = man["in_strict_platinum_set"]
    cls0 = man["endpoint_resistance_class"]
    det0 = man["endpoint_detail"]
    reason0 = man["inclusion_exclusion_reason"]
    pltx_doc = man["platinum_documented"]
    hist = man["histological_type"]
    stage = man["summarystage"]

    rec = [(v or "") for v in phe["recurrence_status"]]
    days = [as_float(v) for v in phe["days_to_tumor_recurrence"]]
    dd = [as_float(v) for v in phe["days_to_death"]]
    vs = [(v or "") for v in phe["vital_status"]]
    batch = [(v or "") for v in phe["batch"]]

    # ---- blacklist membership -------------------------------------------------
    bl_by_cohort = cfg["removal_list_intersecting_selected_cohorts"]["by_cohort"]
    bl_ids = {s for v in bl_by_cohort.values() for s in v}
    bl_member = [sid[i] in bl_ids for i in range(n)]
    bl_src = [
        f"{CONFIG_REL}::duplicates" if bl_member[i] else "" for i in range(n)
    ]
    n_bl = sum(bl_member)
    assert n_bl == cfg["removal_list_intersecting_selected_cohorts"]["n"] == 26, n_bl

    # ---- two prespecified populations ----------------------------------------
    in_internal = [bool(incl[i]) for i in range(n)]
    in_canonical = [bool(incl[i]) and not bl_member[i] for i in range(n)]
    canon_reason = [
        "" if not incl[i] else
        ("REMOVED_CANONICAL_DUPLICATE_BLACKLIST" if bl_member[i] else "RETAINED")
        for i in range(n)
    ]

    # ---- endpoint variants ---------------------------------------------------
    var_cls: dict[str, list[str]] = {}
    var_det: dict[str, list[str]] = {}
    for cut in THRESHOLDS:
        k = cut_key(cut)
        cc, dl = [], []
        for i in range(n):
            c, d = endpoint_at(cut, rec[i], days[i])
            cc.append(c)
            dl.append(d)
        var_cls[k] = cc
        var_det[k] = dl
    # primary must reproduce the frozen v1.0 labels exactly
    pk = cut_key(PRIMARY_CUT)
    mism = [i for i in range(n) if var_cls[pk][i] != cls0[i] or var_det[pk][i] != det0[i]]
    assert not mism, f"primary endpoint drift at {len(mism)} rows"
    print(f"[3] endpoint variants built for {len(THRESHOLDS)} cuts; "
          f"primary {PRIMARY_CUT}d reproduces v1.0 labels exactly (0 mismatches)")

    # ---- flags ---------------------------------------------------------------
    f_r30 = [rec[i] == "recurrence" and days[i] is not None and days[i] <= REFRACTORY_CUT_DAYS
             for i in range(n)]
    # Boundary proximity has TWO distinct channels and they are never merged.
    #  (a) recurrence timed near the cut  -> RESISTANT/SENSITIVE fragility
    #  (b) censoring  timed near the cut  -> SENSITIVE/INDETERMINATE fragility
    # The directive names the recurrence channel, so flag_within_*_of_183 keeps that
    # meaning; the censoring channel is published separately rather than hidden.
    f_b30 = [rec[i] == "recurrence" and days[i] is not None
             and abs(days[i] - PRIMARY_CUT) <= 30.0 for i in range(n)]
    f_b60 = [rec[i] == "recurrence" and days[i] is not None
             and abs(days[i] - PRIMARY_CUT) <= 60.0 for i in range(n)]
    f_c30 = [rec[i] != "recurrence" and days[i] is not None
             and abs(days[i] - PRIMARY_CUT) <= 30.0 for i in range(n)]
    f_c60 = [rec[i] != "recurrence" and days[i] is not None
             and abs(days[i] - PRIMARY_CUT) <= 60.0 for i in range(n)]
    f_o30 = [f_b30[i] or f_c30[i] for i in range(n)]
    f_o60 = [f_b60[i] or f_c60[i] for i in range(n)]
    f_death = [rec[i] == "norecurrence" and vs[i] == "deceased"
               and dd[i] is not None and dd[i] < PRIMARY_CUT for i in range(n)]
    f_pltx = [pltx_doc[i] == "unrecorded" for i in range(n)]
    refract = list(f_r30)
    det_v11 = [
        "POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE" if refract[i] else det0[i]
        for i in range(n)
    ]

    # ---- GSE26193 precision --------------------------------------------------
    exact_repr = ["" if days[i] is None else g17(days[i]) for i in range(n)]
    # The recovered integer is always published when a value exists; the deviation is
    # published alongside it so the recovery is auditable instead of silently dropped.
    int_days: list[int | None] = []
    int_dev: list[float | None] = []
    for i in range(n):
        if days[i] is None:
            int_days.append(None)
            int_dev.append(None)
        else:
            r = round(days[i])
            int_days.append(int(r))
            int_dev.append(abs(days[i] - r))
    dev_max_by_cohort, nonint_by_cohort, nonint_exact_by_cohort = {}, {}, {}
    for a in ACCESSIONS:
        vals = [days[i] for i in range(n) if coh[i] == a and days[i] is not None]
        devs = [abs(v - round(v)) for v in vals]
        nonint_by_cohort[a] = sum(1 for d in devs if d > 1e-6)
        nonint_exact_by_cohort[a] = sum(1 for d in devs if d != 0.0)
        dev_max_by_cohort[a] = max(devs) if devs else 0.0
    INT_RECOVERY_TOL_DAYS = 1e-3
    n_dev_above_tol = sum(1 for d in int_dev if d is not None and d > INT_RECOVERY_TOL_DAYS)

    # ---- expression scale facts ---------------------------------------------
    scale_facts = {}
    for a in ACCESSIONS:
        idx = [i for i in range(n) if coh[i] == a]
        allv = [exp[g][i] for g in PANEL for i in idx if exp[g][i] is not None]
        mn, mx = min(allv), max(allv)
        scale_facts[a] = {
            "geo_platform_id": plat[idx[0]],
            "panel_min": mn,
            "panel_max": mx,
            "has_negative_values": mn < 0,
            "source_expression_scale": (
                "log_ratio_two_color" if mn < 0 else "log2_single_channel"
            ),
            "n_samples": len(idx),
            "n_batch_annotated": sum(1 for i in idx if batch[i] != ""),
        }

    # ---- canonical per-study rescaled view ----------------------------------
    resc: dict[str, list[float | None]] = {g: [None] * n for g in PANEL}
    zero_var = []
    for a in ACCESSIONS:
        idx = [i for i in range(n) if coh[i] == a]
        for g in PANEL:
            vals = [exp[g][i] for i in idx]
            mu = statistics.fmean(vals)
            sd = statistics.stdev(vals)  # n-1, matching R scale()
            if sd == 0.0:
                zero_var.append({"cohort": a, "gene": g})
                for i in idx:
                    resc[g][i] = None
            else:
                for i in idx:
                    resc[g][i] = (exp[g][i] - mu) / sd
    print(f"[4] canonical per-study rescaling applied; zero-variance gene/cohort pairs: {len(zero_var)}")

    # ---- feature mapping ----------------------------------------------------
    raw = pathlib.Path(os.environ.get("OUT_DIR", "/workspace/tb_out")) / "raw"
    fm_rows = []
    composites_by_cohort = {}
    for a in ACCESSIONS:
        fn = raw / f"{a}_feature_names.txt"
        names = [ln.strip() for ln in fn.read_text().splitlines()] if fn.exists() else []
        comps = sorted(
            nm for nm in names
            if "///" in nm and any(g in nm.split("///") for g in PANEL)
        )
        composites_by_cohort[a] = comps
        sf = scale_facts[a]["source_expression_scale"]
        for g in PANEL:
            fm_rows.append({
                "cohort_accession": a,
                "original_feature_identifier": g,
                "mapped_symbol": g,
                "mapping_status": "UNIQUE",
                "inclusion_status": "INCLUDED",
                "inclusion_exclusion_reason": "uniquely mapped HGNC symbol row exported verbatim",
                "source_expression_scale": sf,
                "canonical_per_study_rescaling_applied": False,
            })
        for nm in comps:
            for g in nm.split("///"):
                if g in PANEL:
                    fm_rows.append({
                        "cohort_accession": a,
                        "original_feature_identifier": nm,
                        "mapped_symbol": g,
                        "mapping_status": "COMPOSITE_MULTI_SYMBOL",
                        "inclusion_status": "EXCLUDED",
                        "inclusion_exclusion_reason":
                            'canonical probes.not.mapped.uniquely="drop"; composite never enters the unique-symbol matrix',
                        "source_expression_scale": sf,
                        "canonical_per_study_rescaling_applied": False,
                    })
    print(f"[5] feature mapping rows: {len(fm_rows)}; composites carrying panel genes: "
          f"{ {k: v for k, v in composites_by_cohort.items() if v} }")

    # ------------------------------------------------------------------ tables
    def col(vals, typ):
        return pa.array(vals, type=typ)

    man_out = {k: man[k] for k in man}
    man_out.update({
        "canonical_blacklist_member": bl_member,
        "canonical_blacklist_source": bl_src,
        "canonical_blacklist_applied": [False] * n,
        "duplicate_audit_scope": [DUP_SCOPE] * n,
        f"in_population_{POP_INTERNAL.lower()}": in_internal,
        f"in_population_{POP_CANONICAL.lower()}": in_canonical,
        "canonical_population_reason": canon_reason,
        "endpoint_detail_v1_1": det_v11,
        "possible_refractory_or_persistent_disease": refract,
        "flag_recurrence_within_30d": f_r30,
        "flag_within_30d_of_183": f_b30,
        "flag_within_60d_of_183": f_b60,
        "flag_censoring_within_30d_of_183": f_c30,
        "flag_censoring_within_60d_of_183": f_c60,
        "flag_observation_within_30d_of_183": f_o30,
        "flag_observation_within_60d_of_183": f_o60,
        "flag_death_before_183_no_recurrence": f_death,
        "flag_platinum_unknown": f_pltx,
    })
    for cut in THRESHOLDS:
        k = cut_key(cut)
        man_out[f"endpoint_class_{k}"] = var_cls[k]
        man_out[f"endpoint_detail_{k}"] = var_det[k]

    schema_man = []
    for k, v in man_out.items():
        if isinstance(v[0], bool) or all(isinstance(x, bool) for x in v):
            schema_man.append(pa.field(k, pa.bool_()))
        else:
            schema_man.append(pa.field(k, pa.string()))
    # keep original dtypes for original columns
    orig_schema = pq.read_schema(DATA / "cohort_sample_manifest.parquet")
    fields = []
    for f in schema_man:
        if f.name in orig_schema.names:
            fields.append(orig_schema.field(f.name))
        else:
            fields.append(f)
    man_tbl = pa.table({f.name: pa.array(man_out[f.name], type=f.type) for f in fields})
    write_parquet(man_tbl, V11 / "cohort_sample_manifest_v1_1.parquet")

    phe_out = {k: phe[k] for k in phe}
    phe_out.update({
        "days_to_tumor_recurrence_exact_repr": exact_repr,
        "days_to_tumor_recurrence_integer_days": int_days,
        "days_to_tumor_recurrence_integer_deviation_days": int_dev,
        "canonical_blacklist_member": bl_member,
        f"in_population_{POP_INTERNAL.lower()}": in_internal,
        f"in_population_{POP_CANONICAL.lower()}": in_canonical,
        "endpoint_detail_v1_1": det_v11,
        "possible_refractory_or_persistent_disease": refract,
        "flag_recurrence_within_30d": f_r30,
        "flag_within_30d_of_183": f_b30,
        "flag_within_60d_of_183": f_b60,
        "flag_censoring_within_30d_of_183": f_c30,
        "flag_censoring_within_60d_of_183": f_c60,
        "flag_observation_within_30d_of_183": f_o30,
        "flag_observation_within_60d_of_183": f_o60,
        "flag_death_before_183_no_recurrence": f_death,
        "flag_platinum_unknown": f_pltx,
    })
    for cut in THRESHOLDS:
        k = cut_key(cut)
        phe_out[f"endpoint_class_{k}"] = var_cls[k]
        phe_out[f"endpoint_detail_{k}"] = var_det[k]
    orig_pschema = pq.read_schema(DATA / "track_b_phenotypes.parquet")
    pfields = []
    for k in phe_out:
        if k in orig_pschema.names:
            pfields.append(orig_pschema.field(k))
        elif k == "days_to_tumor_recurrence_integer_days":
            pfields.append(pa.field(k, pa.int64()))
        elif k == "days_to_tumor_recurrence_integer_deviation_days":
            pfields.append(pa.field(k, pa.float64()))
        elif isinstance(phe_out[k][0], bool) or all(isinstance(x, bool) for x in phe_out[k]):
            pfields.append(pa.field(k, pa.bool_()))
        else:
            pfields.append(pa.field(k, pa.string()))
    phe_tbl = pa.table({f.name: pa.array(phe_out[f.name], type=f.type) for f in pfields})
    write_parquet(phe_tbl, V11 / "track_b_phenotypes_v1_1.parquet")

    resc_tbl = pa.table(
        {"public_sample_id": pa.array(sid, pa.string()),
         "cohort_accession": pa.array(coh, pa.string()),
         **{g: pa.array(resc[g], pa.float64()) for g in PANEL}}
    )
    write_parquet(resc_tbl, V11 / "track_b_14gene_expression_canonical_rescaled.parquet")

    fm_tbl = pa.table({
        k: pa.array([r[k] for r in fm_rows],
                    pa.bool_() if k == "canonical_per_study_rescaling_applied" else pa.string())
        for k in fm_rows[0]
    })
    write_parquet(fm_tbl, V11 / "feature_mapping.parquet")

    # ------------------------------------------------------- population report
    def pop_stats(mask: list[bool], cls: list[str]) -> dict:
        idx = [i for i in range(n) if mask[i]]
        ev = sum(1 for i in idx if cls[i] == "RESISTANT")
        byc = {}
        for a in ACCESSIONS:
            ii = [i for i in idx if coh[i] == a]
            e = sum(1 for i in ii if cls[i] == "RESISTANT")
            byc[a] = {"n": len(ii), "events": e,
                      "prevalence": (e / len(ii)) if ii else None}
        return {"n": len(idx), "events": ev,
                "prevalence": (ev / len(idx)) if idx else None,
                "cohort_distribution": byc}

    removed_ids = sorted(sid[i] for i in range(n) if in_internal[i] and not in_canonical[i])
    populations = {
        "status": "TWO_PRESPECIFIED_POPULATIONS_PUBLISHED_NEITHER_PRIVILEGED",
        "primary_endpoint_cut_days": PRIMARY_CUT,
        POP_INTERNAL: {
            "definition": (
                "v1.0 permissive analysis set. Canonical duplicate blacklist members are FLAGGED "
                "but NOT removed, because no retained counterpart exists inside the five selected "
                "cohorts, so removing them would discard real samples without preventing any "
                "double-counting within this set."
            ),
            "canonical_blacklist_applied": False,
            "filter_chain": [
                "sample_type == 'tumor'",
                "neo != 'y'",
                "endpoint class != INDETERMINATE at the 183-day cut",
            ],
            **pop_stats(in_internal, cls0),
            "removed_sample_ids": [],
            "removal_reason": None,
        },
        POP_CANONICAL: {
            "definition": (
                "Same analysis set with the package's canonical duplicate blacklist applied, for "
                "compatibility with broader curatedOvarianData pooled analyses that include the "
                "studies holding the retained counterparts."
            ),
            "canonical_blacklist_applied": True,
            "filter_chain": [
                "sample_type == 'tumor'",
                "neo != 'y'",
                "endpoint class != INDETERMINATE at the 183-day cut",
                f"NOT in {CONFIG_REL}::remove.samples",
            ],
            **pop_stats(in_canonical, cls0),
            "removed_sample_ids": removed_ids,
            "removal_reason": "REMOVED_CANONICAL_DUPLICATE_BLACKLIST",
        },
        "delta": {
            "n": pop_stats(in_internal, cls0)["n"] - pop_stats(in_canonical, cls0)["n"],
            "events": pop_stats(in_internal, cls0)["events"] - pop_stats(in_canonical, cls0)["events"],
            "all_removed_from_cohort": "GSE17260",
        },
        "prior_claim_corrected": (
            "v1.0 stated a zero-duplicate result without qualification. Correct statement: zero "
            "duplicate fingerprints and zero r>0.99 pairs WITHIN the selected five cohorts; the "
            "package-wide canonical blacklist flags 26 further samples that a within-five audit "
            "structurally cannot detect."
        ),
    }
    write_json(populations, V11 / "population_definitions.json")
    pi, pc = populations[POP_INTERNAL], populations[POP_CANONICAL]
    print(f"[6] populations: {POP_INTERNAL} {pi['n']}/{pi['events']} | "
          f"{POP_CANONICAL} {pc['n']}/{pc['events']}")

    # ------------------------------------------------------ denominator report
    hist_ok = [hist[i] == "ser" for i in range(n)]
    late_ok = [stage[i] == "late" for i in range(n)]
    tumor_ok = [phe["sample_type"][i] == "tumor" for i in range(n)]
    neo_ok = [(phe["neo"][i] or "") != "y" for i in range(n)]

    variants = {
        "all_package_rows": lambda i: True,
        "analysis_set_permissive": lambda i: in_internal[i],
        "strict_platinum_set": lambda i: bool(strict[i]),
        "endpoint_definite_class": lambda i: cls0[i] in ("RESISTANT", "SENSITIVE"),
        "tumor_only": lambda i: tumor_ok[i],
        "tumor_and_not_neoadjuvant": lambda i: tumor_ok[i] and neo_ok[i],
        "analysis_set_serous_only": lambda i: in_internal[i] and hist_ok[i],
        "analysis_set_late_stage_only": lambda i: in_internal[i] and late_ok[i],
        "analysis_set_serous_late_stage": lambda i: in_internal[i] and hist_ok[i] and late_ok[i],
    }
    rows = {}
    for name, fn in variants.items():
        for applied in (False, True):
            key = name if not applied else f"{name}__canonical_blacklist_applied"
            mask = [fn(i) and (not applied or not bl_member[i]) for i in range(n)]
            st = pop_stats(mask, cls0)
            rem = sorted(sid[i] for i in range(n) if fn(i) and applied and bl_member[i])
            st["removed_sample_ids"] = rem
            st["removal_reason"] = "REMOVED_CANONICAL_DUPLICATE_BLACKLIST" if applied else None
            st["canonical_blacklist_applied"] = applied
            rows[key] = st

    hit52 = sorted(k for k, v in rows.items() if v["events"] == 52)
    hit518 = sorted(k for k, v in rows.items() if v["n"] == 518)
    hitboth = sorted(k for k, v in rows.items() if v["n"] == 518 and v["events"] == 52)
    denom = {
        "status": DENOM_STATUS,
        "documented_target": {
            "source_manifest": "api/services/resistance_prophet/research/manifests/track_b_cohorts.json",
            "n_cohorts": 5, "n_total": 518, "n_events": 52,
            "n_total_provenance": "INFERRED upstream from model_53_v2_comparator.json; not present in the v3 receipt",
        },
        "conclusion": (
            "No prespecified variant reproduces the documented 518-sample denominator, with or "
            "without the canonical blacklist applied. The documented pooled set is NOT reconciled."
        ),
        "event_count_coincidence": {
            "n_variants_evaluated": len(rows),
            "variants_matching_n_events_52": hit52,
            "n_variants_matching_52": len(hit52),
            "variants_matching_n_total_518": hit518,
            "variants_matching_both": hitboth,
            "interpretation": (
                f"{len(hit52)} of {len(rows)} prespecified variants land on 52 events. Matching an "
                "event count is therefore COINCIDENTAL and carries no evidentiary weight about "
                "sample-set identity. Superseded v1.0 language framed one such match as a close "
                "approximation of 518/52; that framing is withdrawn."
            ),
        },
        "withdrawn_statement": (
            "WITHDRAWN: any language implying that 574/52 meaningfully approximates 518/52. The "
            "denominator differs by 56 samples and the event agreement is one of several "
            "coincidental matches."
        ),
        "filter_optimisation_prohibited": (
            "Filters MUST NOT be tuned to hit 518. Reconciliation requires recovery of an exact "
            "518-sample ID list or the exact generating filter expression from the original run."
        ),
        "variants": rows,
    }
    write_json(denom, V11 / "denominator_variants.json")
    print(f"[7] denominator variants: {len(rows)} evaluated, {len(hit52)} hit 52 events, "
          f"{len(hit518)} hit 518 samples, {len(hitboth)} hit both -> {DENOM_STATUS}")

    # --------------------------------------------------------- endpoint report
    def counts_for(cls: list[str], mask: list[bool] | None = None) -> dict:
        idx = range(n) if mask is None else [i for i in range(n) if mask[i]]
        out = {"RESISTANT": 0, "SENSITIVE": 0, "INDETERMINATE": 0}
        for i in idx:
            out[cls[i]] += 1
        return out

    def transition(a: list[str], b: list[str], mask: list[bool] | None = None) -> dict:
        idx = range(n) if mask is None else [i for i in range(n) if mask[i]]
        out = {}
        for i in idx:
            out[f"{a[i]}->{b[i]}"] = out.get(f"{a[i]}->{b[i]}", 0) + 1
        return {k: out[k] for k in sorted(out)}

    ep = {
        "endpoint_rule_id": "track_b_public_recurrence_window.v1_1",
        "primary_cut_days": PRIMARY_CUT,
        "primary_is_unchanged_from_v1_0": True,
        "inputs": ["recurrence_status", "days_to_tumor_recurrence"],
        "forbidden_inputs": ["any model score", "any signature exposure", "any prophet output"],
        "reference_timepoint": "days since diagnosis/surgery (NOT since last platinum dose)",
        "not_equivalent_to_platinum_free_interval": (
            "This endpoint is NOT a platinum-free interval and MUST NOT be labelled or compared as "
            "PFI-6. Recurrence time is measured from diagnosis/surgery, so a 183-day window is "
            "STRICTER than a true PFI-6 and enriches for refractory or early-recurrent disease."
        ),
        "thresholds_days": THRESHOLDS,
        "counts_all_rows": {cut_key(c): counts_for(var_cls[cut_key(c)]) for c in THRESHOLDS},
        "counts_five_cohort_internal": {
            cut_key(c): counts_for(var_cls[cut_key(c)], in_internal) for c in THRESHOLDS
        },
        "counts_by_cohort_all_rows": {
            a: {cut_key(c): counts_for(var_cls[cut_key(c)], [coh[i] == a for i in range(n)])
                for c in THRESHOLDS}
            for a in ACCESSIONS
        },
        "transition_matrices_from_primary": {
            "scope_all_rows": {
                f"{cut_key(PRIMARY_CUT)}_to_{cut_key(c)}":
                    transition(var_cls[cut_key(PRIMARY_CUT)], var_cls[cut_key(c)])
                for c in THRESHOLDS if c != PRIMARY_CUT
            },
            "scope_five_cohort_internal": {
                f"{cut_key(PRIMARY_CUT)}_to_{cut_key(c)}":
                    transition(var_cls[cut_key(PRIMARY_CUT)], var_cls[cut_key(c)], in_internal)
                for c in THRESHOLDS if c != PRIMARY_CUT
            },
            "scope_by_cohort_all_rows": {
                a: {f"{cut_key(PRIMARY_CUT)}_to_{cut_key(c)}":
                    transition(var_cls[cut_key(PRIMARY_CUT)], var_cls[cut_key(c)],
                               [coh[i] == a for i in range(n)])
                    for c in THRESHOLDS if c != PRIMARY_CUT}
                for a in ACCESSIONS
            },
        },
        "pinned_sensitivity": {
            "basis": "all 764 package rows, before inclusion gates",
            "resistant_at_152_5d": counts_for(var_cls[cut_key(152.5)])["RESISTANT"],
            "resistant_at_183_0d": counts_for(var_cls[cut_key(183.0)])["RESISTANT"],
            "resistant_at_213_5d": counts_for(var_cls[cut_key(213.5)])["RESISTANT"],
            "delta_minus_one_month": (counts_for(var_cls[cut_key(152.5)])["RESISTANT"]
                                      - counts_for(var_cls[cut_key(183.0)])["RESISTANT"]),
            "delta_plus_one_month": (counts_for(var_cls[cut_key(213.5)])["RESISTANT"]
                                     - counts_for(var_cls[cut_key(183.0)])["RESISTANT"]),
            "statement": (
                "A one-month shift of the cut changes the resistant-event count by approximately "
                "-19 or +16 against a pooled analysis-set total of 63 events. The endpoint is "
                "therefore MATERIALLY threshold-sensitive and every downstream result must be "
                "reported across these variants."
            ),
        },
        "flags": {
            "flag_recurrence_within_30d": {
                "n": sum(f_r30), "by_cohort": {a: sum(1 for i in range(n) if coh[i] == a and f_r30[i]) for a in ACCESSIONS},
                "meaning": "recurrence recorded at or before 30 days; implausible as post-platinum relapse",
            },
            "possible_refractory_or_persistent_disease": {
                "n": sum(refract),
                "detail_value": "POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE",
                "kept_separate_from": "PRIMARY_RESISTANT",
                "note": "surfaced in endpoint_detail_v1_1; endpoint_resistance_class is unchanged so v1.0 denominators still reproduce",
            },
            "flag_within_30d_of_183": {
                "n": sum(f_b30),
                "rule": "recurrence_status == 'recurrence' and |days_to_tumor_recurrence - 183| <= 30",
                "fragility_channel": "RESISTANT <-> SENSITIVE",
            },
            "flag_within_60d_of_183": {
                "n": sum(f_b60),
                "rule": "recurrence_status == 'recurrence' and |days_to_tumor_recurrence - 183| <= 60",
                "fragility_channel": "RESISTANT <-> SENSITIVE",
            },
            "flag_censoring_within_30d_of_183": {
                "n": sum(f_c30),
                "rule": "recurrence_status != 'recurrence' and |days_to_tumor_recurrence - 183| <= 30",
                "fragility_channel": "SENSITIVE <-> INDETERMINATE",
                "sample_ids": sorted(sid[i] for i in range(n) if f_c30[i]),
                "note": (
                    "Published separately because a censoring time near the cut is a different "
                    "failure mode from a recurrence near the cut and must not be pooled with it."
                ),
            },
            "flag_censoring_within_60d_of_183": {
                "n": sum(f_c60),
                "rule": "recurrence_status != 'recurrence' and |days_to_tumor_recurrence - 183| <= 60",
                "fragility_channel": "SENSITIVE <-> INDETERMINATE",
            },
            "flag_observation_within_30d_of_183": {
                "n": sum(f_o30),
                "rule": "|days_to_tumor_recurrence - 183| <= 30 regardless of recurrence_status",
                "note": "union of the recurrence and censoring channels; reported so the total is not ambiguous",
            },
            "flag_observation_within_60d_of_183": {
                "n": sum(f_o60),
                "rule": "|days_to_tumor_recurrence - 183| <= 60 regardless of recurrence_status",
            },
            "flag_death_before_183_no_recurrence": {
                "n": sum(f_death),
                "sample_ids": sorted(sid[i] for i in range(n) if f_death[i]),
                "handling": "already INDETERMINATE and excluded; competing risk is declared, not imputed",
            },
            "flag_platinum_unknown": {
                "n": sum(f_pltx),
                "by_cohort": {a: sum(1 for i in range(n) if coh[i] == a and f_pltx[i]) for a in ACCESSIONS},
            },
        },
        "structurally_unpopulatable": {
            "PRIMARY_REFRACTORY": "primary_therapy_outcome_success is empty in all five cohorts; never inferred",
        },
    }
    write_json(ep, V11 / "endpoint_variants.json")
    print(f"[8] endpoint sensitivity pinned: {ep['pinned_sensitivity']['delta_minus_one_month']} / "
          f"+{ep['pinned_sensitivity']['delta_plus_one_month']} events per one-month shift; "
          f"{sum(refract)} refractory-flagged")

    # ------------------------------------------------- confounding declaration
    tab = []
    for a in ACCESSIONS:
        ii = [i for i in range(n) if coh[i] == a and in_internal[i]]
        e = sum(1 for i in ii if cls0[i] == "RESISTANT")
        tab.append((a, e, len(ii) - e, len(ii)))
    grand = sum(r[3] for r in tab)
    ev_tot = sum(r[1] for r in tab)
    chi2 = 0.0
    for _a, e, ne, tot in tab:
        for obs, marg in ((e, ev_tot), (ne, grand - ev_tot)):
            expc = tot * marg / grand
            chi2 += (obs - expc) ** 2 / expc
    dof = (len(tab) - 1) * 1
    try:
        from scipy.stats import chi2 as chi2dist
        pval = float(chi2dist.sf(chi2, dof))
    except Exception:
        pval = None
    prevs = {a: (e / tot) for a, e, _ne, tot in tab}
    conf = {
        "status": CV_PROHIBITION,
        "population_used": POP_INTERNAL,
        "cohort_prevalence": prevs,
        "prevalence_ratio_max_over_min": max(prevs.values()) / min(prevs.values()),
        "highest_prevalence_cohort": max(prevs, key=prevs.get),
        "lowest_prevalence_cohort": min(prevs, key=prevs.get),
        "heterogeneity_test": {
            "test": "Pearson chi-square on the 5x2 cohort-by-outcome table",
            "chi2": chi2, "dof": dof, "p_value": pval,
            "significant_at_0_05": (pval is not None and pval < 0.05),
        },
        "per_cohort": {
            a: {
                "n": scale_facts[a]["n_samples"],
                "geo_platform_id": scale_facts[a]["geo_platform_id"],
                "source_expression_scale": scale_facts[a]["source_expression_scale"],
                "panel_min": scale_facts[a]["panel_min"],
                "panel_max": scale_facts[a]["panel_max"],
                "has_negative_values": scale_facts[a]["has_negative_values"],
                "n_batch_annotated": scale_facts[a]["n_batch_annotated"],
                "batch_annotation_complete": scale_facts[a]["n_batch_annotated"] == scale_facts[a]["n_samples"],
                "analysis_set_n": dict((x[0], x[3]) for x in tab)[a],
                "analysis_set_events": dict((x[0], x[1]) for x in tab)[a],
                "analysis_set_prevalence": prevs[a],
            }
            for a in ACCESSIONS
        },
        "batch_annotation_total": sum(scale_facts[a]["n_batch_annotated"] for a in ACCESSIONS),
        "prohibited_validation_strategies": [
            "random_pooled_cv", "stratified_random_pooled_cv", "any_fold_assignment_ignoring_cohort",
        ],
        "mandatory_validation_strategy": "leave_one_cohort_out",
        "mandatory_baselines_in_every_comparison": [
            "cohort_identity_only", "platform_identity_only", "prevalence_only",
        ],
        "normalization_requirement": (
            "Cross-platform raw values are NOT model-ready. Any normalization must be fitted inside "
            "the training folds only (fold-contained), never across the pooled set."
        ),
        "rationale": (
            "Analysis-set prevalence spans a "
            f"{max(prevs.values()) / min(prevs.values()):.2f}x range across cohorts and the 5x2 "
            "cohort-by-outcome table is significantly heterogeneous. Cohort membership is therefore "
            "informative about the label, and cohort is perfectly confounded with platform and "
            "expression scale, so random pooled folds leak cohort identity as a predictor."
        ),
    }
    write_json(conf, V11 / "cohort_platform_confounding.json")
    print(f"[9] confounding: chi2={chi2:.4f} dof={dof} p={pval:.6f} "
          f"ratio={conf['prevalence_ratio_max_over_min']:.2f}x -> {CV_PROHIBITION}")

    # ------------------------------------------------- upstream processing doc
    up = {
        "package": "curatedOvarianData 1.44.0 (Bioconductor 3.20)",
        "probe_to_symbol_mapping": {
            "performed_by": "curatedOvarianData upstream pipeline, via the Biomart database",
            "performed_by_this_pipeline": False,
            "multi_symbol_convention": 'probesets mapping to several HGNC symbols are named "A///B"',
            "canonical_handling": 'probes.not.mapped.uniquely="drop" -- composites are dropped',
            "our_handling": "only uniquely mapped symbol rows were exported, which is equivalent to the canonical drop",
            "composites_carrying_panel_genes": {k: v for k, v in composites_by_cohort.items()},
            "consequence": (
                "Signal from pseudogene-cross-mapping probes such as PTEN///PTENP1 is EXCLUDED from "
                "the exported matrix. This was not documented in v1.0."
            ),
        },
        "per_study_rescaling": {
            "canonical_setting": "rescale = TRUE",
            "exact_r_expression": "exprs(eset) <- t(scale(t(exprs(eset))))",
            "semantics": "per-gene z-score within each study; R scale() centres on the mean and divides by the n-1 standard deviation",
            "ordering_in_canonical_pipeline": "applied BEFORE any sample removal, so z-scores use all samples shipped for that study",
            "reproduced_here": True,
            "reproduced_in_file": "track_b_14gene_expression_canonical_rescaled.parquet",
            "row_independence_note": (
                "z-scoring is row-independent, so computing it on the 14-gene subset over all "
                "samples of a cohort is identical to computing it on the full matrix and subsetting."
            ),
            "zero_variance_gene_cohort_pairs": zero_var,
            "raw_file_untouched": "track_b_14gene_expression.parquet (v1.0, byte-identical)",
            "warning": (
                "Raw cross-platform values are NOT model-ready and must never be described as such. "
                "The rescaled view is provided for canonical comparability; it is NOT a substitute "
                "for fold-contained normalization inside a model fit."
            ),
        },
        "expression_scale_by_cohort": scale_facts,
        "recurrence_day_precision": {
            "finding": (
                "GSE26193 recurrence-day values are non-integer, indicating a lossy upstream unit "
                "conversion. The other four cohorts are integer-valued."
            ),
            "non_integer_counts_by_cohort_tolerance_1e_6": nonint_by_cohort,
            "non_integer_counts_by_cohort_exact": nonint_exact_by_cohort,
            "non_integer_count_is_tolerance_dependent": (
                "The GSE26193 count depends on the tolerance used and both are reported: "
                f"{nonint_exact_by_cohort['GSE26193']} of 107 differ from their nearest integer at all, "
                f"and {nonint_by_cohort['GSE26193']} of 107 differ by more than 1e-6 days. No GSE26193 "
                "value is exactly integral. Any single headline count without a stated tolerance is "
                "ambiguous and must not be quoted alone."
            ),
            "max_deviation_from_integer_days_by_cohort": dev_max_by_cohort,
            "source_units_conclusion": (
                "Every GSE26193 value lies within "
                f"{max(dev_max_by_cohort.values()):.6g} days of an integer, so the underlying source "
                "values are integer DAYS that passed through a lossy conversion. The intermediate "
                "unit is not stated by the package and is NOT asserted here."
            ),
            "integer_recovery": {
                "rule": "round-half-to-even of the stored double, applied to every non-null value",
                "deviation_column": "days_to_tumor_recurrence_integer_deviation_days",
                "documented_tolerance_days": INT_RECOVERY_TOL_DAYS,
                "n_values_with_deviation_above_tolerance": n_dev_above_tol,
                "max_deviation_days": max(d for d in int_dev if d is not None),
                "note": (
                    "Recovery is never suppressed. Values whose deviation exceeds the documented "
                    "tolerance are still published with their deviation so the conversion error is "
                    "visible rather than represented as a missing value."
                ),
            },
            "retention_policy": (
                "The exact stored double is preserved unchanged, its %.17g representation is exported "
                "as days_to_tumor_recurrence_exact_repr, and the recovered integer is exported "
                "separately as days_to_tumor_recurrence_integer_days together with "
                "days_to_tumor_recurrence_integer_deviation_days. Nothing is rounded in place."
            ),
            "impact_on_endpoint": (
                "Sub-day noise cannot move a sample across the 183-day cut; no GSE26193 label depends on it."
            ),
        },
    }
    write_json(up, V11 / "upstream_processing.json")
    print("[10] upstream processing documented")

    # -------------------------------------------------------- duplicate audit
    dup0 = json.loads((DATA / "duplicate_audit.json").read_text())
    dup = {
        "scope": DUP_SCOPE,
        "scope_statement": (
            "Zero duplicate fingerprints within the selected five cohorts; the package-wide "
            "canonical blacklist is flagged separately and is NOT covered by this audit."
        ),
        "scope_is_package_wide": False,
        "method_within_scope": {
            "fingerprint": "sha256 over each sample's %.17g vector across the 14704 common HGNC symbols",
            "near_duplicate": "Pearson r > 0.99 on mean-centred unit-norm common-gene vectors",
            "comparisons_made": "within and across the five selected cohorts only",
        },
        "v1_0_results_within_scope": dup0,
        "package_wide_blacklist": {
            "source": CONFIG_REL,
            "sha256": cfg["source"]["sha256"],
            "n_ids_total": cfg["removal_list"]["total_sample_ids"],
            "n_ids_intersecting_selected_cohorts": n_bl,
            "ids_intersecting_selected_cohorts": {a: bl_by_cohort[a] for a in ACCESSIONS},
            "why_undetectable_within_scope": cfg["why_our_v1_0_duplicate_audit_could_not_find_these"],
            "counterpart_study_identifiable": False,
        },
        "superseded_claim": "duplicate audit: zero duplicates",
        "replacement_claim": (
            "zero duplicate fingerprints within the selected five cohorts; package-wide canonical "
            "blacklist separately flagged (26 samples, all GSE17260)"
        ),
    }
    write_json(dup, V11 / "duplicate_audit_v1_1.json")

    # ------------------------------------------------------- correction notice
    corrections = [
        {
            "id": "C1",
            "topic": "duplicate audit scope",
            "superseded_statement": "Duplicate audit: zero duplicates.",
            "replacement_statement": (
                "Zero duplicate fingerprints within the selected five cohorts; package-wide "
                "canonical blacklist separately flagged (26 GSE17260 samples)."
            ),
            "superseded_in": ["data/track_b_public_v1/README.md", "data/track_b_public_v1/duplicate_audit.json"],
            "replaced_in": ["data/track_b_public_v1_1/duplicate_audit_v1_1.json",
                            "data/track_b_public_v1_1/canonical_patient_selection.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C2",
            "topic": "dataset readiness",
            "superseded_statement": "Track B analysis inputs.",
            "replacement_statement": (
                "Provenance-complete candidate inputs. Modeling requires an explicit endpoint "
                "choice, an explicit canonical-population choice, and fold-contained normalization."
            ),
            "superseded_in": ["commit b81b5e52 subject line", "data/track_b_public_v1/README.md"],
            "replaced_in": ["data/track_b_public_v1_1/README.md",
                            "data/track_b_public_v1_1/population_definitions.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C3",
            "topic": "validation scope",
            "superseded_statement": "68 checks, 0 failures.",
            "replacement_statement": (
                "67 checks passed, establishing expression/phenotype alignment, required-gene "
                "presence, endpoint-unit and vocabulary conformance, endpoint independence from "
                "model scores, internal denominator arithmetic, checksum integrity, byte-identical "
                "regeneration, and absence of restricted identifiers or credentials. They did NOT "
                "establish package-wide duplicate freedom, endpoint threshold robustness, "
                "cross-cohort comparability, platinum-free-interval equivalence, or model readiness."
            ),
            "superseded_in": ["data/track_b_public_v1/README.md", "commit 88a01955 subject line"],
            "replaced_in": ["data/track_b_public_v1_1/README.md",
                            "data/track_b_public_v1_1/validation_scope.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C4",
            "topic": "documented v3 pooled set",
            "superseded_statement": (
                "Closest candidate analysis_set_serous_late_stage reproduces the event count "
                "(574/52 versus the documented 518/52)."
            ),
            "replacement_statement": (
                f"{len(hit52)} of {len(rows)} prespecified variants land on 52 events, so the event "
                "agreement is coincidental and carries no evidentiary weight. No variant reaches "
                f"518 samples. Status remains {DENOM_STATUS}."
            ),
            "superseded_in": ["data/track_b_public_v1/denominator_by_cohort.json",
                              "data/track_b_public_v1/README.md section 4.2"],
            "replaced_in": ["data/track_b_public_v1_1/denominator_variants.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C5",
            "topic": "endpoint threshold robustness",
            "superseded_statement": (
                "The 183-day window is documented with a reference-timepoint caveat only."
            ),
            "replacement_statement": (
                "The window is materially threshold-sensitive: a one-month shift changes resistant "
                "events by about -19 or +16. Five prespecified cuts, boundary flags, refractory "
                "flags and full transition matrices are now published."
            ),
            "superseded_in": ["data/track_b_public_v1/schema.json"],
            "replaced_in": ["data/track_b_public_v1_1/endpoint_variants.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C6",
            "topic": "cohort and platform confounding",
            "superseded_statement": (
                "Cohorts differ in platform and expression scale; no cross-cohort normalization was applied."
            ),
            "replacement_statement": (
                "Analysis-set prevalence differs significantly across cohorts "
                f"(chi2={chi2:.4f}, dof={dof}, p={pval:.6f}, "
                f"{conf['prevalence_ratio_max_over_min']:.2f}x range), so cohort is informative "
                f"about the label. {CV_PROHIBITION}: leave-one-cohort-out validation is mandatory "
                "and cohort-only and platform-only baselines are required in every comparison."
            ),
            "superseded_in": ["data/track_b_public_v1/README.md"],
            "replaced_in": ["data/track_b_public_v1_1/cohort_platform_confounding.json"],
            "severity": "MATERIAL",
        },
        {
            "id": "C7",
            "topic": "upstream probe handling",
            "superseded_statement": "No silent probe collapsing was performed.",
            "replacement_statement": (
                "No probe collapsing was performed BY THIS PIPELINE. curatedOvarianData already "
                "mapped probesets to HGNC symbols via Biomart upstream and encodes multi-mapping "
                "probes as composites such as PTEN///PTENP1, which are excluded from the exported "
                "unique-symbol matrix."
            ),
            "superseded_in": ["data/track_b_public_v1/README.md"],
            "replaced_in": ["data/track_b_public_v1_1/upstream_processing.json",
                            "data/track_b_public_v1_1/feature_mapping.parquet"],
            "severity": "CLARIFYING",
        },
        {
            "id": "C8",
            "topic": "GSE26193 day precision",
            "superseded_statement": "Recurrence days are reported as exported.",
            "replacement_statement": (
                "GSE26193 values are non-integer from a lossy upstream unit conversion "
                f"({nonint_exact_by_cohort['GSE26193']} of 107 values differ from their nearest "
                f"integer at all and {nonint_by_cohort['GSE26193']} of 107 differ by more than "
                f"1e-6 days; max deviation {dev_max_by_cohort['GSE26193']:.6g} days). The count is "
                "tolerance dependent and both figures are published. Exact values are retained, "
                "the recovered integer days and their deviation are exported separately, and "
                "nothing is rounded in place."
            ),
            "superseded_in": ["data/track_b_public_v1/schema.json"],
            "replaced_in": ["data/track_b_public_v1_1/upstream_processing.json"],
            "severity": "CLARIFYING",
        },
    ]
    corrections.append({
        "id": "C9",
        "topic": "v1.0 validator check count",
        "superseded_statement": (
            "Standalone validator scripts/track_b_data/05_validate.py: 68 checks pass."
        ),
        "replacement_statement": (
            "The standalone v1.0 validator emits 67 checks, not 68. The committed figure is an "
            "off-by-one produced by counting lines matching PASS loosely, which also matched the "
            "terminal 'ALL CHECKS PASSED' summary line. Counting only '[PASS]' result lines gives "
            "67 passing checks and 0 failures against the unmodified committed data and the "
            "unmodified committed validator, whose own hash still matches MANIFEST.json. No check "
            "was removed, no check changed outcome, and no denominator, event count, hash or gate "
            "value is affected. 07_validate_corrections.py now re-runs the v1.0 validator and "
            "asserts the count is exactly 67 so the miscount cannot recur."
        ),
        "superseded_in": ["commit 88a019555300f9eaa1d2bd06f363c239da0c1a89 message body"],
        "replaced_in": ["data/track_b_public_v1_1/validation_scope.json",
                        "data/track_b_public_v1_1/README.md",
                        "data/track_b_public_v1/SUPERSEDED_BY_V1_1.md"],
        "severity": "MATERIAL",
    })

    notice = {
        "notice_id": "TRACK_B_CORRECTION_NOTICE_V1_1",
        "generated_from": "data/track_b_public_v1 at commit 88a019555300f9eaa1d2bd06f363c239da0c1a89",
        "pre_correction_parent_commit": "88a019555300f9eaa1d2bd06f363c239da0c1a89",
        "pre_correction_layer_policy": (
            "data/track_b_public_v1/ is FROZEN and byte-identical to the pre-correction parent so "
            "the superseded state stays auditable. No file in it was rewritten. Its MANIFEST.json "
            "is therefore also frozen and does not list the SUPERSEDED_BY_V1_1.md banner added "
            "alongside it; that banner's hash is recorded in this v1_1 layer instead."
        ),
        "pre_correction_file_hashes": pre,
        "n_corrections": len(corrections),
        "n_material": sum(1 for c in corrections if c["severity"] == "MATERIAL"),
        "corrections": corrections,
        "status_tokens_established": [DENOM_STATUS, CV_PROHIBITION],
        "status_tokens_unchanged": ["TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE"],
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
    }
    write_json(notice, V11 / "CORRECTION_NOTICE.json")
    print(f"[11] correction notice: {len(corrections)} entries "
          f"({notice['n_material']} material)")

    # -------------------------------------------------------- validation scope
    vscope = {
        "v1_0_validator": "scripts/track_b_data/05_validate.py",
        "v1_0_result": "67 checks, 0 failures",
        "v1_0_result_count_correction": (
            "The commit message for 88a019555300f9eaa1d2bd06f363c239da0c1a89 states 68 checks. "
            "That figure is an off-by-one: a loose PASS line count also matched the terminal "
            "'ALL CHECKS PASSED' summary line. The validator emits 67 '[PASS]' result lines and 0 "
            "failures. See correction C9."
        ),
        "v1_0_check_count_verified_by": (
            "07_validate_corrections.py re-runs 05_validate.py and asserts exit 0 with exactly "
            "67 '[PASS]' lines and 0 '[FAIL]' lines."
        ),
        "v1_0_established": [
            "expression and phenotype tables are row-aligned on an identical ordered sample index",
            "all 14 panel genes present in all five cohorts; frozen five non-null in all 764 rows",
            "endpoint vocabulary conforms and re-derives from recurrence_status plus days_to_tumor_recurrence with 0 mismatches",
            "endpoint is independent of any model score",
            "internal denominator arithmetic is self-consistent",
            "committed-file checksums match and MANIFEST sizes agree",
            "all 8 generated files regenerate byte-identically",
            "no restricted identifiers or credential patterns present",
        ],
        "v1_0_did_not_establish": [
            "package-wide duplicate freedom (audit scope was the five selected cohorts only)",
            "endpoint robustness to the choice of recurrence-window threshold",
            "cross-cohort or cross-platform comparability of expression values",
            "equivalence between this endpoint and a platinum-free interval",
            "readiness of raw values for pooled modeling",
            "reconciliation with the documented Track B v3 pooled set",
        ],
        "v1_1_validator": "scripts/track_b_data/07_validate_corrections.py",
        "scoped_statement": (
            "67 v1.0 checks establish internal consistency, provenance integrity and deterministic "
            "regeneration of the v1.0 layer. They do not establish package-wide duplicate freedom, "
            "endpoint robustness, cross-cohort comparability, or model readiness. The v1_1 layer "
            "adds explicit contracts for each of those gaps."
        ),
    }
    write_json(vscope, V11 / "validation_scope.json")
    write_json(cfg, V11 / "canonical_patient_selection.json")

    # ------------------------------------------------------------------ schema
    schema = {
        "dataset_id": "track_b_public_v1_1",
        "supersedes": "track_b_public_v1",
        "pre_correction_parent_commit": "88a019555300f9eaa1d2bd06f363c239da0c1a89",
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
        "raw_expression_file": {
            "path": "../track_b_public_v1/track_b_14gene_expression.parquet",
            "canonical_per_study_rescaling_applied": False,
            "model_ready": False,
            "note": "package values verbatim; cross-platform scales differ and two cohorts are log-ratio with negative values",
        },
        "rescaled_expression_file": {
            "path": "track_b_14gene_expression_canonical_rescaled.parquet",
            "canonical_per_study_rescaling_applied": True,
            "rule": "exprs(eset) <- t(scale(t(exprs(eset))))",
            "scope": "per gene within each cohort, over all samples shipped for that cohort",
            "model_ready": False,
            "note": "provided for canonical comparability only; not a substitute for fold-contained normalization",
        },
        "populations": [POP_INTERNAL, POP_CANONICAL],
        "duplicate_audit_scope": DUP_SCOPE,
        "duplicate_audit_scope_is_package_wide": False,
        "endpoint_thresholds_days": THRESHOLDS,
        "primary_endpoint_cut_days": PRIMARY_CUT,
        "endpoint_reference_timepoint": "days since diagnosis/surgery (NOT since last platinum dose)",
        "endpoint_is_platinum_free_interval": False,
        "new_sample_level_fields": {
            "canonical_blacklist_member": "bool; sample appears in the package removal vector",
            "canonical_blacklist_source": "string; config path and vector name, empty when not a member",
            "canonical_blacklist_applied": "bool; always false in the manifest, application is encoded by population membership",
            "duplicate_audit_scope": f"string constant {DUP_SCOPE}",
            f"in_population_{POP_INTERNAL.lower()}": "bool",
            f"in_population_{POP_CANONICAL.lower()}": "bool",
            "canonical_population_reason": "RETAINED | REMOVED_CANONICAL_DUPLICATE_BLACKLIST | empty",
            "endpoint_class_d*": "resistance class at each prespecified threshold",
            "endpoint_detail_d*": "detail label at each prespecified threshold",
            "endpoint_detail_v1_1": "detail with POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE separated out",
            "possible_refractory_or_persistent_disease": "bool; recurrence at or before 30 days",
            "flag_recurrence_within_30d": "bool",
            "flag_within_30d_of_183": "bool; recurrence timed within 30d of the 183d cut",
            "flag_within_60d_of_183": "bool; recurrence timed within 60d of the 183d cut",
            "flag_censoring_within_30d_of_183": "bool; censoring timed within 30d of the cut (SENSITIVE/INDETERMINATE fragility)",
            "flag_censoring_within_60d_of_183": "bool; censoring timed within 60d of the cut",
            "flag_observation_within_30d_of_183": "bool; union of the recurrence and censoring channels at 30d",
            "flag_observation_within_60d_of_183": "bool; union of the recurrence and censoring channels at 60d",
            "flag_death_before_183_no_recurrence": "bool; competing risk, declared not imputed",
            "flag_platinum_unknown": "bool; platinum receipt unrecorded",
            "days_to_tumor_recurrence_exact_repr": "string; %.17g of the stored double",
            "days_to_tumor_recurrence_integer_days": "int64 or null; recovered integer days, always populated when a value exists",
            "days_to_tumor_recurrence_integer_deviation_days": "double or null; |stored - recovered integer|",
        },
        "validation_strategy": {
            "prohibited": conf["prohibited_validation_strategies"],
            "mandatory": conf["mandatory_validation_strategy"],
            "required_baselines": conf["mandatory_baselines_in_every_comparison"],
            "status_token": CV_PROHIBITION,
        },
        "denominator_status": DENOM_STATUS,
    }
    write_json(schema, V11 / "schema_v1_1.json")

    # ------------------------------------------------- manifest and checksums
    gen = sorted(p.name for p in V11.iterdir()
                 if p.suffix in {".parquet", ".json"} and p.name != "MANIFEST_v1_1.json")
    lines = ["# v1.1 corrective layer derived files"]
    for f in gen:
        lines.append(f"{sha256_file(V11 / f)}  {f}")
    lines.append("# frozen v1.0 inputs (unmodified)")
    for f in sorted(PRE_CORRECTION_SHA256):
        lines.append(f"{PRE_CORRECTION_SHA256[f]}  ../track_b_public_v1/{f}")
    lines.append("# package configuration pinned")
    lines.append(f"{cfg['source']['sha256']}  {CONFIG_REL}")
    (V11 / "SOURCE_CHECKSUMS_v1_1.sha256").write_text("\n".join(lines) + "\n")

    banner = DATA / "SUPERSEDED_BY_V1_1.md"
    scripts_dir = REPO / "scripts/track_b_data"
    manifest = {
        "dataset_id": "track_b_public_v1_1",
        "supersedes": "track_b_public_v1",
        "pre_correction_parent_commit": "88a019555300f9eaa1d2bd06f363c239da0c1a89",
        "canonical_config": {
            "path_within_package": CONFIG_REL,
            "sha256": cfg["source"]["sha256"],
            "bytes": cfg["source"]["bytes"],
        },
        "frozen_v1_0_inputs": pre,
        "committed_files": {
            f: {"bytes": (V11 / f).stat().st_size, "sha256": sha256_file(V11 / f)}
            for f in sorted(
                p.name for p in V11.iterdir()
                if p.suffix in {".parquet", ".json", ".sha256", ".md"}
                and p.name != "MANIFEST_v1_1.json"
            )
        },
        "banner_in_frozen_layer": (
            {"path": "data/track_b_public_v1/SUPERSEDED_BY_V1_1.md",
             "bytes": banner.stat().st_size, "sha256": sha256_file(banner)}
            if banner.exists() else None
        ),
        "pipeline_scripts": {
            p.name: {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
            for p in sorted(scripts_dir.iterdir())
            if p.is_file() and p.name != "07_validate_corrections.py"
        },
        "regeneration": (
            "python3 scripts/track_b_data/06_build_corrections.py && "
            "python3 scripts/track_b_data/07_validate_corrections.py"
        ),
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
    }
    write_json(manifest, V11 / "MANIFEST_v1_1.json")

    print(f"[12] wrote {len(manifest['committed_files'])} v1_1 files to {V11}")
    for f, e in sorted(manifest["committed_files"].items()):
        print(f"     {e['bytes']:>9d}  {e['sha256'][:16]}  {f}")


if __name__ == "__main__":
    main()
