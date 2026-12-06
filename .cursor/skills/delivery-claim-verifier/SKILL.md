---
name: delivery-claim-verifier
description: >-
  Verify every completion/DONE/PASS/validated claim against on-disk artifacts before
  handoff. Use before claiming task complete, shipping deliverables, publishing
  tables, or closing a Biomni run. Pairs with anti-sandbagging-iron-cage.
---

# Delivery Claim Verifier (Fail-Closed Handoff Gate)

## When to Use

- Before writing **done**, **complete**, **PASS**, **validated**, **shipped**, or **ready for review**
- After producing final tables, JSON receipts, or manuscript numbers
- Before Alpha/user sign-off on a deliverable bundle

## Core Laws

1. **One claim → one artifact.** Every stated number, file state, or outcome must map to a path + key/row on disk this turn.
2. **Verdict before narrative.** Run `scripts/verify_delivery_claims.py` and cite its output path before summarizing success.
3. **FAIL blocks DONE.** Any `FAIL` or `UNVERIFIABLE` row in the verdict downgrades the handoff; do not smooth into success language.
4. **Delegate numeric bounds** to `anti-sandbagging-iron-cage/scripts/audit_receipt_gate.py` when a canonical receipt JSON exists.

## Mandatory Procedure

### Step 1 — Author `delivery_claims.json`

```json
{
  "schema_version": "delivery_claims_v1",
  "claims": [
    {
      "id": "C1",
      "claim": "Table 2 AUROC matches receipt",
      "artifact": "/path/to/receipt.json",
      "key_or_metric": "metrics.auroc",
      "expected_type": "float",
      "bounds": [0, 1]
    }
  ]
}
```

### Step 2 — Run verifier

```bash
python3 scripts/verify_delivery_claims.py \
  --claims /path/to/delivery_claims.json \
  --out /path/to/delivery_verdict.json
```

- Exit `0`: all claims `PASS` — may claim handoff complete (subject to iron cage receipt gate if applicable).
- Exit `1`: one or more `FAIL` / `UNVERIFIABLE` — **STOP** and fix.

### Step 3 — Reply footer

```
DELIVERY_GATE: status=PASS|FAIL artifact=<path> pass=<n> fail=<n> unverifiable=<n>
```

## Depth Checklist

| # | Check | Status |
|---|---|---|
| 1 | `delivery_claims.json` lists every completion claim | |
| 2 | `verify_delivery_claims.py` exit 0 | |
| 3 | Verdict JSON path cited in final message | |
| 4 | No completion language while any claim UNVERIFIABLE | |