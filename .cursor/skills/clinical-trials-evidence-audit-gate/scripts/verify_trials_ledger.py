#!/usr/bin/env python3
"""
Clinical Trials & Responder Evidence Gate (`verify_trials_ledger.py`)
=====================================================================
Fail-closed auditor for ClinicalTrials.gov CSV/TSV ledgers.
Rejects malformed/duplicate NCT IDs, missing provenance, behavioral contamination
when drug/genetic mode is enforced, and uncited responder/failure claims.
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

NCT_RE = re.compile(r"^NCT\d{8}$")
CITATION_RE = re.compile(r"(PMID\s*:\s*\d+|10\.\d{4,9}/\S+|CTGOV_RESULTS\s*:\s*NCT\d{8})", re.I)
VALID_RESULTS_STATUS = {
    "RESULTS_POSTED_CTGOV",
    "PUBLISHED_PMID_ONLY",
    "NO_RESULTS_POSTED",
    "ONGOING_RECRUITING",
}
NON_DRUG_TYPES = {"BEHAVIORAL", "DIETARY_SUPPLEMENT", "DIAGNOSTIC_TEST", "DEVICE", "OTHER", "PROCEDURE"}

REQUIRED_COLS = [
    "nct_id", "title", "status", "phase", "intervention_type", "enrollment",
    "genotype_stratified", "biomarker_inclusion", "results_status",
    "responder_claim", "evidence_citation", "source_url",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate ClinicalTrials.gov ledger for anti-sandbagging compliance")
    ap.add_argument("--table", required=True, help="CSV/TSV clinical trials ledger")
    ap.add_argument("--drug-genetic-only", action="store_true", help="Reject behavioral/device/other non-drug trials")
    ap.add_argument("--out", default="", help="Optional JSON report output path")
    args = ap.parse_args()

    path = Path(args.table)
    violations: List[Dict[str, Any]] = []
    if not path.exists():
        print(json.dumps({"gate_status": "REJECT", "violations": [{"code": "MISSING_TABLE", "detail": str(path)}]}, indent=2))
        return 1

    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows_checked = 0
    seen_ncts = set()
    stratified_count = 0
    results_posted_count = 0

    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        fields = set(reader.fieldnames or [])
        missing = [c for c in REQUIRED_COLS if c not in fields]
        if missing:
            violations.append({"code": "MISSING_REQUIRED_COLUMNS", "row": 0, "detail": f"Missing columns: {missing}"})

        for row_idx, row in enumerate(reader, start=2):
            rows_checked += 1
            nct = (row.get("nct_id") or "").strip().upper()
            itype = (row.get("intervention_type") or "").strip().upper()
            rstat = (row.get("results_status") or "").strip().upper()
            claim = (row.get("responder_claim") or "").strip()
            cite = (row.get("evidence_citation") or "").strip()
            url = (row.get("source_url") or "").strip()
            gstrat = (row.get("genotype_stratified") or "").strip().lower()
            enr = (row.get("enrollment") or "").strip()

            if not NCT_RE.match(nct):
                violations.append({"code": "BAN_FAKE_NCT", "row": row_idx, "detail": f"Invalid NCT ID: '{nct}'"})
            elif nct in seen_ncts:
                violations.append({"code": "DUPLICATE_NCT", "row": row_idx, "detail": f"Duplicate NCT ID: {nct}"})
            seen_ncts.add(nct)

            if not url or nct not in url.upper():
                violations.append({"code": "MISSING_SOURCE_URL", "row": row_idx, "nct_id": nct, "detail": f"source_url '{url}' missing or does not match {nct}"})

            if enr and not enr.isdigit():
                violations.append({"code": "CORRUPT_ENROLLMENT", "row": row_idx, "nct_id": nct, "detail": f"Non-integer enrollment '{enr}'"})

            if gstrat not in ("true", "false"):
                violations.append({"code": "MISSING_GENOTYPE_FLAG", "row": row_idx, "nct_id": nct, "detail": f"genotype_stratified='{gstrat}' (must be true|false)"})
            elif gstrat == "true":
                stratified_count += 1

            if rstat not in VALID_RESULTS_STATUS:
                violations.append({"code": "INVALID_RESULTS_STATUS", "row": row_idx, "nct_id": nct, "detail": f"results_status='{rstat}' not in {sorted(VALID_RESULTS_STATUS)}"})
            elif rstat in ("RESULTS_POSTED_CTGOV", "PUBLISHED_PMID_ONLY"):
                results_posted_count += 1

            if args.drug_genetic_only and itype in NON_DRUG_TYPES:
                violations.append({"code": "BAN_BEHAVIORAL_CONFLATION", "row": row_idx, "nct_id": nct, "detail": f"Non-drug/genetic intervention_type='{itype}' in drug-genetic-only ledger"})

            # Responder / failure claim requires verified results + PMID/DOI/CTGOV_RESULTS citation
            if claim and claim.lower() not in ("none", "na", "null", "no_claim", "no_results_posted"):
                if rstat not in ("RESULTS_POSTED_CTGOV", "PUBLISHED_PMID_ONLY"):
                    violations.append({
                        "code": "BAN_UNREPORTED_RESPONDER",
                        "row": row_idx,
                        "nct_id": nct,
                        "detail": f"Responder/outcome claim '{claim[:80]}' made while results_status='{rstat}'",
                    })
                if not CITATION_RE.search(cite):
                    violations.append({
                        "code": "BAN_UNCITED_RESPONDER",
                        "row": row_idx,
                        "nct_id": nct,
                        "detail": f"Responder/outcome claim '{claim[:80]}' lacks PMID/DOI/CTGOV_RESULTS citation (got '{cite}')",
                    })

    if rows_checked == 0:
        violations.append({"code": "EMPTY_TABLE", "row": 0, "detail": "0 rows audited"})

    report = {
        "gate_status": "PASS" if not violations else "REJECT",
        "table_path": str(path),
        "rows_checked": rows_checked,
        "unique_ncts": len(seen_ncts),
        "genotype_stratified_count": stratified_count,
        "results_backed_count": results_posted_count,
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
