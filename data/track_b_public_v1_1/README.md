# Track B public ovarian cohorts — v1.1 correction layer

**Status:** provenance-complete **candidate** inputs.
**Not** a model-ready dataset. Modeling requires three explicit choices that this
layer deliberately refuses to make for you:

1. an **endpoint threshold** (the 183-day primary rule is materially threshold-sensitive),
2. a **canonical population** (two are published; neither is a default),
3. **fold-contained normalization** (raw cross-platform values are not comparable).

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.

---

## 1. What this layer is, and what it is not

`data/track_b_public_v1/` is the pre-correction layer. It is **frozen byte-for-byte**
at commit `88a019555300f9eaa1d2bd06f363c239da0c1a89` so the superseded state stays
auditable. No file in it was rewritten and no prior commit was amended or squashed.

This directory adds the corrections *alongside* it. Every superseded statement is
mapped to its replacement in `CORRECTION_NOTICE.json` (9 corrections, 7 material).

The v1.0 validator `scripts/track_b_data/05_validate.py` still runs green (67 checks,
0 failures) against the frozen layer, unchanged. The v1.1 validator
`scripts/track_b_data/07_validate_corrections.py` enforces this layer's contracts.

## 2. The canonical patient-selection configuration (was missing in v1.0)

`curatedOvarianData` ships the patient-selection configuration used to build its
canonical pooled analyses. v1.0 did not read it. It is now parsed and versioned in
`canonical_patient_selection.json`.

| | |
|---|---|
| Path in package | `curatedOvarianData/extdata/patientselection.config` |
| Package version | 1.44.0 (Bioconductor 3.20) |
| Bytes | 11,389 |
| SHA-256 | `20a93c1ecde6a1bb5f9819853a2cb090acf5f53433ad8997a57a4080b84c9b75` |

The file defines `remove.samples <- c(tcga.lowcor.outliers, duplicates)`:
**292 unique sample IDs across 11 studies** (294 entries with 2 repeats —
`TCGA_eset:TCGA.24.1927` and `TCGA_eset:TCGA.31.1955` appear in both vectors).

By study: `GSE32062.GPL6480_eset` 81, `PMID15897565_eset` 51, `TCGA_eset` 51,
`PMID19318476_eset` 34, `GSE12470_eset` 33, **`GSE17260_eset` 26**,
`GSE2109_eset` 5, `GSE32063_eset` 5, `PMID17290060_eset` 3, `GSE14764_eset` 2,
`E.MTAB.386_eset` 1.

**26 of those IDs are inside this dataset**, all in GSE17260:

```
GSM432225 GSM432234 GSM432235 GSM432259 GSM432265 GSM432274 GSM432277
GSM432284 GSM432287 GSM432290 GSM432291 GSM432293 GSM432296 GSM432298
GSM432301 GSM432303 GSM432305 GSM432308 GSM432311 GSM432313 GSM432314
GSM432315 GSM432318 GSM432319 GSM432322 GSM432328
```

### 2.1 Why v1.0's duplicate audit could not see them

The v1.0 audit compared expression fingerprints and Pearson r **within the five
selected cohorts only**. These samples duplicate material in studies *outside* the
five, so no within-five comparison could surface them. The zero-duplicate result was
correct in its scope and misleading as a general claim.

### 2.2 The duplication cannot be independently verified

Three approaches were attempted; all fail. Details in
`canonical_patient_selection.json → counterpart_identifiability`.

| Test | Result |
|---|---|
| Pair annotation in the config | **Not identifiable.** It is a flat character vector — which copy to discard, never which study retains the counterpart. |
| Package metadata (`unique_patient_ID`) | **Not identifiable.** The field intended for exactly this cross-study linkage is entirely unpopulated (0 non-NA) in all five cohorts *and* in the candidate counterpart studies `GSE32062.GPL6480_eset` (n=260) and `GSE32063_eset` (n=40). |
| Expression-similarity matching against `GSE32062.GPL6480_eset` | **No separation.** Best-match Spearman rho over the top 2000 variable common features: flagged 26 median 0.4516 (max 0.5607) vs non-flagged 84 median 0.4342 (max 0.5555); Wilcoxon p = 0.4246. Both matrices are gene-centred, which removes the mean-expression component duplicate detection relies on. |

A near-monotone best-match pattern among the flagged 26 (rho 0.9802) initially looks
like recovered pairing, but the same artifact is present among the **non-flagged** 84
(rho 0.5940) and 70% of their best matches also land inside the canonical removal
block against a 31.2% chance rate. It is shared series-order structure, not sample
identity, and is **not** treated as evidence.

**Consequence:** the canonical removal is adopted on the package authors' authority,
not on independently reproduced evidence. Neither published population is privileged.

