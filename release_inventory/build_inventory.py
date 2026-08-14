#!/usr/bin/env python3
"""Generate the machine-readable change inventory for a Zeta-Core v4 review branch.

One record per changed path, classified by artifact class and by the review
questions that actually gate this release: does the change alter runtime
behavior, does it touch a public API field, does it touch fail-closed behavior,
does it add a dependency, and who must review it.

Curated annotations are keyed by exact path. Paths without a curated entry fall
back to structural classification by location, and are marked
``curated: false`` so a reviewer can see which records are rule-derived.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pathlib
import subprocess

CHANGE_KIND = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed"}

CURATED: dict[str, dict] = {
    "api/services/tumor_marker_kinetics/data/venice_psa_k_day_reference_cdf_v1.json": {
        "artifact_class": "artifact",
        "role": "frozen reference CDF artifact: n=446 week-15 survivors, 296 events",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["reference_artifact_sha256", "reference_artifact_version"],
        "fail_closed_behavior_affected": True,
        "notes": (
            "File and content digests are pinned in reference_cdf.py and in a committed "
            ".sha256 sidecar; a mismatch must refuse the request rather than degrade."
        ),
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/data/venice_psa_k_day_reference_cdf_v1.json.sha256": {
        "artifact_class": "artifact",
        "role": "committed checksum sidecar for the frozen reference CDF",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": True,
        "reviewer_required": "release_engineering_reviewer",
    },
    "api/services/tumor_marker_kinetics/reference_cdf.py": {
        "artifact_class": "production",
        "role": "artifact loader and checksum enforcement for the frozen CDF",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["reference_artifact_sha256"],
        "fail_closed_behavior_affected": True,
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/prognostic_index.py": {
        "artifact_class": "production",
        "role": "continuous PSA prognostic-index computation (z-rank, log-hazard index)",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": [
            "k_day",
            "percentile",
            "z_rank",
            "log_hazard_index",
            "relative_hazard_multiplier",
            "relative_prognostic_band",
        ],
        "fail_closed_behavior_affected": True,
        "notes": (
            "Emits a relative index only. The categorical band is constructed null on "
            "every path because the prespecified band-stability gate failed "
            "(quartile-knot concordance 0.6662 against a required 0.90)."
        ),
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/serializer.py": {
        "artifact_class": "production",
        "role": "response serializer and prohibited-field enforcement",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": [
            "relative_prognostic_band",
            "band_status",
            "band_gate_pass",
            "absolute_risk_calibrated",
            "exploratory_band_definition",
        ],
        "fail_closed_behavior_affected": True,
        "notes": (
            "Raises rather than serializes when a categorical band, an absolute-risk "
            "field or a treatment-benefit field is populated, and scans the assembled "
            "body for band-derived descendants and aliases."
        ),
        "reviewer_required": "backend_api_reviewer",
    },
    "api/services/tumor_marker_kinetics/refusal_schema.py": {
        "artifact_class": "production",
        "role": "typed refusal schema with an explicit key allow-list",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["refusal_reason", "refusal_block", "refusal_receipt"],
        "fail_closed_behavior_affected": True,
        "notes": "Rejects unknown keys and any percentile-lineage value inside a refusal.",
        "reviewer_required": "backend_api_reviewer",
    },
    "api/services/tumor_marker_kinetics/models.py": {
        "artifact_class": "production",
        "role": "typed models plus the capability sets that would authorize absolute risk",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["reference_artifact_sha256", "fail_closed_keys"],
        "fail_closed_behavior_affected": True,
        "notes": (
            "The status sets that would permit an absolute survival probability or a "
            "treatment-benefit score are deliberately empty."
        ),
        "reviewer_required": "backend_api_reviewer",
    },
    "api/routers/ayesha_therapy_fit.py": {
        "artifact_class": "production",
        "role": "HTTP router surfacing the prognostic block on the Therapy-Fit response",
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["prognostic", "axes", "fail_closed_keys"],
        "fail_closed_behavior_affected": True,
        "reviewer_required": "backend_api_reviewer",
    },
    "api/services/synthetic_lethality/v3_contract/translate.py": {
        "artifact_class": "production",
        "role": "v3 contract translation touched by the additive axis change",
        "runtime_behavior_affected": True,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "backend_api_reviewer",
    },
    "tests/test_cohere_with_key.py": {
        "artifact_class": "test",
        "role": "Cohere live-key integration module, collection-safe harness",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": False,
        "notes": (
            "Old behavior: module-level credential handling aborted collection for some "
            "key states. New behavior: collection always succeeds; the live probe is a "
            "single explicitly marked test that skips only for an absent or empty key, "
            "fails for a malformed key, and reaches the provider path only when the key "
            "is validly shaped and the live flag is set."
        ),
        "reviewer_required": "qa_test_reviewer",
    },
    "tests/unit/test_cohere_key_harness.py": {
        "artifact_class": "test",
        "role": "hermetic contract tests for the four key states and for collection safety",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": False,
        "notes": (
            "Key-state branches covered: absent, empty or whitespace, malformed, and "
            "validly shaped. The validly shaped path is exercised against an injected "
            "fake provider, so no real provider call occurs at import or collection."
        ),
        "reviewer_required": "qa_test_reviewer",
    },
}

EVIDENCE_ONLY_SCRIPTS = {
    "scripts/validation/d10_transport_core.py": "D10 absolute-risk transport, evidence-only",
    "scripts/validation/d11_functional_form_validation.py": "D11 functional form, evidence-only",
    "scripts/validation/d12_selection_analysis.py": "D12 selection bias, evidence-only",
    "scripts/validation/d12_selection_core.py": "D12 selection bias core, evidence-only",
    "scripts/validation/d5_runtime_equivalence.py": "D5 runtime equivalence, evidence-only",
    "scripts/validation/survival_metrics.py": "D9 survival metrics used by D10, evidence-only",
    "scripts/validation/b6_bootstrap_band_stability.py": "B6 band-stability gate, evidence-only",
    "scripts/validation/qualify_zeta_d10_d11_d12.py": "diagnostic qualifier, evidence-only",
    "scripts/validation/verify_zeta_core_delivery.py": "delivery manifest verifier, evidence-only",
    "scripts/validation/retire_zeta_delivery_report.py": "report retirement tool, evidence-only",
    "scripts/generate_venice_psa_reference_cdf.py": "reference CDF generator, evidence-only",
}


def structural_class(path: str) -> tuple[str, bool, str]:
    if path.startswith(".github/"):
        return "ci", False, "release_engineering_reviewer"
    if path.startswith("ci/"):
        return "ci", False, "release_engineering_reviewer"
    if path.startswith("scripts/ci/"):
        return "ci", False, "release_engineering_reviewer"
    if path.startswith("release_inventory/"):
        return "report", False, "release_engineering_reviewer"
    if path.startswith("scripts/"):
        return "script_evidence_only", False, "clinical_biostatistics_reviewer"
    if path.startswith("tests/fixtures/"):
        return "fixture", False, "qa_test_reviewer"
    if path.startswith("tests/"):
        return "test", False, "qa_test_reviewer"
    if path.startswith("api/"):
        return "production", True, "backend_api_reviewer"
    if path.startswith("tumor_marker_kinetics_validation/"):
        return "artifact", False, "clinical_biostatistics_reviewer"
    return "config", False, "release_engineering_reviewer"


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=pathlib.Path, required=True)
    parser.add_argument("--pr", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--base", default="main")
    parser.add_argument("--head", required=True)
    parser.add_argument("--frozen-source-commit", required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    args = parser.parse_args()

    base_sha = git(args.repo, "rev-parse", args.base)
    head_sha = git(args.repo, "rev-parse", args.head)
    head_tree = git(args.repo, "rev-parse", f"{args.head}^{{tree}}")

    records = []
    for line in git(args.repo, "diff", "--name-status", base_sha, head_sha).splitlines():
        parts = line.split("\t")
        status, path = parts[0], parts[-1]
        klass, runtime, reviewer = structural_class(path)
        record = {
            "path": path,
            "change": CHANGE_KIND.get(status[0], status),
            "artifact_class": klass,
            "runtime_behavior_affected": runtime,
            "public_api_fields_affected": [],
            "fail_closed_behavior_affected": False,
            "dependency_added": [],
            "reviewer_required": reviewer,
            "curated": False,
        }
        if path in EVIDENCE_ONLY_SCRIPTS:
            record["role"] = EVIDENCE_ONLY_SCRIPTS[path]
            record["runtime_behavior_affected"] = False
            record["curated"] = True
        if path in CURATED:
            record.update(CURATED[path])
            record["curated"] = True
        records.append(record)

    payload = {
        "pr": args.pr,
        "title": args.title,
        "base_branch": args.base,
        "base_sha": base_sha,
        "head_ref": args.head,
        "head_sha": head_sha,
        "head_tree": head_tree,
        "frozen_source_commit": args.frozen_source_commit,
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "record_count": len(records),
        "dependency_additions_total": sorted(
            {dep for record in records for dep in record["dependency_added"]}
        ),
        "records": sorted(records, key=lambda record: record["path"]),
    }
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    print(f"{args.out.name}: {len(records)} records, sha256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
