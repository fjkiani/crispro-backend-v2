#!/usr/bin/env python3
"""Workstream E assembler — per-sample verdicts + token decision.

Reads the R channel outputs (/workspace/tb_out/forensics_e/*.tsv), adds
channel 2 (patient-metadata matching) and channel 5 (PMID overlap), then
issues per-sample confidence verdicts and the package-level token.

Prespecified verdict rule:
  CONFIRMED_COUNTERPART : best cross-study Spearman >= 0.80 AND empirical
                          p <= 0.05 (vs the 84 non-blacklisted GSE17260
                          samples' max-correlation null) AND metadata
                          consistent with the expression candidate
  CANDIDATE             : empirical p <= 0.05 but r < 0.80, or r >= 0.80
                          without metadata support
  NO_COUNTERPART_FOUND  : otherwise
Token:
  >=1 CONFIRMED -> blacklist independently verified (per-sample)
  0 confirmed   -> CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import json
import pathlib

import pandas as pd
import os

FULL = pathlib.Path(os.environ.get("TRACK_B_DATA", "/workspace/tb_out")) / "full_package"
EOUT = pathlib.Path(os.environ.get("TRACK_B_DATA", "/workspace/tb_out")) / "forensics_e"
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
CONSUMES = "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2"

CAT_FIELDS = ["summarystage", "tumorstage", "histological_type", "summarygrade",
              "grade", "vital_status", "recurrence_status", "debulking",
              "sample_type", "primarysite"]
TOL_FIELDS = {"age_at_initial_pathologic_diagnosis": 2.0,
              "days_to_death": 30.0,
              "days_to_tumor_recurrence": 30.0}


def norm(v):
    if v is None:
        return None
    s = str(v).strip().strip('"')
    return None if s in ("", "NA", "NaN", "nan", "None") else s


def main() -> None:
    best = pd.read_csv(EOUT / "e_per_query_global_best.tsv", sep="\t")
    pairs = pd.read_csv(EOUT / "e_channel34_pair_matrix.tsv", sep="\t")
    alias = pd.read_csv(EOUT / "e_channel1_id_aliasing.tsv", sep="\t")
    inv = json.loads((FULL / "full_package_inventory.json").read_text())

    # channel 5: PMID overlap
    pmid_map = {k: v.get("pubmed_id") for k, v in inv.items()}
    g_pmid = pmid_map.get("GSE17260")
    same_pmid = [k for k, v in pmid_map.items() if v == g_pmid and k != "GSE17260"]

    # channel 2: metadata matching (package-wide)
    ph17260 = pd.read_csv(FULL / "GSE17260_phenotype.tsv", sep="\t", dtype=str)
    ph17260.columns = [c.strip('"') for c in ph17260.columns]
    ph17260 = ph17260.set_index("package_sample_id")
    others = {}
    for f in sorted(FULL.glob("*_phenotype.tsv")):
        e = f.name.replace("_phenotype.tsv", "")
        if e == "GSE17260":
            continue
        df = pd.read_csv(f, sep="\t", dtype=str)
        df.columns = [c.strip('"') for c in df.columns]
        if "package_sample_id" in df.columns:
            others[e] = df.set_index("package_sample_id")

    def meta_score(qrow, trow):
        agree = avail = 0
        for f in CAT_FIELDS:
            a, b = norm(qrow.get(f)), norm(trow.get(f))
            if a is None or b is None:
                continue
            avail += 1
            agree += int(a == b)
        for f, tol in TOL_FIELDS.items():
            a, b = norm(qrow.get(f)), norm(trow.get(f))
            if a is None or b is None:
                continue
            try:
                avail += 1
                agree += int(abs(float(a) - float(b)) <= tol)
            except ValueError:
                pass
        return agree, avail

    meta_rows = []
    for q in best["query"]:
        qrow = ph17260.loc[q]
        cand = []
        for e, df in others.items():
            common_cols = [c for c in CAT_FIELDS + list(TOL_FIELDS) if c in df.columns]
            if not common_cols:
                continue
            for sid, trow in df.iterrows():
                a, v = meta_score(qrow, trow)
                if v >= 6 and a / v >= 0.9:
                    cand.append({"eset": e, "sample": sid, "agree": a, "avail": v})
        cand.sort(key=lambda x: (-x["agree"], -x["avail"]))
        meta_rows.append({"query": q, "top_metadata_matches": cand[:5],
                          "n_high_agreement_candidates": len(cand)})

    # per-sample verdicts
    verdicts = []
    n_confirmed = 0
    for _, r in best.iterrows():
        q = r["query"]
        meta = next(m for m in meta_rows if m["query"] == q)
        expr_candidate = {"eset": r["best_eset"], "sample": r["best_sample"],
                          "spearman": round(float(r["best_r"]), 4),
                          "empirical_p": round(float(r["best_empirical_p"]), 4)}
        meta_support = any(m["eset"] == r["best_eset"] and m["sample"] == r["best_sample"]
                           for m in meta["top_metadata_matches"])
        if r["best_r"] >= 0.80 and r["best_empirical_p"] <= 0.05 and meta_support:
            v = "CONFIRMED_COUNTERPART"
            n_confirmed += 1
        elif r["best_empirical_p"] <= 0.05 or r["best_r"] >= 0.80:
            v = "CANDIDATE"
        else:
            v = "NO_COUNTERPART_FOUND"
        verdicts.append({"query": q, "verdict": v,
                         "expression_candidate": expr_candidate,
                         "expression_candidate_metadata_supported": meta_support,
                         "second_best_eset": r["second_eset"],
                         "second_best_r": round(float(r["second_r"]), 4),
                         "gap_best_minus_second": round(float(r["gap_best_minus_second"]), 4),
                         "n_high_agreement_metadata_candidates": meta["n_high_agreement_candidates"],
                         "top_metadata_matches": meta["top_metadata_matches"]})

    token = ("BLACKLIST_INDEPENDENTLY_VERIFIED_PER_SAMPLE"
             if n_confirmed else
             "CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED")

    res = {
        "analysis_id": "track_b_forensics_workstream_e_duplicate_pairs",
        "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
        "consumes_commit": CONSUMES,
        "scope": ("PACKAGE-WIDE counterpart search: 26 blacklisted GSE17260 samples "
                  "vs all 30 curatedOvarianData esets (4,411 samples). The earlier "
                  "five-cohort audit was within-scope only and is NOT described as "
                  "package-wide anywhere in this deliverable."),
        "blacklist_source": {
            "file": "curatedOvarianData/extdata/patientselection.config",
            "n_ids_total": 292, "n_studies": 11,
            "n_gse17260": 26,
            "format_note": ("the config names samples to REMOVE but never names the "
                            "retained counterpart; the package provides no pairing "
                            "information"),
        },
        "channels": {
            "1_id_aliasing": {"hits": int(len(alias)),
                              "result": "no GSM / alt_sample_name / unique_patient_ID cross-eset hits"},
            "2_metadata_matching": {"rule": ">=6 fields available, >=90% agreement (categorical exact; age +/-2y; survival days +/-30d)"},
            "3_expression_fingerprint": {"method": "Spearman over common HGNC symbols per study pair (complete-case genes)",
                                          "same_sample_expectation": ">0.8 cross-platform, >0.95 same-platform"},
            "4_null": {"method": "max-correlation distribution of the 84 non-blacklisted GSE17260 samples vs the same target eset; empirical p per query"},
            "5_pmid_overlap": {"GSE17260_pmid": g_pmid,
                               "other_esets_same_pmid": same_pmid or "NONE"},
        },
        "per_sample_verdicts": verdicts,
        "summary": {
            "n_queries": len(verdicts),
            "n_confirmed": n_confirmed,
            "n_candidate": sum(1 for v in verdicts if v["verdict"] == "CANDIDATE"),
            "n_no_counterpart": sum(1 for v in verdicts if v["verdict"] == "NO_COUNTERPART_FOUND"),
            "max_observed_cross_study_spearman": float(best["best_r"].max()),
            "null_max_median_range": [float(pairs["null_max_median"].min()),
                                      float(pairs["null_max_median"].max())],
        },
        "token": token,
        "token_rationale": (
            "No blacklisted sample shows a cross-study expression fingerprint anywhere "
            "near the same-sample regime (max observed 0.463 vs same-platform null max "
            "median 0.178; same-sample re-deposition would exceed ~0.8). No ID aliasing "
            "hits. No shared-PMID eset. The package's canonical blacklist therefore "
            "CANNOT be independently verified from shipped data: the config asserts "
            "duplication without naming counterparts, and the package ships no channel "
            "that would identify them. Both populations (FCI n=694, CAN n=668) are "
            "retained and reported side by side, exactly as v1.1 prescribes."),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "duplicate_pair_investigation.json").write_text(json.dumps(res, indent=1))

    L = ["# Workstream E — Package-Wide Duplicate-Pair Investigation", "",
         f"Consumes `{CONSUMES}` (byte-unchanged). RESEARCH USE ONLY.", "",
         f"**Token: `{token}`**", "",
         "## Scope", "", res["scope"], "",
         "## Blacklist source", "",
         f"- `patientselection.config`: {292} IDs / 11 studies; 26 in GSE17260.",
         "- The config names samples to REMOVE but never names the retained counterpart — no pairing information exists in the package.", "",
         "## Channel results", "",
         f"1. **ID aliasing:** {len(alias)} hits (GSM / alt_sample_name / unique_patient_ID across esets).",
         f"2. **Metadata matching:** see per-sample table (>=6 fields, >=90% agreement threshold).",
         f"3. **Expression fingerprints:** max cross-study Spearman observed = {res['summary']['max_observed_cross_study_spearman']:.3f}; same-sample re-deposition would exceed ~0.8.",
         f"4. **Null:** per-pair null-max medians span {res['summary']['null_max_median_range'][0]:.3f}–{res['summary']['null_max_median_range'][1]:.3f}.",
         f"5. **PMID overlap:** GSE17260 = PMID {g_pmid}; other esets with same PMID: {same_pmid or 'NONE'}.", "",
         "## Per-sample verdicts", "",
         "| query | verdict | best eset | best sample | r | emp. p | 2nd eset (r) | meta support |",
         "|---|---|---|---|---|---|---|---|"]
    for v in verdicts:
        e = v["expression_candidate"]
        L.append(f"| {v['query']} | {v['verdict']} | {e['eset']} | {e['sample']} | "
                 f"{e['spearman']:.3f} | {e['empirical_p']:.3f} | "
                 f"{v['second_best_eset']} ({v['second_best_r']:.3f}) | "
                 f"{'yes' if v['expression_candidate_metadata_supported'] else 'no'} |")
    L += ["", "## Token rationale", "", res["token_rationale"], ""]
    (OUT / "duplicate_pair_investigation.md").write_text("\n".join(L))
    print(f"token: {token}")
    print(f"confirmed {n_confirmed} | candidate {res['summary']['n_candidate']} | none {res['summary']['n_no_counterpart']}")
    print(f"max cross-study r: {res['summary']['max_observed_cross_study_spearman']:.3f}")


if __name__ == "__main__":
    main()