## 3. Two prespecified populations — neither is a default

Samples are **flagged, never silently deleted**. See `population_definitions.json`.

| Population | Blacklist | n | events | prevalence |
|---|---|---|---|---|
| `FIVE_COHORT_INTERNAL` | flagged, not applied | **694** | **63** | 0.090778 |
| `CURATED_OVARIAN_CANONICAL_COMPATIBLE` | applied | **668** | **62** | 0.092814 |

Delta: 26 samples, 1 event, all from GSE17260. GSE17260 prevalence moves
17/110 = 0.1545 → 16/84 = 0.1905; the other four cohorts are unchanged.

- Use `FIVE_COHORT_INTERNAL` when analysing these five cohorts standalone: no retained
  counterpart is demonstrably present inside the selected set, so removing the 26
  discards real samples without preventing any double-counting *within this set*.
- Use `CURATED_OVARIAN_CANONICAL_COMPATIBLE` when pooling with broader
  `curatedOvarianData` analyses that include the studies holding the counterparts.

New sample-level fields: `canonical_blacklist_member`, `canonical_blacklist_source`,
`canonical_blacklist_applied`, `duplicate_audit_scope`,
`in_population_five_cohort_internal`,
`in_population_curated_ovarian_canonical_compatible`, `canonical_population_reason`.

## 4. Denominator — `TRACK_B_DENOMINATOR_NOT_RECONCILED`

18 prespecified variants (9 filters x blacklist off/on) in `denominator_variants.json`,
each with n, events, prevalence, removed sample IDs, removal reason and cohort
distribution.

| Variant | n / events | + blacklist |
|---|---|---|
| `all_package_rows` | 764 / 67 | 738 / 66 |
| `analysis_set_permissive` | 694 / 63 | 668 / 62 |
| `strict_platinum_set` | 382 / 40 | 356 / 39 |
| `endpoint_definite_class` | 727 / 67 | 701 / 66 |
| `tumor_only` | 746 / 67 | 720 / 66 |
| `tumor_and_not_neoadjuvant` | 728 / 63 | 702 / 62 |
| `analysis_set_serous_only` | 616 / 53 | **590 / 52** |
| `analysis_set_late_stage_only` | 626 / 61 | 600 / 60 |
| `analysis_set_serous_late_stage` | **574 / 52** | 548 / 51 |

**Withdrawn:** any language implying 574/52 meaningfully approximates the documented
518/52. **2 of 18** variants land on 52 events, so event agreement is coincidental and
carries no evidentiary weight about sample-set identity. **No variant reaches 518
samples** — the nearest differs by 56.

Filters must **not** be tuned to hit 518. Reconciliation requires recovery of an exact
518-sample ID list or the exact generating filter expression from the original run.
The documented 518 total is itself INFERRED upstream from
`model_53_v2_comparator.json` and is not present in the v3 receipt.

## 5. Endpoint — versioned, and materially threshold-sensitive

The primary rule is **unchanged** from v1.0 (`183.0` days) so v1.0 denominators still
reproduce exactly. Four further cuts are published alongside it.
See `endpoint_variants.json`.

**This endpoint is NOT a platinum-free interval.** `days_to_tumor_recurrence` runs from
diagnosis/surgery, **not** from last platinum dose. A 183-day window is therefore
*stricter* than a true PFI-6 and enriches for refractory or early-recurrent disease.
It must never be labelled or compared as PFI-6.

Resistant/sensitive counts over all 764 rows:

| Cut (days) | RESISTANT | SENSITIVE | INDETERMINATE |
|---|---|---|---|
| 91.25 | 27 | 706 | 31 |
| 152.5 | 48 | 680 | 36 |
| **183.0 (primary)** | **67** | **660** | **37** |
| 213.5 | 83 | 642 | 39 |
| 365.25 | 229 | 482 | 53 |

**Pinned sensitivity:** a one-month shift changes the resistant-event count by
**-19 or +16** against a pooled analysis-set total of 63 events — roughly a quarter to
a third of all events. Every downstream result must be reported across these variants.

Full label transition matrices from the primary cut are published for all rows, for
`FIVE_COHORT_INTERNAL`, and **per cohort**.

### 5.1 Flags (surfaced, never silently merged)

| Flag | n |
|---|---|
| `flag_recurrence_within_30d` | 11 |
| `possible_refractory_or_persistent_disease` | 11 |
| `flag_within_30d_of_183` | 35 |
| `flag_within_60d_of_183` | 60 |
| `flag_censoring_within_30d_of_183` | 5 |
| `flag_censoring_within_60d_of_183` | 11 |
| `flag_observation_within_30d_of_183` | 40 |
| `flag_observation_within_60d_of_183` | 71 |
| `flag_death_before_183_no_recurrence` | 2 |
| `flag_platinum_unknown` | 314 |

