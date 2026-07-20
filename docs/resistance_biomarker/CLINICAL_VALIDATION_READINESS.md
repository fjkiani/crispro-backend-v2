# Clinical-Validation Readiness Dossier
## Ovarian HGSOC Resistance & Biomarker Framework — v3 Spine

**Status: Research Use Only (RUO). No component is clinically validated.**
**Registry version: 3.0**

This dossier is the honest bridge between what the framework has *earned* on retrospective,
publicly archived cohorts and what *clinical validation* would require. It is deliberately
separated from any current performance claim. Its purpose is to state, per component:

1. the strongest **honest earned tier** today, and the evidence that earned it;
2. exactly **what is validated** and what is not;
3. the **specific, ordered steps** that would move the component toward clinical validation.

### Why nothing here is labeled "clinically validated"

Clinical validation is a defined regulatory/analytical bar, not a synonym for "well-tested".
It requires, at minimum:

- **Prospective validation in the intended-use population**, with the model and its decision
  thresholds **locked before** outcomes are observed, and **pre-specified endpoints**. We have
  retrospective, publicly archived cohorts only.
- **Decision thresholds tied to clinical outcomes.** Our TF/PF and 5.3 cutoffs are explicitly
  **exploratory / locked-for-evaluation**, not tied to a clinical decision.
- **Analytical validation** (accuracy, precision, reproducibility, limits of detection/quantitation,
  interference, specimen stability) **under a quality management system (QMS)**. We have performed
  *in-silico* precision/robustness analogs only — not wet-lab analytical validation.

Because those conditions are not met, the reachable ceiling for any component on the present
evidence is **`EXTERNALLY_VALIDATED_RUO`** (external replication of a signal on independent
retrospective cohorts), never a clinical stamp. The tiers below are the strongest honest grades
actually earned, plus the concrete path beyond them.

---

## Tier ladder (earned grades, RUO)

`EXTERNALLY_VALIDATED_RUO` > `COHORT_VALIDATED_RUO` > `CALIBRATED_RUO` = `EXPRESSION_REPLICATES_DIRECTION_RUO`
> `BORDERLINE_RUO` > `COHORT_TESTED_NULL` > `LITERATURE_ONLY` > `DISCOVERY_ONLY` > `INSUFFICIENT_EVENTS`

None of these is, or implies, "clinically validated".

---

## Component 1 — Prognostic expression markers (survival outcome-validation)

**Ground truth.** curatedOvarianData serous cohorts (28 loaded; OS available in 20, ~3,329 serous
patients). TCGA cohorts are **derivation-only**; the meta-analysis is run on **independent
(non-TCGA)** cohorts. Per-gene univariable Cox on **per-SD z-scored expression**, DerSimonian–Laird
random-effects meta-analysis, Benjamini–Hochberg FDR across all tested genes.

**Earned tier today: `EXTERNALLY_VALIDATED_RUO`** for four markers (BH-FDR q<0.05):

| Marker | Pooled OS HR/SD | 95% CI | q (BH-FDR) | I² | Indep. cohorts | Mean C-index |
|---|---|---|---|---|---|---|
| MFAP4 | 1.226 | 1.154–1.303 | 7.0e-10 | 0% | 15 | 0.555 |
| CCNE1 | 1.128 | 1.060–1.200 | 9.9e-4 | 0% | 16 | 0.546 |
| KRAS (expr) | 1.120 | 1.037–1.210 | 0.015 | 17.5% | 14 | 0.545 |
| BRCA2 (expr) | 1.095 | 1.031–1.163 | 0.015 | 0% | 16 | 0.533 |

Honestly null / FDR-non-significant (recorded as such, not hidden): BRAF, KEAP1, TP53, BRCA1,
NF1, SLC31A1, PALB2, TP53BP1, CDK12, NRAS, PTEN.

