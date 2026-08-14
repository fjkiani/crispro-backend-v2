#!/usr/bin/env python3
"""Fail a required CI job when a required test skipped, errored or vanished.

A required job must never be green because a fixture, URL or credential was
absent. This parses the JUnit XML a required job produced and fails when:

  * any test skipped and its node id is not in the explicit allow-list;
  * any test errored;
  * the total number of executed tests is below ``--min-tests``.

Skips are allowed only for node ids passed via ``--allow-skip``. The Cohere live
integration test is the sole intended user of that flag, and it belongs to the
optional live job, never to a required job.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("junit_xml", type=Path)
    parser.add_argument("--allow-skip", action="append", default=[])
    parser.add_argument("--min-tests", type=int, default=1)
    args = parser.parse_args()

    if not args.junit_xml.is_file():
        print(f"SKIP_GATE_FAIL: JUnit XML not produced at {args.junit_xml}")
        return 1

    root = ET.parse(args.junit_xml).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))

    executed = 0
    unexpected_skips: list[str] = []
    errors: list[str] = []
    allow = set(args.allow_skip)

    for suite in suites:
        for case in suite.iter("testcase"):
            classname = (case.get("classname") or "").replace(".", "/")
            name = case.get("name") or ""
            node = f"{classname}::{name}" if classname else name
            file_attr = case.get("file")
            file_node = f"{file_attr}::{name}" if file_attr else node
            executed += 1
            if case.find("error") is not None:
                errors.append(file_node)
            if case.find("skipped") is not None:
                if not any(a in (node, file_node) or file_node.endswith(a) for a in allow):
                    unexpected_skips.append(file_node)

    failed = False
    if executed < args.min_tests:
        print(
            f"SKIP_GATE_FAIL: only {executed} tests executed, "
            f"minimum required is {args.min_tests}"
        )
        failed = True
    for node in errors:
        print(f"SKIP_GATE_FAIL: required test errored: {node}")
        failed = True
    for node in unexpected_skips:
        print(f"SKIP_GATE_FAIL: unexpected skip in a required job: {node}")
        failed = True

    if failed:
        return 1
    print(f"SKIP_GATE_PASS: {executed} tests executed, 0 errors, 0 unexpected skips")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
