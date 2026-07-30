# Formula Governance — PATH A Decision Record

**Status:** SIGNED — EFFECTIVE 2026-04-28  
**Signatory:** Fahad Kiani (Manager of Record)  
**Approval statement:** "Approved PATH A as production ranker formula effective immediately."

---

## Why this folder exists in the v2 backend repo

The v2 backend owns:
- `receipt_preflight.py` — output gating before any result is surfaced externally
- Output guardrails — quarantine enforcement at the API layer
- Export gating — controls which computed values are allowed in external responses

All three of these systems must know:
1. **Which formula is locked** (PATH A) — so output gating can reject PATH B outputs
2. **Which statistics are quarantined** — so guardrails can suppress them from API responses
3. **Which items are unblocked pending recomputation** — so receipt preflight can flag stale values

This folder provides the authoritative governance record for those decisions.

---

## Files

| File | Purpose |
|------|---------|
| `path_a_manager_decision_record.md` | Signed decision record — PATH A locked as production ranker formula |
| `formula_quarantine_status_update.yaml` | Machine-readable quarantine status for all 7 formula-dependent items |
| `path_a_unblock_actions_checklist.md` | 8-step ordered checklist for unblocking quarantined items |

---

## Quarantine Summary (for output gating)

| Statistic | Status | Safe to surface externally? |
|-----------|--------|-----------------------------|
| DDR mean 0.874 (DL-03) | UNBLOCKED — pending recomputation | NO — stale value |
| DDR mean 0.983 / Figure 2 (DL-07) | QUARANTINED — publication-blocking | NO |
| DDR mean 0.821 (PC-05) | UNBLOCKED — pending recomputation | NO — stale value |
| Formula certainty language (CT-01) | UNBLOCKED — pending wording lock | NO — not yet locked |
| Figure 2 discrepancy (CT-02) | INVESTIGATION AUTHORIZED — still quarantined | NO |
| LATIFY deltas (CT-03/DL-05/PC-06) | QUARANTINED — vector version unresolved | NO |
| PC-02 reproducibility | PERMANENTLY DOWNGRADED | NO — never |

**Rule for receipt_preflight.py:** Any response containing DDR mean, discrimination ratio, LATIFY delta, or "reproducible in ~2 seconds" language must be flagged as QUARANTINED_OUTPUT before surfacing.

---

## Separation rule

- **This repo (v2):** receipt_preflight, output guardrails, API gating, export controls
- **Brenus repo:** documentary deliverables (audit, diligence, PMO, comparator pack)
- **v3 repo:** canonical compute/scoring engine logic only
