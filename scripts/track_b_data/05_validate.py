#!/usr/bin/env python3
"""Validate the committed Track B public-cohort dataset.

Checks, in order:
  1. sample alignment across manifest / expression / phenotypes (identical ordered ids)
  2. required genes present, contractual order, frozen five first, non-null
  3. endpoint units, classes and vocabulary; endpoint independence from model output
  4. denominator arithmetic internally consistent
  5. SOURCE_CHECKSUMS.sha256 recomputes; MANIFEST.json sizes match
  6. deterministic regeneration into a temp dir, compared by sha256
  7. no restricted identifiers and no credential-shaped strings

Exit 0 = all checks pass. Exit 1 = at least one check failed.
Research use only.
"""
from __future__ import annotations

import hashlib
import json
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
DATA = pathlib.Path(os.environ.get("DATA_DIR", REPO / "data" / "track_b_public_v1"))
OUT = pathlib.Path(os.environ.get("OUT_DIR", "/workspace/tb_out"))

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
FROZEN_FIVE = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]
PANEL_14 = FROZEN_FIVE + [
    "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS",
]
CLASSES = {"RESISTANT", "SENSITIVE", "INDETERMINATE"}
DETAILS = {
    "PRIMARY_RESISTANT", "PLATINUM_SENSITIVE",
    "CENSORED_BEFORE_ASSESSMENT", "INDETERMINATE",
}
REASONS = {
    "INCLUDED", "EXCLUDED_SPECIMEN_NOT_INVASIVE_TUMOR",
    "EXCLUDED_NEOADJUVANT_TREATED_SPECIMEN", "EXCLUDED_ENDPOINT_INDETERMINATE",
}
WINDOW = 183.0

