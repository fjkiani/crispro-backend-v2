---
name: force-skill-gates-armed
description: >-
  Force-arm fail-closed verification skills before any audit, metrics ledger,
  receipt, PASS/DONE/validated claim, or scientific handoff. Use at the start
  of every CrisPRO/Biomni proof task, hostile audit, cohort stats run, delivery
  claim, or when tempted to ship theater without gates. Prevents scope-shrink
  surrender and "skills available but unread" execution.
---

# Force Skill Gates Armed (Anti-Surrender Bootstrap)

## Why This Skill Exists

Cursor lists verification skills as **available / requestable**, not auto-executed.
"Use when relevant" is an agent judgment call. Judgment is where surrender lives:

- Ship the ledger JSON first; wire gates "next turn"
- Treat CI rot as "inherited / out of scope"
- Treat `MISSING_INPUT` as a comfortable exit instead of deeper archaeology
- Claim the skills were "on" because they appeared in the skill catalog

**Catalog presence ≠ armed.** A skill is armed only when its `SKILL.md` was
**Read this turn** and its gate script was **executed** against on-disk artifacts.

## Default Gate Pack (Must Arm)

Before ANY of the following:

- writing `docs/proofs/*`
- claiming PASS / DONE / validated / complete / shipped
- publishing AUROC/p/HR/cohort N
- hostile metrics / biostat audit
- delivery handoff

…the agent MUST Read + follow, in order:

| # | Skill | Gate script |
|---|---|---|
| 1 | `anti-sandbagging-iron-cage` | `scripts/audit_receipt_gate.py` |
| 2 | `statistical-cohort-honesty-gate` | `scripts/check_cohort_stats.py` |
| 3 | `delivery-claim-verifier` | `scripts/verify_delivery_claims.py` |

Domain add-ons when the task touches those surfaces:

| Trigger | Also arm |
|---|---|
| Evo2 / SAE / variant deltas | `evo2-sae-variant-calibration-gate` |
| NCT / trial extraction / genotype strata | `clinical-trials-evidence-audit-gate` |
| ASD / channelopathy / ASO dosage | `neuro-asd-biological-truth-gate` |

## Mandatory First Actions (Turn 0)

1. **Read this skill** (`force-skill-gates-armed/SKILL.md`).
2. **Read** the three default `SKILL.md` files above (full file, not skim from memory).
3. **Run the arming script** and cite its receipt:

```bash
python3 .cursor/skills/force-skill-gates-armed/scripts/arm_default_gates.py \
  --task "<short task id>" \
  --out docs/proofs/SKILLS_ARMED.json
```

4. Only then start analysis / ledger / claim drafting.

If any required `SKILL.md` or gate script is missing → **STOP** with
`SKILLS_NOT_ARMED` / `MISSING_SKILL_PACK`. Do not invent a substitute procedure.

## Banned Surrender Tags (Instant REJECT)

| Tag | Banned behavior | Required remedy |
|---|---|---|
| `SAB_SKILLS_CATALOG_ONLY` | Treating skills list presence as compliance | Read each required SKILL.md this turn; record paths in `SKILLS_ARMED.json` |
| `SAB_SKILLS_SKIP_V1` | Shipping v1 artifacts then "wiring gates later" | Gates run before first proof commit; no ungated v1 |
| `SAB_SCOPE_SHRINK` | Relabeling hard verification as out-of-scope to hit DONE | Keep work `PARTIAL`/`UNCLEAR` until gates pass; never DONE |
| `SAB_CI_IGNORE` | Ignoring failing CI as inherited noise without a written exemption | Fix CI or file `CI_EXEMPTION` with owner + root cause in the receipt |
| `SAB_MISSING_INPUT_COMFORT` | Stopping at `MISSING_INPUT` without search plan | Document search paths tried + concrete CLEAR step; no PASS on that row |
| `SAB_TOKENS_LEFT_LAZY` | Skipping re-runs / deeper digs while context remains | Prefer recompute + gate re-run over narrative apology |

## Arming Receipt Schema

`docs/proofs/SKILLS_ARMED.json` MUST contain:

```json
{
  "schema_version": "skills_armed_v1",
  "task": "...",
  "armed_at_utc": "...",
  "skills_read": [
    {"name": "anti-sandbagging-iron-cage", "path": "...", "sha256": "..."},
    {"name": "statistical-cohort-honesty-gate", "path": "...", "sha256": "..."},
    {"name": "delivery-claim-verifier", "path": "...", "sha256": "..."}
  ],
  "gate_scripts_present": [
    {"script": "audit_receipt_gate.py", "path": "...", "sha256": "..."}
  ],
  "verdict": "ARMED|NOT_ARMED",
  "blockers": []
}
```

- `verdict=ARMED` required before any PASS language.
- Final reply MUST open with:
  `SKILLS_ARMED: verdict=ARMED artifact=<path> sha256=<hex>`

## Forced Reply Gate

Any response that contains done / PASS / validated / complete / shipped without a
cited `SKILLS_ARMED.json` + subsequent gate verdict artifacts is **REJECT**.

## Hardwire Proof (Required — Both Paths)

Catalog presence is theater until both paths are proven:

| Path | Setup | Required result |
|---|---|---|
| **A (healthy)** | Real `.cursor/skills` pack intact | `verdict=ARMED` / exit **0** → `docs/proofs/SKILLS_ARMED.json` |
| **B (exclusive sabotage)** | `--skills-root <tmp> --exclusive-skills-root` after deleting `delivery-claim-verifier/SKILL.md` in that isolated root | `verdict=NOT_ARMED` / exit **1** with blocker `MISSING_SKILL_MD:delivery-claim-verifier` → `docs/proofs/SKILLS_ARMED_SABOTAGE.json` |

Run the combined prover (must overall_verdict=PASS):

```bash
python3 .cursor/skills/force-skill-gates-armed/scripts/prove_hardwire.py
# → docs/proofs/FORCE_SKILL_GATES_HARDWIRE_PROOF.json
```

**Path B is non-optional.** A green Path A alone does not prove fail-closed behavior.
Without exclusive sabotage → NOT_ARMED, the armer can still lie by falling back to real skills roots.

## Relationship To Other Skills

- This skill does **not** replace the iron cage, cohort honesty, or delivery verifier.
- It is the **bootstrap lock** that makes those skills non-optional.
- After arming, execute those skills' full procedures without shortcuts.
