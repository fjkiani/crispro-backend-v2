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
    "api/services/tumor_marker_kinetics/universal_decay_fitter.py": {
        "artifact_class": "production",
        "role": (
            "first-order decay fitter: fit_first_order_decay, summarize_fit_results, "
            "legacy_crc_landmark_rate"
        ),
        "runtime_behavior_affected": True,
        "public_api_fields_affected": ["k_day"],
        "fail_closed_behavior_affected": False,
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/universal_kinetics_parser.py": {
        "artifact_class": "production",
        "role": (
            "cohort marker-frame normalization and per-patient grouping: "
            "CohortParserSpec, normalize_marker_frame, group_by_patient"
        ),
        "runtime_behavior_affected": True,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/fit_precision.py": {
        "artifact_class": "production",
        "role": (
            "per-fit precision status and leave-one-out decline-sign establishment: "
            "assign_fit_precision_status, loo_sign_establishment, "
            "released_fit_precision_receipt"
        ),
        "runtime_behavior_affected": True,
        "fail_closed_behavior_affected": True,
        "notes": (
            "The A1-RSE precision gate failed at 66.5 percent against a prespecified 80 "
            "percent, so precision status is disclosed and the percentile is withheld "
            "when the decline sign is not independently established."
        ),
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    "api/services/tumor_marker_kinetics/registry.py": {
        "artifact_class": "production",
        "role": "pinned evidence-receipt registry: AXIS_EVIDENCE_STATE_RECEIPT, PINNED_RECEIPT_PATHS",
        "runtime_behavior_affected": True,
        "fail_closed_behavior_affected": True,
        "notes": "Receipt checksums are pinned and asserted by a named test rather than recomputed.",
        "reviewer_required": "release_engineering_reviewer",
    },
    "api/services/tumor_marker_kinetics/__init__.py": {
        "artifact_class": "production",
        "role": "package export surface for the tumour-marker-kinetics subsystem",
        "runtime_behavior_affected": True,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "backend_api_reviewer",
    },
    "tests/efficacy/test_therapy_fit_axes.py": {
        "artifact_class": "test",
        "role": "existing Therapy-Fit axis tests extended for the additive prognostic axis",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "qa_test_reviewer",
    },
    "tests/fixtures/d9_survival_metric_equivalence.json": {
        "artifact_class": "fixture",
        "role": "D9 survival-metric equivalence fixture consumed by the runtime-equivalence test",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "qa_test_reviewer",
    },
    "tumor_marker_kinetics_validation/b6_bootstrap_band_stability.json": {
        "artifact_class": "artifact",
        "role": (
            "B6 band-stability gate output: FAILED, quartile-knot concordance "
            "0.6661666666666667 against a prespecified 0.90"
        ),
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": True,
        "notes": "This failed gate is the reason the categorical band is null on every path.",
        "reviewer_required": "clinical_biostatistics_reviewer",
    },
    ".gitignore": {
        "artifact_class": "config",
        "role": "ignore rules for generated validation output",
        "runtime_behavior_affected": False,
        "fail_closed_behavior_affected": False,
        "reviewer_required": "release_engineering_reviewer",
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


# Assertions the release directive requires to be stated explicitly rather than
# left implicit in the per-path records. Every value here is read from the
# committed source or from a measured command, never restated from memory.
RELEASE_ASSERTIONS: dict[str, dict] = {
    "A": {
        "frozen_artifact": {
            "path": "api/services/tumor_marker_kinetics/data/venice_psa_k_day_reference_cdf_v1.json",
            "file_sha256": "2302bfaba3acdb48dbcc731406cded140ce68169fb922ae516215bc8e80e62da",
            "content_sha256": "a1acb23232c13a4089f6eb78a426292816864b2345e4651ccf01eaa7abd9d51f",
            "n_reference": 446,
            "events": 296,
            "pinned_in": "api/services/tumor_marker_kinetics/reference_cdf.py",
            "sidecar": (
                "api/services/tumor_marker_kinetics/data/"
                "venice_psa_k_day_reference_cdf_v1.json.sha256"
            ),
            "unhashed_fields": ["content_sha256", "generated_utc"],
            "verified_by": "scripts/ci/verify_frozen_artifacts.py",
        },
        "prognostic_index_computation": {
            "path": "api/services/tumor_marker_kinetics/prognostic_index.py",
            "locked_beta_z": -0.17278419421744848,
            "form": "log hazard index equals beta_z times the z-rank of the released k_day percentile",
            "emits": "relative index only",
        },
        "serializer_and_router": {
            "serializer": "api/services/tumor_marker_kinetics/serializer.py",
            "router": "api/routers/ayesha_therapy_fit.py",
            "enforcement": (
                "the serializer raises rather than emitting a populated band, an "
                "absolute-risk field or a treatment-benefit field, and scans the "
                "assembled body for band-derived descendants and aliases"
            ),
        },
        "refusal_schema": {
            "path": "api/services/tumor_marker_kinetics/refusal_schema.py",
            "enforcement": "unknown keys rejected; percentile lineage rejected inside a refusal",
        },
        "fields_that_stay_null": {
            "categorical_band": {
                "field": "relative_prognostic_band",
                "value": None,
                "band_status": "UNSTABLE_NOT_FOR_RENDERING",
                "band_gate_pass": False,
                "reason": (
                    "the prespecified band-stability gate failed: quartile-knot "
                    "concordance 0.6661666666666667 against a required 0.90"
                ),
            },
            "absolute_risk_and_treatment_keys": [
                "score",
                "therapy_fit_score",
                "probability",
                "calibrated_probability",
                "calibrated_survival_probability",
                "calibrated_response_probability",
                "risk_score",
                "treatment_recommendation",
                "treatment_priority",
                "predicted_treatment_benefit",
            ],
            "authorizing_capability_sets_are_empty": [
                "CALIBRATED_AXIS_STATUSES",
                "ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES",
                "TREATMENT_PREDICTIVE_AXIS_STATUSES",
            ],
            "source": "api/services/tumor_marker_kinetics/models.py",
        },
        "diagnostic_classification": {
            "note": (
                "No runtime module imports any path under scripts/validation/, so D9 "
                "through D12 ship no runtime code. Their conclusions reach runtime only "
                "as frozen constants and null-by-construction fields."
            ),
            "D9": {
                "classification": "evidence_only",
                "paths": [
                    "scripts/validation/survival_metrics.py",
                    "tests/fixtures/d9_survival_metric_equivalence.json",
                ],
                "runtime_consumer": "tests/unit/test_tumor_marker_kinetics_equivalence.py",
            },
            "D10": {
                "classification": "evidence_only",
                "paths": ["scripts/validation/d10_transport_core.py"],
                "gate_state": "NOT_MET: 0 PASS, 0 CLEAR_FAIL, 8 INDETERMINATE",
                "runtime_consequence": "absolute-risk keys stay null",
            },
            "D11": {
                "classification": "evidence_only",
                "paths": ["scripts/validation/d11_functional_form_validation.py"],
            },
            "D12": {
                "classification": "evidence_only",
                "paths": [
                    "scripts/validation/d12_selection_analysis.py",
                    "scripts/validation/d12_selection_core.py",
                ],
            },
        },
        "release_contract": "CONTRACT_A_RUO_SCIENTIFIC_WITHHOLDING, 14 reasons, 13 active",
    },
    "B": {
        "cohere_collection_contract": {
            "module": "tests/test_cohere_with_key.py",
            "old_behavior_on_main": {
                "import_side_effects": [
                    "load_dotenv() at module import",
                    "banner printed to stdout at import",
                    "sys.exit(1) at module level when COHERE_API_KEY is absent",
                    "prints the first 10 characters of the key when a key is present",
                    "asyncio.run(test_cohere()) at module level, a real provider call",
                ],
                "measured_collection_absent_key": (
                    "pytest --collect-only aborts with INTERNALERROR SystemExit: 1, "
                    "return code 3, 0 tests collected"
                ),
                "real_provider_call_possible_at_collection": True,
                "credential_prefix_leaked_to_logs": True,
            },
            "new_behavior": {
                "import_side_effects": [],
                "measured_collection_absent_key": "1 test collected, return code 0",
                "measured_collection_valid_shape_key": "1 test collected, return code 0",
                "real_provider_call_possible_at_collection": False,
                "credential_prefix_leaked_to_logs": False,
                "live_call_preconditions": [
                    "key classifies as VALID_SHAPE",
                    "COHERE_LIVE_TEST equals 1",
                ],
            },
            "key_state_branches": {
                "absent": "test skips with reason COHERE_KEY_ABSENT",
                "empty_or_whitespace": "test skips with reason COHERE_KEY_EMPTY",
                "malformed": "test fails with COHERE_KEY_MALFORMED; it must not skip",
                "valid_shape_without_opt_in": "test skips with reason COHERE_LIVE_OPT_IN_REQUIRED",
                "valid_shape_with_opt_in": "the provider path executes a real call",
            },
            "hermetic_coverage": "tests/unit/test_cohere_key_harness.py, 13 tests, injected fake provider",
        }
    },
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
        "release_assertions": RELEASE_ASSERTIONS.get(args.pr, {}),
        "self_reference_caveat": (
            "This inventory cannot contain its own digest. It covers every path in the "
            "diff except itself and the SHA256SUMS file that records its digest."
        ),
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