Boundary proximity has **two distinct channels** and they are published separately
rather than pooled into one number:

- `flag_within_*_of_183` — a **recurrence** timed near the cut. Moving the cut moves
  these samples between `RESISTANT` and `SENSITIVE`.
- `flag_censoring_within_*_of_183` — a **censoring** time near the cut. Moving the cut
  moves these samples between `SENSITIVE` and `INDETERMINATE`, which changes the
  denominator rather than the event count.
- `flag_observation_within_*_of_183` — the union, reported so the total is unambiguous.

The two channels are disjoint by construction and the union equals their sum
(60 + 11 = 71 at the 60-day radius). Reporting only the recurrence channel would
understate cut sensitivity, because 4 of the 5 censoring-channel samples at the
30-day radius change class when the cut moves to 213.5 days.

The 11 samples with recurrence at or before 30 days are implausible as true
post-platinum relapse. They get `POSSIBLE_REFRACTORY_OR_PERSISTENT_DISEASE` in a
**separate** `endpoint_detail_v1_1` column and are **not** merged into
`PRIMARY_RESISTANT`. `endpoint_resistance_class` is untouched.

The 2 competing-risk samples (`GSM249740` at 60d, `GSM249996` at 30d, both GSE9891,
both deceased without recorded recurrence) were already `INDETERMINATE` and excluded
with explicit reasons. The competing risk is **declared, not imputed**.

`PRIMARY_REFRACTORY` is **structurally unpopulatable**:
`primary_therapy_outcome_success` is empty in all five cohorts. It is never inferred.

`flag_platinum_unknown` covers 314 rows because `pltx` is unrecorded for all 107
GSE26193, all 204 GSE49997, and 3 GSE9891 samples. This is why two denominators are
carried and **neither is privileged**.

## 6. Cohort and platform confounding — `RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING`

See `cohort_platform_confounding.json`.

| Cohort | Platform | Scale | Negatives | Batch | Analysis n | Events | Prevalence |
|---|---|---|---|---|---|---|---|
| GSE17260 | GPL6480 | log-ratio two-colour | yes | 0/110 | 110 | 17 | 0.1545 |
| GSE26193 | GPL570 | log2 single-channel | no | 107/107 | 107 | 9 | 0.0841 |
| GSE30161 | GPL570 | log2 single-channel | no | 58/58 | 53 | 9 | 0.1698 |
| GSE49997 | GPL2986 | log-ratio two-colour | yes | 0/204 | 193 | 13 | 0.0674 |
| GSE9891 | GPL570 | log2 single-channel | no | 285/285 | 231 | 15 | 0.0649 |

Prevalence ratio max/min = **2.62x** (GSE30161 vs GSE9891).
Pearson chi-square on the 5x2 cohort-by-outcome table: **chi2 = 12.6396, dof = 4,
p = 0.013178**.

Cohort membership is therefore informative about the label, and cohort is perfectly
confounded with platform and expression scale. Random pooled folds leak cohort
identity as a predictor.

- **Prohibited:** `random_pooled_cv`, `stratified_random_pooled_cv`, any fold
  assignment ignoring cohort.
- **Mandatory:** leave-one-cohort-out.
- **Required baselines in every model comparison:** cohort-identity-only,
  platform-identity-only, prevalence-only.
- Batch annotation covers only **450 of 764** rows, so batch adjustment cannot be
  applied uniformly.

## 7. Upstream expression processing (was undocumented in v1.0)

See `upstream_processing.json` and `feature_mapping.parquet`.

`curatedOvarianData` maps probesets to HGNC symbols **upstream via Biomart** — this
pipeline performs no probe collapsing of its own. Multi-mapping probes are encoded as
composites like `A///B`, and the canonical setting
`probes.not.mapped.uniquely = "drop"` discards them. v1.0 exported only uniquely
mapped rows, which matches the canonical behaviour but was never documented.

Composites carrying panel genes, whose signal is therefore **excluded**:

| Cohort | Composites | Features with `///` |
|---|---|---|
| GSE17260 | `BRAF///BRAFP1`, `PTEN///PTENP1`, `SLC31A1P1///SLC31A1` | 1,558 / 20,106 |
| GSE26193 | `PTEN///PTENP1` | 1,292 / 19,816 |
| GSE30161 | `PTEN///PTENP1` | 1,292 / 19,816 |
| GSE49997 | none | 0 / 16,048 |
| GSE9891 | `PTEN///PTENP1` | 1,292 / 19,816 |

### 7.1 Raw vs rescaled — two files, never confused

