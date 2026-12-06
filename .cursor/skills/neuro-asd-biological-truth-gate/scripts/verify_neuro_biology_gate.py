#!/usr/bin/env python3
"""
Neurodevelopmental & ASD Biological Truth Gate (`verify_neuro_biology_gate.py`)
===============================================================================
Fail-closed biological safety gate for ASD / neurodevelopmental targets & variants.
Bans DepMap tumor proxies for human cortex, unsigned GoF/LoF inference on ion channels,
and uncapped CRISPRa/ASO recommendations on duplication-toxic ASD genes.
Exit 0 = PASS. Exit 1 = REJECT.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ION_CHANNEL_GENES = {
    "SCN2A", "SCN1A", "SCN8A", "KCNQ2", "KCNQ3",
    "GRIN2A", "GRIN2B", "CACNA1C", "GABRB3",
}

DOSAGE_SENSITIVE_GENES = {
    "MECP2", "SHANK3", "SYNGAP1", "UBE3A", "RAI1", "PTEN", "FOXP1", "CHD8",
}

CORE_STRANDS = {
    "SHANK3": "1",
    "SCN2A": "1",
    "SYNGAP1": "1",
    "PTEN": "1",
    "CHD8": "-1",
    "MECP2": "-1",
    "CREBBP": "-1",
}

BANNED_PROXY_RE = re.compile(r"(?:^|[\W_])(depmap|ccle|glioma|glioblastoma|medulloblastoma|neuroblastoma|k562|hepg2)(?:$|[\W_])", re.I)
UNSIGNED_ONLY_RE = re.compile(r"(?:^|[\W_])(abs_delta|peak_delta|unsigned|cadd_only|revel_only|alphamissense_only|phylop_only|sae_magnitude_only)(?:$|[\W_])", re.I)
ACTIVATOR_MODALITY_RE = re.compile(r"(?:^|[\W_])(crispra|activator|tango|aso_rescue|upregul\w*|gene_replacement|aav)(?:$|[\W_])", re.I)
BLOCKED_MODALITY_RE = re.compile(r"(?:^|[\W_])(blocked|pending_polarity|none|hold|deferred)(?:$|[\W_])", re.I)

REQUIRED_COLS = [
    "gene", "variant_or_target", "hg38_coord", "strand", "mane_transcript",
    "expression_source", "polarity_call", "polarity_evidence_source",
    "modality_proposed", "duplication_ceiling_check", "off_target_verified",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate neurodevelopmental biological safety gates")
    ap.add_argument("--table", required=True, help="CSV/TSV of ASD variants/targets")
    ap.add_argument("--out", default="", help="Optional JSON report path")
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
        missing = [c for c in REQUIRED_COLS if c not in fields]
        if missing:
            violations.append({"code": "MISSING_SAFETY_COLUMNS", "row": 0, "detail": f"Missing columns: {missing}"})

        for row_idx, row in enumerate(reader, start=2):
            rows_checked += 1
            gene = (row.get("gene") or "").strip().upper()
            target = (row.get("variant_or_target") or "").strip()
            expr = (row.get("expression_source") or "").strip()
            pol = (row.get("polarity_call") or "").strip()
            pol_src = (row.get("polarity_evidence_source") or "").strip()
            mod = (row.get("modality_proposed") or "").strip()
            dup = (row.get("duplication_ceiling_check") or "").strip()
            ot = (row.get("off_target_verified") or "").strip()
            strand = (row.get("strand") or "").strip().lstrip("+")

            # 1. Ban DepMap/CCLE tumor proxy as cortical expression
            if BANNED_PROXY_RE.search(expr) and "NON_NEURONAL_TUMOR_PROXY" not in expr.upper():
                violations.append({
                    "code": "BAN_DEPMAP_BRAIN_PROXY",
                    "row": row_idx,
                    "gene": gene,
                    "detail": f"Cancer/non-cortical proxy '{expr}' used as cortical expression without BrainSpan/GTEx/iPSC evidence",
                })
            if not expr:
                violations.append({"code": "MISSING_EXPRESSION_SOURCE", "row": row_idx, "gene": gene, "detail": "expression_source is empty"})

            # 2. Strand lock check for core 7 ASD genes
            if gene in CORE_STRANDS and strand and strand != CORE_STRANDS[gene]:
                violations.append({
                    "code": "STRAND_MISMATCH",
                    "row": row_idx,
                    "gene": gene,
                    "detail": f"Expected coding strand {CORE_STRANDS[gene]} for {gene}, got '{strand}'",
                })

            # 3. Ion channel GoF vs LoF polarity gate
            if gene in ION_CHANNEL_GENES:
                pol_u = pol.upper()
                if pol_u not in ("GOF", "LOF", "MIXED", "POLARITY_UNCLEAR"):
                    violations.append({
                        "code": "BAN_UNSIGNED_POLARITY",
                        "row": row_idx,
                        "gene": gene,
                        "detail": f"Ion channel {gene} ({target}) invalid polarity_call='{pol}' (must be GoF/LoF/Mixed/POLARITY_UNCLEAR)",
                    })
                elif pol_u in ("GOF", "LOF", "MIXED"):
                    if not pol_src or UNSIGNED_ONLY_RE.search(pol_src):
                        violations.append({
                            "code": "BAN_UNSIGNED_POLARITY",
                            "row": row_idx,
                            "gene": gene,
                            "detail": f"Ion channel {gene} polarity '{pol}' lacks directional patch-clamp/domain source (got '{pol_src}')",
                        })
                elif pol_u == "POLARITY_UNCLEAR":
                    if mod and not BLOCKED_MODALITY_RE.search(mod):
                        violations.append({
                            "code": "CLINICAL_HAZARD_UNBLOCKED_MODALITY",
                            "row": row_idx,
                            "gene": gene,
                            "detail": f"Ion channel {gene} has POLARITY_UNCLEAR but proposed unblocked modality '{mod}'",
                        })

            # 4. Dosage-ceiling check for duplication-sensitive ASD genes
            if gene in DOSAGE_SENSITIVE_GENES and ACTIVATOR_MODALITY_RE.search(mod):
                if not dup or dup.lower() in ("none", "na", "no", "false", "pending", "tbd"):
                    violations.append({
                        "code": "BAN_UNCAPPED_CRISPRA",
                        "row": row_idx,
                        "gene": gene,
                        "detail": f"Dosage-sensitive gene {gene} with activator/rescue modality '{mod}' lacks duplication_ceiling_check",
                    })
                if not ot or ot.lower() in ("none", "na", "no", "false", "pending", "tbd"):
                    violations.append({
                        "code": "MISSING_OFF_TARGET_CHECK",
                        "row": row_idx,
                        "gene": gene,
                        "detail": f"Modality '{mod}' on {gene} lacks off_target_verified evidence",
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
