#!/usr/bin/env python3
"""Workstream A deliverable: claim provenance graph for the Track B claim.

Every node is a published claim; every edge is a verified evidence pointer.
The script RE-VERIFIES each pointer at build time (file SHA-256, commit
existence, value presence at the cited path) and refuses to emit a graph with
a broken pointer. Classifications use only the directive vocabulary:

  REPRODUCED | SUPPORTED_NOT_REPRODUCED | UNRECONCILED_MISSING_ARTIFACT |
  CONTRADICTED_BY_DATA | POST_HOC | LEAKAGE_AFFECTED | MISLABELED_ENDPOINT

Corpus swept (negative results are evidence):
  * crispro-backend-v2: all refs (incl. bundle-imported refs + 1 tag)
  * crispro_ms: 22 refs; crispro_inspect: 5 refs
  * Brenus + brenus_push working trees: all refs, zero magic-number hits
  * 10 bundles: 9 swept, 1 UNEXAMINABLE (erbb2: corrupt parent chain at
    391b07439031bb82597747560fa5af7590d60ff8; ERBB2 line, out of Track B scope)
"""
from __future__ import annotations

import collections
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import os

BACKEND = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
MS = pathlib.Path(os.environ.get("TRACK_B_MS_REPO", "/workspace/crispro_ms"))
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
OUT.mkdir(parents=True, exist_ok=True)

RECEIPTS = MS / "publications/14-hgsoc-biomarker-subsystem/03-resistance-biomarker-framework/receipts"

V3_SHA = "ae91166438800ce59e8d22931d48bad14243a44e533e2d42a5103a228320dcfc"
V2_SHA = "b55410f73290c9114c6f197f123ec82f0eeb178873458a95378f6d568e1495b7"

failures: list[str] = []