| File | Rescaled | Model-ready |
|---|---|---|
| `../track_b_public_v1/track_b_14gene_expression.parquet` | no | **no** |
| `track_b_14gene_expression_canonical_rescaled.parquet` | yes | **no** |

The raw export is **preserved untouched** (SHA-256
`18a4ff856bd2abff0b54b737e1ce5d78714efdcf1879a6284f79dda11e613b1c`, byte-identical to
the frozen commit). The rescaled view applies the exact package-documented rule from
`createEsetList.R`:

```r
exprs(eset) <- t(scale(t(exprs(eset))))
```

per-gene z-score **within each study**, R `scale()` centring on the mean and dividing
by the n-1 standard deviation, applied before any sample removal. Reproduced to
4.4e-15 across all 70 gene-by-cohort blocks; 0 zero-variance pairs.

Raw cross-platform values are **not** model-ready and must never be described as
such. The rescaled view is for canonical comparability only and is **not** a
substitute for fold-contained normalization inside a model fit.

### 7.2 GSE26193 recurrence-day precision

The GSE26193 non-integer count is **tolerance dependent** and both figures are
published, because a single headline number without a stated tolerance is ambiguous:

| Comparison | GSE26193 non-integer | Other four cohorts |
|---|---|---|
| exact (deviation != 0) | 107 of 107 | 0 |
| deviation > 1e-6 days | 106 of 107 | 0 |

No GSE26193 value is exactly integral. The maximum deviation from an integer is
**0.012450000000171713 days** (about 1.08 seconds). The underlying source values are
integer **days** that passed through a lossy upstream conversion; the intermediate unit
is not stated by the package and is **not** asserted here.

Nothing is rounded in place. The exact stored double is preserved, its `%.17g`
representation is exported as `days_to_tumor_recurrence_exact_repr`, and the recovered
integer is exported separately as `days_to_tumor_recurrence_integer_days` alongside
`days_to_tumor_recurrence_integer_deviation_days`. Recovery is never suppressed: the
33 values whose deviation exceeds the documented 1e-3-day tolerance are still published
with their deviation, so the conversion error is visible rather than being represented
as a missing value. Sub-day noise cannot move a sample across the 183-day cut, and no
GSE26193 label depends on it.

## 8. Files

| File | Purpose |
|---|---|
| `canonical_patient_selection.json` | parsed config, full 292-ID removal list, rule semantics, counterpart-identifiability evidence |
| `population_definitions.json` | the two prespecified populations |
| `denominator_variants.json` | 18 variants, coincidence analysis, not-reconciled conclusion |
| `endpoint_variants.json` | 5 cuts, flags, transition matrices, pinned sensitivity |
| `cohort_platform_confounding.json` | prevalence heterogeneity, platform/scale, CV prohibition |
| `upstream_processing.json` | probe mapping, composites, rescaling rule, day precision |
| `duplicate_audit_v1_1.json` | scoped audit statement, package-wide blacklist |
| `validation_scope.json` | what the 67 v1.0 checks did and did not establish, plus the C9 count correction |
| `CORRECTION_NOTICE.json` | machine-readable superseded → replacement map |
| `schema_v1_1.json` | field contracts |
| `cohort_sample_manifest_v1_1.parquet` | 764 x 41 |
| `track_b_phenotypes_v1_1.parquet` | 764 x 58 |
| `track_b_14gene_expression_canonical_rescaled.parquet` | 764 x 16 |
| `feature_mapping.parquet` | 76 x 8 feature provenance |
| `SOURCE_CHECKSUMS_v1_1.sha256`, `MANIFEST_v1_1.json` | integrity |

## 9. Regeneration

```sh
export R_LIBS_USER=/workspace/.Rlib OUT_DIR=/workspace/tb_out
bash    scripts/track_b_data/01_acquire_package.sh   # network
Rscript scripts/track_b_data/02_extract_cohorts.R
python3 scripts/track_b_data/03_geo_crosscheck.py    # network
python3 scripts/track_b_data/04_build_derived.py     # offline, deterministic
python3 scripts/track_b_data/05_validate.py          # 67 checks, frozen v1.0 layer
python3 scripts/track_b_data/06_build_corrections.py # offline, deterministic
python3 scripts/track_b_data/07_validate_corrections.py
```

`06_build_corrections.py` opens with a hard integrity gate: it recomputes all 9 frozen
v1.0 file hashes and exits non-zero on any mismatch, so the correction layer cannot be
built on top of a modified pre-correction layer.

The 14-gene panel order is contractual:
`MFAP4, KRAS, CCNE1, NF1, PTEN` (frozen five), then
`PALB2, BRCA1, BRCA2, TP53, CDK12, SLC31A1, KEAP1, BRAF, NRAS`.
No model is fitted anywhere in this pipeline and no model coefficients appear in any
committed artifact.
