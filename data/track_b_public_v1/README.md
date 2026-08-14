# Track B public cohorts, v1 - harmonized analysis inputs

**RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.**

Compact, Git-safe derived inputs for the five public ovarian-cancer expression cohorts that
Track B reproduction requires. Every value here is copied from the official Bioconductor
`curatedOvarianData` package without rescaling, renormalisation, or imputation. No model is fitted
in this directory and no model output is used to derive any field.

This dataset is the source material that the previously BLOCKED gate
`TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE` was waiting on. Acquiring it does not
by itself change the Track B grade.

## 1. Provenance

| Item | Value |
|---|---|
| Package | `curatedOvarianData` 1.44.0 |
| Bioconductor | 3.20 |
| R | 4.4.3 (2025-02-28), `x86_64-conda-linux-gnu` |
| Source URL | `https://bioconductor.org/packages/3.20/data/experiment/src/contrib/curatedOvarianData_1.44.0.tar.gz` |
| Source size | 400,072,625 bytes |
| Source sha256 | `692394c66d501b0630678ce9a1ea54e4a6d0c5e8947efa807f65d61876d88036` |
| Source `Last-Modified` | Thu, 24 Apr 2025 17:22:05 GMT |
| Downloaded (UTC) | 2026-08-14T18:56:35Z |
| Extracted (UTC) | 2026-08-14T18:58:47Z |

Bioconductor 3.20 was pinned, not floated, because its `curatedOvarianData` build matches R 4.4.3.
Full pins and `sessionInfo()` are in `environment/track_b_data/`.

The 400 MB upstream tarball is **not committed**. Its checksum is recorded in
`SOURCE_CHECKSUMS.sha256` so a re-download can be verified byte-for-byte.

## 2. Accession to package object mapping

The mapping is exact and 1:1; no accession required a substitute or a related series.

| GEO accession | Package object | Package annotation | GEO platform | Features | Samples | PubMed |
|---|---|---|---|---|---|---|
| GSE17260 | `GSE17260_eset` | `hgug4112a` | GPL6480 | 20,106 | 110 | 20300634 |
| GSE26193 | `GSE26193_eset` | `hgu133plus2` | GPL570 | 19,816 | 107 | 22101765 |
| GSE30161 | `GSE30161_eset` | `hgu133plus2` | GPL570 | 19,816 | 58 | 22348014 |
| GSE49997 | `GSE49997_eset` | *(empty in package)* | GPL2986 | 16,048 | 204 | 22497737 |
| GSE9891  | `GSE9891_eset`  | `hgu133plus2` | GPL570 | 19,816 | 285 | 18698038 |

764 samples total. Sample names shipped by the package **are** GEO GSM identifiers, so
`public_sample_id` is directly resolvable at GEO. No cohort had duplicated feature names.
`object_inventory.json` records all 30 objects in the package, including the 25 not used.

## 3. GEO cross-check

For each accession, `scripts/track_b_data/03_geo_crosscheck.py` fetched
`https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=<ACC>&targ=self&form=text&view=brief`
and compared the deposited GSM set with the package sample set.

All five: deposited count equals package count, `only_in_geo = 0`, `only_in_package = 0` -> **PASS**.
GEO platform identifiers were taken from the same GEO record, not from the package, because
`GSE49997_eset` ships an empty annotation string.

## 4. Denominators

`annot` counts samples carrying any clinical annotation. A sample is counted as *unannotated* only
when all of `histological_type`, `summarystage`, `summarygrade`, `tumorstage`, `grade`,
`age_at_initial_pathologic_diagnosis`, `days_to_tumor_recurrence`, `recurrence_status`,
`days_to_death`, `vital_status`, `debulking` are empty.

| Cohort | GEO | Package | Annotated | Analysis set | Resistant | Prevalence | Strict-platinum set | Strict resistant |
|---|---|---|---|---|---|---|---|---|
| GSE17260 | 110 | 110 | 110 | 110 | 17 | 0.1545 | 110 | 17 |
| GSE26193 | 107 | 107 | 107 | 107 | 9 | 0.0841 | 0 | 0 |
| GSE30161 | 58 | 58 | 58 | 53 | 9 | 0.1698 | 53 | 9 |
| GSE49997 | 204 | 204 | 194 | 193 | 13 | 0.0674 | 0 | 0 |
| GSE9891 | 285 | 285 | 285 | 231 | 15 | 0.0649 | 219 | 14 |
| **Pooled** | **764** | **764** | - | **694** | **63** | **0.0908** | **382** | **40** |

