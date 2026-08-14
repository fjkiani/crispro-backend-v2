#!/usr/bin/env python3
"""Report drift between the comparison environment and the committed requirements.

The authoritative test comparison for this release ran in one local Python
3.11.13 environment. That environment's exact ``pip freeze`` is committed as
evidence, but it is not a portable lock: a large share of its entries are direct
references to local paths or version-control URLs that no clean runner can
resolve. ``requirements_frozen.txt`` is likewise not usable as CI input: it was
frozen on macOS, contains at least one Apple-internal direct reference, and does
not declare the test runner.

This script states those facts as data instead of prose: which distributions
appear in one file and not the other, where the pinned versions disagree, how
many entries are non-portable direct references, and whether the test runner is
declared. Nothing here is remediation; it is the drift disclosure the comparison
depends on.

Usage:
  environment_drift.py --freeze ci/environment_lock.comparison_env.txt \
      --declared requirements_frozen.txt --out ci/environment_drift_report.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DIRECT_REFERENCE = re.compile(r"\s@\s")
PIN = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)==(?P<version>.+)$")
RUNNER_PACKAGES = ("pytest", "pytest-asyncio")


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse(path: Path) -> dict:
    pins: dict[str, str] = {}
    direct: dict[str, str] = {}
    unpinned: list[str] = []
    raw_lines = 0

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("-"):
            continue
        raw_lines += 1
        if DIRECT_REFERENCE.search(stripped):
            name = stripped.split("@", 1)[0].strip()
            direct[normalize(name)] = stripped
            continue
        match = PIN.match(stripped)
        if match:
            pins[normalize(match.group("name"))] = match.group("version").strip()
        else:
            unpinned.append(stripped)

    return {
        "path": str(path),
        "requirement_lines": raw_lines,
        "exact_pins": pins,
        "direct_references": direct,
        "unpinned_or_ranged": unpinned,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", type=Path, required=True)
    parser.add_argument("--declared", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    freeze = parse(args.freeze)
    declared = parse(args.declared)

    freeze_names = set(freeze["exact_pins"]) | set(freeze["direct_references"])
    declared_names = set(declared["exact_pins"]) | set(declared["direct_references"])

    version_conflicts = {
        name: {
            "comparison_environment": freeze["exact_pins"][name],
            "declared": declared["exact_pins"][name],
        }
        for name in set(freeze["exact_pins"]) & set(declared["exact_pins"])
        if freeze["exact_pins"][name] != declared["exact_pins"][name]
    }

    report = {
        "comparison_environment": {
            "path": freeze["path"],
            "requirement_lines": freeze["requirement_lines"],
            "exact_pins": len(freeze["exact_pins"]),
            "direct_references": len(freeze["direct_references"]),
            "unpinned_or_ranged": len(freeze["unpinned_or_ranged"]),
            "portable": not freeze["direct_references"],
        },
        "declared_requirements": {
            "path": declared["path"],
            "requirement_lines": declared["requirement_lines"],
            "exact_pins": len(declared["exact_pins"]),
            "direct_references": len(declared["direct_references"]),
            "direct_reference_lines": sorted(declared["direct_references"].values()),
            "unpinned_or_ranged": len(declared["unpinned_or_ranged"]),
            "portable": not declared["direct_references"],
        },
        "test_runner_declared": {
            pkg: {
                "in_comparison_environment": normalize(pkg) in freeze_names,
                "comparison_environment_version": freeze["exact_pins"].get(normalize(pkg)),
                "in_declared_requirements": normalize(pkg) in declared_names,
            }
            for pkg in RUNNER_PACKAGES
        },
        "only_in_comparison_environment_count": len(freeze_names - declared_names),
        "only_in_declared_requirements": sorted(declared_names - freeze_names),
        "shared_distribution_count": len(freeze_names & declared_names),
        "version_conflicts": version_conflicts,
        "version_conflict_count": len(version_conflicts),
        "conclusion": (
            "Neither file is usable as clean-runner CI input: the comparison "
            "environment carries non-portable direct references and the declared "
            "requirements omit the test runner. CI therefore installs from the "
            "separately committed derived pin set, and no run was repeated to "
            "chase this drift."
        ),
    }

    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "conclusion"}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
