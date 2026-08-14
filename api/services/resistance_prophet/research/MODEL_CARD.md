# Model Card — Resistance Prophet research shadow scorers

Scope: `api/services/resistance_prophet/research/`
Status: **RESEARCH USE ONLY. NOT AUTHORIZED FOR CLINICAL DECISIONS.**
Feature flag: `ZETA_S3_RESEARCH_ENABLED` — **off by default**.

Two research scorers and one research outcome contract are packaged here. Neither
scorer is a default scorer, neither contributes to the resistance probability,
treatment ranking, Kill Chain routing, eligibility, or recommendations. Both
declare `influences_routing: false` and that field is asserted at attach time.

---

## 1. Track B v3 — parsimonious expression resistance classifier

| Field | Value |
|---|---|
| `model_id` | `track_b_v3` |
| Feature order (contractual) | `MFAP4, KRAS, CCNE1, NF1, PTEN` |
| Source receipt | `model_53_v3.json` → `track_B_parsimonious_resistance_classifier` |
| Source receipt SHA-256 | `ae91166438800ce59e8d22931d48bad14243a44e533e2d42a5103a228320dcfc` |
| Artifact | `artifacts/track_b_v3_evidence.json`, payload SHA-256 `0f5b878e1eb55e0157df4fa14d79d0318334cf48a1b51e97fdf73f2e95b14226` |
| **Evidence grade** | **`DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED`** |
| Superseded claim | `CALIBRATED_RUO` (withdrawn — see §1.2) |
| Runtime status today | `NOT_EVALUABLE_ARTIFACT_INCOMPLETE` |

### 1.1 Measured evidence (preserved verbatim from the receipt)

| Metric | Value |
|---|---|
| OOF AUROC | 0.6438038705480565 |
| OOF AUROC 95% CI | [0.5577603325504418, 0.7206930708061199] |
| Permutation p | 0.004975124378109453 |
| Brier | 0.22715163413648767 |
| Events / total | 52 / 518 |
| Prevalence | 0.10038610038610038 |
| Prevalence-only Brier | 0.09030873123537216 |
| Brier ratio (model ÷ baseline) | **2.515278766838846** |
| Locked threshold | 0.5 — carried as `frozen_research_threshold`, **never applied** |
| Raw EPV | 10.4 |
| `n_total = 518` | **INFERRED**, not a v3 receipt field — see §1.5 |

### 1.2 Why the calibration claim was withdrawn

The `CALIBRATED_RUO` verdict rests on two **discrimination** tests
(`ci_excludes_0.5 = true`, `permutation_p = 0.004975`). The receipt contains no
calibration test at all. Assessed against the only baseline available from the
receipt's own numbers — always predicting the prevalence 52/518 — the model's
Brier is **2.52× worse** than the trivial baseline. Discrimination and
calibration are different properties; passing one is not evidence for the other.

This is enforced in code, not by convention:

- `evidence.assign_evidence_grade` cannot return a `CALIBRATED_*` grade without
  an explicit calibration PASS, regardless of discrimination significance.
- `evidence.assess_calibration` passes only when the model Brier is **strictly
  less than** the prevalence baseline. Missing inputs yield `NOT_ASSESSED`,
  never a pass.
- `evidence.guard_serialization` raises `EvidenceContractViolation` if a
  calibration-claiming grade is serialized without that PASS.

The four surviving `CALIBRATED_RUO` strings all live in **frozen publication
trees** outside this repository (2 receipts, 2 rendered figures). They are
recorded site-by-site with file SHA-256 and enclosing JSON block in
`artifacts/track_b_calibration_correction_notice.json` (payload SHA-256
`b9db65267217c6721c6a104464491f7eaeff7cbc09653e2c82548e9ac87c86e7`). That notice
**supersedes** the claim; sealed receipts are not amended and no cross-repository
write is performed.

Out of scope and untouched: the v2 comparator's `CALIBRATED_RUO_BORDERLINE`
(a different, 14-feature, separately demoted model, whose own receipt already
concedes "Brier 0.225 indicates modest calibration"), and Track A
(`pooled_c_index` 0.5544).

### 1.3 Why the scorer cannot produce a score

The frozen Track B block contains exactly these keys: `brier`,
`ci_excludes_0.5`, `feature_set`, `locked_threshold`, `n_cohorts`, `n_events`,
`oof_auc`, `oof_auc_ci`, `permutation_p`, `raw_epv`, `verdict`.