Pooled counts are bookkeeping only. Expression is **not** pooled across cohorts.

### 4.1 GSE49997: 204 deposited vs 194 analyzed

This is the discrepancy that motivated the reconciliation requirement, and it resolves in the data
rather than by assertion. The package ships **204** samples, matching GEO exactly - it does not ship
194. Exactly **10** rows carry no clinical annotation at all: every one of the clinical fields above
is empty for them, `days_to_tumor_recurrence` is non-null for exactly the complementary 194, and the
empty sets for `histological_type`, `summarystage`, `recurrence_status`, `debulking`,
`days_to_tumor_recurrence`, `tumorstage`, `age_at_initial_pathologic_diagnosis`, `vital_status` and
`days_to_death` are all the *same* 10 rows.

```
204 deposited in GEO = 204 shipped in curatedOvarianData (PASS on sample-id set equality)
204 - 10 with no clinical annotation = 194 clinically annotated
194 -  1 failing the inclusion cascade = 193 in the analysis set
```

The 10 unannotated GSMs are: GSM1211542, GSM1211545, GSM1211562, GSM1211568, GSM1211629,
GSM1211636, GSM1211642, GSM1211682, GSM1211731, GSM1211738. They are retained as rows with
`included_in_analysis_set = false` and reason `EXCLUDED_ENDPOINT_INDETERMINATE`, not deleted.
The 1 further exclusion is a recorded non-recurrence censored before day 183.

Note that a published "194 analyzed" figure and this "194 clinically annotated" figure agree in
count; that agreement is reported as an arithmetic reconciliation, not as proof that the two sets
contain identical patients.

### 4.2 The documented Track B v3 pooled set does NOT reproduce

`api/services/resistance_prophet/research/manifests/track_b_cohorts.json` declares
`n_cohorts = 5`, `n_events = 52`, `n_total = 518`, and itself flags 518 as **INFERRED** (not
present in the v3 receipt; taken from `model_53_v2_comparator.json`).

Nine **pre-declared** candidate denominators were computed from the acquired data. The list was
fixed before the comparison and was not extended or tuned to hit 518/52:

| Candidate | n_total | n_events |
|---|---|---|
| `all_package_rows` | 764 | 67 |
| `analysis_set_permissive` | 694 | 63 |
| `strict_platinum_set` | 382 | 40 |
| `endpoint_definite_class` | 727 | 67 |
| `tumor_only` | 746 | 67 |
| `tumor_and_not_neoadjuvant` | 728 | 63 |
| `analysis_set_serous_only` | 616 | 53 |
| `analysis_set_late_stage_only` | 626 | 61 |
| `analysis_set_serous_late_stage` | **574** | **52** |

**Status: `NOT_RECONCILED`.** No candidate reproduces both numbers. The closest,
serous + late-stage within the analysis set, reproduces the documented event count exactly
(52) but overshoots the documented sample count by 56 (574 vs 518).

Read that carefully: matching an event count is weak evidence of matching a sample set, and this
is 1 of 9 candidates examined, so the agreement is reported as an observation, **not** as
identification of the original cohort. Because the repo already marks 518 as inferred, the
unexplained quantity is the denominator rather than the events.

Consequence: source-cohort *availability* is no longer the blocker, but this acquisition does not
reproduce the documented pooled Track B v3 sample set. Accordingly this commit changes **no** gate,
grade, artifact, or status value; `TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE` is left
exactly as it stands. Closing it would require the original inclusion rule, which is not recorded.

### 4.3 Exclusions, by first failing gate

The cascade is ordered and the first failing gate wins, so the tallies below do not double-count.

| Cohort | `EXCLUDED_SPECIMEN_NOT_INVASIVE_TUMOR` | `EXCLUDED_NEOADJUVANT_TREATED_SPECIMEN` | `EXCLUDED_ENDPOINT_INDETERMINATE` | Total |
|---|---|---|---|---|
| GSE17260 | 0 | 0 | 0 | 0 |
| GSE26193 | 0 | 0 | 0 | 0 |
| GSE30161 | 0 | 0 | 5 | 5 |
| GSE49997 | 0 | 0 | 11 | 11 |
| GSE9891 | 18 | 18 | 18 | 54 |
| Total | 18 | 18 | 34 | 70 |