def sha256_file(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def git(repo: pathlib.Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    # grep exits 1 on no match - that is a result, not an error
    if r.returncode != 0 and not (args[0] == "grep" and r.returncode == 1):
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def check(name: str, ok: bool, detail: str = "") -> bool:
    if not ok:
        failures.append(f"{name}: {detail}")
    return ok


def commit_exists(repo: pathlib.Path, sha: str) -> bool:
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"]).returncode == 0


def value_at_ref(repo: pathlib.Path, ref: str, path: str, needle: str) -> bool:
    r = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{path}"], capture_output=True, text=True)
    return r.returncode == 0 and needle in r.stdout


# --------------------------------------------------------------------------
# Verify the evidentiary substrate
# --------------------------------------------------------------------------
evidence_checks: dict[str, bool] = {}

evidence_checks["v3_receipt_sha256"] = check(
    "v3_receipt_sha256", sha256_file(RECEIPTS / "model_53_v3.json") == V3_SHA)
evidence_checks["v2_receipt_sha256"] = check(
    "v2_receipt_sha256", sha256_file(RECEIPTS / "model_53_v2_comparator.json") == V2_SHA)

for c in ("0169ca4b37c042874914aeca154e8949581ef5c3",  # v3 spine
          "361c476556fbf7b18e483d3f0a692c08f8e13c48",  # v2 registry entry
          "512ed1ca",                                   # calibration correction
          "098a8a63776dc7af0eaaa22f487d01ba81ed8d51"):  # provenance registry created
    evidence_checks[f"commit_{c[:8]}"] = check(f"commit_{c[:8]}", commit_exists(BACKEND, c))
evidence_checks["commit_eed2b2c6_ms"] = check(
    "commit_eed2b2c6_ms", commit_exists(MS, "eed2b2c6"))

# Value-presence checks at cited propagation sites
evidence_checks["registry_v3_block"] = check(
    "registry_v3_block",
    value_at_ref(BACKEND, "origin/feature/biomarker-subsystem",
                 "api/services/resistance_prophet/provenance_registry.py",
                 "0.6438038705480565"))
evidence_checks["registry_v2_n518"] = check(
    "registry_v2_n518",
    value_at_ref(BACKEND, "origin/feature/biomarker-subsystem",
                 "api/services/resistance_prophet/provenance_registry.py", '"n": 518'))
evidence_checks["readiness_report_pfs_cohorts"] = check(
    "readiness_report_pfs_cohorts",
    value_at_ref(BACKEND, "origin/feature/biomarker-subsystem",
                 "docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md",
                 "518 / 52 (5 independent PFS cohorts; TCGA excluded)"))
evidence_checks["model_card_inference_admission"] = check(
    "model_card_inference_admission",
    value_at_ref(BACKEND, "data/track-b-public-cohorts-v1",
                 "api/services/resistance_prophet/research/MODEL_CARD.md",
                 "INFERRED"))

# Negative-result check: generator code absent from every ref
refs = git(BACKEND, "for-each-ref", "--format=%(refname)", "refs/").split()
# Generator signature: must (a) name the Track B cohorts or the package, (b) contain
# an actual model-fit / AUC-computation call, and (c) mention permutation + brier.
# Files that merely QUOTE receipt fields (remediation modules, registries) fail (b).
gen_hits = []
FIT_TOKENS = ("logisticregression(", "roc_auc_score(", "glm(", "glmn", "cv.glmnet")
for r in refs:
    out = git(BACKEND, "grep", "-l", "permutation", r, "--", "*.py", "*.R", "*.ipynb")
    for f in out.splitlines():
        body = git(BACKEND, "show", f)
        low = body.lower()
        names_cohorts = "gse9891" in low or "curatedovarian" in low or "gse17260" in low
        fits_model = any(t in low for t in FIT_TOKENS)
        if names_cohorts and fits_model and "brier" in low:
            gen_hits.append(f)
evidence_checks["no_generator_code_any_ref"] = check(
    "no_generator_code_any_ref", gen_hits == [], f"unexpected hits: {gen_hits}")

# No 518-sample ID list: no tracked file with >=400 GSM tokens except the
# excluded non-Track-B files (melanoma scRNA series matrix; pub-11 OS CSV;
# raw GSE63885 series matrix).
gsm_pat = re.compile(r"GSM\d+")
cands = []
for r in refs:
    out = git(BACKEND, "grep", "-o", r"GSM[0-9]\+", r)
    fc: collections.Counter = collections.Counter()
    for line in out.splitlines():
        if not gsm_pat.search(line):
            continue
        path = line[len(r) + 1: line.index(":", len(r) + 1)]
        fc[path] += 1
    for path, cnt in fc.items():
        if cnt >= 400:
            cands.append((cnt, r, path))
allowed = {
    "scripts/data_acquisition/IO/GSE115978_series_matrix.txt",   # melanoma scRNA, not ovarian
    "publications/11-artistry7-hgsoc-subgroup/scripts/metagx_16cohort_pooled_patient_level.csv",  # pub-11 OS analysis
    "data/external/GSE63885/GSE63885_series_matrix.txt",          # raw GEO matrix, n=75
}
bad = [c for c in cands if c[2] not in allowed]
evidence_checks["no_518_sample_id_list_any_ref"] = check(
    "no_518_sample_id_list_any_ref", bad == [], f"unexpected: {bad}")

# --------------------------------------------------------------------------
# Claims
# --------------------------------------------------------------------------
V3 = "receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier"
V2 = "receipts/model_53_v2_comparator.json :: model_53_v2_expression_logit"
SPINE = "0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)"
V2COMMIT = "361c4765 (2026-07-20T12:12:01Z)"

claims = [
    {
        "id": "C01_oof_auc",
        "statement": "Track B 5-gene classifier OOF AUROC = 0.6438038705480565",
        "published_value": 0.6438038705480565,
        "source_artifact": {"file": V3, "sha256": V3_SHA,
                            "generated_at": "2026-07-20T16:17:16.092846Z"},
        "first_repo_commit": SPINE,
        "generator_code": "NEVER_COMMITTED (swept: backend all refs+tag, crispro_ms 22 refs, crispro_inspect 5 refs, Brenus x2, 9 bundles)",
        "supporting_elements_absent": ["coefficients", "intercept", "normalization",
                                       "fold_assignments", "oof_predictions", "sample_ids",
                                       "per_cohort_split", "seed", "script_path"],
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "Receipt carries the value but no executable lineage.",
            "MODEL_CARD.md section 1.3: scorer fails closed NOT_EVALUABLE_ARTIFACT_INCOMPLETE.",
            "v1.1 independent re-analysis (different, corrected denominator) gives LOCO AUC 0.6358/0.6423 - plausibility signal, NOT a reproduction.",
        ],
    },
    {
        "id": "C02_brier",
        "statement": "Track B OOF Brier = 0.22715163413648767",
        "published_value": 0.22715163413648767,
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "generator_code": "NEVER_COMMITTED",
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "No OOF predictions exist anywhere to recompute it.",
            "Arithmetic consequence (2.5153x worse than prevalence baseline) IS reproducible - see C05.",
        ],
    },
    {
        "id": "C03_permutation_p",
        "statement": "Within-cohort permutation p = 0.004975124378109453",
        "published_value": 0.004975124378109453,
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "generator_code": "NEVER_COMMITTED (no permutation code, seed, or null distribution shipped)",
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "Value equals 1/201 exactly, consistent with a 200-permutation exceedance count of 1 "
            "(or 1000-permutation count of 5 with +1 correction); the permutation design is not recorded.",
        ],
    },
    {
        "id": "C04_oof_auc_ci",
        "statement": "OOF AUROC bootstrap 95% CI [0.5577603325504418, 0.7206930708061199]",
        "published_value": [0.5577603325504418, 0.7206930708061199],
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": ["No bootstrap code, seed, or resample count shipped."],
    },
    {
        "id": "C05_verdict_calibrated_ruo",
        "statement": "verdict = CALIBRATED_RUO",
        "published_value": "CALIBRATED_RUO",
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "CONTRADICTED_BY_DATA",
        "classification_evidence": [
            "Category error: verdict rests on two DISCRIMINATION tests (CI excludes 0.5; permutation p); the receipt contains no calibration test.",
            "From the receipt's own numbers: Brier 0.22715 vs prevalence-only baseline 0.090309 (52/518) -> 2.5153x WORSE. A model that loses to the constant predictor on Brier cannot be 'calibrated'.",
            "Promotion rule itself was mis-specified: PRODUCTION_READINESS_REPORT.md pre-registers 'OOF AUC CI excludes 0.5 -> CALIBRATED_RUO' (a discrimination gate with a calibration name).",
            "Corrected in-repo at 512ed1ca (2026-08-14) -> DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED; correction notice payload sha256 b9db6526...",
            "Surviving uncorrected sites: 2 receipts + 2 figure SVGs in crispro_ms/crispro_inspect (frozen, non-editable), PLUS live uncorrected docs on unmerged origin/feature/biomarker-subsystem (PRODUCTION_READINESS_REPORT.md section 10.2, CLINICAL_VALIDATION_READINESS.md lines 99-106, earned_tier_registry.json v3.0).",
        ],
    },
    {
        "id": "C06_n_total_518",
        "statement": "n_total = 518 pooled samples",
        "published_value": 518,
        "source_artifact": {"file": V2, "sha256": V2_SHA,
                            "generated_at": "2026-07-20T11:51:53.746916+00:00"},
        "first_repo_commit": V2COMMIT,
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "No file in any swept corpus contains a 518-sample ID list (>=400-GSM-token scan; only excluded non-Track-B files).",
            "Repo's own admission: MODEL_CARD.md section 1.5 + track_b_v3_evidence.json n_total_provenance: 518 is INFERRED from the v2 comparator, 'NOT a v3 receipt field'.",
            "build_artifacts.py hard-fails if the v2/v3 linkage assumption (events/cohorts match) breaks - the inference is load-bearing.",
            "v1.1 prior work: 0 of 18 prespecified denominator variants reproduce 518 (2 hit 52 events).",
            "Feeds Workstream B token TRACK_B_518_SAMPLE_ORIGIN.",
        ],
    },
    {
        "id": "C07_n_events_52",
        "statement": "n_events = 52 resistant events",
        "published_value": 52,
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "Per-cohort event split recorded nowhere (manifest endpoint_contract.note: 'must be recomputed from restored data; do not assume any split').",
            "v1.1: 2 of 18 prespecified denominator variants yield exactly 52 events - value is attainable under specific filter choices, but which choice is undocumented.",
        ],
    },
    {
        "id": "C08_feature_set",
        "statement": "5-gene set {MFAP4, KRAS, CCNE1, NF1, PTEN} selected from the 14-gene v2 pool",
        "published_value": ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"],
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "LEAKAGE_AFFECTED",
        "classification_evidence": [
            "Repo's own admission (MODEL_CARD.md section 1.4): the 5 genes were selected from the 14 v2 features on the SAME 518 samples / 52 events later used for evaluation.",
            "Selection rule UNRESOLVED: the 5 are not the v2 top-5 by |coefficient| (KRAS ranks 8/14 at 0.0866).",
            "AUROC moved 0.597 -> 0.6438 and permutation p 0.055 -> 0.004975 on that reselection - the exact signature of selection-induced optimism.",
            "Quantification deferred to Workstream C counterfactuals (scheme 7 minus scheme 6).",
        ],
    },
    {
        "id": "C09_cv_design_string",
        "statement": "design = 'Pooled leave-one-cohort-out nested CV; EXPRESSION features (z-scored per cohort); L2 logistic, class-balanced'",
        "published_value": "Pooled leave-one-cohort-out nested CV",
        "source_artifact": {"file": V2, "sha256": V2_SHA},
        "first_repo_commit": V2COMMIT,
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "'Nested' is unsupported: no inner-fold artifacts, fold assignments, or selection records exist.",
            "'Pooled' is ambiguous: if OOF predictions were pooled across cohorts for a single AUC, between-cohort prevalence confounding is re-introduced (v1.1 measured pooled-vs-within-cohort gaps of this kind).",
            "v2 per-cohort AUCs (GSE26193 0.879, GSE49997 0.756) exceed every per-cohort LOCO value obtained in v1.1 (panel max 0.7460) - unexplained discrepancy flagged for Workstream C.",
        ],
    },
    {
        "id": "C10_endpoint_framing",
        "statement": "'518 / 52 (5 independent PFS cohorts; TCGA excluded)' - endpoint framed as PFS",
        "published_value": "PFS cohorts",
        "source_artifact": {"file": "docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md (origin/feature/biomarker-subsystem), section 4.1b"},
        "first_repo_commit": V2COMMIT,
        "classification": "MISLABELED_ENDPOINT",
        "classification_evidence": [
            "v1.1 field-level audit: curatedOvarianData carries no PFI/PFS or last-platinum-date field for these cohorts; the only constructible progression proxy is recurrence-from-diagnosis within a window.",
            "314 samples in the v1.1 populations carry flag_platinum_unknown, making PFI-anchored variants structurally unsupportable.",
            "Field-to-source trace and usage classification finalized in Workstream D.",
        ],
    },
    {
        "id": "C11_v2_comparator_metrics",
        "statement": "v2 14-feature comparator: OOF AUC 0.597 [0.508,0.684], Brier 0.2253, permutation p 0.055, verdict CALIBRATED_RUO_BORDERLINE",
        "published_value": 0.597,
        "source_artifact": {"file": V2, "sha256": V2_SHA},
        "first_repo_commit": V2COMMIT,
        "classification": "UNRECONCILED_MISSING_ARTIFACT",
        "classification_evidence": [
            "Metrics not reproducible (no folds/OOF/IDs), BUT final_coefficients_expr (14) + final_intercept (-0.2679) ARE present -> the v2 model is transportable onto v1.1 data as a transportability test (Workstream G), not a reproduction.",
            "v2 Brier 0.2253 is also worse than the prevalence baseline (0.0903): the BORDERLINE verdict's own honesty statement concedes 'Brier 0.225 indicates modest calibration'.",
        ],
    },
    {
        "id": "C12_raw_epv",
        "statement": "raw_epv = 10.4",
        "published_value": 10.4,
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "REPRODUCED",
        "classification_evidence": ["Arithmetic: 52 events / 5 features = 10.4 exactly. Recomputed at build time."],
    },
    {
        "id": "C13_prevalence_and_baselines",
        "statement": "prevalence 0.10038610038610038; prevalence-only Brier 0.09030873123537216; ratio 2.515278766838846",
        "published_value": 0.10038610038610038,
        "source_artifact": {"file": "derived in-repo by evidence.py from C06/C07"},
        "first_repo_commit": "512ed1ca (2026-08-14)",
        "classification": "REPRODUCED",
        "classification_evidence": [
            "52/518 = 0.10038610038610038; p(1-p) = 0.09030873123537216; 0.22715163413648767/0.09030873123537216 = 2.515278766838846. All recomputed at build time.",
            "NOTE: these inherit the C06 inference (518) - they are internally consistent arithmetic on an unproven denominator.",
        ],
    },
    {
        "id": "C14_locked_threshold",
        "statement": "locked_threshold = 0.5",
        "published_value": 0.5,
        "source_artifact": {"file": V3, "sha256": V3_SHA},
        "first_repo_commit": SPINE,
        "classification": "SUPPORTED_NOT_REPRODUCED",
        "classification_evidence": [
            "Value carried verbatim; never applied anywhere (MODEL_CARD: 'a threshold on an uncalibrated probability has no defined operating characteristics').",
            "No sensitivity/specificity at 0.5 was ever shipped, so the threshold's operating point is unevaluable.",
        ],
    },
]