`coefficients`, `intercept`, and `normalization` are **absent**. (Track A in the
same receipt does carry `locked_coefficients`; Track B does not.) The scorer
therefore fails closed with:

```json
{
  "model": "track_b_v3",
  "status": "NOT_EVALUABLE_ARTIFACT_INCOMPLETE",
  "missing_parameters": ["coefficients", "intercept", "normalization"],
  "discrimination_score": null,
  "research_probability": null,
  "threshold_result": null,
  "evidence_grade": "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED",
  "calibration_status": "FAILED",
  "feature_selection_audit": "PENDING_SOURCE_COHORTS",
  "influences_routing": false
}
```

The `EVALUATED_SHADOW_RUO` branch exists and is schema-complete but is
**unreachable** until real parameters are added to the artifact. Parameters were
not invented, and the v2 comparator's 14-feature coefficients were **not**
substituted — that is a different model.

### 1.4 Feature-selection optimism (unresolved)

The five v3 features were selected from the fourteen v2 features on the **same**
518 samples / 52 events. AUROC moved 0.597 → 0.6438 and permutation p moved
0.055 → 0.004975 on that reselection. This pattern is consistent with
selection-induced optimism, and the receipt contains no select-within-fold
check. The five are also not simply the v2 top-5 by |coefficient| (KRAS ranks
8/14 at 0.0866), so the selection rule itself is unknown.

`selection_audit_track_b.py` + `manifests/track_b_cohorts.json` are committed
runnable to settle this. The audit computes leave-one-cohort-out AUROC under both
protocols, defines `optimism = auroc(select_then_cv) − auroc(select_within_fold)`,
and refuses promotion if optimism > 0.02, or the contract 5-gene set is
reselected in fewer than 4/5 folds, or the fold-contained AUROC is at or below
chance. Refusal is the default outcome. Thresholds are module constants and
cannot be loosened from the command line. It also hard-fails
`BLOCKED_DENOMINATOR_MISMATCH` if restored data does not reproduce n=518 /
52 events, so it cannot silently audit a different cohort.

Today it exits `BLOCKED_SOURCE_COHORTS_UNAVAILABLE` (exit code 3): GSE17260,
GSE26193, GSE30161, GSE49997, GSE9891 are not on disk. There is no code path
that produces an AUROC without them.

### 1.5 The 518 denominator is an inference

`n_total` is not in the v3 receipt. It is taken from
`model_53_v2_comparator.json` (n=518, events=52, 5 cohorts), which matches the v3
`n_events` and `n_cohorts`. `build_artifacts.py` hard-fails if that linkage
assumption breaks. The artifact labels it `n_total_inferred` with an explicit
`n_total_provenance` string. Every derived quantity above (prevalence, baseline
Brier, ratio) inherits this inference.

### 1.6 Limitations

- No deployable parameters; the model cannot score anything today.
- Calibration FAILED. No probability from this model may be read as a risk.
- Feature-selection optimism unaudited, source cohorts unavailable.
- No cohort carries both the 5-gene expression panel and diagnostic s3, so no
  combined Track B + S3 performance claim is supportable.
- Never a clinical or default scorer.

---

## 2. S3 — copy-number signature resistance-oriented research scorer

| Field | Value |
|---|---|
| `model_id` | `s3_resistance_oriented` |
| Input | **Precomputed `s3_diag` only** (provenance-verified) |
| Frozen model | `cn_resistance_scorer_frozen_model.json`, SHA-256 `80ff3b2c31f2f0061aa62fa8312c9ee41c22b168ebf21d7fd9d080d8dc5e0b7b` |
| Validation receipt | `s3_diag_cv_validation.json`, SHA-256 `95565d2ccf079a9d9e80496fee746fb28e310f760e228e5d07572b068fdc946a` |
| Artifact | `artifacts/s3_resistance_frozen.json`, payload SHA-256 `86644dfa209132ec39c0c4fbfdcbfd4289a91b8faaaee404e9ab2ec29cb3ff65` |
| Parameters | mu 0.1767425892802721, sd 0.13804070487798628, beta0 −1.5244530417837185, beta1 −2.349692574868657 |
| Evidence grade | `DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED` |
| `intended_use` | `RESEARCH_STRATIFICATION` |
| `influences_routing` | `false` |

### 2.1 Direction (stated explicitly, tested)

s3 is a BRCA1/2-HRD copy-number signature exposure (Macintyre 2018).

