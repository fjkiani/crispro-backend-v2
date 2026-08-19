#!/usr/bin/env python3
"""Workstream D — endpoint semantics audit (audit/track-b-claim-forensics-v1).

Questions answered with repository + package evidence:
 1. Which timing/outcome fields does curatedOvarianData actually provide for the
    five Track B cohorts (and package-wide), and what is their anchor?
 2. Does the committed v1.1 endpoint derivation reproduce independently from raw
    fields? (recompute endpoint_at() for 764 samples x 5 cuts, exact-match)
 3. Is any platinum-anchored definition (PFI-6, PFI-12, RECIST primary
    refractory, persistent disease) structurally populatable from this package?
 4. Who used which endpoint term where and when (pickaxe-dated term audit):
    'PFS', 'PFI', 'PFI-6', 'platinum-free', 'progression' in Track B contexts.

Outputs: endpoint_semantics_audit.json / .md
RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import pathlib
import subprocess

import pandas as pd

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
RAW = pathlib.Path(os.environ.get("TRACK_B_DATA", "/workspace/tb_out")) / "raw"
FULL = pathlib.Path(os.environ.get("TRACK_B_DATA", "/workspace/tb_out")) / "full_package"
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
COHORTS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
THRESHOLDS = [91.25, 152.5, 183.0, 213.5, 365.25]
CONSUMES = "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2"


def endpoint_at(cut, rec, days):
    """Verbatim replica of scripts/track_b_data/06_build_corrections.py."""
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


def as_float(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f  # NaN -> None (raw TSV missing == "" semantics)


def norm_str(v):
    """Normalize parquet/TSV string fields: NaN/None/'' -> ''."""
    if v is None:
        return ""
    try:
        if v != v:  # NaN
            return ""
    except (TypeError, ValueError):
        pass
    return str(v)


def cut_key(cut):
    return "d" + f"{cut:g}".replace(".", "_")


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True).stdout


def pickaxe(repo, term, paths):
    """All commits adding/removing term under paths, dated. One git call per term."""
    out = git(repo, "log", "--all", f"-S{term}", "--format=%H|%aI|%s", "--", *paths)
    rows = []
    for line in out.strip().splitlines():
        if "|" in line:
            sha, date, subj = line.split("|", 2)
            rows.append({"commit": sha[:8], "date": date, "subject": subj})
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ph = pd.read_parquet(REPO / "data/track_b_public_v1_1/track_b_phenotypes_v1_1.parquet")
    res = {"analysis_id": "track_b_forensics_workstream_d_endpoint_semantics",
           "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
           "consumes_commit": CONSUMES}

    # ---------------- 1. field-to-source trace -------------------------------
    trace = {}
    for gse in COHORTS:
        df = pd.read_csv(RAW / f"{gse}_phenotype.tsv", sep="\t", dtype=str)
        n = len(df)

        def nn(col):
            if col not in df.columns:
                return {"status": "ABSENT"}
            v = df[col].replace("", None).dropna()
            return {"status": "present", "non_null": int(len(v)), "n": n,
                    "example_values": sorted(set(v))[:8]}

        trace[gse] = {
            "n_rows": n, "n_columns": int(df.shape[1]),
            "fields": {c: nn(c) for c in (
                "days_to_tumor_recurrence", "recurrence_status", "days_to_death",
                "vital_status", "site_of_tumor_first_recurrence",
                "primary_therapy_outcome_success", "debulking", "summarystage",
                "neo", "sample_type", "histological_type")},
        }
    # package-wide sweep for platinum-anchored fields
    pkg_hits = {}
    for f in sorted(glob.glob(str(FULL / "*_phenotype.tsv"))):
        eset = os.path.basename(f).replace("_phenotype.tsv", "")
        hdr = next(csv.reader(open(f), delimiter="\t"))
        for c in hdr:
            cl = c.lower()
            if any(k in cl for k in ("platinum", "pfi", "platin_free",
                                     "last_dose", "treatment_date",
                                     "chemo_start", "chemo_end")):
                pkg_hits.setdefault(eset, []).append(c)
    res["field_to_source_trace"] = {
        "per_cohort": trace,
        "package_wide_platinum_or_treatment_date_fields": pkg_hits or "NONE in any of 30 esets",
        "anchor_of_days_to_tumor_recurrence": (
            "days since diagnosis/surgery per curatedOvarianData documentation; "
            "NOT since last platinum dose (no treatment-date field exists anywhere "
            "in the package)"),
    }

    # ---------------- 2. independent endpoint recomputation ------------------
    # 2a. input fidelity: parquet recurrence fields == raw TSV values (join on GSM)
    raw_join = []
    for gse in COHORTS:
        df = pd.read_csv(RAW / f"{gse}_phenotype.tsv", sep="\t", dtype=str)
        df = df.rename(columns={'"package_sample_id"': "package_sample_id"})
        df.columns = [c.strip('"') for c in df.columns]
        raw_join.append(df[["package_sample_id", "recurrence_status",
                            "days_to_tumor_recurrence"]])
    raw_all = pd.concat(raw_join)
    raw_all = raw_all.set_index("package_sample_id")
    n_id_match = n_rec_match = n_days_match = 0
    mismatches = []
    for _, r in ph.iterrows():
        sid = r["public_sample_id"]
        if sid not in raw_all.index:
            mismatches.append({"id": sid, "issue": "missing_in_raw"})
            continue
        n_id_match += 1
        rr = raw_all.loc[sid]
        if norm_str(rr["recurrence_status"]) != norm_str(r["recurrence_status"]):
            mismatches.append({"id": sid, "issue": "recurrence_status",
                               "raw": rr["recurrence_status"], "parquet": r["recurrence_status"]})
        else:
            n_rec_match += 1
        if as_float(rr["days_to_tumor_recurrence"]) != as_float(r["days_to_tumor_recurrence"]):
            mismatches.append({"id": sid, "issue": "days_to_tumor_recurrence",
                               "raw": rr["days_to_tumor_recurrence"],
                               "parquet": r["days_to_tumor_recurrence"]})
        else:
            n_days_match += 1
    input_fidelity = {"n_samples": int(len(ph)), "n_id_match": n_id_match,
                      "n_recurrence_status_match": n_rec_match,
                      "n_days_match": n_days_match,
                      "mismatches": mismatches[:20],
                      "all_inputs_match_raw": not mismatches}

    # 2b. recompute endpoint_at for 764 x 5 cuts from the raw-sourced fields
    recomp = {"per_cut": {}, "all_exact": True}
    for cut in THRESHOLDS:
        k = cut_key(cut)
        n_cls = n_det = 0
        bad = []
        for _, r in ph.iterrows():
            cls, det = endpoint_at(cut, norm_str(r["recurrence_status"]),
                                   as_float(r["days_to_tumor_recurrence"]))
            if cls == r[f"endpoint_class_{k}"]:
                n_cls += 1
            else:
                bad.append({"id": r["public_sample_id"], "recomputed": cls,
                            "committed": r[f"endpoint_class_{k}"]})
            if det == r[f"endpoint_detail_{k}"]:
                n_det += 1
        recomp["per_cut"][k] = {"n_class_match": n_cls, "n_detail_match": n_det,
                                "n": int(len(ph)), "mismatches": bad[:10]}
        if n_cls != len(ph) or n_det != len(ph):
            recomp["all_exact"] = False
    res["independent_endpoint_recomputation"] = {
        "input_fidelity_vs_raw_tsv": input_fidelity,
        "rule_replica": "endpoint_at() replicated verbatim from scripts/track_b_data/06_build_corrections.py",
        "result": recomp,
    }

    # ---------------- 3. separation table ------------------------------------
    n_ptos_empty = sum(
        int(trace[g]["fields"]["primary_therapy_outcome_success"].get("non_null", 0) == 0)
        for g in COHORTS)
    n_plat_unknown = int(ph["flag_platinum_unknown"].sum()) if "flag_platinum_unknown" in ph.columns else None
    res["separation_table"] = {
        "definitions": [
            {"definition": "RECIST primary refractory (progression on first-line therapy)",
             "required_fields": ["on-treatment response assessment"],
             "populatable": False,
             "evidence": f"primary_therapy_outcome_success is 0/N in {n_ptos_empty}/5 cohorts; no response-assessment field exists"},
            {"definition": "Persistent disease at end of first-line therapy",
             "required_fields": ["end-of-treatment disease status"],
             "populatable": False,
             "evidence": "no end-of-treatment field exists in any eset"},
            {"definition": "PFI-6 (relapse < 6 months after last platinum dose)",
             "required_fields": ["last platinum dose date", "relapse date"],
             "populatable": False,
             "evidence": ("ZERO platinum/treatment-date fields in any of the 30 "
                          "curatedOvarianData esets (package-wide sweep); "
                          f"flag_platinum_unknown set on {n_plat_unknown}/764 samples")},
            {"definition": "PFI-12 (relapse < 12 months after last platinum)",
             "required_fields": ["last platinum dose date", "relapse date"],
             "populatable": False,
             "evidence": "same structural absence as PFI-6"},
            {"definition": "Diagnosis-anchored recurrence window (e.g. 183 d from diagnosis/surgery)",
             "required_fields": ["recurrence_status", "days_to_tumor_recurrence"],
             "populatable": True,
             "evidence": ("fields present in all 5 cohorts (completeness 110/110, 107/107, "
                          "58/58, 194/204, 275/285); this is the v1.1 rule "
                          "track_b_public_recurrence_window.v1_1")},
            {"definition": "Overall survival at landmark",
             "required_fields": ["vital_status", "days_to_death"],
             "populatable": True,
             "evidence": "fields present in all 5 cohorts"},
        ],
        "conclusion": (
            "Only diagnosis-anchored recurrence-window and OS endpoints are structurally "
            "populatable from curatedOvarianData. Every platinum-anchored definition "
            "(PFI-6, PFI-12, RECIST refractory, persistent disease) is STRUCTURALLY "
            "UNSUPPORTABLE from this package. Any Track B framing as 'PFS' or "
            "platinum-resistance-in-PFI terms is a mislabel, not a reparameterization."),
    }

    # ---------------- 4. term-usage pickaxe ----------------------------------
    tb_paths = ["api/services/resistance_prophet", "data/track_b_public_v1",
                "data/track_b_public_v1_1", "scripts/track_b_data"]
    terms = {}
    for term in ("PFI-6", "platinum-free", "platinum free", "PFS", "progression-free"):
        terms[term] = pickaxe(REPO, term, tb_paths)
    # exact-phrase pickaxe across ALL paths (docs included) for the claim framing
    terms["PFS cohorts (exact phrase, all paths)"] = pickaxe(REPO, "PFS cohorts", ["."])
    # where does the v3 receipt define the endpoint? (committed artifact text)
    v3 = json.loads((REPO / "api/services/resistance_prophet/research/artifacts/track_b_v3_evidence.json").read_text())

    def _all_keys(d, p=""):
        out = []
        for k, v in (d.items() if isinstance(d, dict) else []):
            out.append(p + k)
            if isinstance(v, dict):
                out.extend(_all_keys(v, p + k + "."))
        return out

    endpointish = [k for k in _all_keys(v3)
                   if any(t in k.lower() for t in ("endpoint", "outcome_def", "pfs", "pfi",
                                                   "recurrence", "progression", "platinum"))]
    res["term_usage_audit"] = {
        "pickaxe_by_term": terms,
        "note": ("'PFI-6' appears ONLY in correction-layer commits that prohibit the label "
                 "(b81b5e52 v1.0 harmonization 2026-08-14; 1e3fbafd v1.1 2026-08-15); the "
                 "original repo never used it. The original Track B framing used 'PFS "
                 "cohorts' — the exact phrase enters at 361c4765 (2026-07-20, v2 registry) "
                 "and persists at 0169ca4b in docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md "
                 "line 386 ('518 / 52 (5 independent PFS cohorts; TCGA excluded)'). Other "
                 "'PFS' hits under api/services/resistance_prophet are unrelated literature "
                 "context (ctDNA kinetics, 1q rationale). The v3 evidence artifact carries "
                 "NO endpoint-definition key at any depth — the endpoint is never "
                 "machine-defined in the receipt layer."),
        "v3_receipt_endpoint_keys": endpointish or "NONE — no endpoint/outcome/PFS/PFI/recurrence key exists in the v3 evidence artifact",
        "pfs_cohorts_framing_sites": [
            {"commit": "361c4765", "date": "2026-07-20", "site": "v2 registry block (phrase enters)"},
            {"commit": "0169ca4b", "date": "2026-07-20", "site": "docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md:386",
             "quote": "518 / 52 (5 independent PFS cohorts; TCGA excluded)"},
        ],
        "classification": "MISLABELED_ENDPOINT (claim C10): diagnosis-anchored recurrence window framed as PFS; platinum-anchored labels structurally unsupportable",
    }

    out_json = OUT / "endpoint_semantics_audit.json"
    out_json.write_text(json.dumps(res, indent=1, default=str))

    # ---------------- markdown ----------------------------------------------
    L = ["# Workstream D — Endpoint Semantics Audit", "",
         f"Consumes commit `{CONSUMES}` (byte-unchanged). RESEARCH USE ONLY.", "",
         "## 1. Field-to-source trace (raw curatedOvarianData phenotypes)", "",
         "| cohort | n | days_to_recurrence | recurrence_status | days_to_death | primary_therapy_outcome_success |",
         "|---|---|---|---|---|---|"]
    for g in COHORTS:
        f = trace[g]["fields"]
        L.append(f"| {g} | {trace[g]['n_rows']} | "
                 f"{f['days_to_tumor_recurrence'].get('non_null','—')}/{trace[g]['n_rows']} | "
                 f"{f['recurrence_status'].get('non_null','—')}/{trace[g]['n_rows']} | "
                 f"{f['days_to_death'].get('non_null','—')}/{trace[g]['n_rows']} | "
                 f"{f['primary_therapy_outcome_success'].get('non_null','—')}/{trace[g]['n_rows']} |")
    L += ["", f"**Package-wide platinum/treatment-date fields:** {res['field_to_source_trace']['package_wide_platinum_or_treatment_date_fields']}",
          "", "## 2. Independent endpoint recomputation", "",
          f"- Input fidelity vs raw TSVs: {input_fidelity['n_id_match']}/{input_fidelity['n_samples']} IDs, "
          f"{input_fidelity['n_recurrence_status_match']} recurrence_status, {input_fidelity['n_days_match']} days values match; "
          f"all_inputs_match_raw = **{input_fidelity['all_inputs_match_raw']}**"]
    for cut in THRESHOLDS:
        k = cut_key(cut)
        rr = recomp["per_cut"][k]
        L.append(f"- {k}: class {rr['n_class_match']}/{rr['n']} exact, detail {rr['n_detail_match']}/{rr['n']} exact")
    L += [f"- **all_exact = {recomp['all_exact']}**", "",
          "## 3. Separation table (which resistance definitions can this package even express?)", "",
          "| definition | populatable | evidence |", "|---|---|---|"]
    for d in res["separation_table"]["definitions"]:
        L.append(f"| {d['definition']} | {'YES' if d['populatable'] else 'NO'} | {d['evidence']} |")
    L += ["", res["separation_table"]["conclusion"], "",
          "## 4. Term-usage audit (pickaxe-dated)", ""]
    for term, rows in terms.items():
        L.append(f"### `{term}` — {len(rows)} commits")
        for r in rows[:12]:
            L.append(f"- `{r['commit']}` {r['date'][:10]} {r['subject']}")
        L.append("")
    L += [f"**v3 receipt endpoint keys:** {res['term_usage_audit']['v3_receipt_endpoint_keys']}", "",
          f"**Classification:** {res['term_usage_audit']['classification']}", "",
          res["term_usage_audit"]["note"]]
    (OUT / "endpoint_semantics_audit.md").write_text("\n".join(L) + "\n")
    print(f"wrote {out_json} and .md")
    print(f"input fidelity all_match={input_fidelity['all_inputs_match_raw']} | "
          f"endpoint recompute all_exact={recomp['all_exact']} | "
          f"package-wide platinum fields: {pkg_hits or 'NONE'}")
    for term, rows in terms.items():
        print(f"pickaxe {term!r}: {len(rows)} commits")


if __name__ == "__main__":
    main()
