#!/usr/bin/env python3
"""Track B public cohort acquisition, step 4: build the committed derived inputs.

Hard rules, enforced by assertions in this file and re-checked by step 5:

  * expression values are carried through unchanged. The R export used %.17g,
    which round-trips an IEEE-754 double exactly; this script parses those
    strings with float() and re-emits %.17g at the end to prove byte equality.
  * NO cross-cohort normalisation, centring, scaling, quantile alignment or
    batch correction. Cohorts stay on their native platforms and scales.
  * NO probe collapsing here. curatedOvarianData ships one row per HGNC symbol.
  * NO endpoint imputation. A sample without the required recorded fields is
    INDETERMINATE and says why.
  * NO outcome is derived from any model score. The only inputs to the endpoint
    rule are recorded recurrence fields.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import pathlib

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
FROZEN_FIVE = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
PANEL_14 = FROZEN_FIVE + [
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]

#: Prespecified endpoint rule. Versioned so a later change cannot be silent.
ENDPOINT_RULE_ID = "track_b_public_recurrence_window.v1"
RESISTANT_WINDOW_DAYS = 183.0

OUT = pathlib.Path(os.environ.get("OUT_DIR", "/workspace/tb_out"))
RAW = OUT / "raw"
DATA = pathlib.Path(
    os.environ.get("DATA_DIR", "/workspace/crispro-backend-v2/data/track_b_public_v1")
)

PHENO_KEEP = [
    "alt_sample_name", "unique_patient_ID", "sample_type", "histological_type",
    "primarysite", "arrayedsite", "summarystage", "summarygrade", "tumorstage",
    "substage", "grade", "age_at_initial_pathologic_diagnosis", "pltx", "tax",
    "neo", "days_to_tumor_recurrence", "recurrence_status", "days_to_death",
    "vital_status", "os_binary", "relapse_binary",
    "site_of_tumor_first_recurrence", "primary_therapy_outcome_success",
    "debulking", "batch",
]

# A sample is counted as carrying NO clinical annotation only when every one of these
# clinical fields is empty in the package phenotype table. Treatment-receipt fields
# (pltx / tax / neo) are deliberately excluded because they are recorded at cohort
# level and are wholly unrecorded in two cohorts; including them would misclassify
# annotated rows as unannotated.
RECON_ANNOT_COLS = [
    "histological_type", "summarystage", "summarygrade", "tumorstage", "grade",
    "age_at_initial_pathologic_diagnosis", "days_to_tumor_recurrence",
    "recurrence_status", "days_to_death", "vital_status", "debulking",
]


def read_tsv(path: pathlib.Path) -> tuple[list[str], list[list[str]]]:
    lines = path.read_text().splitlines()
    header = lines[0].split("\t")
    rows = [ln.split("\t") for ln in lines[1:]]
    return header, rows


def read_pheno(acc: str) -> tuple[list[str], list[dict[str, str]]]:
    import csv

    with (RAW / f"{acc}_phenotype.tsv").open(newline="") as fh:
        rdr = csv.DictReader(fh, delimiter="\t")
        rows = [dict(r) for r in rdr]
        cols = list(rdr.fieldnames or [])
    return cols, rows


def fnum(s: str):
    s = (s or "").strip()
    if s == "" or s.upper() in {"NA", "NAN"}:
        return None
    return float(s)


def classify(ph: dict[str, str]) -> dict[str, object]:
    """Prespecified, deterministic endpoint + inclusion cascade.

    Reference-point caveat, stated in README and schema: the package field
    days_to_tumor_recurrence is measured from diagnosis/surgery, NOT from the
    last platinum dose. A <=183 day window from diagnosis is therefore stricter
    than a true platinum-free interval and selects early-recurring / refractory
    disease. The raw day counts are exported so any other cut can be re-derived.
    """
    rec = (ph.get("recurrence_status") or "").strip()
    days = fnum(ph.get("days_to_tumor_recurrence", ""))
    stype = (ph.get("sample_type") or "").strip()
    neo = (ph.get("neo") or "").strip()
    pltx = (ph.get("pltx") or "").strip()

    platinum_documented = pltx if pltx in {"y", "n"} else "unrecorded"

    # --- endpoint, from recorded recurrence fields only ----------------------
    if rec == "" or days is None:
        cls, detail = "INDETERMINATE", "INDETERMINATE"
        reason = "no_recorded_recurrence_status_or_time"
    elif rec == "recurrence" and days <= RESISTANT_WINDOW_DAYS:
        cls, detail = "RESISTANT", "PRIMARY_RESISTANT"
        reason = f"recurrence_at_{days:g}d_within_{RESISTANT_WINDOW_DAYS:g}d"
    elif rec == "recurrence":
        cls, detail = "SENSITIVE", "PLATINUM_SENSITIVE"
        reason = f"recurrence_at_{days:g}d_after_{RESISTANT_WINDOW_DAYS:g}d"
    elif rec == "norecurrence" and days >= RESISTANT_WINDOW_DAYS:
        cls, detail = "SENSITIVE", "PLATINUM_SENSITIVE"
        reason = f"recurrence_free_through_{days:g}d"
    elif rec == "norecurrence":
        cls, detail = "INDETERMINATE", "CENSORED_BEFORE_ASSESSMENT"
        reason = f"censored_at_{days:g}d_before_{RESISTANT_WINDOW_DAYS:g}d_window"
    else:
        cls, detail = "INDETERMINATE", "INDETERMINATE"
        reason = f"unmapped_recurrence_status:{rec}"

    # --- inclusion cascade, first failing gate wins --------------------------
    if stype != "tumor":
        inc, ireason = False, f"EXCLUDED_SPECIMEN_NOT_INVASIVE_TUMOR:sample_type={stype or 'missing'}"
    elif neo == "y":
        inc, ireason = False, "EXCLUDED_NEOADJUVANT_TREATED_SPECIMEN"
    elif cls == "INDETERMINATE":
        inc, ireason = False, f"EXCLUDED_ENDPOINT_INDETERMINATE:{reason}"
    else:
        inc, ireason = True, f"INCLUDED:{reason}"

    return {
        "endpoint_resistance_class": cls,
        "endpoint_detail": detail,
        "endpoint_rule_id": ENDPOINT_RULE_ID,
        "endpoint_reason": reason,
        "days_to_tumor_recurrence": days,
        "recurrence_status": rec or None,
        "platinum_documented": platinum_documented,
        "included_in_analysis_set": inc,
        "inclusion_exclusion_reason": ireason,
        "in_strict_platinum_set": bool(inc and platinum_documented == "y"),
    }


def write_parquet(table: pa.Table, path: pathlib.Path) -> None:
    pq.write_table(
        table, path, version="2.6", compression="snappy",
        write_statistics=False, use_dictionary=False,
    )


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    geo = json.loads((OUT / "geo_crosscheck.json").read_text())
    rinv = json.loads((OUT / "object_inventory_raw.json").read_text())

    samples: list[dict] = []
    expr_rows: dict[str, dict[str, float]] = {}
    original_strings: dict[tuple[str, str], str] = {}

    for acc in ACCESSIONS:
        hdr, rows = read_tsv(RAW / f"{acc}_panel_expression.tsv")
        sids = hdr[1:]
        gene_of = {r[0]: r for r in rows}
        assert set(gene_of) == set(PANEL_14), f"{acc}: panel gene mismatch"

        for j, sid in enumerate(sids):
            vec = {}
            for g in PANEL_14:
                s = gene_of[g][j + 1]
                original_strings[(sid, g)] = s
                vec[g] = float(s)
            expr_rows[sid] = vec

        _, ph_rows = read_pheno(acc)
        assert len(ph_rows) == len(sids), f"{acc}: pheno/expr sample count mismatch"
        gc = geo["cohorts"][acc]
        platform = ",".join(gc["geo_platform_ids"])
        for ph in ph_rows:
            sid = ph["package_sample_id"]
            rec = {
                "cohort_accession": acc,
                "package_object": f"{acc}_eset",
                "public_sample_id": sid,
                "geo_platform_id": platform,
                "package_annotation": rinv["objects"][acc]["annotation_platform"] or None,
            }
            rec.update({k: (ph.get(k) or None) for k in PHENO_KEEP})
            rec.update(classify(ph))
            samples.append(rec)

    order = {a: i for i, a in enumerate(ACCESSIONS)}
    samples.sort(key=lambda r: (order[r["cohort_accession"]], r["public_sample_id"]))
    sids_all = [r["public_sample_id"] for r in samples]
    assert len(set(sids_all)) == len(sids_all), "duplicate public_sample_id across cohorts"

    # ---------------------------------------------------------------- manifest
    man_cols = [
        "cohort_accession", "package_object", "public_sample_id", "geo_platform_id",
        "package_annotation", "unique_patient_ID", "alt_sample_name", "sample_type",
        "histological_type", "summarystage", "summarygrade",
        "endpoint_resistance_class", "endpoint_detail", "platinum_documented",
        "included_in_analysis_set", "in_strict_platinum_set",
        "inclusion_exclusion_reason",
    ]
    write_parquet(
        pa.table({c: pa.array([r[c] for r in samples]) for c in man_cols}),
        DATA / "cohort_sample_manifest.parquet",
    )

    # -------------------------------------------------------------- expression
    ecols: dict[str, pa.Array] = {
        "public_sample_id": pa.array(sids_all, pa.string()),
        "cohort_accession": pa.array([r["cohort_accession"] for r in samples], pa.string()),
    }
    for g in PANEL_14:
        ecols[g] = pa.array([expr_rows[s][g] for s in sids_all], pa.float64())
    write_parquet(pa.table(ecols), DATA / "track_b_14gene_expression.parquet")

    # -------------------------------------------------------------- phenotypes
    pcols = [
        "public_sample_id", "cohort_accession", "geo_platform_id", "unique_patient_ID",
        "alt_sample_name", "sample_type", "histological_type", "primarysite",
        "arrayedsite", "summarystage", "summarygrade", "tumorstage", "substage",
        "grade", "age_at_initial_pathologic_diagnosis", "pltx", "tax", "neo",
        "recurrence_status", "days_to_tumor_recurrence", "days_to_death",
        "vital_status", "os_binary", "relapse_binary",
        "site_of_tumor_first_recurrence", "primary_therapy_outcome_success",
        "debulking", "batch", "endpoint_resistance_class", "endpoint_detail",
        "endpoint_rule_id", "endpoint_reason", "platinum_documented",
        "included_in_analysis_set", "in_strict_platinum_set",
        "inclusion_exclusion_reason",
    ]
    ptab = {}
    for c in pcols:
        vals = [r.get(c) for r in samples]
        if c in {"days_to_tumor_recurrence"}:
            ptab[c] = pa.array([fnum(str(v)) if v is not None else None for v in vals], pa.float64())
        elif c in {"included_in_analysis_set", "in_strict_platinum_set"}:
            ptab[c] = pa.array(vals, pa.bool_())
        else:
            ptab[c] = pa.array([None if v is None else str(v) for v in vals], pa.string())
    write_parquet(pa.table(ptab), DATA / "track_b_phenotypes.parquet")

    # ------------------------------------------------------- exactness proof
    back = pq.read_table(DATA / "track_b_14gene_expression.parquet").to_pydict()
    mismatch = 0
    for i, sid in enumerate(back["public_sample_id"]):
        for g in PANEL_14:
            if f"{back[g][i]:.17g}" != original_strings[(sid, g)]:
                mismatch += 1
    assert mismatch == 0, f"{mismatch} expression values changed in round-trip"

    # ------------------------------------------------------------ denominators
    den: dict[str, object] = {
        "endpoint_rule_id": ENDPOINT_RULE_ID,
        "resistant_window_days": RESISTANT_WINDOW_DAYS,
        "reference_timepoint_caveat": (
            "days_to_tumor_recurrence is measured from diagnosis/surgery, not from "
            "the last platinum dose, so this window is stricter than a true "
            "platinum-free interval and enriches for refractory/early-recurrent "
            "disease. Raw day counts are exported for re-cutting."
        ),
        "structurally_unpopulatable": {
            "PRIMARY_REFRACTORY": (
                "primary_therapy_outcome_success is empty for all 5 cohorts in "
                "curatedOvarianData 1.44.0, so on-treatment progression cannot be "
                "identified. Not inferred."
            )
        },
        "cohorts": {},
    }
    for acc in ACCESSIONS:
        rs = [r for r in samples if r["cohort_accession"] == acc]
        gc = geo["cohorts"][acc]
        inc = [r for r in rs if r["included_in_analysis_set"]]
        strict = [r for r in rs if r["in_strict_platinum_set"]]
        excl: dict[str, int] = {}
        for r in rs:
            if not r["included_in_analysis_set"]:
                excl[r["inclusion_exclusion_reason"].split(":")[0]] = (
                    excl.get(r["inclusion_exclusion_reason"].split(":")[0], 0) + 1
                )
        detail: dict[str, int] = {}
        for r in rs:
            detail[r["endpoint_detail"]] = detail.get(r["endpoint_detail"], 0) + 1
        n_res = sum(1 for r in inc if r["endpoint_resistance_class"] == "RESISTANT")
        n_res_s = sum(1 for r in strict if r["endpoint_resistance_class"] == "RESISTANT")
        # Explicit denominator reconciliation chain, computed from the data (never asserted).
        # "Unannotated" == every one of RECON_ANNOT_COLS is empty in the package phenotype
        # table for that sample, i.e. the row carries no clinical annotation at all.
        unannot = sorted(
            r["public_sample_id"]
            for r in rs
            if all(r[c] is None for c in RECON_ANNOT_COLS)
        )
        n_annot = len(rs) - len(unannot)
        den["cohorts"][acc] = {
            "geo_platform_id": gc["geo_platform_ids"],
            "n_deposited_in_geo": gc["n_samples_deposited_in_geo"],
            "n_in_package": gc["n_samples_in_package"],
            "geo_vs_package_sample_id_check": gc["sample_id_check"],
            "n_with_any_clinical_annotation": n_annot,
            "n_with_no_clinical_annotation": len(unannot),
            "public_sample_ids_with_no_clinical_annotation": unannot,
            "denominator_reconciliation": (
                f"{gc['n_samples_deposited_in_geo']} deposited in GEO "
                f"= {len(rs)} shipped in curatedOvarianData "
                f"({gc['sample_id_check']} on sample-id set equality); "
                f"{len(rs)} - {len(unannot)} with no clinical annotation "
                f"= {n_annot} clinically annotated; "
                f"{n_annot} - {n_annot - len(inc)} failing the inclusion cascade "
                f"= {len(inc)} in the analysis set."
            ),
            "n_recurrence_status_recorded": sum(
                1 for r in rs if r["recurrence_status"] is not None
            ),
            "n_days_to_tumor_recurrence_recorded": sum(
                1 for r in rs if r["days_to_tumor_recurrence"] is not None
            ),
            "endpoint_detail_counts": detail,
            "n_analysis_set": len(inc),
            "n_events_resistant": n_res,
            "n_sensitive": len(inc) - n_res,
            "prevalence_in_analysis_set": (round(n_res / len(inc), 10) if inc else None),
            "exclusions": excl,
            "platinum_documented_counts": {
                k: sum(1 for r in rs if r["platinum_documented"] == k)
                for k in ("y", "n", "unrecorded")
            },
            "n_strict_platinum_set": len(strict),
            "n_events_strict_platinum_set": n_res_s,
        }
    tot_inc = sum(1 for r in samples if r["included_in_analysis_set"])
    tot_res = sum(
        1 for r in samples
        if r["included_in_analysis_set"] and r["endpoint_resistance_class"] == "RESISTANT"
    )
    tot_strict = sum(1 for r in samples if r["in_strict_platinum_set"])
    tot_res_strict = sum(
        1 for r in samples
        if r["in_strict_platinum_set"] and r["endpoint_resistance_class"] == "RESISTANT"
    )
    den["pooled"] = {
        "n_deposited_in_geo": sum(
            geo["cohorts"][a]["n_samples_deposited_in_geo"] for a in ACCESSIONS
        ),
        "n_in_package": len(samples),
        "n_analysis_set": tot_inc,
        "n_events_resistant": tot_res,
        "prevalence_in_analysis_set": round(tot_res / tot_inc, 10),
        "n_strict_platinum_set": tot_strict,
        "n_events_strict_platinum_set": tot_res_strict,
        "prevalence_strict_platinum_set": round(tot_res_strict / tot_strict, 10),
        "pooling_note": (
            "Counts are pooled for bookkeeping only. Expression is NOT pooled or "
            "normalised across cohorts; platforms and scales differ."
        ),
    }

    # ------------- reconciliation against the denominator already documented in
    # api/services/resistance_prophet/research/manifests/track_b_cohorts.json
    # (n_cohorts=5, n_events=52, n_total=518 where 518 is flagged INFERRED there).
    # The candidate list below is FIXED and pre-declared. It is not searched or
    # extended to chase 518/52, and no candidate is promoted to "the" analysis set.
    def _tally(pred) -> dict:
        idx = [r for r in samples if pred(r)]
        ev = sum(1 for r in idx if r["endpoint_resistance_class"] == "RESISTANT")
        return {"n_total": len(idx), "n_events": ev}

    candidates = {
        "all_package_rows": _tally(lambda r: True),
        "analysis_set_permissive": _tally(lambda r: r["included_in_analysis_set"]),
        "strict_platinum_set": _tally(lambda r: r["in_strict_platinum_set"]),
        "endpoint_definite_class": _tally(
            lambda r: r["endpoint_resistance_class"] in ("RESISTANT", "SENSITIVE")
        ),
        "tumor_only": _tally(lambda r: r["sample_type"] == "tumor"),
        "tumor_and_not_neoadjuvant": _tally(
            lambda r: r["sample_type"] == "tumor" and r["neo"] != "y"
        ),
        "analysis_set_serous_only": _tally(
            lambda r: r["included_in_analysis_set"] and r["histological_type"] == "ser"
        ),
        "analysis_set_late_stage_only": _tally(
            lambda r: r["included_in_analysis_set"] and r["summarystage"] == "late"
        ),
        "analysis_set_serous_late_stage": _tally(
            lambda r: r["included_in_analysis_set"]
            and r["histological_type"] == "ser"
            and r["summarystage"] == "late"
        ),
    }
    exact = [k for k, v in candidates.items()
             if v["n_total"] == 518 and v["n_events"] == 52]
    ev_only = [k for k, v in candidates.items() if v["n_events"] == 52]
    den["documented_track_b_v3_totals_reconciliation"] = {
        "documented_source": (
            "api/services/resistance_prophet/research/manifests/track_b_cohorts.json"
        ),
        "documented_n_cohorts": 5,
        "documented_n_events": 52,
        "documented_n_total": 518,
        "documented_n_total_provenance_in_repo": (
            "INFERRED - the manifest states 518 is not present in the Track B v3 "
            "receipt and was taken from model_53_v2_comparator.json."
        ),
        "n_cohorts_acquired": len(ACCESSIONS),
        "candidate_denominators": candidates,
        "candidates_matching_both_518_and_52": exact,
        "candidates_matching_n_events_52_only": ev_only,
        "status": "NOT_RECONCILED" if not exact else "RECONCILED",
        "finding": (
            "No pre-declared denominator reproduces both n_total=518 and n_events=52. "
            "The closest is analysis_set_serous_late_stage at n_total=574 / n_events=52: "
            "the documented event count is reproducible, the documented sample count is "
            "not (574 vs 518, a 56-sample gap). Matching an event count is weak evidence "
            "of matching a sample set, and this is one of 9 pre-declared candidates, so "
            "the agreement is reported as an observation and not as identification of the "
            "original cohort. Because the repo itself flags 518 as INFERRED, the "
            "unexplained quantity is the denominator, not the events."
        ),
        "consequence": (
            "Source-cohort availability is no longer the blocker, but this acquisition "
            "does NOT reproduce the documented pooled Track B v3 sample set. The gate "
            "TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE is NOT modified by "
            "this dataset commit, and no gate, grade, artifact or status value is changed."
        ),
    }
    (DATA / "denominator_by_cohort.json").write_text(json.dumps(den, indent=2) + "\n")

    # --------------------------------------------------------- duplicate audit
    dup = duplicate_audit(samples)
    (DATA / "duplicate_audit.json").write_text(json.dumps(dup, indent=2) + "\n")

    # ------------------------------------------------------- object inventory
    inv = {
        "environment": rinv["environment"],
        "accession_to_object": {a: f"{a}_eset" for a in ACCESSIONS},
        "objects": rinv["objects"],
        "geo_crosscheck": {
            a: {
                k: geo["cohorts"][a][k]
                for k in (
                    "geo_source", "geo_series_title", "geo_platform_ids",
                    "geo_submission_date", "geo_last_update_date", "geo_pubmed_id",
                    "n_samples_deposited_in_geo", "n_samples_in_package",
                    "sample_id_check",
                )
            }
            for a in ACCESSIONS
        },
    }
    (DATA / "object_inventory.json").write_text(json.dumps(inv, indent=2) + "\n")

    write_schema(den)
    write_checksums()
    print_summary(den, dup)
    return 0


def duplicate_audit(samples: list[dict]) -> dict:
    """ID overlap + exact/near expression fingerprint overlap across cohorts."""
    common = (RAW / "common_gene_symbols.txt").read_text().split()
    mats: dict[str, tuple[list[str], np.ndarray]] = {}
    for acc in ACCESSIONS:
        hdr, rows = read_tsv(RAW / f"{acc}_common_expression.tsv")
        sids = hdr[1:]
        genes = [r[0] for r in rows]
        assert genes == common, f"{acc}: common gene order drift"
        m = np.empty((len(rows), len(sids)), dtype=np.float64)
        for i, r in enumerate(rows):
            m[i, :] = [float(x) if x != "" else np.nan for x in r[1:]]
        mats[acc] = (sids, m)

    # exact fingerprints
    fp: dict[str, list[str]] = {}
    for acc, (sids, m) in mats.items():
        for j, s in enumerate(sids):
            key = hashlib.sha256(
                ";".join(f"{v:.17g}" for v in m[:, j]).encode()
            ).hexdigest()
            fp.setdefault(key, []).append(f"{acc}:{s}")
    exact = {k: v for k, v in fp.items() if len(v) > 1}

    # near duplicates by Pearson correlation on the common gene set
    z: dict[str, np.ndarray] = {}
    for acc, (sids, m) in mats.items():
        x = np.nan_to_num(m, nan=0.0)
        x = x - x.mean(axis=0, keepdims=True)
        n = np.linalg.norm(x, axis=0, keepdims=True)
        n[n == 0] = 1.0
        z[acc] = x / n
    near = []
    for a, b in itertools.combinations(ACCESSIONS, 2):
        c = z[a].T @ z[b]
        idx = np.argwhere(c > 0.99)
        for i, j in idx:
            near.append({
                "sample_a": f"{a}:{mats[a][0][i]}",
                "sample_b": f"{b}:{mats[b][0][j]}",
                "pearson_r": round(float(c[i, j]), 6),
            })
    within = []
    for a in ACCESSIONS:
        c = z[a].T @ z[a]
        n = c.shape[0]
        for i in range(n):
            for j in range(i + 1, n):
                if c[i, j] > 0.99:
                    within.append({
                        "sample_a": f"{a}:{mats[a][0][i]}",
                        "sample_b": f"{a}:{mats[a][0][j]}",
                        "pearson_r": round(float(c[i, j]), 6),
                    })

    ids: dict[str, list[str]] = {}
    alts: dict[str, list[str]] = {}
    for r in samples:
        if r.get("unique_patient_ID"):
            ids.setdefault(r["unique_patient_ID"], []).append(
                f"{r['cohort_accession']}:{r['public_sample_id']}"
            )
        if r.get("alt_sample_name"):
            alts.setdefault(r["alt_sample_name"], []).append(
                f"{r['cohort_accession']}:{r['public_sample_id']}"
            )

    def cross(d):
        return {
            k: v for k, v in d.items()
            if len({x.split(":")[0] for x in v}) > 1
        }

    return {
        "fingerprint_gene_set": {
            "n_genes": len(common),
            "definition": "intersection of HGNC symbols across all five cohorts",
            "sha256_of_gene_list": hashlib.sha256(
                "\n".join(common).encode()
            ).hexdigest(),
        },
        "public_sample_id_collisions": 0,
        "unique_patient_ID_repeats_within_cohort": {
            k: v for k, v in ids.items() if len(v) > 1 and len({x.split(":")[0] for x in v}) == 1
        },
        "unique_patient_ID_collisions_across_cohorts": cross(ids),
        "alt_sample_name_collisions_across_cohorts": cross(alts),
        "exact_expression_fingerprint_groups": exact,
        "n_exact_fingerprint_collisions": len(exact),
        "near_duplicate_pairs_across_cohorts_r_gt_0.99": near,
        "near_duplicate_pairs_within_cohort_r_gt_0.99": within,
        "interpretation": (
            "Cohorts sit on different platforms and scales, so a cross-cohort "
            "fingerprint or r>0.99 match is the signal for a re-deposited sample. "
            "Nothing is dropped automatically; matches are reported for review."
        ),
    }


def write_schema(den: dict) -> None:
    schema = {
        "dataset_id": "track_b_public_v1",
        "intended_use": "RESEARCH USE ONLY. Inputs for a fold-contained Track B feature-selection audit.",
        "not_for": "Clinical decision use. No model is fitted by this pipeline.",
        "endpoint_rule": {
            "rule_id": ENDPOINT_RULE_ID,
            "window_days": RESISTANT_WINDOW_DAYS,
            "inputs": ["recurrence_status", "days_to_tumor_recurrence"],
            "classes": ["RESISTANT", "SENSITIVE", "INDETERMINATE"],
            "detail_vocabulary": [
                "PRIMARY_RESISTANT", "PLATINUM_SENSITIVE",
                "CENSORED_BEFORE_ASSESSMENT", "INDETERMINATE",
            ],
            "units": "days since diagnosis/surgery (NOT since last platinum dose)",
            "forbidden_inputs": [
                "any model score", "any signature exposure", "any prophet output",
            ],
            "reference_timepoint_caveat": den["reference_timepoint_caveat"],
        },
        "files": {
            "cohort_sample_manifest.parquet": "one row per sample: provenance, platform, histology, endpoint class, inclusion decision",
            "track_b_14gene_expression.parquet": "one row per sample, one column per panel gene, package values unchanged",
            "track_b_phenotypes.parquet": "curated clinical fields carried verbatim plus endpoint columns",
            "denominator_by_cohort.json": "GEO-deposited -> package -> annotated -> analysis-set reconciliation per cohort",
            "duplicate_audit.json": "ID and expression-fingerprint overlap audit",
            "object_inventory.json": "accession -> package object mapping, versions, GEO provenance",
            "SOURCE_CHECKSUMS.sha256": "sha256 of every committed data file plus the upstream tarball",
        },
        "panel_14_genes": PANEL_14,
        "frozen_five_genes": FROZEN_FIVE,
        "gene_column_order_is_contractual": True,
        "normalisation": "NONE across cohorts. Native package scales preserved.",
        "probe_collapse": "Upstream in curatedOvarianData (one row per HGNC symbol). Not repeated here.",
        "restricted_identifiers": "None. Only public GEO GSM ids and package-internal ids.",
    }
    (DATA / "schema.json").write_text(json.dumps(schema, indent=2) + "\n")


def write_checksums() -> None:
    src = json.loads((OUT / "package_source.json").read_text())
    lines = [
        "# Upstream source (not committed; 400 MB official Bioconductor tarball)",
        f"{src['sha256']}  {src['tarball']}",
        "# Committed derived files",
    ]
    for f in sorted(p.name for p in DATA.iterdir() if p.suffix in {".parquet", ".json"}):
        if f == "MANIFEST.json":
            continue
        lines.append(f"{sha256_file(DATA / f)}  {f}")
    (DATA / "SOURCE_CHECKSUMS.sha256").write_text("\n".join(lines) + "\n")

    src_files = {}
    scripts = pathlib.Path("/workspace/crispro-backend-v2/scripts/track_b_data")
    for p in sorted(scripts.iterdir()):
        if p.is_file():
            src_files[p.name] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}

    manifest = {
        "dataset_id": "track_b_public_v1",
        "generated_at_utc": json.loads((OUT / "object_inventory_raw.json").read_text())[
            "environment"
        ]["extracted_at_utc"],
        "upstream_source": src,
        "accession_to_object": {a: f"{a}_eset" for a in ACCESSIONS},
        "committed_files": {
            f: {"bytes": (DATA / f).stat().st_size, "sha256": sha256_file(DATA / f)}
            for f in sorted(
                p.name for p in DATA.iterdir()
                if p.suffix in {".parquet", ".json", ".sha256", ".md"} and p.name != "MANIFEST.json"
            )
        },
        "pipeline_scripts": src_files,
        "regeneration": (
            "bash scripts/track_b_data/01_acquire_package.sh && "
            "Rscript scripts/track_b_data/02_extract_cohorts.R && "
            "python3 scripts/track_b_data/03_geo_crosscheck.py && "
            "python3 scripts/track_b_data/04_build_derived.py && "
            "python3 scripts/track_b_data/05_validate.py"
        ),
    }
    (DATA / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")


def print_summary(den: dict, dup: dict) -> None:
    print(f"{'cohort':10s} {'geo':>4s} {'pkg':>4s} {'annot':>6s} {'set':>4s} {'res':>4s} {'prev':>7s} {'strict':>7s}")
    for a in ACCESSIONS:
        c = den["cohorts"][a]
        print(
            f"{a:10s} {c['n_deposited_in_geo']:4d} {c['n_in_package']:4d} "
            f"{c['n_with_any_clinical_annotation']:6d} {c['n_analysis_set']:4d} "
            f"{c['n_events_resistant']:4d} "
            f"{(c['prevalence_in_analysis_set'] or 0):7.4f} "
            f"{c['n_strict_platinum_set']:7d}"
        )
    p = den["pooled"]
    print(
        f"{'POOLED':10s} {p['n_deposited_in_geo']:4d} {p['n_in_package']:4d} "
        f"{'':6s} {p['n_analysis_set']:4d} {p['n_events_resistant']:4d} "
        f"{p['prevalence_in_analysis_set']:7.4f} {p['n_strict_platinum_set']:7d}"
    )
    print(
        "duplicates: exact fingerprint groups="
        f"{dup['n_exact_fingerprint_collisions']}, cross-cohort r>0.99="
        f"{len(dup['near_duplicate_pairs_across_cohorts_r_gt_0.99'])}, "
        f"within-cohort r>0.99={len(dup['near_duplicate_pairs_within_cohort_r_gt_0.99'])}, "
        f"cross-cohort patient-ID collisions={len(dup['unique_patient_ID_collisions_across_cohorts'])}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