- **High s3 ⇒ HR-deficient ⇒ platinum-SENSITIVE.** s3 is *protective*.
- The resistance ranking is therefore the **reversed** axis, which is why
  `beta1 < 0`.
- Raw-axis AUROC for the resistance label is **0.11302681992337164**; the
  resistance-oriented AUROC is **0.8807231800766283**. These are the same
  information read in opposite directions, not two independent results.

`raw_s3` and `resistance_oriented_score` are returned as **separate fields** so
the two axes can never be confused. The direction is protected by a mutation
test: flipping the sign of `beta1` must be caught.

### 2.2 Evidence

| Metric | Value |
|---|---|
| n | 67 (9 resistant, 58 sensitive) |
| Prevalence | 0.13432835820895522 |
| Raw-axis AUROC | 0.11302681992337164 |
| Resistance-oriented CV AUROC | 0.8807231800766283 |
| LOO AUROC | 0.871647509578544 |
| Permutation p (two-sided, 5000 perms) | 0.0003999200159968006 |
| OOF Brier | 0.15286348564965177 |
| Prevalence-only Brier | 0.11628425038984185 |
| Brier ratio (model ÷ baseline) | **1.3145674082016987** |
| `calibration_status` | **FAILED** |
| CV scheme | RepeatedStratifiedKFold 5-fold × 200 repeats, class-balanced logistic, scaler fit in-fold |
| Selection leakage check | select-then-CV 0.8802681992337165 **==** select-in-fold 0.8802681992337165; s3 selected 5/5 folds |
| Grade (source receipt) | "INTERNALLY CROSS-VALIDATED, DISCOVERY-GRADE. NOT clinically proven." |

Unlike Track B, S3 **passes** the fold-contained selection check. It still fails
calibration, and by a smaller margin than Track B (1.31× vs 2.52×).

### 2.3 What is deliberately suppressed

Because OOF Brier is worse than the prevalence baseline, absolute risk is not
trustworthy and is suppressed **at the serializer**, not by convention:

- `absolute_risk` is always `null`, accompanied by a machine-readable
  suppression reason.
- The returned `resistance_oriented_score` is the **monotone linear predictor**
  `beta0 + beta1·z`, tagged
  `resistance_oriented_score_kind: "monotone_linear_predictor_rank_only"`. The
  sigmoid is deliberately **not** applied, so no field in the response can be
  misread as a probability.
- No "88% confidence" rendering exists anywhere. 0.8807 is a rank-ordering
  AUROC over 67 patients, not a per-patient confidence.

Output is a `research_stratum` (`S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING`,
`S3_INTERMEDIATE`, `S3_LOW__PLATINUM_RESISTANT_LEANING`) plus the raw value.

### 2.4 Input contract and rejection matrix

s3 cannot be computed from a BAM here: `score_from_cn_features()` in the upstream
pipeline raises `NotImplementedError` by design, because faithful s3 requires the
published Macintyre mixture/NMF signature-fitting model. The contract therefore
accepts a provenance-verified precomputed value and rejects everything else,
fail-closed with a typed status:

| Rejection status | Trigger |
|---|---|
| `REJECTED_SCHEMA_DRIFT` | unsupported input schema version, or unexpected fields |
| `REJECTED_CHECKSUM_VERSION_UNSUPPORTED` | unsupported checksum algorithm version |
| `REJECTED_MISSING_PROVENANCE` | any required assay/sample/provenance field absent |
| `REJECTED_CHECKSUM_MALFORMED` | source artifact SHA-256 not 64 lowercase hex |
| `REJECTED_UNKNOWN_UNITS` | units other than `exposure_fraction` |
| `REJECTED_WRONG_SPECIMEN_TIMING` | specimen timing other than `diagnosis` |
| `REJECTED_UNKNOWN_CALCULATION_METHOD` | method other than `macintyre_2018_cn_signature_exposure.v1` |
| `REJECTED_NON_FINITE_VALUE` | NaN / ±inf |
| `REJECTED_OUT_OF_RANGE` | outside [0.0, 1.0] |
| `NOT_EVALUABLE_ARTIFACT_UNAVAILABLE` | frozen artifact missing or checksum mismatch |

The [0, 1] domain is not arbitrary: all seven diagnostic signature exposures
(`s1_diag`…`s7_diag`) sum to exactly 1.0 across all 98 rows with complete data,
so s3 is a simplex component. Values outside the labelled training support
[0.0, 0.441690] are **flagged** `out_of_distribution` rather than rejected — that
is extrapolation, not invalidity.

