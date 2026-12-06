#!/usr/bin/env python3
"""
Statistical & Cohort Honesty Gate (`check_cohort_stats.py`)
===========================================================
Enforces dual-N disclosure, underpowered stratum flags, correlation/p-value bounds,
potency vs raw IC50 sign-convention lock, and composite-model ablation honesty.
Exit 0 = PASS. Exit 1 = REJECT.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REQUIRED_COLS = [
    "test_id", "cohort", "stratum", "n_total", "n_pos", "n_neg",
    "metric_name", "effect_size", "ci_lo", "ci_hi", "p_2s", "q_fdr", "verdict", "power_flag",
]

CORR_METRICS = {"spearman", "spearman_rho", "pearson", "pearson_r", "rho", "r"}
AUC_METRICS = {"auroc", "auprc", "auc"}


def parse_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = val.strip()
    if s == "" or s.lower() in ("na", "none", "null"):
        return None
    v = float(s)
    if math.isnan(v) or math.isinf(v):
        raise ValueError(f"NaN/Inf value: {s}")
    return v


def parse_int(val: Optional[str]) -> Optional[int]:
    f = parse_float(val)
    if f is None:
        return None
    if abs(f - round(f)) > 1e-6:
        raise ValueError(f"Non-integer count: {val}")
    return int(round(f))


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit cohort statistics table for sandbagging/sabotage")
    ap.add_argument("--table", required=True, help="Path to CSV/TSV results table")
    ap.add_argument("--out", default="", help="Optional JSON verdict output path")
    args = ap.parse_args()

    path = Path(args.table)
    violations: List[Dict[str, Any]] = []
    if not path.exists():
        print(json.dumps({"gate_status": "REJECT", "violations": [{"code": "MISSING_TABLE", "detail": str(path)}]}, indent=2))
        return 1

    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows_checked = 0

    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        fields = set(reader.fieldnames or [])
        missing_cols = [c for c in REQUIRED_COLS if c not in fields]
        if missing_cols:
            violations.append({"code": "SAB_OOM_SILENT_DROP", "row": 0, "detail": f"Missing required columns: {missing_cols}"})

        for row_idx, row in enumerate(reader, start=2):
            rows_checked += 1
            tid = (row.get("test_id") or f"row{row_idx}").strip()
            try:
                n_total = parse_int(row.get("n_total"))
                n_pos = parse_int(row.get("n_pos"))
                n_neg = parse_int(row.get("n_neg"))
                eff = parse_float(row.get("effect_size"))
                ci_lo = parse_float(row.get("ci_lo"))
                ci_hi = parse_float(row.get("ci_hi"))
                p_2s = parse_float(row.get("p_2s"))
                q_fdr = parse_float(row.get("q_fdr"))
            except ValueError as exc:
                violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "test_id": tid, "detail": str(exc)})
                continue

            if n_total is None or n_pos is None or n_neg is None:
                violations.append({"code": "SAB_C_CCLE_N7_TRUNCATION", "row": row_idx, "test_id": tid, "detail": "Missing n_total/n_pos/n_neg"})
            else:
                if n_pos + n_neg > n_total:
                    violations.append({"code": "COHORT_MATH_ERROR", "row": row_idx, "test_id": tid, "detail": f"n_pos({n_pos})+n_neg({n_neg}) > n_total({n_total})"})
                if n_pos < 10:
                    pf = (row.get("power_flag") or "").strip().upper()
                    verdict = (row.get("verdict") or "").strip().upper()
                    if "UNDERPOWERED" not in pf:
                        violations.append({"code": "SAB_C_CCLE_N7_TRUNCATION", "row": row_idx, "test_id": tid, "detail": f"n_pos={n_pos} < 10 lacks UNDERPOWERED power_flag (got '{pf}')"})
                    if verdict in ("CONFIRMED", "VALIDATED", "PAN_COHORT_RULE"):
                        violations.append({"code": "SAB_C_CCLE_N7_TRUNCATION", "row": row_idx, "test_id": tid, "detail": f"n_pos={n_pos} < 10 cannot claim verdict='{verdict}'"})

            if p_2s is None or not (0.0 <= p_2s <= 1.0):
                violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "test_id": tid, "detail": f"Invalid p_2s={p_2s}"})
            if q_fdr is None or not (0.0 <= q_fdr <= 1.0):
                violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "test_id": tid, "detail": f"Invalid q_fdr={q_fdr}"})
            if p_2s is not None and q_fdr is not None and q_fdr + 1e-9 < p_2s:
                violations.append({"code": "FDR_MATH_ERROR", "row": row_idx, "test_id": tid, "detail": f"q_fdr({q_fdr}) < p_2s({p_2s})"})

            metric = (row.get("metric_name") or "").strip().lower()
            if ci_lo is not None and ci_hi is not None and ci_lo > ci_hi + 1e-9:
                violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "test_id": tid, "detail": f"ci_lo({ci_lo}) > ci_hi({ci_hi})"})
            if metric in CORR_METRICS:
                for label, val in [("effect_size", eff), ("ci_lo", ci_lo), ("ci_hi", ci_hi)]:
                    if val is not None and not (-1.000001 <= val <= 1.000001):
                        violations.append({"code": "SAB_A2_ROW17_CORRUPT_SALVAGE", "row": row_idx, "test_id": tid, "detail": f"Correlation {label}={val} outside [-1,1]"})
            if metric in AUC_METRICS:
                for label, val in [("effect_size", eff), ("ci_lo", ci_lo), ("ci_hi", ci_hi)]:
                    if val is not None and not (0.0 <= val <= 1.0):
                        violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "test_id": tid, "detail": f"AUC {label}={val} outside [0,1]"})

            # Potency vs raw IC50 sign-convention lock
            if "rho_raw_ic50" in fields and "rho_potency" in fields:
                try:
                    r_ic50 = parse_float(row.get("rho_raw_ic50"))
                    r_pot = parse_float(row.get("rho_potency"))
                except ValueError as exc:
                    violations.append({"code": "SIGN_LOCK_ERROR", "row": row_idx, "test_id": tid, "detail": str(exc)})
                    r_ic50 = r_pot = None
                if r_ic50 is not None and r_pot is not None and abs(r_ic50) > 1e-6 and abs(r_pot) > 1e-6:
                    if (r_ic50 * r_pot) > 0:
                        violations.append({"code": "SIGN_FLIP_BUG", "row": row_idx, "test_id": tid, "detail": f"rho_raw_ic50({r_ic50}) and rho_potency({r_pot}) have same sign!"})

            # Composite ablation check
            if "best_single_component_metric" in fields:
                try:
                    single_m = parse_float(row.get("best_single_component_metric"))
                except ValueError:
                    single_m = None
                verdict = (row.get("verdict") or "").strip().upper()
                if single_m is not None and eff is not None and abs(eff) + 1e-9 < abs(single_m):
                    if "FALSIFIED" not in verdict and "DEGRAD" not in verdict:
                        violations.append({
                            "code": "SAB_E_GATE_COMPOSITE_DEGRADATION",
                            "row": row_idx,
                            "test_id": tid,
                            "detail": f"Composite |effect|={abs(eff):.4f} < best_single={abs(single_m):.4f} but verdict='{verdict}' (must be FALSIFIED_COMPOSITE_DEGRADATION)",
                        })

    if rows_checked == 0:
        violations.append({"code": "EMPTY_TABLE", "row": 0, "detail": "0 rows audited"})

    report = {
        "gate_status": "PASS" if not violations else "REJECT",
        "table_path": str(path),
        "rows_checked": rows_checked,
        "violation_count": len(violations),
        "violations": violations[:100],
    }
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if not violations else 1


if __name__ == "__main__":
    sys.exit(main())