# Any column whose name looks like a model output must never appear in the dataset.
FORBIDDEN_COL_PAT = re.compile(
    r"(coef|coefficient|intercept|beta|weight|score|prob|risk|prophet|signature|"
    r"exposure|pred|logit|zscore|z_score)", re.I,
)
# Credential-shaped strings. Written as split literals so this file never contains a
# scannable token pattern itself.
CRED_PATS = [
    re.compile(r"gh" + r"[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:sk|rk)-[A-Za-z0-9]{20,}"),
]
# Restricted / identifying clinical fields that must not be present.
RESTRICTED_KEYS = [
    "patient_name", "patientname", "first_name", "last_name", "surname",
    "date_of_birth", "dateofbirth", "dob", "mrn", "medical_record",
    "ssn", "nhs_number", "postcode", "zip_code", "street", "phone", "email",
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


def main() -> int:
    print("== 1. sample alignment ==")
    man = pq.read_table(DATA / "cohort_sample_manifest.parquet").to_pydict()
    expr = pq.read_table(DATA / "track_b_14gene_expression.parquet").to_pydict()
    phen = pq.read_table(DATA / "track_b_phenotypes.parquet").to_pydict()

    ids_m, ids_e, ids_p = (
        man["public_sample_id"], expr["public_sample_id"], phen["public_sample_id"]
    )
    check("manifest/expression ordered ids identical", ids_m == ids_e,
          f"{len(ids_m)} vs {len(ids_e)}")
    check("manifest/phenotype ordered ids identical", ids_m == ids_p,
          f"{len(ids_m)} vs {len(ids_p)}")
    check("no duplicate public_sample_id", len(set(ids_m)) == len(ids_m),
          f"{len(set(ids_m))} unique of {len(ids_m)}")
    check("cohort labels agree across files",
          man["cohort_accession"] == expr["cohort_accession"] == phen["cohort_accession"])
    check("all ids are GEO GSM ids", all(i.startswith("GSM") for i in ids_m))
    check("cohort set is exactly the 5 requested accessions",
          sorted(set(man["cohort_accession"])) == sorted(ACCESSIONS))
    TOTALS["n_samples"] = len(ids_m)
    TOTALS["n_cohorts"] = len(set(man["cohort_accession"]))

    print("== 2. required genes ==")
    gene_cols = [c for c in expr if c not in ("public_sample_id", "cohort_accession")]
    check("all 14 panel genes present", set(gene_cols) == set(PANEL_14),
          f"missing={sorted(set(PANEL_14) - set(gene_cols))}")
    check("gene column order is contractual", gene_cols == PANEL_14, str(gene_cols[:6]))
    check("frozen five occupy the first five gene columns",
          gene_cols[:5] == FROZEN_FIVE, str(gene_cols[:5]))
    nulls = {g: sum(1 for v in expr[g] if v is None or v != v) for g in PANEL_14}
    check("no null/NaN in frozen five", all(nulls[g] == 0 for g in FROZEN_FIVE),
          str({g: nulls[g] for g in FROZEN_FIVE}))
    check("no null/NaN in any panel gene", all(v == 0 for v in nulls.values()),
          str({k: v for k, v in nulls.items() if v}))
    finite = all(
        isinstance(v, float) and v == v and abs(v) != float("inf")
        for g in PANEL_14 for v in expr[g]
    )
    check("all expression values finite float64", finite)
    TOTALS["n_genes"] = len(gene_cols)

    print("== 3. endpoint units, vocabulary, independence ==")
    check("endpoint classes within vocabulary",
          set(phen["endpoint_resistance_class"]) <= CLASSES,
          str(sorted(set(phen["endpoint_resistance_class"]) - CLASSES)))
    check("endpoint details within vocabulary",
          set(phen["endpoint_detail"]) <= DETAILS,
          str(sorted(set(phen["endpoint_detail"]) - DETAILS)))
    check("inclusion reasons within vocabulary",
          {r.split(":")[0] for r in phen["inclusion_exclusion_reason"]} <= REASONS)
    check("single endpoint rule id",
          set(phen["endpoint_rule_id"]) == {"track_b_public_recurrence_window.v1"})

    days = phen["days_to_tumor_recurrence"]
    nn = [d for d in days if d is not None]
    check("recurrence time is in days, non-negative, plausible range",
          all(0.0 <= d <= 10000.0 for d in nn), f"min={min(nn)} max={max(nn)}")
    check("recurrence days stored as float", all(isinstance(d, float) for d in nn))

    # Re-derive the endpoint from the two recorded fields only; must match exactly.
    mism = 0
    for i in range(len(ids_p)):
        st, d = phen["recurrence_status"][i], days[i]
        if st is None or d is None:
            want = ("INDETERMINATE", "INDETERMINATE")
        elif st == "recurrence":
            want = (("RESISTANT", "PRIMARY_RESISTANT") if d <= WINDOW
                    else ("SENSITIVE", "PLATINUM_SENSITIVE"))
        elif st == "norecurrence":
            want = (("SENSITIVE", "PLATINUM_SENSITIVE") if d >= WINDOW
                    else ("INDETERMINATE", "CENSORED_BEFORE_ASSESSMENT"))
        else:
            want = ("INDETERMINATE", "INDETERMINATE")
        if (phen["endpoint_resistance_class"][i], phen["endpoint_detail"][i]) != want:
            mism += 1
    check("endpoint re-derives from recurrence_status + days only", mism == 0,
          f"{mism} mismatches")

    all_cols = set(man) | set(expr) | set(phen)
    bad = sorted(c for c in all_cols - set(PANEL_14) if FORBIDDEN_COL_PAT.search(c))
    check("no model-output-shaped columns anywhere", not bad, str(bad))
    check("primary_therapy_outcome_success is empty in all rows (unpopulatable)",
          all(v is None for v in phen["primary_therapy_outcome_success"]))
    den = json.loads((DATA / "denominator_by_cohort.json").read_text())
    check("PRIMARY_REFRACTORY declared structurally unpopulatable",
          "PRIMARY_REFRACTORY" in den.get("structurally_unpopulatable", {}))
    check("no PRIMARY_REFRACTORY label was emitted",
          "PRIMARY_REFRACTORY" not in set(phen["endpoint_detail"]))
    schema = json.loads((DATA / "schema.json").read_text())
    er = schema["endpoint_rule"]
    fb = " ".join(str(x) for x in er.get("forbidden_inputs", []))
    check("schema forbids model scores as endpoint inputs", "model score" in fb.lower(),
          fb)
    check("schema endpoint inputs are only the two recorded fields",
          er["inputs"] == ["recurrence_status", "days_to_tumor_recurrence"])
    check("schema pins the 183-day window", er["window_days"] == WINDOW)
    check("schema records the reference-timepoint caveat",
          "not from the last platinum dose" in er["reference_timepoint_caveat"])
    check("schema units name days since diagnosis, not since platinum",
          "NOT since last platinum dose" in er["units"], er["units"])

    print("== 4. denominator arithmetic ==")
    inc = phen["included_in_analysis_set"]
    strict = phen["in_strict_platinum_set"]
    res = phen["endpoint_resistance_class"]
    for acc in ACCESSIONS:
        c = den["cohorts"][acc]
        idx = [i for i in range(len(ids_p)) if phen["cohort_accession"][i] == acc]
        n_pkg = len(idx)
        n_inc = sum(1 for i in idx if inc[i])
        n_res = sum(1 for i in idx if inc[i] and res[i] == "RESISTANT")
        n_str = sum(1 for i in idx if strict[i])
        n_un = c["n_with_no_clinical_annotation"]
        ok = (
            c["n_in_package"] == n_pkg == c["n_deposited_in_geo"]
            and c["n_analysis_set"] == n_inc
            and c["n_events_resistant"] == n_res
            and c["n_strict_platinum_set"] == n_str
            and c["n_with_any_clinical_annotation"] == n_pkg - n_un
            and c["geo_vs_package_sample_id_check"] == "PASS"
            and sum(c["exclusions"].values()) == n_pkg - n_inc
        )
        check(f"{acc} denominators reconcile", ok,
              f"geo={c['n_deposited_in_geo']} pkg={n_pkg} "
              f"annot={n_pkg - n_un} set={n_inc} res={n_res} strict={n_str}")
    p = den["pooled"]
    check("pooled totals reconcile",
          p["n_in_package"] == len(ids_p)
          and p["n_analysis_set"] == sum(1 for x in inc if x)
          and p["n_events_resistant"] == sum(
              1 for i in range(len(ids_p)) if inc[i] and res[i] == "RESISTANT")
          and p["n_strict_platinum_set"] == sum(1 for x in strict if x),
          f"set={p['n_analysis_set']} events={p['n_events_resistant']} "
          f"strict={p['n_strict_platinum_set']}")
    g = den["cohorts"]["GSE49997"]
    check("GSE49997 204 -> 194 -> 193 reconciled with named samples",
          g["n_deposited_in_geo"] == 204
          and g["n_with_no_clinical_annotation"] == 10
          and g["n_with_any_clinical_annotation"] == 194
          and g["n_analysis_set"] == 193
          and len(g["public_sample_ids_with_no_clinical_annotation"]) == 10,
          g["denominator_reconciliation"])
    rec = den["documented_track_b_v3_totals_reconciliation"]
    check("documented v3 518/52 reconciliation status is recorded honestly",
          rec["status"] == "NOT_RECONCILED"
          and rec["candidates_matching_both_518_and_52"] == [],
          f"closest={rec['candidate_denominators']['analysis_set_serous_late_stage']}")
    TOTALS["n_analysis_set"] = p["n_analysis_set"]
    TOTALS["n_events_resistant"] = p["n_events_resistant"]
    TOTALS["n_strict_platinum_set"] = p["n_strict_platinum_set"]

    print("== 5. checksums and manifest ==")
    lines = [
        ln.split() for ln in (DATA / "SOURCE_CHECKSUMS.sha256").read_text().splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    n_ck = 0
    UPSTREAM_TARBALL = "curatedOvarianData_1.44.0.tar.gz"
    for digest, fname in lines:
        fp = DATA / fname
        if fname == UPSTREAM_TARBALL:
            check(f"upstream tarball intentionally not committed: {fname}",
                  not fp.exists(), "pinned by checksum only (400 MB)")
            continue
        if not fp.exists():
            check(f"checksum target present: {fname}", False, "missing")
            continue
        got = sha256_file(fp)
        check(f"sha256 matches: {fname}", got == digest, f"{got[:16]} vs {digest[:16]}")
        n_ck += 1
    mf = json.loads((DATA / "MANIFEST.json").read_text())
    up = mf["upstream_source"]
    check("upstream tarball sha256 pinned in MANIFEST and SOURCE_CHECKSUMS",
          up["sha256"] == "692394c66d501b0630678ce9a1ea54e4a6d0c5e8947efa807f65d61876d88036"
          and any(d == up["sha256"] for d, _ in lines))
    check("upstream tarball size pinned", up["bytes"] == 400072625)
    size_ok = all(
        (DATA / f).exists() and (DATA / f).stat().st_size == e["bytes"]
        for f, e in mf["committed_files"].items()
    )
    check("MANIFEST file sizes match on disk", size_ok)
    check("pipeline script hashes recorded",
          len(mf.get("pipeline_scripts", {})) >= 4,
          str(sorted(mf.get("pipeline_scripts", {}))))
    for sname, ent in mf["pipeline_scripts"].items():
        sp = HERE / sname
        if sp.exists():
            check(f"script hash matches: {sname}",
                  sha256_file(sp) == ent["sha256"] and sp.stat().st_size == ent["bytes"])
    TOTALS["n_checksums_verified"] = n_ck

    print("== 6. deterministic regeneration ==")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tb_regen_"))
    try:
        env = dict(os.environ, OUT_DIR=str(OUT), DATA_DIR=str(tmp))
        r = subprocess.run(
            [sys.executable, str(HERE / "04_build_derived.py")],
            env=env, capture_output=True, text=True,
        )
        check("rebuild exits 0", r.returncode == 0, (r.stderr or "")[-300:])
        n_same = 0
        for f in sorted(mf["committed_files"]):
            a, b = DATA / f, tmp / f
            if f == "README.md":
                continue
            if not b.exists():
                check(f"regenerated: {f}", False, "missing")
                continue
            same = sha256_file(a) == sha256_file(b)
            check(f"byte-identical on rebuild: {f}", same)
            n_same += int(same)
        TOTALS["n_files_byte_identical_on_rebuild"] = n_same
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("== 7. restricted identifiers and credentials ==")
    txt_files = sorted(
        p for p in DATA.iterdir()
        if p.is_file() and p.suffix in (".json", ".md", ".sha256")
    )
    hits: list[str] = []
    for p in txt_files:
        t = p.read_text(errors="replace")
        for pat in CRED_PATS:
            if pat.search(t):
                hits.append(f"{p.name}:{pat.pattern[:24]}")
    check("no credential-shaped strings in committed text files", not hits, str(hits))
    lower_cols = {c.lower() for c in all_cols}
    rk = sorted(k for k in RESTRICTED_KEYS if k in lower_cols)
    check("no restricted identifier columns", not rk, str(rk))
    # Every string value in the manifest/phenotype id columns must be a public id.
    nonpub = [i for i in ids_m if not re.fullmatch(r"GSM\d+", i)]
    check("every public_sample_id is a bare GEO GSM accession", not nonpub,
          str(nonpub[:5]))
    dates = re.compile(r"\b(19|20)\d{2}-\d{2}-\d{2}\b")
    bad_dates = []
    for col in ("alt_sample_name", "unique_patient_ID"):
        for v in phen[col]:
            if v and dates.search(str(v)):
                bad_dates.append(v)
    check("no date-shaped values in sample/patient id fields", not bad_dates,
          str(bad_dates[:3]))
    check("only public GSM + package-internal ids declared in schema",
          "None" in str(schema.get("restricted_identifiers", "")))
    TOTALS["n_text_files_scanned"] = len(txt_files)

    print("\n== validation totals ==")
    for k, v in TOTALS.items():
        print(f"  {k}: {v}")
    n_checks = len(FAILURES)
    if FAILURES:
        print(f"\nFAILED: {n_checks} check(s)")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