GSE9891's 18 specimen exclusions are the `sample_type = borderline` samples; its 18 neoadjuvant
exclusions are `neo = y`.

## 5. Endpoint definition

Rule id `track_b_public_recurrence_window.v1`, window **183 days**. The only inputs are the package
fields `recurrence_status` and `days_to_tumor_recurrence`.

| Recorded state | `endpoint_resistance_class` | `endpoint_detail` |
|---|---|---|
| recurrence, days <= 183 | RESISTANT | `PRIMARY_RESISTANT` |
| recurrence, days > 183 | SENSITIVE | `PLATINUM_SENSITIVE` |
| norecurrence, days >= 183 | SENSITIVE | `PLATINUM_SENSITIVE` |
| norecurrence, days < 183 | INDETERMINATE | `CENSORED_BEFORE_ASSESSMENT` |
| missing either field | INDETERMINATE | `INDETERMINATE` |

Endpoint-detail counts over all 764 rows (before the inclusion cascade):

| Cohort | `PLATINUM_SENSITIVE` | `PRIMARY_RESISTANT` | `CENSORED_BEFORE_ASSESSMENT` | `INDETERMINATE` |
|---|---|---|---|---|
| GSE17260 | 93 | 17 | 0 | 0 |
| GSE26193 | 98 | 9 | 0 | 0 |
| GSE30161 | 44 | 9 | 1 | 4 |
| GSE49997 | 180 | 13 | 1 | 10 |
| GSE9891 | 245 | 19 | 11 | 10 |

GSE9891 shows 19 `PRIMARY_RESISTANT` rows but 15 resistant events in its analysis set: 4 resistant
rows are borderline or neoadjuvant specimens and are excluded by an earlier gate.

### 5.1 Reference-timepoint caveat (read before using the endpoint)

`days_to_tumor_recurrence` in `curatedOvarianData` is measured from **diagnosis/surgery, not from
the last platinum dose**. A 183-day window from diagnosis is therefore *stricter* than a true
platinum-free interval and enriches for refractory and very-early-recurrent disease. This label is
not interchangeable with a PFI-6 label derived from end of chemotherapy. Raw `days_to_tumor_recurrence`
values are exported in `track_b_phenotypes.parquet` so any other cut can be re-derived without
returning to the package.

### 5.2 `PRIMARY_REFRACTORY` is structurally unpopulatable

`primary_therapy_outcome_success` is empty in **all five** cohorts, so on-treatment progression
cannot be identified from this source. The class is declared unpopulatable with a reason in
`denominator_by_cohort.json` rather than being approximated. This mirrors the outcome contract
already committed for BriTROC.

### 5.3 Platinum receipt is unrecorded in two cohorts, hence two denominators

`pltx` is empty for all 107 GSE26193 samples and all 204 GSE49997 samples. It is `y` for all of
GSE17260 and GSE30161, and `y` 243 / `n` 39 / empty 3 in GSE9891.

Requiring documented platinum would drop 311 samples on a *recording* gap, not a *treatment* gap, so
receipt is carried as a recorded field `platinum_documented` with values `y`, `n`, `unrecorded`, and
two denominators are reported:

- **Analysis set** (permissive, 694 samples, 63 events): passes the inclusion cascade.
- **Strict-platinum set** (382 samples, 40 events, prevalence 0.1047): additionally requires
  `pltx = y`.

Neither is privileged here. Choose one explicitly downstream and report which.

## 6. Files

| File | Bytes | sha256 (see `SOURCE_CHECKSUMS.sha256`) |
|---|---|---|
| `cohort_sample_manifest.parquet` | 22,373 | `805ec7a3...` |
| `track_b_14gene_expression.parquet` | 92,440 | `18a4ff85...` |
| `track_b_phenotypes.parquet` | 45,825 | `61e6afd0...` |
| `denominator_by_cohort.json` | 9,818 | `88673c4c...` |
| `duplicate_audit.json` | 832 | `7d0e99a4...` |
| `object_inventory.json` | 15,229 | `aa9dcd05...` |
| `schema.json` | 2,463 | `aebf2978...` |