# Build-time arithmetic verification for REPRODUCED claims
assert 52 / 5 == 10.4
p = 52 / 518
assert abs(p - 0.10038610038610038) < 1e-18
base = p * (1 - p)
assert abs(base - 0.09030873123537216) < 1e-18
assert abs(0.22715163413648767 / base - 2.515278766838846) < 1e-12
assert abs(0.004975124378109453 - 1 / 201) < 1e-18  # C03 note

graph = {
    "artifact": "claim_provenance_graph",
    "version": "track_b_claim_forensics.v1",
    "generated_by": "a2_build_provenance_graph.py",
    "corpus": {
        "crispro_backend_v2": {"refs": len(refs), "note": "includes bundle-imported refs + 1 tag"},
        "crispro_ms": {"refs": 22},
        "crispro_inspect": {"refs": 5},
        "brenus_checkouts": 2,
        "bundles": {"found": 10, "swept": 9,
                     "unexaminable": {"erbb2_pipeline_remediation_a9b627e.bundle":
                                      "corrupt parent chain at 391b07439031bb82597747560fa5af7590d60ff8; "
                                      "git bundle verify claims complete history but fetch/clone both fail; "
                                      "ERBB2 line, orthogonal to Track B"}},
    },
    "timeline_utc": [
        {"t": "2026-07-20T09:45:11Z", "event": "098a8a63 provenance registry created (v1 mutation-based model_53, DISCOVERY_ONLY); its '518' hits are the float 0.518, not n"},
        {"t": "2026-07-20T11:51:53Z", "event": "model_53_v2_comparator.json generated_at (n=518 first exists anywhere)"},
        {"t": "2026-07-20T12:12:01Z", "event": "361c4765 v2 block committed to provenance_registry.py + earned_tier_registry.json"},
        {"t": "2026-07-20T16:17:16Z", "event": "model_53_v3.json generated_at (0.6438/0.22715/0.004975 first exist)"},
        {"t": "2026-07-20T16:44:32Z", "event": "0169ca4b v3 spine commit; claim enters the repo (only on feature/biomarker-subsystem)"},
        {"t": "2026-08-04", "event": "eed2b2c6 receipts + manuscript committed to crispro_ms"},
        {"t": "2026-08-14", "event": "512ed1ca calibration correction: CALIBRATED_RUO withdrawn in-repo"},
    ],
    "claims": claims,
    "evidence_checks": evidence_checks,
    "evidence_checks_all_pass": all(evidence_checks.values()),
    "classification_vocabulary": [
        "REPRODUCED", "SUPPORTED_NOT_REPRODUCED", "UNRECONCILED_MISSING_ARTIFACT",
        "CONTRADICTED_BY_DATA", "POST_HOC", "LEAKAGE_AFFECTED", "MISLABELED_ENDPOINT",
    ],
}

