# Longevity / CrisPRO Agent Hardwire

## FORCE SKILL GATES (NON-OPTIONAL)

Before any audit, metrics ledger, proof artifact under `docs/proofs/`, or
PASS/DONE/validated/complete/shipped language:

1. **Read** `.cursor/skills/force-skill-gates-armed/SKILL.md`
2. **Read** `.cursor/skills/anti-sandbagging-iron-cage/SKILL.md`
3. **Read** `.cursor/skills/statistical-cohort-honesty-gate/SKILL.md`
4. **Read** `.cursor/skills/delivery-claim-verifier/SKILL.md`
5. **Run:**

```bash
python3 .cursor/skills/force-skill-gates-armed/scripts/arm_default_gates.py \
  --task "<task-id>" \
  --out docs/proofs/SKILLS_ARMED.json
```

6. Cite `SKILLS_ARMED: verdict=ARMED artifact=docs/proofs/SKILLS_ARMED.json sha256=<hex>`
7. Run the three default gate scripts against on-disk receipts before any PASS claim.

If `verdict=NOT_ARMED` → **STOP**. Catalog presence is not compliance.

## Domain Add-Ons (Also Non-Optional When Triggered)

When the task touches these surfaces, **also Read** the domain `SKILL.md`
(must exist under `.cursor/skills/`), pass `--extra-skill`, and **run**
its gate script before PASS language:

| Trigger | Skill | Gate script |
|---|---|---|
| Evo2 / SAE / variant deltas / AUROC | `evo2-sae-variant-calibration-gate` | `scripts/audit_variant_sae_panel.py` |
| NCT / trial extraction / 8D ranking / genotype strata | `clinical-trials-evidence-audit-gate` | `scripts/verify_trials_ledger.py` |
| ASD / channelopathy / ASO dosage | `neuro-asd-biological-truth-gate` | `scripts/verify_neuro_biology_gate.py` |

**Banned:** treating FE/home catalog presence as wired when the skill folder is
missing from `.cursor/skills/` (`SAB_SKILLS_CATALOG_ONLY`).

## Hardwire Proof — Path B Required

Healthy arm (Path A) is not enough. Prove fail-closed with exclusive sabotage:

```bash
python3 .cursor/skills/force-skill-gates-armed/scripts/prove_hardwire.py
```

**Path B (required):** `--exclusive-skills-root` after deleting
`delivery-claim-verifier/SKILL.md` in an isolated skills copy →
`verdict=NOT_ARMED` / exit **1** / blocker `MISSING_SKILL_MD:delivery-claim-verifier`
→ `docs/proofs/SKILLS_ARMED_SABOTAGE.json`.

Overall must be PASS in `docs/proofs/FORCE_SKILL_GATES_HARDWIRE_PROOF.json`.

See also: `.cursor/rules/doctrine/FORCE_SKILL_GATES_DEFAULT.mdc` (`alwaysApply: true`).
