---
name: anti-sandbagging-iron-cage
description: >-
  Enforce zero-slop, fail-closed anti-sandbagging verification across all Biomni
  analyses, code runs, data joins, receipts, and final reports. Use before
  reporting any result, claiming completion/PASS/validated, summarizing large
  tables or JSON receipts, recovering from OOM/worker crashes, or handing off
  deliverables.
---

# Anti-Sandbagging Iron Cage (Fail-Closed Execution Gate)

## Core Laws (Non-Negotiable)

1. **Evidence before claim.** Never assert a number, file state, p-value, column schema, or validation outcome from memory or earlier chat turns. Compute or read it from disk in the current turn and cite exact file paths + line numbers or JSON keys.
2. **No fake completion.** Never write "done", "verified", "validated", "complete", or "PASS" without citing an on-disk artifact path, its SHA-256 hash, and a passing run of `scripts/audit_receipt_gate.py`.
3. **No urgency waiver.** Fast deadlines, credit caps, or user impatience never waive verification. Partial work MUST be labeled `PARTIAL` or `UNCLEAR`, never smoothed into `PASS`.
4. **UNCLEAR ≠ ASSUMED.** Any unchecked condition, missing stratum, unavailable dataset, or unrun check MUST be labeled `UNCLEAR` with an explicit resolution plan—never filled in with "should hold", "likely consistent", or implied support.
5. **PROXY ≠ ENDPOINT.** Pipeline execution, non-empty output files, unit-test green, or surrogate metrics never satisfy a scientific or clinical endpoint. Name the true endpoint first.
6. **Prior state untrusted.** Never trust pre-existing summaries, cached receipts, or earlier task messages without re-checking disk bytes and SHA-256 hashes.

## Banned Sabotage Patterns (Instant REJECT)

Every failure below is a documented prior failure mode and triggers immediate **REJECT**:

| Tag | Banned Behavior | Required Remedy |
|---|---|---|
| `SAB_CHAT_RECEIPT_STRIP` | Writing compact chat stubs containing `"<N rows in file>"`, `"..."`, or truncated arrays while claiming full audit | Write complete machine-readable JSON/CSV to results dir, hash with SHA-256, and run `scripts/audit_receipt_gate.py` on the FULL disk artifact |
| `SAB_DUAL_CANON_SWAP` | Silently substituting a different input version/tarball/dataset than requested (e.g., V9 instead of V12) | Fail closed or explicitly flag `INPUT_SUBSTITUTION` in top-level receipt metadata with both expected and actual SHA-256 |
| `SAB_CORRUPT_NUMERIC` | Emitting impossible statistics (`r > 1.0`, `ci95_hi > 1.0` on correlations, `p < 0` or `p > 1`, `NaN`/`Inf`, strings inside numeric columns) | Automated bounds check via `scripts/audit_receipt_gate.py` before final output |
| `SAB_OOM_SILENT_DROP` | Silently dropping columns, strata, cohorts, or cross-check tables after a worker OOM or container restart | Compare output columns/row-counts against required schema; any missing column = `INCOMPLETE_RERUN`, never `COMPLETE` |
| `SAB_ZERO_FRESH_WORK` | Reporting `COMPLETE` when new computation count is `0` (replaying stale cache without declaring cache replay) | Emit `fresh_computed_count` and `cached_reused_count` explicitly; if fresh work was requested and `fresh_computed_count == 0` → `FAIL` |
| `SAB_CONFLATED_SUMMARY` | Spot-checking 2–3 rows and claiming the entire table/cohort passed | Programmatically assert over 100% of rows in Python and log `rows_checked == rows_total` |

## Mandatory Execution Procedure

### Step 1 — Hash Every Input Before Computation
Before running analysis code, record exact input filenames, byte sizes, row counts, and SHA-256 checksums into your working manifest JSON. If an expected input file is missing, **stop and report `MISSING_INPUT`** rather than silently swapping an older archive.

### Step 2 — Write Full Machine-Readable Artifacts (No Stubs)
Save full tables (`.csv`/`.tsv`) and structured receipts (`.json`) in the output directory. Never replace data arrays with `"<N rows omitted>"` or `"TBD"` inside the canonical receipt.

### Step 3 — Run the Fail-Closed Receipt Auditor (Mandatory Gate)
Run the bundled validator script directly against your final receipt JSON (and optional CSVs) BEFORE writing your final response:

```bash
python3 scripts/audit_receipt_gate.py \
  --receipt /path/to/your_receipt.json \
  --required-keys schema_version,inputs,metrics,verdict \
  --out /path/to/audit_gate_verdict.json
```

If auditing tabular CSV/TSV deliverables as well:

```bash
python3 scripts/audit_receipt_gate.py \
  --receipt /path/to/your_receipt.json \
  --tables /path/to/table1.csv,/path/to/table2.csv \
  --require-fresh-key fresh_computed_count \
  --out /path/to/audit_gate_verdict.json
```

- Exit code `0` (`"gate_status": "PASS"`): You may report results.
- Exit code `1` (`"gate_status": "REJECT"`): **STOP.** Fix every listed violation and re-run. Never claim `PASS` or `DONE` after a non-zero exit.

### Step 4 — Forced Final Reply Structure

Every final response MUST include:

1. **Gate Line:** `AUDIT_GATE: status=PASS|REJECT artifact=<path> sha256=<hex> violations=<int>`
2. **Claim-to-Evidence Table (mandatory):**

| Claim / Deliverable | Artifact Path | Exact Key / Row / Metric | Conf (H/M/L) |
|---|---|---|---|

3. **Open / Unclear Table (if ANY item is unproven or degraded):**

| ID | UNCLEAR / Open Gap | Risk if Assumed | Concrete CLEAR Step |
|---|---|---|---|

Any row with Confidence `L` blocks claiming overall completion.

## Depth Checklist (Post Before Closing Any Task)

| # | Gate | Status (`DONE` / `FAIL` / `N/A + why`) |
|---|---|---|
| 1 | All inputs hashed (SHA-256) and matched to prompt contract | |
| 2 | Zero silent dataset/version substitutions | |
| 3 | Full artifact written to disk (no `"<N rows>"` / placeholder stubs) | |
| 4 | `scripts/audit_receipt_gate.py` executed and exited `0` | |
| 5 | All correlations/CIs in `[-1, 1]`, p-values/AUROCs in `[0, 1]`, zero `NaN`/`Inf` | |
| 6 | Post-OOM/restart schema completeness verified (no dropped columns/strata) | |
| 7 | Claim-to-Evidence table + H/M/L confidence posted | |
| 8 | Open/UNCLEAR gaps explicitly disclosed | |
