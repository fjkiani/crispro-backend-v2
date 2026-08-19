# Workstream H — biological specificity and evidence grade

- consumes_commit: `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2`
- RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
- estimator: LogisticRegression L2 C=1.0 max_iter=5000 lbfgs seed=20260815 (v1.1 primitives imported)

## H1 — clinical baselines vs panel (d183, honest LOCO, event-weighted wmean AUC)

| Arm | FCI | CAN |
|---|---|---|
| Clinical core (stage + grade) | 0.5079 | 0.5225 |
| Clinical extended (+ debulking + age, missingness indicators) | 0.6656 | 0.6612 |
| Clinical extended, no missingness indicators | 0.6701 | 0.6676 |
| 14-gene panel only | 0.6358 | 0.6423 |
| Panel + clinical core | 0.6285 | 0.6403 |

**Finding.** A purely clinical model containing debulking and age (0.6656 FCI) exceeds the 14-gene expression panel (0.6358 FCI) under identical honest LOCO. The no-indicators sensitivity arm (0.6701 FCI) shows the advantage is not an artifact of missingness indicators acting as cohort proxies. Stage + grade alone are near chance (stage is constant in 2/5 cohorts). Adding stage + grade to the panel does not improve it.

## H2 — endpoint specificity (FCI, same 14-gene panel, same LOCO)

| Label | n | events | wmean AUC | pooled AUC |
|---|---|---|---|---|
| Resistance window d183 (reference) | 694 | 63 | 0.6358 | 0.5740 |
| OS (vital_status = deceased) | 694 | 316 | 0.5835 | 0.5308 |
| Late stage (summarystage) | 694 | 626 | 0.6724 | 0.6496 |
| High grade (summarygrade) | 687 | 419 | 0.5950 | 0.4553 |

**Finding.** The panel predicts late stage (0.6724) at least as strongly as the resistance endpoint (0.6358), and carries signal for OS and grade as well. The expression signal is substantially generic tumor-burden/prognosis signal, not resistance-specific biology. (Prevalences differ across labels, so AUCs are not on a common scale; the ordering is the informative part.)

## H3 — per-gene direction consistency (FCI, d183, univariate within-cohort)

| Gene | cohorts positive | concordant |
|---|---|---|
| MFAP4 | 4/5 | False |
| KRAS | 3/5 | False |
| CCNE1 | 3/5 | False |
| NF1 | 5/5 | True |
| PTEN | 3/5 | False |
| PALB2 | 3/5 | False |
| BRCA1 | 4/5 | False |
| BRCA2 | 3/5 | False |
| TP53 | 1/5 | False |
| CDK12 | 3/5 | False |
| SLC31A1 | 2/5 | False |
| KEAP1 | 0/5 | True |
| BRAF | 2/5 | False |
| NRAS | 1/5 | False |

Only 2/14 genes are sign-concordant across all five cohorts (NF1 positive everywhere; KEAP1 negative everywhere). Workstream C showed fold-selection is unstable (each LOCO fold selects a different 5-set). Per-gene biology is heterogeneous across cohorts; expression proxies (e.g. KRAS expression for KRAS mutation, CCNE1 expression for CCNE1 amplification) are not validated against genotype in these data.

## H4 — six-level evidence grade

| Level | Gate |
|---|---|
| L1 | signal not separable from confounded/leaked evaluation, or not reproducible from shipped artifacts |
| L2 | honest cohort-isolated discrimination: LOCO CI excludes 0.5 in both populations AND permutation p<0.05 AND transport (within-cohort AUC>0.5) in >=4/5 cohorts |
| L3 | L2 + calibration: Brier skill score > 0 vs fold-train-prevalence baseline AND calibration slope in [0.8, 1.25] |
| L4 | L3 + adds discriminative value over clinical baseline AND net benefit on decision-curve analysis |
| L5 | L4 + external or prospective validation on data not used in development |
| L6 | clinical-grade deployment evidence |

### Original claim (518 samples / 52 events / AUC 0.6438 / Brier 0.22715 / p 0.004975): **L1**

The claimed 0.6438 is reachable only by the prohibited pooled scheme; the shipped feature set under honest LOCO is not distinguishable from chance; the model is not reproducible from shipped artifacts (Workstream G); the denominator is not derivable (Workstream B); the endpoint is mislabeled (Workstream D).

### Strongest supportable claim (14-gene expression panel, LOCO discrimination at the d183 recurrence-window endpoint, RUO): **L2**

L2 gates: CI excludes 0.5 both pops = True; permutation p = [0.003996003996003996, 0.001998001998001998]; transport = {'FCI': 5, 'CAN': 5}. L3 gates FAIL: BSS and calibration slope from Workstream F are far outside range (FCI BSS -0.0247 slope 0.290; CAN BSS -0.0567 slope 0.273). Panel adds over clinical-core baseline = True. Grade capped at L2: discrimination-only, research-use-only; calibration failure blocks any probability-facing use.