**What IS validated.** Direction and magnitude of a **prognostic** association with overall
survival, **externally replicated** across many independent HGSOC cohorts with zero-to-low
heterogeneity. The effect sizes are modest (per-SD HR ≈ 1.1–1.23; C-index ≈ 0.53–0.56): these are
real but weak *prognostic* signals, not strong classifiers and not resistance calls.

**What is NOT validated.** (a) Any *predictive* (treatment-effect-modifying) claim — these are
prognostic only. (b) A locked expression threshold tied to a clinical decision. (c) Assay-level
performance for measuring the marker in a real specimen.

**Path to clinical validation (ordered).**
1. Define **intended use** (e.g., prognostic stratification of newly diagnosed HGSOC for OS) and
   **intended-use population** (histology, stage, line of therapy).
2. Lock a **measurement method** (platform, gene panel or IHC, normalization) and a **pre-specified
   cutoff** (e.g., the locked tertiles used here) *before* prospective outcome ascertainment.
3. **Analytical validation under QMS**: accuracy vs a reference method, intra-/inter-run precision,
   reproducibility across sites/lots/operators, specimen stability, interference; define LoD/LoQ
   for the chosen platform.
4. **Prospective (or prospective-specimen, blinded) clinical validation** in the intended-use
   population with pre-specified endpoints and the locked cutoff; report calibration and
   discrimination with confidence intervals.
5. Regulatory path appropriate to intended use (LDT under CLIA vs IVD submission); intended-use
   statement, risk classification, and a locked test report.

---

## Component 2 — 5.3 recalibration (survival risk score + parsimonious resistance classifier)

**Track A — multivariable survival risk score.** 14-gene Cox risk score **derived on TCGA
(RNASeqV2)** with **locked coefficients and locked tertile cutoffs**, evaluated **only on
independent held-out cohorts**.
- Earned result: pooled held-out **C-index 0.554 [0.531–0.581]** across 9 independent cohorts;
  CI excludes 0.5. Strongest single cohorts: GSE9891 C=0.595 (log-rank p=0.0019), GSE49997
  C=0.636 (p=0.049).
- Honest read: a **real but weak** prognostic risk score. Tier: prognostic, RUO.

**Track B — parsimonious binary resistance classifier (the key v3 upgrade).**
Feature set locked to **5 genes (MFAP4, KRAS, CCNE1, NF1, PTEN)**, leave-one-cohort-out nested CV,
**locked 0.5 threshold**.
- Earned result: **OOF AUC 0.644 [0.558–0.721]**, Brier 0.227, **permutation p=0.005**, 52 events,
  events-per-variable ≈ 10.4. **Verdict: `CALIBRATED_RUO`.**
- Why this matters: shrinking the feature set from 14→5 raised events-per-variable to ≥10 and
  **cleared the internal calibration bar the v2 14-feature model failed** (permutation p=0.055).
  This is an *earned* internal-calibration grade — **not** clinical calibration.

**What IS validated.** Track A: weak prognostic discrimination that holds on held-out cohorts.
Track B: an internally calibrated, permutation-significant resistance classifier with honest
events-per-variable.

**What is NOT validated.** Clinical calibration (calibration-in-the-large / slope on a prospective
cohort), a clinically actionable threshold, or transportability to a real assay + real intended-use
population.

**Path to clinical validation (ordered).**
1. Freeze the intended use ("platinum-resistance risk at diagnosis", or the precise decision the
   score informs) and the intended-use population.
2. Keep the **already-locked** coefficients/threshold; do **not** re-fit on the validation data.
3. Assemble a **prospective or prospective-specimen** resistance-outcome cohort with a
   pre-specified resistance definition and adjudicated events; power it for the target AUC and for
   **calibration** (calibration curve, calibration slope/intercept), not just discrimination.
4. Analytical validation of the input assay(s) under QMS (as Component 1, step 3).
5. Report discrimination **and** calibration with CIs; define the decision threshold's clinical
   consequences (sensitivity/specificity/PPV/NPV at the locked cutoff in the intended-use
   prevalence).
