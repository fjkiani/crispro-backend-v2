# Workstream C — CV-scheme reconstruction and counterfactual panel

- analysis_id: `track_b_forensics_workstream_c_cv_schemes`
- consumes_commit: `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2`
- research_use_only: RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
- estimator: `{"C": 1.0, "family": "L2 logistic regression", "hyperparameter_tuning": "NONE", "max_iter": 5000, "normalization": "fold-contained train z-score (ddof=1)", "random_state": 20260815, "solver": "lbfgs", "v2_v3_coefficients_read": false}`
- primary_metric: within_cohort_auc_event_weighted_mean (v1.1 headline metric); n_perm=1000; n_boot=2000
- v3 receipt claimed OOF AUC: **0.6438038705480565**

Populations: FCI = FIVE_COHORT_INTERNAL (n=694, 63 events); CAN = CURATED_OVARIAN_CANONICAL_COMPATIBLE (n=668, 62 events). All AUCs are out-of-fold unless stated. wmean = event-weighted mean of within-cohort AUCs.

## Headline: all schemes at the d183 cut

| Scheme | FCI wmean AUC | CAN wmean AUC | Notes |
|---|---|---|---|
| 1. Pooled stratified 10-fold (prohibited) | 0.6375 | 0.6604 | pooled, no cohort isolation; permutation p FCI 0.0030 / CAN 0.0010 |
| 2. Pooled cohort-identity-only | 0.5150 | 0.5686 | exact match to committed prohibited contrasts |
| 3. LOCO cohort-balanced | 0.6328 | 0.6349 | 14-gene, cohort-balanced weights |
| 4. Frozen v3 five, LOCO | 0.5359 | 0.5464 | perm p FCI 0.2358 / CAN 0.2058 |
| 5. 14-gene LOCO (v1.1) | 0.6358 | 0.6423 | perm p FCI 0.0040 / CAN 0.0020 |
| 6. Select-within-fold LOCO | 0.5472 | 0.5497 | perm p FCI 0.1369 / CAN 0.1409 |
| 7. Select-global-then-LOCO | 0.5415 | 0.5341 | global selection leaks |
| 6r. Repo-rule full replica (within-fold) | 0.5400 | 0.5476 | folds reselecting contract 5-set: FCI 0, CAN 0 (gate min 4) |
| 7r. Repo-rule full replica (global) | 0.5380 | 0.5363 | |

Selection optimism (scheme7 − scheme6, v1.1 estimator arm): FCI -0.0057 / CAN -0.0156; repo-rule full-replica arm: FCI -0.0020 / CAN -0.0113 (repo gate MAX_TOLERATED_OPTIMISM = 0.02; neither arm exceeds it).

## Endpoint-cut sweep (wmean AUC by cut)

| Cut | FCI 14-gene | FCI frozen-5 | CAN 14-gene | CAN frozen-5 | n/events FCI | n/events CAN |
|---|---|---|---|---|---|---|
| d91_25 | 0.5612 | 0.4733 | 0.5850 | 0.5121 | 694/26 | 668/25 |
| d152_5 | 0.6266 | 0.4831 | 0.6337 | 0.4956 | 694/45 | 668/44 |
| d183 | 0.6358 | 0.5359 | 0.6423 | 0.5464 | 694/63 | 668/62 |
| d213_5 | 0.6102 | 0.4924 | 0.6191 | 0.5133 | 692/78 | 666/76 |
| d365_25 | 0.5867 | 0.5503 | 0.5887 | 0.5525 | 680/219 | 654/216 |

Spread (max−min across cuts): FCI 14-gene 0.0746, FCI frozen-5 0.0770; CAN 14-gene 0.0573, CAN frozen-5 0.0570.

## d183 uncertainty (bootstrap CI over cohorts; label-permutation p)