Frozen `mu`/`sd` were independently reproduced from the source CSV: `mu` equals
the labelled-subset mean and `sd` equals the labelled-subset population standard
deviation (ddof = 0).

### 2.5 Limitations

- Absolute risk is not trustworthy (Brier worse than baseline). Rank use only.
- Internal cross-validation only, n=67 with 9 events. Discovery-grade.
- No external validation → gate `S3_EXTERNAL_VALIDATION_PENDING`.
- Cannot be computed from a BAM → gate `S3_BAM_SCORING_NOT_IMPLEMENTED`.
- Honesty statement carried in the artifact: this **re-derives a known
  HRD/platinum-sensitivity axis** with an independent implementation. It is
  method validation, not a novel biomarker, and it is a CN-exposure → outcome
  association, not a synthetic-lethal dependency.

#### 2.5.1 The three research strata are asymmetric (measured, not retuned)

The ±0.5 z cuts are **not** balanced on the labelled cohort, because the frozen
`mu` = 0.1767425892802721 sits essentially on top of the platinum-sensitive
median (0.1765128612447275, z = −0.001664; `mu` is +0.001664 z from it). A
typical sensitive patient therefore lands in `S3_INTERMEDIATE`, and the
sensitive-leaning stratum can only be reached by patients well above the
sensitive median. Measured on the same n=67 / 9-event labelled subset used to fit
the frozen parameters (`s3_diag` and `resistant` both non-null):

| Research stratum | n | resistant | sensitive | resistant rate |
|---|---|---|---|---|
| `S3_LOW__PLATINUM_RESISTANT_LEANING` | 28 | 9 | 19 | 0.321 |
| `S3_INTERMEDIATE` | 16 | 0 | 16 | 0.000 |
| `S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING` | 23 | 0 | 23 | 0.000 |

Consequences that must be stated whenever a stratum is reported:

- **Sensitivity is high, specificity is low at the resistant-leaning cut.** All
  9/9 resistant cases (100.0%) fall in `S3_LOW__…`, but so do 19 sensitive
  cases, so that stratum is 32.1% resistant — it is an *enrichment* stratum, not
  a resistant call. Resistant median s3 = 0.0243531972097147 (z = −1.103945).
- **`S3_INTERMEDIATE` and `S3_HIGH_…` contained zero resistant cases here.** With
  9 events total this is a small-sample observation, not a demonstrated
  zero-risk region, and it must never be reported as "no resistance risk".
- **The sensitive-leaning stratum captures only 23/58 sensitive cases (39.7%).**
  Absence from it carries little information.
- These counts are in-sample on the fitting cohort, so the resistant rates are
  optimistic; they are descriptive of stratum composition only.

**The cuts were deliberately not retuned.** Re-centring or re-spacing them on the
same 67 samples that produced `mu`, `sd`, `beta0`, `beta1` would be circular and
would fabricate an apparent improvement. Rebalancing requires the independent
cohort tracked by gate `S3_EXTERNAL_VALIDATION_PENDING`.

---

## 3. Research outcome contract — `PRIMARY_PLATINUM_RESISTANT_RESEARCH`

Defined in `outcome_contract.py`. Derived from **clinical response fields only**
and **never** from s3 or any signature exposure:
`assert_independent_of_s3()` scans candidate input keys against a forbidden-token
list (`s1_`…`s7_`, `signature`, `sig_`, `cn_`, `copy_number`, `exposure`,
`prophet_score`) and raises `OutcomeContractViolation` on any hit. S3 may
*predict* this endpoint; it may not *define* it.

Categories are encoded separately, never collapsed:

| Category | Populatable from available data? |
|---|---|
| `PRIMARY_RESISTANT` | yes |
| `PLATINUM_SENSITIVE` | yes |
| `INDETERMINATE` | yes (null / unmapped label) |
| `PRIMARY_REFRACTORY` | **no** — requires on-treatment progression, absent |
| `CENSORED_BEFORE_ASSESSMENT` | **no** — requires PFI/PFS timing, absent |

Two unpopulatable categories are declared in an `UNPOPULATABLE` map with the
reason, rather than being silently dropped or force-fitted.

### 3.1 Rules (versioned, no silent choice)

| Key | `rule_id` | Input | Primary |
|---|---|---|---|
| `v1_primary` | `britroc_registration_binary` | `resistant` | yes |
| `v1_sensitivity_categorical` | `britroc_registration_categorical` | `pt_sensitivity_at_reg` | no |

