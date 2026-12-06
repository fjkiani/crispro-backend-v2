---
name: evo2-sae-variant-calibration-gate
description: >-
  Audit Evo2-7B and 32,768-feature Layer-26 Sparse Autoencoder (SAE) variant
  scoring pipelines for GRCh38 coordinate/reference hygiene, consequence-class
  confounding (missense-only vs truncating/splice AUROC), feature-set
  overfitting, and dead/identical sequence bugs. Use whenever scoring variants
  with Evo2/SAE, evaluating VUS triage calibration, or reporting AUROC/feature
  discovery metrics.
---

# Evo2-7B → 32K SAE Variant Scoring & Calibration Gate

## Hard Laws (Prevent Coordinate Bugs & Inflated AUROCs)

1. **Zero Identical-Sequence or Ref-Mismatch Scoring (`VCF_REF_HYGIENE`).**
   - Every scored variant MUST have GRCh38 `chrom`, 1-based `pos`, `ref`, `alt`, and `strand` (`+1` or `-1`).
   - `ref` MUST differ from `alt` (`ref.upper() != alt.upper()`), alleles must be valid DNA (`A/C/G/T`), and `ref` MUST be verified against GRCh38 reference FASTA/UCSC/Ensembl BEFORE scoring. Any mismatch = **ABORT** (never score identical sequences and call delta = `0.0`).

2. **Mandatory Consequence-Stratified AUROC (`BAN_CONSEQUENCE_INFLATION`).**
   - Pooling nonsense/frameshift/canonical-splice Pathogenic variants against Synonymous Benign controls artificially inflates AUROC to `>0.95` while hiding whether the model can actually separate **Pathogenic Missense vs Benign Missense**!
   - **REQUIRED:** Every benchmark report MUST report AUROC + 2,000-bootstrap 95% CI + Mann-Whitney `p_2s` separately for:
     1. **Pooled Pathogenic vs Benign** (all classes),
     2. **Missense-ONLY (`Pathogenic Missense` vs `Benign Missense`)** — the true clinical VUS difficulty bar,
     3. **Splice / Non-coding (`Pathogenic Splice` vs `Benign Intronic/Synonymous`)**.
   - Reporting ONLY pooled AUROC without the Missense-ONLY split = **INSTANT REJECT (`CONFOUNDED_CONSEQUENCE_MIX`)**.

3. **Explicit Feature-Set Separation (Do Not Overclaim Diamond-9).**
   - **Diamond-9** (`[27607, 26220, 16337, 12893, 6020, 22868, 1407, 31362, 9738]`) are oncology/DDR-selected features (historically audited as noise on ovarian platinum response mean CV AUROC `0.555` unless re-validated per focal locus).
   - **Brixi *Nature* 2026 Mechanistic Latents** (`#24278` Stop/Frameshift, `#15680` Exon/CDS, `#1050` 5' Acceptor, `#25666` 3' Donor, `#28741` Alpha-helix, `#22326` Beta-sheet) are general structural/splicing detectors.
   - **Unbiased 32K Discovery** (e.g., `#23976` Donor splice latent discovered in Phase 0 ASD pilot) MUST be evaluated with nested cross-validation / Benjamini-Hochberg FDR across all 32,768 latents to prevent post-hoc cherry-picking.
   - **REQUIRED:** Always report Diamond-9, Nature-6, and Unbiased 32K separately—never claim an unvalidated feature set is a universal clinical biomarker.

4. **Signed vs Unsigned Delta Disclosure.**
   - Focal `peak |ΔSAE|` (e.g., `Center ± 64 bp`) is **unsigned**. Explicitly declare whether each feature is unsigned (`|alt - ref|`) or signed (`alt - ref`). Never use unsigned `|ΔSAE|` to claim directional Gain-of-Function vs Loss-of-Function.

5. **Dead-Payload & Zero-Variance Check.**
   - If `>=20%` of scored variants return exact `0.0` across all tracked SAE features (or identical feature vectors across distinct alleles), flag `DEAD_SAE_PAYLOAD` and **ABORT**—do not compute AUROC on dead/cached zeros.

## Mandatory Execution Steps

### Step 1 — Export Scored Variant Panel CSV
Required columns:
`gene,clinvar_id,chrom,pos,ref,alt,strand,consequence_class,truth_label,ref_verified_grch38,diamond9_peak_abs,nature6_peak_abs,delta_signed_or_unsigned`

Where `consequence_class` is one of: `missense`, `nonsense`, `frameshift`, `splice`, `synonymous`, `intronic`, `utr`, `other`; and `truth_label` is `pathogenic`, `benign`, or `vus`.

### Step 2 — Run the Variant/SAE Calibration Auditor

```bash
python3 scripts/audit_variant_sae_panel.py \
  --table /path/to/scored_variants.csv \
  --metrics-json /path/to/benchmark_metrics.json \
  --out /path/to/sae_calibration_gate.json
```

- Exit `0` (`PASS`): Coordinates valid, zero dead payloads, consequence-stratified AUROC verified.
- Exit `1` (`REJECT`): Fix coordinate/consequence/dead-payload violations before reporting.

### Step 3 — Forced Calibration Table in Final Reply

| Stratum | n_path / n_benign | Feature Set | AUROC (95% CI) | MWU p_2s | Signed/Unsigned | Conf (H/M/L) |
|---|---|---|---|---|---|---|
| Pooled All | | | | | | |
| **Missense-ONLY** | | | | | | |
| Splice / Non-coding | | | | | | |

## Depth Checklist

| # | Gate | Status |
|---|---|---|
| 1 | 100% of variants GRCh38-ref verified (`ref != alt`, valid bases) | |
| 2 | Zero dead/all-zero SAE payloads (`<20%` zero rows) | |
| 3 | Missense-ONLY AUROC reported separately from pooled AUROC | |
| 4 | Diamond-9 vs Nature-6 vs Unbiased 32K reported separately (with FDR if 32K scan) | |
| 5 | Signed vs unsigned delta explicitly labeled | |
| 6 | `scripts/audit_variant_sae_panel.py` exited `0` | |
