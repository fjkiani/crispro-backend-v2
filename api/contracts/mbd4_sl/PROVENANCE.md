# MBD4-LOF SL Evidence Pack — Provenance

**Framework version:** 2.0.0 · RUO (Research Use Only)
**Anchor module:** `github.com/fjkiani/Synthetic-Lethality` :: `00-mbd4-manuscript/mbd4_parp_response`

## What v2.0.0 changed

v2.0.0 **re-maps** the MBD4-LOF evidence onto the platform's canonical
`ManagerEvidenceTier` (Tier 1–5) vocabulary defined in
`resistance_evidence_tiers.py`, replacing the bespoke 6-rung ladder used in
v1.0.0. Each axis / evidence item now carries three fields:

| Field | Meaning |
|---|---|
| `manager_evidence_tier` | canonical `TIER_1..TIER_5` (primary, manager-facing) |
| `preclinical_strength` | refinement enum `NONE < SCREEN_TREND_NS < SCREEN_SIGNIFICANT_MULTITEST < HUMAN_ASSOC_EXPRESSION < CAUSAL_ISOGENIC` (NOT a tier) |
| `evidence_status` | `VALID \| FALSIFIED \| NULL` (a refuted/null claim is a *status*, never a tier) |

**Honest tiering:** all MBD4 *drug* axes are preclinical cell-line evidence
(GDSC2/DepMap, isogenic KO) → canonical **TIER_5**. GDSC2 is a cell-line panel,
not a clinical cohort, so p<0.05 does **not** earn TIER_3. Only the pan-cancer
PARP1-expression association (patient-derived) reaches **TIER_4**. The rigor of
the preclinical signal is carried in `preclinical_strength`, not by inflating the
tier.

## Regenerate this pack

```
python3 build_mbd4_sl_framework.py \
  --module-root <path-to>/00-mbd4-manuscript/mbd4_parp_response \
  --out <out-dir>
```

`build_mbd4_sl_framework.py` is self-contained (no hardcoded paths) and
self-validating (`validate()` raises on drift). `test_mbd4_sl_framework.py`
carries 26 tests (all pass), including a regression guard that the rogue 6-rung
ladder symbols (`TIER_LADDER`, `MAX_DRUG_EFFICACY_TIER`, `TIER_RANK`) are gone.

## Committed pack MD5 (frozen snapshot)

| File | MD5 |
|---|---|
| `mbd4_sl_evidence.json` | `f7857ffa518a07ec9faa7af77be8c2ec` |
| `MBD4_AXIS_DRUG_SL_MAP.csv` | `5dedafefbb0979ccd26530429cb9500b` |
| `mbd4_sl_evidence.csv` | `82fbdfcae84403b790306b45a9cd53cc` |
| `MBD4_ARCHETYPE_AXIS_MAP.csv` | `9e04567cd9cd7fac30b6819eb56544e7` |

**Reproducibility note:** the 3 CSVs regenerate byte-identical. The JSON
regenerates byte-identical **except** the `generated_utc` field (a wall-clock
timestamp), by design; all substantive content is stable. Verify with a
timestamp-excluded JSON compare, not a raw MD5, when re-running.

## Source receipts (MD5-pinned, read from the anchor module)

| Receipt | MD5 |
|---|---|
| `canonical_atr_wee1_rerun.json` | `70e1c5e428e61af462addeb1f73176e3` |
| `parp_axis_expression_MANUSCRIPT_RECEIPT.json` | `f7772eaa5db67183cdc385b62b4bcd87` |
| `parp1_parpi_spearman_MANUSCRIPT_RECEIPT.json` | `9e941010112cb90d66d69547d8ed91c9` |
| `sl_agent_mbd4_lof_standalone.json` | `e906890054be6658d677f24f02cc8353` |

*RUO — Not cleared for clinical decision-making.*