`SOURCE_CHECKSUMS.sha256` carries the full digests and `MANIFEST.json` adds sizes, row and column
counts, and the hashes of the pipeline scripts themselves. Column-level meaning is in `schema.json`.

Row ordering is deterministic: cohorts in the order GSE17260, GSE26193, GSE30161, GSE49997, GSE9891,
then `public_sample_id` ascending. All three parquet files carry the same 764 sample ids in the same
order.

## 7. Gene panel

`track_b_14gene_expression.parquet` holds the prespecified 14-gene panel in contractual column
order, frozen five first:

```
MFAP4, KRAS, CCNE1, NF1, PTEN,            <- frozen five
PALB2, BRCA1, BRCA2, TP53, CDK12, SLC31A1, KEAP1, BRAF, NRAS
```

All 14 genes are present in all five cohorts, and all five frozen genes are non-null in all 764 rows.
Column order is contractual; `schema.json` sets `gene_column_order_is_contractual: true`.

No model coefficients, signature weights, or prophet scores appear in any file in this directory.

## 8. What was deliberately not done

- **No cross-cohort normalisation.** Cohorts remain on their own platforms and scales. Observed
  ranges: GSE17260 [-9.131375, 14.074791], GSE26193 [2.6278, 14.5653], GSE30161 [2.6853, 14.2092],
  GSE49997 [-7.6318, 13.4646], GSE9891 [2.6023, 14.5661]. GSE17260 and GSE49997 are two-colour /
  log-ratio scales that include negative values; the other three are single-channel log2. Any
  cross-cohort modelling must handle this explicitly.
- **No probe collapsing in this pipeline.** `curatedOvarianData` already maps probes to one row per
  HGNC symbol upstream. That collapse is the package's, is not repeated here, and is not hidden:
  0 duplicated feature names were found in any cohort.
- **No value transformation.** R wrote each value with `%.17g` and the builder asserts that every
  parsed float re-formats to the identical string, so the committed float64 values round-trip the
  package values exactly.
- **No inferred endpoints.** Missing recurrence fields yield `INDETERMINATE`, never a guess.
- **No outcomes from model scores.** `schema.json` lists model scores, signature exposures and
  prophet outputs as forbidden endpoint inputs.
- **Nothing dropped by the duplicate audit.** Matches would be reported for review.

## 9. Duplicate audit

Fingerprint = sha256 over each sample's `%.17g` vector across the 14,704 HGNC symbols common to all
five cohorts (gene-list sha256 `a5440a1e22617f5ca6bec995a0038d67b5524447cf38000de707937e2c55c45f`).
Near-duplicates use Pearson r > 0.99 on mean-centred, unit-norm common-gene vectors.

| Check | Result |
|---|---|
| `public_sample_id` collisions across cohorts | 0 |
| Exact expression-fingerprint groups | 0 |
| Cross-cohort pairs r > 0.99 | 0 |
| Within-cohort pairs r > 0.99 | 0 |
| `unique_patient_ID` repeats within a cohort | 0 |
| `unique_patient_ID` collisions across cohorts | 0 |
| `alt_sample_name` collisions across cohorts | 0 |

Because the cohorts sit on different platforms and scales, a cross-cohort exact match or r > 0.99 is
the signal for a re-deposited sample. None was found, so the five cohorts are sample-disjoint at this
resolution.

## 10. Reproduction and validation

```bash
export R_LIBS_USER=/workspace/.Rlib OUT_DIR=/workspace/tb_out
bash    scripts/track_b_data/01_acquire_package.sh
Rscript scripts/track_b_data/02_extract_cohorts.R
python3 scripts/track_b_data/03_geo_crosscheck.py
python3 scripts/track_b_data/04_build_derived.py
python3 scripts/track_b_data/05_validate.py
```

`05_validate.py` checks sample alignment across the three parquet files, required genes and their
order, non-null frozen five, endpoint vocabulary and units, endpoint independence from model scores,
`SOURCE_CHECKSUMS.sha256` recomputation, byte-identical deterministic regeneration into a temporary
directory, and the absence of restricted identifiers or credential-shaped strings. Only public GEO
GSM identifiers and package-internal identifiers are committed; there are no patient names, dates of
birth, MRNs, or tokens.

Steps 01 and 03 need network access. Steps 04 and 05 are offline and deterministic.