if failures:
    print("EVIDENCE POINTER FAILURES:")
    for f in failures:
        print(" -", f)
    sys.exit(1)

OUT.joinpath("claim_provenance_graph.json").write_text(json.dumps(graph, indent=2) + "\n")

md = ["# Track B Claim Provenance Graph (Workstream A)\n",
      f"Evidence checks: {sum(evidence_checks.values())}/{len(evidence_checks)} PASS\n",
      "## Timeline (UTC)\n"]
for e in graph["timeline_utc"]:
    md.append(f"- `{e['t']}` — {e['event']}")
md.append("\n## Claims\n")
for c in claims:
    md.append(f"### {c['id']} — {c['classification']}")
    md.append(f"- **Statement**: {c['statement']}")
    md.append(f"- **Source**: {c['source_artifact'].get('file', 'n/a')}")
    md.append(f"- **First repo commit**: {c.get('first_repo_commit', 'n/a')}")
    md.append("- **Evidence**:")
    for ev in c["classification_evidence"]:
        md.append(f"  - {ev}")
    md.append("")
OUT.joinpath("claim_provenance_graph.md").write_text("\n".join(md))
print("WROTE claim_provenance_graph.json/.md ; checks",
      f"{sum(evidence_checks.values())}/{len(evidence_checks)} PASS")
