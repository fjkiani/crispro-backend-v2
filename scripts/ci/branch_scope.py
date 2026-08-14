#!/usr/bin/env python3
"""Decide, fail-closed, which subsystems exist on the checked-out ref.

The two review branches for this release carry disjoint feature content: the PSA
tumour-marker-kinetics subsystem lives on one, the Cohere key harness on the
other. Both branches carry a byte-identical workflow so the two pull requests do
not conflict textually, which means every job must be able to answer "is my
subsystem present on this ref?" without guessing.

The answer is deliberately all-or-nothing. A subsystem is IN SCOPE only when
every required path for it exists, and OUT OF SCOPE only when every required
path is missing. Any partial state is an incoherent tree and exits non-zero
rather than letting a job quietly test half a feature.

Out-of-scope is recorded explicitly in the job log and in the step output, so a
skipped job is visibly "this feature is not on this branch" and never "the tests
could not be found".

Usage:
  branch_scope.py --subsystem psa
  branch_scope.py --subsystem cohere
  branch_scope.py --all
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

SUBSYSTEMS: dict[str, tuple[str, ...]] = {
    "psa": (
        "api/services/tumor_marker_kinetics/__init__.py",
        "api/services/tumor_marker_kinetics/prognostic_index.py",
        "api/services/tumor_marker_kinetics/reference_cdf.py",
        "api/services/tumor_marker_kinetics/refusal_schema.py",
        "api/services/tumor_marker_kinetics/serializer.py",
        "api/services/tumor_marker_kinetics/data/venice_psa_k_day_reference_cdf_v1.json",
        "api/services/tumor_marker_kinetics/data/venice_psa_k_day_reference_cdf_v1.json.sha256",
        "tests/unit/test_venice_psa_reference_cdf.py",
        "tests/unit/test_tumor_marker_kinetics_contract.py",
        "tests/unit/test_tumor_marker_kinetics_router.py",
        "tests/unit/test_prostate_prognostic_index.py",
        "tests/unit/test_prognostic_direction_negative.py",
        "tests/unit/test_refusal_schema_lineage.py",
        "tests/unit/test_contract_a_release.py",
        "tests/unit/test_audit_correction_d13.py",
    ),
    # tests/test_cohere_with_key.py exists on main as well, so it cannot be the
    # discriminator; the harness module is what the Cohere pull request adds.
    "cohere": ("tests/unit/test_cohere_key_harness.py",),
}


def evaluate(subsystem: str, root: Path) -> dict:
    required = SUBSYSTEMS[subsystem]
    present = [p for p in required if (root / p).exists()]
    missing = [p for p in required if not (root / p).exists()]
    if present and missing:
        state = "INCOHERENT"
    elif present:
        state = "IN_SCOPE"
    else:
        state = "OUT_OF_SCOPE"
    return {
        "subsystem": subsystem,
        "state": state,
        "in_scope": state == "IN_SCOPE",
        "required_paths": list(required),
        "present_paths": present,
        "missing_paths": missing,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--subsystem", choices=sorted(SUBSYSTEMS))
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()

    if not args.subsystem and not args.all:
        raise SystemExit("pass --subsystem NAME or --all")

    names = sorted(SUBSYSTEMS) if args.all else [args.subsystem]
    results = [evaluate(name, args.root) for name in names]
    print(json.dumps(results, indent=2))

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as handle:
            for result in results:
                handle.write(f"{result['subsystem']}_in_scope={str(result['in_scope']).lower()}\n")
                handle.write(f"{result['subsystem']}_state={result['state']}\n")

    for result in results:
        if result["state"] == "INCOHERENT":
            print(
                f"SCOPE_FAIL: {result['subsystem']} is partially present on this ref; "
                f"missing {result['missing_paths']}"
            )
            return 1
        print(f"SCOPE: {result['subsystem']} = {result['state']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