6. Regulatory path per intended use.

---

## Component 3 — ctDNA outcome channel (prognostic-only)

**Reference cohort.** Paracchini et al. 2026, *ESMO Open* 11(3):106087 (MITO16a/MaNGO-OV2a phase IV;
393 plasma samples / 173 patients), tumor-agnostic ctDNA MRD; reproduced in silico (n=167 per-patient
records available for re-analysis).

**Earned tier today: `OUTCOME_VALIDATED_PROGNOSTIC__EXTERNALLY_VALIDATED_RUO` — prognostic channel only.**
Univariable Cox on PFS and OS, markers **z-scored → HR-per-SD** (published HRs are per-unit,
multivariable-adjusted, so not directly comparable in magnitude; **direction matches**):

| Marker / endpoint | HR/SD | 95% CI | p | C-index |
|---|---|---|---|---|
| Tumor fraction (TF) — PFS | 1.335 | 1.152–1.548 | 1.2e-4 | 0.583 |
| TF — OS | 1.256 | 1.08–1.46 | 0.003 | 0.564 |
| Pre-treatment fraction (PF) — PFS | 1.206 | 1.032–1.408 | 0.018 | 0.548 |
| PF — OS | 1.193 | 1.01–1.41 | 0.037 | 0.548 |

Locked-group Kaplan–Meier log-rank: PFS p=3.7e-4, OS p=0.014.

**What IS validated.** A **prognostic** association of ctDNA tumor-fraction / pre-treatment-fraction
with PFS and OS, reproducing the published direction; all CIs exclude 1.0.

**What is NOT validated.** This channel is **structurally excluded from resistance scoring and drug
routing** (`WIRED_PROGNOSTIC_ONLY_V1`). Cutoffs are **exploratory**, not locked clinical thresholds.
No censoring flag was present in the reproduced file (events treated as observed) — a documented
limitation. Not a resistance predictor; not clinically validated.

**Path to clinical validation (ordered).**
1. Fix the intended use as **prognostic MRD/risk stratification** (the only supported scope) and the
   assay (tumor-agnostic ctDNA method, input, bioinformatic pipeline).
2. **Analytical validation of the ctDNA assay under QMS**: LoD/LoQ for tumor fraction, precision,
   input-mass sensitivity, contamination controls, specimen (plasma) stability.
3. Pre-specify TF/PF thresholds and lock them; obtain properly censored PFS/OS with adjudicated
   progression.
4. Prospective (or prospective-specimen, blinded) validation in the intended-use population with
   pre-specified endpoints.
5. Keep resistance/routing exclusion until (and unless) a separate predictive study is designed and
   passes; do not repurpose a prognostic signal as a treatment-selection tool without that study.

---

## Component 4 — PLCO CA-125 kinetics (screening early-signal; outcome-context tested and NULL)

**Cohort.** PLCO ovarian screening arm (`ovar_data_t20241011.csv`, package-plco-2010; access under a
restricted NCI Data Use Agreement — only aggregate statistics leave the analysis environment).
Kinetics computed from **pre-diagnosis-only** CA-125 timepoints (≥2) for incident cases (leakage guard).

**Screening anchor (unchanged, retained).** CA-125 log-slope discriminates **incident ovarian
cancer** with AUROC **0.652 [0.605–0.695]**. This is a *screening* early-signal result.

**Outcome-context test (done, not skipped) — result is honestly NULL:**
- Kinetics vs **stage at diagnosis**: AUROC 0.531 [0.441–0.618], Mann–Whitney p=0.52
  (n_advanced=143, n_early=48) → `OUTCOME_CONTEXT_NULL_RUO`.
- Kinetics vs **post-diagnosis survival** (ovarian-cancer-specific death): Cox HR/SD 1.057
  [0.923–1.209], p=0.42, C-index 0.503; KM-tertile log-rank p=0.76 (n=201, 131 deaths) →
  `OUTCOME_CONTEXT_NULL_RUO`.