| Pop | Scheme | wmean AUC | boot 95% CI | perm p |
|---|---|---|---|---|
| FCI | 3 cohort-balanced | 0.6328 | [0.5663, 0.7141] | — |
| FCI | 4 frozen-5 | 0.5359 | [0.4905, 0.5802] | 0.2358 |
| FCI | 5 14-gene | 0.6358 | [0.5731, 0.7121] | 0.0040 |
| FCI | 6 select-within-fold | 0.5472 | [0.4652, 0.6350] | 0.1369 |
| FCI | 7 select-global | 0.5415 | [0.4802, 0.6255] | — |
| CAN | 3 cohort-balanced | 0.6349 | [0.5775, 0.6987] | — |
| CAN | 4 frozen-5 | 0.5464 | [0.4889, 0.6066] | 0.2058 |
| CAN | 5 14-gene | 0.6423 | [0.5874, 0.7016] | 0.0020 |
| CAN | 6 select-within-fold | 0.5497 | [0.4761, 0.6188] | 0.1409 |
| CAN | 7 select-global | 0.5341 | [0.4668, 0.6157] | — |

## Fold-selection instability (scheme 6, d183)

- **FCI**: GSE17260: ['MFAP4', 'CCNE1', 'NF1', 'BRCA1', 'BRCA2']; GSE26193: ['KRAS', 'TP53', 'KEAP1', 'BRAF', 'NRAS']; GSE30161: ['TP53', 'SLC31A1', 'KEAP1', 'BRAF', 'NRAS']; GSE49997: ['KRAS', 'PALB2', 'KEAP1', 'BRAF', 'NRAS']; GSE9891: ['CCNE1', 'NF1', 'BRCA1', 'BRCA2', 'NRAS']
- **CAN**: GSE17260: ['MFAP4', 'CCNE1', 'NF1', 'BRCA1', 'BRCA2']; GSE26193: ['KRAS', 'TP53', 'KEAP1', 'BRAF', 'NRAS']; GSE30161: ['TP53', 'SLC31A1', 'KEAP1', 'BRAF', 'NRAS']; GSE49997: ['PALB2', 'TP53', 'KEAP1', 'BRAF', 'NRAS']; GSE9891: ['NF1', 'BRCA1', 'TP53', 'KEAP1', 'NRAS']
- Global selection (v1.1 data) picks: ['KRAS', 'TP53', 'KEAP1', 'BRAF', 'NRAS'] — not the v3 five (MFAP4, KRAS, CCNE1, NF1, PTEN).

## Scheme-5 reproduction check vs committed v1.1 findings

- checks: 320/320 PASS; all_pass=True; max_abs_diff=0.000e+00
- worst cell: FIVE_COHORT_INTERNAL d91_25 within_cohort_auc_event_weighted_mean (recomputed 0.5611910941497043, committed 0.5611910941497043)

## Repo's own selection-audit gate, run against derivable data

- **FCI**: exit 4 `BLOCKED_DENOMINATOR_MISMATCH` — restored data gives n_total=694, n_events=63; receipt expects n_total=518, n_events=52. The audit refuses to report on a cohort that is not the one behind the claim. (gate_behaviour_as_expected=True)
- **CAN**: exit 4 `BLOCKED_DENOMINATOR_MISMATCH` — restored data gives n_total=668, n_events=62; receipt expects n_total=518, n_events=52. The audit refuses to report on a cohort that is not the one behind the claim. (gate_behaviour_as_expected=True)

## Interpretation

1. The claimed 0.6438 sits between the prohibited pooled stratified 10-fold panel AUCs (FCI 0.6375, CAN 0.6604) — consistent with a pooled-CV scheme, not with cohort-isolated evaluation.
2. The shipped v3 five-gene set under honest LOCO reaches only 0.5359/0.5464 with permutation p ≈ 0.2358/0.2058 — not significant; bootstrap CI includes 0.5.
3. The 14-gene panel under honest LOCO reaches 0.6358/0.6423 with permutation p 0.0040/0.0020 — the honest discriminative signal lives in the 14-gene panel, not the v3 five.
4. Selection optimism measurable on derivable data is ≈0/negative; the v3 five's advantage exists only on the missing 518-sample set.
5. The repo's own audit gate hard-fails (exit 4, BLOCKED_DENOMINATOR_MISMATCH) on every derivable denominator — the claim is unauditable by the repo's own instrument.

