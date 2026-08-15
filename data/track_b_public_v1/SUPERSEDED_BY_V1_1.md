# SUPERSEDED — read `../track_b_public_v1_1/` before using anything in this directory

This directory is the **pre-correction** Track B public-cohort layer. It is kept
**byte-for-byte frozen** at commit `88a019555300f9eaa1d2bd06f363c239da0c1a89` so
the superseded state stays auditable. Nothing in it was rewritten, amended or
squashed.

Several statements made in this layer were **overstated or incomplete**. They are
corrected in `../track_b_public_v1_1/`, and every superseded statement is mapped
to its replacement in machine-readable form in
`../track_b_public_v1_1/CORRECTION_NOTICE.json`.

## What was wrong

| # | This layer said | Corrected to |
|---|---|---|
| C1 | "Duplicate audit: zero duplicates." | Zero duplicate fingerprints **within the selected five cohorts only**. The package-wide canonical blacklist flags **26 further GSE17260 samples** that a within-five audit structurally cannot detect. |
| C2 | "Track B analysis inputs." | **Provenance-complete candidate inputs.** Modeling additionally requires an explicit endpoint choice, an explicit canonical-population choice, and fold-contained normalization. |
| C3 | "68 checks, 0 failures." | 67 checks passed and establish internal consistency, provenance integrity and deterministic regeneration. They do **not** establish package-wide duplicate freedom, endpoint threshold robustness, cross-cohort comparability, platinum-free-interval equivalence, or model readiness. |
| C4 | 574/52 framed as the closest candidate for the documented 518/52. | **Withdrawn.** 2 of 18 prespecified variants land on 52 events, so event agreement is coincidental. No variant reaches 518 samples. `TRACK_B_DENOMINATOR_NOT_RECONCILED`. |
| C5 | 183-day window documented with a reference-timepoint caveat only. | The endpoint is **materially threshold-sensitive**: a one-month shift changes resistant events by about **-19 or +16**. Five prespecified cuts, boundary flags and transition matrices are now published. |
| C6 | Cohorts differ in platform and scale; no cross-cohort normalization applied. | Cohort prevalence differs significantly (chi2 = 12.6396, dof = 4, p = 0.013178, 2.62x range). `RANDOM_POOLED_CV_PROHIBITED_COHORT_OUTCOME_CONFOUNDING` — leave-one-cohort-out is mandatory. |
| C7 | "No silent probe collapsing was performed." | Correct only for *this* pipeline. `curatedOvarianData` already mapped probesets to HGNC symbols upstream via Biomart and encodes multi-mapping probes as composites such as `PTEN///PTENP1`, which are excluded from the exported unique-symbol matrix. |
| C8 | Recurrence days reported as exported. | GSE26193 values are non-integer from a lossy upstream conversion (106 of 107, max deviation 0.01245 days). Exact values retained; recovered integer days exported separately. |
| C9 | "Standalone validator 05_validate.py: 68 checks pass." (commit 88a0195 message body) | The validator emits **67** `[PASS]` lines and 0 failures. The committed 68 is an off-by-one from a loose `PASS` line count that also matched the terminal `ALL CHECKS PASSED` summary line. No check was removed and no check changed outcome; the validator and the data are byte-identical to the commit. |

## Reading order

1. `../track_b_public_v1_1/CORRECTION_NOTICE.json` — every superseded statement and its replacement.
2. `../track_b_public_v1_1/README.md` — the corrected dataset description.
3. `../track_b_public_v1_1/population_definitions.json` — the two prespecified populations. **Neither is a default.**
4. `../track_b_public_v1_1/endpoint_variants.json` — threshold sensitivity, flags and transition matrices.
5. `../track_b_public_v1_1/cohort_platform_confounding.json` — why random pooled cross-validation is prohibited.

## Note on this file

This banner is **not** listed in this directory's frozen `MANIFEST.json` or
`SOURCE_CHECKSUMS.sha256`, because those were generated before the correction and
are deliberately left untouched. Its hash is recorded in
`../track_b_public_v1_1/MANIFEST_v1_1.json` instead. Adding it does not alter any
pre-existing file hash in this directory.

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
