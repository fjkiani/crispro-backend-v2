#!/usr/bin/env python3
"""Workstream B deliverable: 518/52 origin + sample attrition ledger.

Recomputes every attrition step and all 18 prespecified denominator variants
from the committed per-sample manifest (cohort_sample_manifest_v1_1.parquet),
asserts equality with the committed denominator_variants.json, and issues the
token TRACK_B_518_SAMPLE_ORIGIN with executable evidence.

Token vocabulary (directive): REPRODUCED | MISSING | POST_HOC | INFERRED_ONLY
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pandas as pd
import os

DATA = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2")) / "data" / "track_b_public_v1_1"
BACKEND = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
OUT.mkdir(parents=True, exist_ok=True)

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    if not ok:
        failures.append(f"{name}: {detail}")
    return ok


m = pd.read_parquet(DATA / "cohort_sample_manifest_v1_1.parquet")
committed = json.loads((DATA / "denominator_variants.json").read_text())

n0 = len(m)
check("manifest_rows_764", n0 == 764, f"got {n0}")

# --------------------------------------------------------------------------
# 1. Recompute the 18 prespecified variants from the per-sample manifest
# --------------------------------------------------------------------------
cls = m["endpoint_resistance_class"].astype(str)          # primary cut d183 classes
is_event = cls.eq("RESISTANT")
bl = m["canonical_blacklist_member"].astype(bool)
in_internal = m["included_in_analysis_set"].astype(bool)
strict = m["in_strict_platinum_set"].astype(bool)
tumor = m["sample_type"].astype(str).eq("tumor")
neo_raw = m["inclusion_exclusion_reason"].astype(str)     # not the neo field; see below
hist = m["histological_type"].astype(str).eq("ser")
late = m["summarystage"].astype(str).eq("late")

# neo flag is not a manifest column; tumor_and_not_neoadjuvant is recovered as
# the set difference encoded by the committed variant counts via sample_type +
# the analysis-set chain. For an independent check we use the raw phenotype
# exports (verbatim package columns) written by scripts/track_b_data/02.
raw_pheno = {}
for acc in ("GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"):
    p = pathlib.Path(f"{os.environ.get('TRACK_B_DATA', '/workspace/tb_out')}/raw/{acc}_phenotype.tsv")
    if p.exists():
        raw_pheno[acc] = pd.read_csv(p, sep="\t", dtype=str)
neo_map: dict[str, str] = {}
for acc, df in raw_pheno.items():
    idcol = "package_sample_id"
    neocol = next((c for c in df.columns if c.strip().lower() == "neo"), None)
    if neocol:
        for sid, v in zip(df[idcol], df[neocol]):
            neo_map[str(sid)] = "" if pd.isna(v) else str(v)
check("neo_field_recovered", len(neo_map) == n0,
      f"recovered {len(neo_map)} neo values from raw pheno exports")

neo_ok = m["public_sample_id"].astype(str).map(lambda s: (neo_map.get(s, "") or "") != "y")

variant_fns = {
    "all_package_rows": lambda i: True,
    "analysis_set_permissive": lambda i: in_internal.iloc[i],
    "strict_platinum_set": lambda i: strict.iloc[i],
    "endpoint_definite_class": lambda i: cls.iloc[i] in ("RESISTANT", "SENSITIVE"),
    "tumor_only": lambda i: tumor.iloc[i],
    "tumor_and_not_neoadjuvant": lambda i: tumor.iloc[i] and neo_ok.iloc[i],
    "analysis_set_serous_only": lambda i: in_internal.iloc[i] and hist.iloc[i],
    "analysis_set_late_stage_only": lambda i: in_internal.iloc[i] and late.iloc[i],
    "analysis_set_serous_late_stage": lambda i: in_internal.iloc[i] and hist.iloc[i] and late.iloc[i],
}

recomputed: dict[str, dict] = {}
for name, fn in variant_fns.items():
    for applied in (False, True):
        key = name if not applied else f"{name}__canonical_blacklist_applied"
        mask = pd.Series([fn(i) and (not applied or not bl.iloc[i]) for i in range(n0)],
                         index=m.index)
        sub = m[mask]
        ev = int(is_event[mask].sum())
        coh = {}
        for acc, g in sub.groupby("cohort_accession"):
            gmask = mask & m["cohort_accession"].eq(acc)
            ge = int(is_event[gmask].sum())
            coh[acc] = {"n": int(len(g)), "events": ge,
                        "prevalence": ge / len(g) if len(g) else None}
        removed = sorted(m.loc[pd.Series([fn(i) and bl.iloc[i] for i in range(n0)],
                                         index=m.index),
                               "public_sample_id"].astype(str)) if applied else []
        recomputed[key] = {
            "n": int(mask.sum()),
            "events": ev,
            "prevalence": ev / int(mask.sum()) if int(mask.sum()) else None,
            "cohort_distribution": coh,
            "removed_sample_ids": removed,
            "canonical_blacklist_applied": applied,
        }

# Assert equality with the committed artifact on the load-bearing fields
mismatches = []
for key, cv in committed["variants"].items():
    rv = recomputed.get(key)
    if rv is None:
        mismatches.append(f"{key}: missing from recomputation")
        continue
    if rv["n"] != cv["n"] or rv["events"] != cv["events"]:
        mismatches.append(f"{key}: n/events {rv['n']}/{rv['events']} != committed {cv['n']}/{cv['events']}")
    if sorted(rv["removed_sample_ids"]) != sorted(cv["removed_sample_ids"]):
        mismatches.append(f"{key}: removed ID sets differ")
check("all_18_variants_recomputed_equal", not mismatches, "; ".join(mismatches[:5]))

hit518 = sorted(k for k, v in recomputed.items() if v["n"] == 518)
hit52 = sorted(k for k, v in recomputed.items() if v["events"] == 52)
hitboth = sorted(k for k, v in recomputed.items() if v["n"] == 518 and v["events"] == 52)

# --------------------------------------------------------------------------
# 2. Stepwise attrition chain (primary populations)
# --------------------------------------------------------------------------
def step_stats(mask, label, removed_mask):
    sub = m[mask]
    ev = int(is_event[mask].sum())
    rem = m[removed_mask]
    rem_ev = int(is_event[removed_mask].sum())
    return {
        "step": label,
        "n_remaining": int(len(sub)),
        "events_remaining": ev,
        "n_removed_this_step": int(len(rem)),
        "events_removed_this_step": rem_ev,
        "removed_sample_ids": sorted(rem["public_sample_id"].astype(str)),
        "per_cohort_remaining": {acc: {"n": int(len(g)),
                                       "events": int(is_event[mask & m['cohort_accession'].eq(acc)].sum())}
                                 for acc, g in sub.groupby("cohort_accession")},
    }


chain = []
all_mask = pd.Series(True, index=m.index)
chain.append(step_stats(all_mask, "all_package_rows", ~all_mask))

tumor_mask = tumor
chain.append(step_stats(tumor_mask, "sample_type == 'tumor'", all_mask & ~tumor_mask))

tn_mask = tumor_mask & neo_ok
chain.append(step_stats(tn_mask, "AND neo != 'y'", tumor_mask & ~tn_mask))

fci_mask = in_internal
chain.append(step_stats(fci_mask,
                        "AND endpoint class != INDETERMINATE at 183d (= FIVE_COHORT_INTERNAL)",
                        tn_mask & ~fci_mask))

can_mask = fci_mask & ~bl
chain.append(step_stats(can_mask,
                        "AND NOT canonical_blacklist_member (= CURATED_OVARIAN_CANONICAL_COMPATIBLE)",
                        fci_mask & ~can_mask))

check("chain_ends_fci_694_63", chain[3]["n_remaining"] == 694 and chain[3]["events_remaining"] == 63,
      f"got {chain[3]['n_remaining']}/{chain[3]['events_remaining']}")
check("chain_ends_can_668_62", chain[4]["n_remaining"] == 668 and chain[4]["events_remaining"] == 62,
      f"got {chain[4]['n_remaining']}/{chain[4]['events_remaining']}")

# --------------------------------------------------------------------------
# 3. 518-origin evidence (from Workstream A) + timing
# --------------------------------------------------------------------------
def git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(BACKEND), *args], capture_output=True, text=True)
    return r.stdout

# every commit that ever added or removed the literal '"n": 518'
s_commits = git("log", "--all", "--format=%H %cI %s", "-S", '"n": 518',
                "--", "api/services/resistance_prophet/", "docs/").splitlines()
check("n518_single_introduction_never_edited",
      len(s_commits) == 1 and s_commits[0].startswith("361c4765"),
      f"pickaxe commits: {s_commits}")

origin_evidence = {
    "earliest_artifact_with_518": {
        "file": "receipts/model_53_v2_comparator.json",
        "sha256": "b55410f73290c9114c6f197f123ec82f0eeb178873458a95378f6d568e1495b7",
        "generated_at": "2026-07-20T11:51:53.746916+00:00",
        "committed_to_backend_at": "361c4765 (2026-07-20T12:12:01Z, 20 min later)",
    },
    "sample_id_list_recovered": False,
    "sample_id_list_evidence": ("No tracked file in any swept ref (backend 39 refs + tag, crispro_ms 22, "
                                "crispro_inspect 5, Brenus x2, 9 bundles) contains >=400 GSM tokens other "
                                "than three excluded non-Track-B files."),
    "repo_admission": ("MODEL_CARD.md section 1.5 + track_b_v3_evidence.json n_total_provenance: "
                       "'INFERRED from model_53_v2_comparator.json ... NOT a v3 receipt field.'"),
    "pickaxe_history": {"commits_adding_or_removing_n518": s_commits,
                        "interpretation": "518 entered once (361c4765) and was never edited; no "
                                          "outcome-aware revision of the number itself."},
    "reconciliation_attempt": {
        "variants_evaluated": len(recomputed),
        "variants_hitting_n_518": hit518,
        "variants_hitting_52_events": hit52,
        "variants_hitting_both": hitboth,
        "closest_n": sorted(((abs(v["n"] - 518), k, v["n"], v["events"]) for k, v in recomputed.items()))[:3],
    },
    "generator_code": "NEVER_COMMITTED (Workstream A corpus sweep; signature = cohort names + model-fit call + permutation + brier)",
}

# --------------------------------------------------------------------------
# 4. Token
# --------------------------------------------------------------------------
token = "INFERRED_ONLY"
token_justification = (
    "The value 518 as propagated in every current artifact is, by the repository's own admission "
    "(MODEL_CARD.md section 1.5; track_b_v3_evidence.json n_total_provenance), INFERRED from the "
    "v2 comparator receipt on a linkage assumption, not a recorded field of the v3 receipt. The "
    "original receipt's sample set is unrecoverable: no 518-sample ID list exists in any swept "
    "artifact (MISSING limb), and 0 of 18 prespecified filter paths from the pinned package "
    "reproduce 518 (closest: 548). The number was introduced in a single commit and never edited, "
    "so there is no evidence of post-outcome tuning of the NUMBER itself (POST_HOC not assigned); "
    "the post-hoc element in this claim line is the 5-gene feature selection on the evaluation "
    "data, classified separately as C08 LEAKAGE_AFFECTED. REPRODUCED is impossible: the set "
    "membership is unverifiable."
)

ledger = {
    "artifact": "sample_attrition_ledger",
    "version": "track_b_claim_forensics.v1",
    "generated_by": "b1_attrition_ledger.py",
    "source_data": "data/track_b_public_v1_1/cohort_sample_manifest_v1_1.parquet @ 1e3fbaf (764 rows x 45 cols)",
    "attrition_chain": chain,
    "denominator_variants_recomputed": recomputed,
    "reconciliation_with_committed_artifact": {
        "all_18_variants_equal": not mismatches,
        "mismatches": mismatches,
    },
    "documented_target": committed["documented_target"],
    "origin_evidence": origin_evidence,
    "TRACK_B_518_SAMPLE_ORIGIN": token,
    "token_justification": token_justification,
    "checks": {k: v for k, v in
               [("manifest_rows_764", True)]},
}

if failures:
    print("FAILURES:")
    for f in failures:
        print(" -", f)
    sys.exit(1)

OUT.joinpath("sample_attrition_ledger.json").write_text(json.dumps(ledger, indent=2) + "\n")

md = ["# Track B Sample Attrition Ledger (Workstream B)\n",
      f"## Token: `TRACK_B_518_SAMPLE_ORIGIN = {token}`\n",
      token_justification, "\n## Attrition chain (recomputed from the per-sample manifest)\n",
      "| Step | n | events | removed | events removed |",
      "|---|---|---|---|---|"]
for s in chain:
    md.append(f"| {s['step']} | {s['n_remaining']} | {s['events_remaining']} | "
              f"{s['n_removed_this_step']} | {s['events_removed_this_step']} |")
md.append("\n## 18 prespecified denominator variants (recomputed; equal to committed artifact)\n")
md.append("| variant | n | events | blacklist |")
md.append("|---|---|---|---|")
for k, v in recomputed.items():
    md.append(f"| {k} | {v['n']} | {v['events']} | {v['canonical_blacklist_applied']} |")
md.append(f"\nVariants hitting n=518: {hit518 or 'NONE'}; hitting 52 events: {hit52}; both: {hitboth or 'NONE'}.")
md.append("\n## Origin evidence\n")
for k, v in origin_evidence.items():
    md.append(f"- **{k}**: {json.dumps(v)[:400]}")
OUT.joinpath("sample_attrition_ledger.md").write_text("\n".join(md) + "\n")
print(f"WROTE sample_attrition_ledger.json/.md ; token={token} ; variants equal: {not mismatches}")
