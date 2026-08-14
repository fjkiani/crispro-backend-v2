#!/usr/bin/env python3
"""Build a reconciling node-level regression receipt from pytest JUnit XML.

Node ids are reconstructed as ``<file>::<class chain>::<name>`` from the JUnit
``file`` and ``classname`` attributes, which makes them repository-relative and
therefore invariant to the directory the run was invoked from, and identical to
the node ids pytest itself accepts on the command line. That invariance is the
point: a previous comparison in this programme was invalidated because absolute
paths from different worktrees made every node look new.

The ``file`` attribute is only emitted by the ``xunit1`` JUnit family, so runs
must be produced with ``-o junit_family=xunit1``. A run whose testcases lack the
attribute is rejected unless ``--allow-missing-file-attrs`` is passed, in which
case node ids fall back to the dotted classname and are marked inexact.

Usage:
  node_diff_receipt.py --run main=main.xml --run pr_a=pr_a.xml \
      --base main --out receipt.json

The receipt records, per run, the outcome counts and the node sets, and per
non-base run, the nodes that newly fail, newly error, or disappear relative to
the base. Set arithmetic is checked internally; a receipt whose arithmetic does
not reconcile is written with ``"reconciled": false`` and the process exits 2.
"""

from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path


def build_node_id(case: ET.Element) -> tuple[str, bool]:
    """Return (node_id, exact). Exact node ids require the ``file`` attribute."""
    name = case.get("name") or ""
    classname = case.get("classname") or ""
    file_attr = case.get("file")

    if not file_attr:
        fallback = f"{classname.replace('.', '/')}::{name}" if classname else name
        return fallback, False

    module_dotted = file_attr[:-3] if file_attr.endswith(".py") else file_attr
    module_dotted = module_dotted.replace("/", ".")

    chain: list[str] = []
    if classname and classname != module_dotted:
        if classname.startswith(module_dotted + "."):
            chain = classname[len(module_dotted) + 1 :].split(".")
        else:
            # classname was not derived from this file path; keep it verbatim so
            # nothing is silently dropped from the identity.
            chain = [classname]
    return "::".join([file_attr, *chain, name]), True


def classify(xml_path: Path) -> dict:
    root = ET.parse(xml_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    buckets: dict[str, set[str]] = {
        "passed": set(),
        "failed": set(),
        "errors": set(),
        "skipped": set(),
        "xfailed": set(),
    }
    total_cases = 0
    inexact = 0

    for suite in suites:
        for case in suite.iter("testcase"):
            total_cases += 1
            node, exact = build_node_id(case)
            if not exact:
                inexact += 1
            skip_el = case.find("skipped")
            if case.find("failure") is not None:
                buckets["failed"].add(node)
            elif case.find("error") is not None:
                buckets["errors"].add(node)
            elif skip_el is not None:
                if (skip_el.get("type") or "") == "pytest.xfail":
                    buckets["xfailed"].add(node)
                else:
                    buckets["skipped"].add(node)
            else:
                buckets["passed"].add(node)

    return {"sets": buckets, "total_cases": total_cases, "inexact_node_ids": inexact}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", required=True, metavar="LABEL=XML")
    parser.add_argument("--base", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-missing-file-attrs", action="store_true")
    args = parser.parse_args()

    parsed: dict[str, dict] = {}
    for spec in args.run:
        label, _, path = spec.partition("=")
        parsed[label] = classify(Path(path))
    if args.base not in parsed:
        raise SystemExit(f"base label {args.base!r} was not supplied as a --run")

    inexact = {k: v["inexact_node_ids"] for k, v in parsed.items() if v["inexact_node_ids"]}
    if inexact and not args.allow_missing_file_attrs:
        raise SystemExit(
            "NODE_ID_FAIL: testcases without a JUnit 'file' attribute "
            f"{inexact}; rerun pytest with -o junit_family=xunit1"
        )

    runs = {label: data["sets"] for label, data in parsed.items()}
    reconciled = True
    receipt: dict = {
        "base": args.base,
        "node_id_scheme": "junit file attribute plus class chain plus test name",
        "node_ids_exact": not inexact,
        "runs": {},
        "comparisons": {},
    }

    for label, sets in runs.items():
        collected = set().union(*sets.values())
        counts = {k: len(v) for k, v in sets.items()}
        counts["collected"] = len(collected)
        counts["junit_testcase_elements"] = parsed[label]["total_cases"]
        # Outcome buckets must partition the collected set, and the collected set
        # must account for every testcase element in the XML.
        arithmetic_ok = (
            sum(len(v) for v in sets.values()) == len(collected) == parsed[label]["total_cases"]
        )
        if not arithmetic_ok:
            reconciled = False
        receipt["runs"][label] = {
            "counts": counts,
            "arithmetic_partitions_collected": arithmetic_ok,
            "failed_nodes": sorted(sets["failed"]),
            "error_nodes": sorted(sets["errors"]),
            "skipped_nodes": sorted(sets["skipped"]),
        }

    base = runs[args.base]
    base_all = set().union(*base.values())
    for label, sets in runs.items():
        if label == args.base:
            continue
        head_all = set().union(*sets.values())
        new_failed = sorted(sets["failed"] - base["failed"])
        new_errors = sorted(sets["errors"] - base["errors"])
        removed = sorted(base_all - head_all)
        added = sorted(head_all - base_all)
        receipt["comparisons"][label] = {
            "vs": args.base,
            "new_failed_nodes": new_failed,
            "new_error_nodes": new_errors,
            "removed_nodes": removed,
            "added_nodes_count": len(added),
            "new_failed_nodes_that_are_new_tests": sorted(set(new_failed) & set(added)),
            "new_failed_nodes_that_existed_on_base": sorted(set(new_failed) - set(added)),
            "pre_existing_failed_shared_with_base": len(sets["failed"] & base["failed"]),
            "pre_existing_errors_shared_with_base": len(sets["errors"] & base["errors"]),
            "base_failed_now_passing": sorted(base["failed"] & sets["passed"]),
            "regression_neutral": not new_failed and not new_errors and not removed,
        }

    receipt["reconciled"] = reconciled
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"out": str(args.out), "reconciled": reconciled}, indent=2))
    return 0 if reconciled else 2


if __name__ == "__main__":
    raise SystemExit(main())