**What this establishes (the point of doing the hard test).** We did **not** stop at "screening says
nothing about resistance." We **directly tested** whether a screening early-signal method transfers
to disease aggressiveness and outcome after diagnosis, and it **does not** (both null, with CIs).
This is the empirical, tested demonstration of *why* PLCO screening kinetics cannot be repurposed as
a resistance/outcome predictor — a validated boundary of applicability, not an untested assumption.

**What is NOT claimed.** No treatment-resistance or outcome-prediction claim from PLCO. Screening
performance is unchanged and is a separate intended use.

**Path (if a screening intended use were pursued, which is a different product).**
1. Intended use = early detection in a defined screening population; the kinetics method + threshold
   locked prospectively.
2. Analytical validation of the CA-125 assay + kinetics computation under QMS.
3. Prospective screening validation with pre-specified detection endpoints and interval-cancer
   accounting. (This is orthogonal to the resistance framework and is scoped out here.)

---

## Component 5 — In-silico analytical validation (precision / reproducibility / robustness analogs)

**Explicit disclaimer.** This is **in-silico** analytical validation — computational precision,
reproducibility, and robustness *analogs*. It is **not** wet-lab analytical validation (accuracy,
LoD/LoQ, precision, interference, stability) under a quality management system. RUO.

**Earned results.**
- **MFAP4 (GSE9891):** C-index precision CV% = 3.0 (20 seeds × 2 normalizations, z-score & rank;
  cross-normalization Spearman ≈ 1.0); noise retention 0.95 @ 1 SD added noise; stable under
  down-sampling to 25% of samples; deterministic re-run identical; base C-index = 0.625.
- **ctDNA tumor fraction:** C-index precision CV% = 4.8; tertile-cutoff CV% = 4.0 / 11.5.

**What IS demonstrated.** The computations are **reproducible and robust** to seed, normalization
choice, added noise, and down-sampling — i.e., the *software* behaves stably.

**What is NOT demonstrated.** Anything about a physical assay: measurement accuracy against a
reference, analytical sensitivity/specificity, limits of detection/quantitation, lot-to-lot or
site-to-site reproducibility, or specimen stability.

**Path to (wet-lab) analytical validation.**
1. Choose the production platform/assay per component.
2. Execute a QMS analytical validation protocol: accuracy, precision (repeatability +
   intermediate/reproducibility), LoD/LoQ, linearity/reportable range, interference/specificity,
   carryover, specimen stability.
3. Document under design control with acceptance criteria defined *a priori*.

---

## Summary — earned tiers vs the clinical bar

| Component | Earned tier (RUO) | Prospective? | Locked clinical threshold? | Wet-lab analytical validation? | Clinically validated? |
|---|---|---|---|---|---|
| MFAP4 / CCNE1 / KRAS / BRCA2 (prognostic expr) | EXTERNALLY_VALIDATED_RUO | No | No (locked-for-evaluation only) | No | **No** |
| 5.3 Track A (survival risk score) | Prognostic, held-out (C=0.554) | No | No | No | **No** |
| 5.3 Track B (5-gene classifier) | CALIBRATED_RUO | No | No (locked-for-evaluation only) | No | **No** |
| ctDNA TF/PF (prognostic) | OUTCOME_VALIDATED_PROGNOSTIC (RUO) | No | No (exploratory) | No | **No** |
| PLCO CA-125 kinetics (outcome context) | OUTCOME_CONTEXT_NULL_RUO | No | N/A (tested null) | No | **No** |
| In-silico analytical validation | reproducibility/robustness analogs | N/A | N/A | **No (in-silico only)** | **No** |

The framework's honest position: **externally replicated prognostic signals and an internally
calibrated parsimonious classifier, all Research Use Only, with a fully specified path to clinical
validation.** The remaining gaps (prospective locked-threshold validation in the intended-use
population, and wet-lab analytical validation under a QMS) are the *defining* requirements of clinical
validation and are stated explicitly per component above.
