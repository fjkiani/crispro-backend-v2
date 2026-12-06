#!/usr/bin/env python3
"""
Evo2-7B -> 32K SAE Variant Calibration Gate (`audit_variant_sae_panel.py`)
==========================================================================
Fail-closed validator for variant coordinate/reference hygiene, dead SAE payloads,
and mandatory Missense-ONLY vs Pooled AUROC consequence stratification.
Exit 0 = PASS. Exit 1 = REJECT.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

DNA_RE = re.compile(r"^[ACGTN]+$", re.I)
REQUIRED_COLS = [
    "gene", "clinvar_id", "chrom", "pos", "ref", "alt", "strand",
    "consequence_class", "truth_label", "ref_verified_grch38",
    "diamond9_peak_abs", "nature6_peak_abs", "delta_signed_or_unsigned",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit Evo2/SAE variant scoring panel & benchmark metrics")
    ap.add_argument("--table", required=True, help="CSV/TSV of scored variants")
    ap.add_argument("--metrics-json", default="", help="Optional benchmark summary JSON to verify missense-only split")
    ap.add_argument("--out", default="", help="Optional JSON report path")
    args = ap.parse_args()

    path = Path(args.table)
    violations: List[Dict[str, Any]] = []
    if not path.exists():
        print(json.dumps({"gate_status": "REJECT", "violations": [{"code": "MISSING_TABLE", "detail": str(path)}]}, indent=2))
        return 1

    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows_checked = 0
    zero_sae_rows = 0
    seen_keys = set()
    missense_path = 0
    missense_ben = 0

    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        fields = set(reader.fieldnames or [])
        missing = [c for c in REQUIRED_COLS if c not in fields]
        if missing:
            violations.append({"code": "MISSING_REQUIRED_COLUMNS", "row": 0, "detail": f"Missing columns: {missing}"})

        for row_idx, row in enumerate(reader, start=2):
            rows_checked += 1
            gene = (row.get("gene") or "").strip().upper()
            chrom = (row.get("chrom") or "").strip()
            pos_s = (row.get("pos") or "").strip()
            ref = (row.get("ref") or "").strip().upper()
            alt = (row.get("alt") or "").strip().upper()
            ref_ok = (row.get("ref_verified_grch38") or "").strip().lower()
            cons = (row.get("consequence_class") or "").strip().lower()
            truth = (row.get("truth_label") or "").strip().lower()
            sig_mode = (row.get("delta_signed_or_unsigned") or "").strip().lower()

            if not chrom or not pos_s.isdigit() or int(pos_s) <= 0:
                violations.append({"code": "VCF_REF_HYGIENE", "row": row_idx, "detail": f"Invalid GRCh38 coord {chrom}:{pos_s}"})
            if not ref or not alt or not DNA_RE.match(ref) or not DNA_RE.match(alt):
                violations.append({"code": "VCF_REF_HYGIENE", "row": row_idx, "detail": f"Invalid alleles ref='{ref}' alt='{alt}'"})
            elif ref == alt:
                violations.append({"code": "IDENTICAL_SEQUENCE_BUG", "row": row_idx, "detail": f"ref == alt ('{ref}') at {gene} {chrom}:{pos_s}"})

            if ref_ok not in ("true", "1", "yes", "verified"):
                violations.append({"code": "UNVERIFIED_GRCH38_REF", "row": row_idx, "detail": f"ref_verified_grch38='{ref_ok}' at {gene} {chrom}:{pos_s}"})

            vkey = (chrom, pos_s, ref, alt)
            if vkey in seen_keys:
                violations.append({"code": "DUPLICATE_VARIANT", "row": row_idx, "detail": f"Duplicate variant {vkey}"})
            seen_keys.add(vkey)

            if sig_mode not in ("signed", "unsigned"):
                violations.append({"code": "MISSING_SIGN_DISCLOSURE", "row": row_idx, "detail": f"delta_signed_or_unsigned='{sig_mode}' (must be signed|unsigned)"})

            try:
                d9 = float(row.get("diamond9_peak_abs") or "nan")
                n6 = float(row.get("nature6_peak_abs") or "nan")
                if math.isnan(d9) or math.isinf(d9) or math.isnan(n6) or math.isinf(n6):
                    violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "detail": f"NaN/Inf SAE score at {gene}"})
                elif abs(d9) < 1e-12 and abs(n6) < 1e-12:
                    zero_sae_rows += 1
            except ValueError:
                violations.append({"code": "SAB_CORRUPT_NUMERIC", "row": row_idx, "detail": f"Non-numeric SAE score at {gene}"})

            if cons == "missense" and truth == "pathogenic":
                missense_path += 1
            elif cons == "missense" and truth == "benign":
                missense_ben += 1

    if rows_checked == 0:
        violations.append({"code": "EMPTY_TABLE", "row": 0, "detail": "0 rows audited"})
    elif (zero_sae_rows / rows_checked) >= 0.20:
        violations.append({
            "code": "DEAD_SAE_PAYLOAD",
            "row": 0,
            "detail": f"{zero_sae_rows}/{rows_checked} ({100.0*zero_sae_rows/rows_checked:.1f}%) rows have exact 0.0 across both Diamond-9 and Nature-6",
        })

    if args.metrics_json:
        mp = Path(args.metrics_json)
        if not mp.exists():
            violations.append({"code": "MISSING_METRICS_JSON", "row": 0, "detail": str(mp)})
        else:
            mdata = json.loads(mp.read_text(encoding="utf-8"))
            flat_keys = json.dumps(mdata).lower()
            if "missense" not in flat_keys:
                violations.append({
                    "code": "CONFOUNDED_CONSEQUENCE_MIX",
                    "row": 0,
                    "detail": "Benchmark metrics JSON reports pooled AUROC without a missense-only stratified split",
                })
            if missense_path > 0 and missense_ben == 0 and "no_benign_missense_control" not in flat_keys:
                violations.append({
                    "code": "MISSING_BENIGN_MISSENSE_CONTROL",
                    "row": 0,
                    "detail": f"Panel has {missense_path} pathogenic missense variants but 0 benign missense controls and did not disclose 'no_benign_missense_control'",
                })

    report = {
        "gate_status": "PASS" if not violations else "REJECT",
        "table_path": str(path),
        "rows_checked": rows_checked,
        "zero_sae_rows": zero_sae_rows,
        "missense_counts": {"pathogenic": missense_path, "benign": missense_ben},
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