The primary rule preserves the existing BriTROC label rule exactly
(`score_cn_resistance.py`: `dropna(subset=["s3_diag","resistant"])`, then
`resistant.astype(int)`; docstring "resistant (1=platinum-resistant,
0=platinum-sensitive)"). The endpoint contract deliberately drops the `s3_diag`
part of that `dropna` — that is the *analysis-set* rule, not the *label* rule,
and including it would make the endpoint s3-dependent. `compare_rules()` reports
agreement between the two rules rather than picking one.

### 3.2 Denominator reconciliation

`britroc_master_published.csv` — 159 rows × 30 columns.

| Step | n |
|---|---|
| All rows | 159 |
| `resistant` non-null | 95 |
| `pt_sensitivity_at_reg` non-null | 95 |
| `s3_diag` non-null | 98 |
| **`s3_diag` ∩ `resistant` (S3 analysis set)** | **67** → 9 resistant / 58 sensitive |

The 67 / 9 / 58 split reproduces the S3 receipt exactly. On the full column,
`pt_sensitivity_at_reg` is 'Pt sensitive' 76, 'Pt resistant' 19, NaN 64; its
crosstab against `resistant` is perfectly diagonal (19/0/0, 0/76/0), so
`resistant` is a strict binary re-encoding of the categorical and the two rules
cannot disagree on this dataset.

### 3.3 Semantic caveat on the endpoint name

The source variable is `pt_sensitivity_at_reg` — platinum sensitivity **at
registration**. BriTROC-1 registered patients at **relapse**, so this is not
strictly a primary-therapy endpoint. There is no PFI, PFS, TFI, PTPI, or
progression-date column in the dataset — only `os_time` / `os_event`. The
endpoint name is retained because it was specified, but the contract carries a
`semantic_caveat` field recording this mismatch. Do not read this endpoint as a
first-line-therapy outcome without new data.

---

## 4. Evidence gates

Machine-readable in `gates.py`. None of these disables the independent shadow
paths (`assert_gates_do_not_disable_shadow` enforces
`disables_shadow == False` for all six).

| Gate | State |
|---|---|
| `TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE` | BLOCKED |
| `TRACK_B_SELECTION_AUDIT_PENDING` | PENDING |
| `TRACK_B_CALIBRATION_FAILED` | FAILED |
| `S3_BAM_SCORING_NOT_IMPLEMENTED` | NOT_IMPLEMENTED |
| `S3_EXTERNAL_VALIDATION_PENDING` | PENDING |
| `S3_TRACK_B_INCREMENTAL_VALIDATION_BLOCKED_NO_OVERLAP_COHORT` | BLOCKED |

## 5. Integration invariants

Attached additively under `research_shadow` on the serialized
`predict_resistance` payload only. Asserted:

- Legacy `resistance_probability`, risk level, signals, recommended actions,
  treatment ranking, eligibility, and Kill Chain routing are **byte-identical**
  with the flag on and off (verified diff: no protected-field change; the only
  whole-payload difference is `provenance.timestamp`, wall-clock).
- `provenance.mrd_contribution_to_probability == 0.0`; ctDNA/MRD remain
  prognostic-only (`ctdna_status: NOT_WIRED_INTO_PROPHET`).
- The shadow block never enters `signals_detected`, so it cannot reach
  `aggregation.compute_probability`.
- BRCA sensitivity direction and CCNE1 CNA provenance (19q12 CCNE1 ≠ 19q13.42
  ZNF/miR-515) unchanged.
- Legacy score retained in a clearly labeled compatibility block.
- `attach()` fails open to `status: SHADOW_ERROR`: a research failure can never
  break a clinical response.

Named integration targets `provenance_registry`, `ResistanceProphetPanel`, and
`ValidationProvenancePanel` **do not exist** in any on-disk repository (zero
grep hits across `.py`, `.ts`, `.tsx`) and are reported
`INTEGRATION_TARGET_NOT_FOUND` rather than fabricated.

## 6. Terminal states

- `RESISTANCE_PROPHET_SHADOW_INTEGRATION_COMPLETE`
- `TRACK_B_CLINICAL_DEFAULT_NOT_AUTHORIZED`
- `S3_RESEARCH_STRATIFICATION_OPERATIONAL`
- `CLINICAL_DECISION_USE_NOT_AUTHORIZED`
