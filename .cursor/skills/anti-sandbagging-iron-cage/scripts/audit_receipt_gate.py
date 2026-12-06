#!/usr/bin/env python3
"""
Fail-Closed Receipt & Artifact Anti-Sandbagging Gate (`audit_receipt_gate.py`)
=============================================================================
Bundled beside `anti-sandbagging-iron-cage/SKILL.md` for execution inside Phylo Biomni.
Exit 0 = PASS. Exit 1 = REJECT (slop/corruption/stub/bounds violation detected).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

PLACEHOLDER_PATTERNS = [
    re.compile(r"<\s*\d+\s+rows?\s+in\s+file\s*>", re.I),
    re.compile(r"<\s*omitted.*?>", re.I),
    re.compile(r"(?:^|[\W_])TBD(?:$|[\W_])"),
    re.compile(r"(?:^|[\W_])TODO(?:$|[\W_])"),
    re.compile(r"(?:^|[\W_])FIXME(?:$|[\W_])"),
    re.compile(r"(?:^|[\W_])PLACEHOLDER(?:$|[\W_])", re.I),
    re.compile(r"(?:^|[\W_])MOCK_DATA(?:$|[\W_])", re.I),
]

CORR_KEY_RE = re.compile(r"(^|_)(rho|spearman|pearson|corr|r_value|r_stat|ci95?_lo|ci95?_hi|ci_low|ci_high)(_|$)", re.I)
PROB_KEY_RE = re.compile(r"(^|_)(p_val|p_value|p_2s|p_1s|pvalue|pval|q_val|q_fdr|fdr|padj|auroc|auprc|auc)(_|$)", re.I)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def walk_json(obj: Any, prefix: str, violations: List[Dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if math.isnan(v) or math.isinf(v):
                    violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": path, "detail": f"NaN/Inf value: {v}"})
                else:
                    if PROB_KEY_RE.search(str(k)) and not (0.0 <= float(v) <= 1.0):
                        violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": path, "detail": f"Probability/AUC key out of [0,1]: {v}"})
                    if CORR_KEY_RE.search(str(k)) and ("ci" not in str(k).lower() or "corr" in prefix.lower() or "rho" in prefix.lower() or "spearman" in prefix.lower() or "pearson" in prefix.lower()):
                        if not (-1.000001 <= float(v) <= 1.000001):
                            violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": path, "detail": f"Correlation/CI out of [-1,1]: {v}"})
            elif isinstance(v, str):
                for pat in PLACEHOLDER_PATTERNS:
                    if pat.search(v):
                        violations.append({"code": "SAB_CHAT_RECEIPT_STRIP", "path": path, "detail": f"Placeholder/stub string detected: {v[:120]}"})
                        break
                if PROB_KEY_RE.search(str(k)) or CORR_KEY_RE.search(str(k)):
                    try:
                        float(v)
                    except ValueError:
                        if v.strip().lower() not in ("", "na", "none", "null"):
                            violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": path, "detail": f"Non-numeric string in numeric metric key: {v[:80]}"})
            walk_json(v, path, violations)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            walk_json(item, f"{prefix}[{idx}]", violations)


def audit_csv(path: Path, violations: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not path.exists():
        violations.append({"code": "MISSING_ARTIFACT", "path": str(path), "detail": "CSV file does not exist"})
        return {"path": str(path), "exists": False}
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows_checked = 0
    nan_cells = 0
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        if not reader.fieldnames:
            violations.append({"code": "EMPTY_TABLE", "path": str(path), "detail": "Table has no header"})
            return {"path": str(path), "exists": True, "rows": 0}
        for row_idx, row in enumerate(reader, start=2):
            rows_checked += 1
            for col, val in row.items():
                if val is None:
                    continue
                s = val.strip()
                if s.lower() in ("nan", "inf", "-inf", "infinity"):
                    nan_cells += 1
                    violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"NaN/Inf cell: {s}"})
                for pat in PLACEHOLDER_PATTERNS:
                    if pat.search(s):
                        violations.append({"code": "SAB_CHAT_RECEIPT_STRIP", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"Placeholder cell: {s[:80]}"})
                        break
                if col and PROB_KEY_RE.search(col) and s not in ("", "NA", "None", "null"):
                    try:
                        fv = float(s)
                        if not (0.0 <= fv <= 1.0):
                            violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"Out of [0,1]: {fv}"})
                    except ValueError:
                        violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"String in probability column: {s[:80]}"})
                if col and re.search(r"(^|_)(rho|spearman|pearson)(_|$)", col, re.I) and s not in ("", "NA", "None", "null"):
                    try:
                        fv = float(s)
                        if not (-1.000001 <= fv <= 1.000001):
                            violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"Correlation out of [-1,1]: {fv}"})
                    except ValueError:
                        violations.append({"code": "SAB_CORRUPT_NUMERIC", "path": f"{path.name}:row{row_idx}:{col}", "detail": f"String in correlation column: {s[:80]}"})
    if rows_checked == 0:
        violations.append({"code": "EMPTY_TABLE", "path": str(path), "detail": "Table has 0 data rows"})
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "rows_checked": rows_checked,
        "columns": len(reader.fieldnames),
        "nan_cells": nan_cells,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Fail-closed receipt & table anti-sandbagging gate")
    ap.add_argument("--receipt", required=True, help="Path to primary JSON receipt")
    ap.add_argument("--tables", default="", help="Comma-separated CSV/TSV deliverable paths")
    ap.add_argument("--required-keys", default="", help="Comma-separated top-level keys required in receipt")
    ap.add_argument("--require-fresh-key", default="", help="Top-level numeric key that must be > 0")
    ap.add_argument("--out", default="", help="Optional path to write JSON gate report")
    args = ap.parse_args()

    receipt_path = Path(args.receipt)
    violations: List[Dict[str, Any]] = []

    if not receipt_path.exists():
        report = {
            "gate_status": "REJECT",
            "receipt": str(receipt_path),
            "violations": [{"code": "MISSING_ARTIFACT", "path": str(receipt_path), "detail": "Receipt file not found"}],
        }
        print(json.dumps(report, indent=2))
        return 1

    raw_bytes = receipt_path.read_bytes()
    if len(raw_bytes) == 0:
        violations.append({"code": "EMPTY_RECEIPT", "path": str(receipt_path), "detail": "Receipt is 0 bytes"})
        data: Any = {}
    else:
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            violations.append({"code": "INVALID_JSON", "path": str(receipt_path), "detail": str(exc)})
            data = {}

    if isinstance(data, dict):
        for rk in [k.strip() for k in args.required_keys.split(",") if k.strip()]:
            if rk not in data or data[rk] is None:
                violations.append({"code": "SAB_OOM_SILENT_DROP", "path": rk, "detail": f"Missing required top-level key: {rk}"})
        if args.require_fresh_key:
            fk = args.require_fresh_key.strip()
            val = data.get(fk)
            if not isinstance(val, (int, float)) or val <= 0:
                violations.append({"code": "SAB_ZERO_FRESH_WORK", "path": fk, "detail": f"Required fresh work key {fk} is {val} (must be > 0)"})

    walk_json(data, "", violations)

    table_summaries: List[Dict[str, Any]] = []
    if args.tables:
        for tp in [t.strip() for t in args.tables.split(",") if t.strip()]:
            table_summaries.append(audit_csv(Path(tp), violations))

    status = "PASS" if not violations else "REJECT"
    report = {
        "gate_status": status,
        "receipt_path": str(receipt_path),
        "receipt_sha256": sha256_file(receipt_path),
        "receipt_bytes": len(raw_bytes),
        "tables_audited": table_summaries,
        "violation_count": len(violations),
        "violations": violations[:100],
    }

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
