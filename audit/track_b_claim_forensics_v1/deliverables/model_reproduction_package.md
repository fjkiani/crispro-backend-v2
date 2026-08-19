# Workstream G — Original-Model Reproduction Test

Consumes `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2` (byte-unchanged). Receipts read from crispro_ms@6e6476b0. RESEARCH USE ONLY.

## G1 — v3 Track B model (the headline claim)

**Token: `ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS`**

| required element | status |
|---|---|
| coefficients (5) | absent — track_B block carries feature_set only |
| intercept | absent |
| normalization parameters (per-feature mean/sd or 'z-scored per cohort' recipe) | absent — no normalization key anywhere in the receipt |
| CV fold assignment / scheme definition | absent — no folds, no seed, no scheme string |
| sample ID list (n=518) | absent — no IDs in any swept ref (Workstream A) |
| endpoint labels / rule | absent — no endpoint key in the receipt; prose says 'PFS cohorts' |
| OOF predictions | absent — no oof_pred artifact in any swept ref (Workstream A) |
| generator code | absent — no committed script fits this model (Workstream A sweep) |
| locked_threshold | present (0.5) — but unusable without scores |
| metrics (oof_auc, ci, brier, permutation_p, n_events, raw_epv) | present — numbers only |

The SAME receipt's Track A block ships locked coefficients and tertile cutoffs — the receipt format can carry deployable parameters; Track B carries none.

## G2 — v2 comparator transportability (frozen 14 coefficients + intercept on v1.1 data)

Design string: *Pooled leave-one-cohort-out nested CV; EXPRESSION features (z-scored per cohort); L2 logistic, class-balanced.*

TRANSPORTABILITY test, NOT reproduction: the receipt's n=518 sample list does not exist anywhere (Workstream B token INFERRED_ONLY), so the model is applied to the v1.1 populations (n=694/668) that are derivable.

| population | cut | n | events | pooled AUC | Brier | prevalence-baseline Brier |
|---|---|---|---|---|---|---|
| FIVE_COHORT_INTERNAL | d91_25 | 694 | 26 | 0.6003 | 0.2294 | 0.0361 |
| FIVE_COHORT_INTERNAL | d152_5 | 694 | 45 | 0.6503 | 0.2245 | 0.0606 |
| FIVE_COHORT_INTERNAL | d183 | 694 | 63 | 0.6783 | 0.2208 | 0.0825 |
| FIVE_COHORT_INTERNAL | d213_5 | 692 | 78 | 0.6945 | 0.2172 | 0.1000 |
| FIVE_COHORT_INTERNAL | d365_25 | 680 | 219 | 0.6342 | 0.2295 | 0.2183 |
| CURATED_OVARIAN_CANONICAL_COMPATIBLE | d91_25 | 668 | 25 | 0.6207 | 0.2294 | 0.0360 |
| CURATED_OVARIAN_CANONICAL_COMPATIBLE | d152_5 | 668 | 44 | 0.6628 | 0.2243 | 0.0615 |
| CURATED_OVARIAN_CANONICAL_COMPATIBLE | d183 | 668 | 62 | 0.6877 | 0.2204 | 0.0842 |
| CURATED_OVARIAN_CANONICAL_COMPATIBLE | d213_5 | 666 | 76 | 0.6984 | 0.2173 | 0.1011 |
| CURATED_OVARIAN_CANONICAL_COMPATIBLE | d365_25 | 654 | 216 | 0.6360 | 0.2297 | 0.2212 |

### Per-cohort transported AUC at d183 vs receipt claims

| cohort | receipt per-cohort AUC | transported FCI | transported CAN |
|---|---|---|---|
| GSE17260 | 0.525 | 0.6249 | 0.6636 |
| GSE26193 | 0.879 | 0.7347 | 0.7347 |
| GSE30161 | 0.549 | 0.5505 | 0.5505 |
| GSE49997 | 0.756 | 0.7308 | 0.7308 |
| GSE9891 | 0.611 | 0.7306 | 0.7306 |
