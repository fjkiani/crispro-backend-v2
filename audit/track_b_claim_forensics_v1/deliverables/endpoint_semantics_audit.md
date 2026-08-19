# Workstream D — Endpoint Semantics Audit

Consumes commit `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2` (byte-unchanged). RESEARCH USE ONLY.

## 1. Field-to-source trace (raw curatedOvarianData phenotypes)

| cohort | n | days_to_recurrence | recurrence_status | days_to_death | primary_therapy_outcome_success |
|---|---|---|---|---|---|
| GSE17260 | 110 | 110/110 | 110/110 | 110/110 | 0/110 |
| GSE26193 | 107 | 107/107 | 107/107 | 107/107 | 0/107 |
| GSE30161 | 58 | 58/58 | 54/58 | 58/58 | 0/58 |
| GSE49997 | 204 | 194/204 | 194/204 | 194/204 | 0/204 |
| GSE9891 | 285 | 275/285 | 282/285 | 278/285 | 0/285 |

**Package-wide platinum/treatment-date fields:** NONE in any of 30 esets

## 2. Independent endpoint recomputation

- Input fidelity vs raw TSVs: 764/764 IDs, 764 recurrence_status, 764 days values match; all_inputs_match_raw = **True**
- d91_25: class 764/764 exact, detail 764/764 exact
- d152_5: class 764/764 exact, detail 764/764 exact
- d183: class 764/764 exact, detail 764/764 exact
- d213_5: class 764/764 exact, detail 764/764 exact
- d365_25: class 764/764 exact, detail 764/764 exact
- **all_exact = True**

## 3. Separation table (which resistance definitions can this package even express?)

| definition | populatable | evidence |
|---|---|---|
| RECIST primary refractory (progression on first-line therapy) | NO | primary_therapy_outcome_success is 0/N in 5/5 cohorts; no response-assessment field exists |
| Persistent disease at end of first-line therapy | NO | no end-of-treatment field exists in any eset |
| PFI-6 (relapse < 6 months after last platinum dose) | NO | ZERO platinum/treatment-date fields in any of the 30 curatedOvarianData esets (package-wide sweep); flag_platinum_unknown set on 314/764 samples |
| PFI-12 (relapse < 12 months after last platinum) | NO | same structural absence as PFI-6 |
| Diagnosis-anchored recurrence window (e.g. 183 d from diagnosis/surgery) | YES | fields present in all 5 cohorts (completeness 110/110, 107/107, 58/58, 194/204, 275/285); this is the v1.1 rule track_b_public_recurrence_window.v1_1 |
| Overall survival at landmark | YES | fields present in all 5 cohorts |

Only diagnosis-anchored recurrence-window and OS endpoints are structurally populatable from curatedOvarianData. Every platinum-anchored definition (PFI-6, PFI-12, RECIST refractory, persistent disease) is STRUCTURALLY UNSUPPORTABLE from this package. Any Track B framing as 'PFS' or platinum-resistance-in-PFI terms is a mislabel, not a reparameterization.

## 4. Term-usage audit (pickaxe-dated)

### `PFI-6` — 2 commits
- `1e3fbafd` 2026-08-15 fix(data): correct Track B population endpoint and platform contracts
- `b81b5e52` 2026-08-14 data: add harmonized Track B analysis inputs

### `platinum-free` — 4 commits
- `1e3fbafd` 2026-08-15 fix(data): correct Track B population endpoint and platform contracts
- `b81b5e52` 2026-08-14 data: add harmonized Track B analysis inputs
- `2fb5db0d` 2026-08-14 data: add reproducible official-source acquisition pipeline
- `512ed1ca` 2026-08-14 Correct Track B v3 calibration claim; add research-only shadow scorers

### `platinum free` — 0 commits

### `PFS` — 8 commits
- `512ed1ca` 2026-08-14 Correct Track B v3 calibration claim; add research-only shadow scorers
- `d3b20d10` 2026-07-30 Merge feature/mbd4-lof-sl-targeting-v1.0 into main: MBD4-LOF SL earned-tier + armor-targeting + resistance framework production fixes (ctDNA wiring, CCNE1 CNA, KELIM hermetic)
- `361c4765` 2026-07-20 feat(resistance): v2 external replication + pooled re-test + AK-demo evidence coherence (RUO)
- `098a8a63` 2026-07-20 feat(resistance): real-outcome earned-tier validation + provenance registry (RUO)
- `0f28202b` 2026-07-16 baseline tree @ c0d254a (strike-team frozen snapshot)
- `4cfd0282` 2026-07-10 self-contained snapshot for re-audit workers
- `bfc0add3` 2026-01-28 feat: Resistance Prophet V2 - Deterministic Engine & Split Output
- `a1c1c546` 2026-01-28 feat: Resistance Prophet V2 - Deterministic Engine & Split Output

### `progression-free` — 1 commits
- `b81b5e52` 2026-08-14 data: add harmonized Track B analysis inputs

### `PFS cohorts (exact phrase, all paths)` — 1 commits
- `361c4765` 2026-07-20 feat(resistance): v2 external replication + pooled re-test + AK-demo evidence coherence (RUO)

**v3 receipt endpoint keys:** NONE — no endpoint/outcome/PFS/PFI/recurrence key exists in the v3 evidence artifact

**Classification:** MISLABELED_ENDPOINT (claim C10): diagnosis-anchored recurrence window framed as PFS; platinum-anchored labels structurally unsupportable

'PFI-6' appears ONLY in correction-layer commits that prohibit the label (b81b5e52 v1.0 harmonization 2026-08-14; 1e3fbafd v1.1 2026-08-15); the original repo never used it. The original Track B framing used 'PFS cohorts' — the exact phrase enters at 361c4765 (2026-07-20, v2 registry) and persists at 0169ca4b in docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md line 386 ('518 / 52 (5 independent PFS cohorts; TCGA excluded)'). Other 'PFS' hits under api/services/resistance_prophet are unrelated literature context (ctDNA kinetics, 1q rationale). The v3 evidence artifact carries NO endpoint-definition key at any depth — the endpoint is never machine-defined in the receipt layer.
