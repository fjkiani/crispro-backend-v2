# Ovarian Cancer Resistance Gene Universe — Production Registry

**Version:** v2.1 (post-hardening)
**Date:** 2026-05-09
**Branch:** feat/v3-sl-therapy-bridge
**Status:** LOCKED — 22 canonical genes + 1 RNA marker

---

## Overview

The v2 Resistance Prophet uses three separate gene/marker registries that must be reconciled:

| Registry | File | Count | Purpose |
|----------|------|-------|---------|
| `OV_HIGH_RISK_GENES` | `api/services/resistance_prophet/constants.py` | 16 | Prophet genomic resistance detection |
| `GENE_TO_RESISTANCE_CLASS` | `api/services/kill_chain/vectors.py` | 26 | Kill Chain routing → resistance class → next-strike vector |
| `OV_TRANSCRIPTOMIC_MARKERS` | `api/services/resistance_prophet/constants.py` | 1 | RNA-seq transcriptomic resistance layer |

**Total unique genes across all layers:** 29 genomic + 1 RNA = 30

**Canonical production set:** 22 genes (21 genomic + 1 RNA-seq marker)

**23rd gene:** NF1 → MAPK_BYPASS. NF1 is validated (TCGA_OV_469, RR=2.10) and is now wired into Kill Chain (PATCH 7, commit TBD). The "23-gene" target is now met.

---

## Canonical 23-Gene Exploitation Set

### Validation Tier Definitions
- **VALIDATED**: Cohort-validated with dataset + metric (RR, AUROC, p-value, n)
- **LITERATURE_ONLY**: Mechanistically plausible from peer-reviewed literature; no OV-specific cohort metric
- **HEURISTIC**: Internal inference; no external validation source
- **PLACEHOLDER**: Stub entry; not yet implemented

---

### Group 1: BRCA/HRD Sensitivity (5 genes)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| BRCA1 | VALIDATED | somatic_mutation | NCCN_Guidelines | Standard of care | SENSITIVITY | BRCA_REVERSION | PARPi, platinum | Prophet: sensitivity marker; KC: BRCA_REVERSION vector |
| BRCA2 | VALIDATED | somatic_mutation | NCCN_Guidelines | Standard of care | SENSITIVITY | BRCA_REVERSION | PARPi, platinum | Prophet: sensitivity marker; KC: BRCA_REVERSION vector |
| RAD51C | VALIDATED | somatic_mutation | ARIEL3 | Phase III trial | SENSITIVITY | BRCA_REVERSION | PARPi | Prophet: sensitivity marker; KC: BRCA_REVERSION vector |
| RAD51D | VALIDATED | somatic_mutation | ARIEL3 | Phase III trial | SENSITIVITY | BRCA_REVERSION | PARPi | Prophet: sensitivity marker; KC: BRCA_REVERSION vector |
| PALB2 | LITERATURE_ONLY | somatic_mutation | PMID_23047548 | Case series | SENSITIVITY | BRCA_REVERSION | PARPi, platinum | KC only (no Prophet entry — KC_ONLY_GAP) |

**Wiring gaps:** PALB2 is in Kill Chain but NOT in `OV_HIGH_RISK_GENES`. It should be added to Prophet as SENSITIVITY with LITERATURE_ONLY tier (next PR).

---

### Group 2: HR Restoration / Shieldin Complex (4 genes)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| TP53BP1 | LITERATURE_ONLY | somatic_mutation | Lin_et_al_2019 | Mechanistic | RESISTANCE | HR_RESTORATION_NON_REVERSION | PARPi | Prophet + KC; probability += DDR signal |
| SHLD1 | LITERATURE_ONLY | somatic_mutation | Dev_et_al_Science_2018 | Mechanistic | RESISTANCE | HR_RESTORATION_NON_REVERSION | PARPi | Prophet + KC; same mechanism as TP53BP1 |
| SHLD2 | LITERATURE_ONLY | somatic_mutation | Dev_et_al_Science_2018 | Mechanistic | RESISTANCE | HR_RESTORATION_NON_REVERSION | PARPi | Prophet + KC; shieldin complex member |
| MAD2L2 | LITERATURE_ONLY | somatic_mutation | Jaspers_et_al_Nature_2013 (PMID:23103855) | Mechanistic | RESISTANCE | HR_RESTORATION_NON_REVERSION | PARPi | Prophet + KC; REV7/shieldin anchor |

**Note:** All 4 shieldin genes are LITERATURE_ONLY — no OV cohort RR. Mechanistic evidence is strong but clinical validation is pending.

---

### Group 3: Replication Stress (2 genes)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| CCNE1 | VALIDATED | CNA_amplification | ARIEL3_Feedback | Phase III trial | RESISTANCE | CCNE1_AMPLIFICATION | PARPi, platinum | Prophet + KC; DDR↓ MAPK↑ VEGF↑ vector |
| CDK12 | VALIDATED | somatic_mutation | TCGA_OV_585+MSK_SPECTRUM_39 | 9/585 (1.5%), 1/39 (2.6%) | RESISTANCE | CDK12_TDP | PARPi (ambiguous), IO-preferred | Prophet + KC; DDR↓ IO↑↑ vector |

**Note:** CCNE1 is a CNA (amplification), not a point mutation. The Prophet genomic detector currently checks for CCNE1 in somatic mutations — CNA input is a known gap (TF2-SLOP-004).

---

### Group 4: PI3K/MAPK Bypass (2 genes)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| PTEN | LITERATURE_ONLY | somatic_mutation | TCGA_OV_PI3K_pathway | Pathway analysis | RESISTANCE | PTEN_LOSS_BYPASS | PARPi, platinum | KC only (no Prophet entry — KC_ONLY_GAP) |
| NF1 | VALIDATED | somatic_mutation | TCGA_OV_469 | RR=2.10, n=469 | RESISTANCE | MAPK_BYPASS | platinum | Prophet + KC (PATCH 7); DDR↓ MAPK↑↑ vector |

**Wiring gaps:** PTEN is in Kill Chain but NOT in `OV_HIGH_RISK_GENES`. Next PR: add PTEN to Prophet as RESISTANCE/LITERATURE_ONLY.

---

### Group 5: NRF2 Activation (2 genes)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| KEAP1 | LITERATURE_ONLY | somatic_mutation | PMID_25114896 | 90% HGSOC disruption | RESISTANCE | NRF2_ACTIVATION | platinum, chemo | KC only (no Prophet entry — KC_ONLY_GAP) |
| CUL3 | LITERATURE_ONLY | somatic_mutation | PMID_25114896 | 90% HGSOC disruption | RESISTANCE | NRF2_ACTIVATION | platinum, chemo | KC only (no Prophet entry — KC_ONLY_GAP) |

**Wiring gaps:** KEAP1 and CUL3 are in Kill Chain but NOT in `OV_HIGH_RISK_GENES`. Next PR: add both to Prophet.

---

### Group 6: Drug Uptake Loss (1 gene)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| SLC31A1 | LITERATURE_ONLY | rna_seq_expression | PMID_32816860 | Downregulation promotes cisplatin resistance | RESISTANCE | DRUG_UPTAKE_LOSS | platinum | KC only (no Prophet entry — KC_ONLY_GAP) |

**Note:** SLC31A1 (CTR1) is expression-driven, not mutation-driven. Signal modality is RNA-seq, not somatic mutation. The Kill Chain signal `SIGNAL_SLC31A1_LOSS` uses log2FC threshold of -1.5.

---

### Group 7: Lineage Plasticity (1 gene)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| RB1 | VALIDATED | somatic_mutation | MSK_SPECTRUM_39 | H000021 (RB1+TP53 FS), H000023 (RB1 deepdel+TP53 splice) | RESISTANCE | LINEAGE_PLASTICITY | PARPi, platinum, standard chemo | Prophet + KC; requires TP53 co-loss for full activation |

**Note:** RB1 alone triggers LINEAGE_PLASTICITY in Kill Chain. The compound rule (RB1+TP53 co-loss) is handled by `detect_lineage_plasticity()` in `signals/ovarian.py`.

---

### Group 8: Drug Efflux (1 gene)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| ABCB1 | VALIDATED | CNA_fusion | Patch_2015_S12.15+Christie_2019_109pt | 4/92 (4.3%) fusions, 109-pt cohort | RESISTANCE | DRUG_EFFLUX | PARPi, platinum, taxane | Prophet + KC; Efflux↑↑ DDR↓ vector |

---

### Group 9: Antigen Presentation Loss (1 gene)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| B2M | VALIDATED | somatic_mutation | TCGA_OV_316+Sade_Feldman_2017 | 2/316 translation_start_site muts | RESISTANCE | ANTIGEN_PRESENTATION_LOSS | IO | Prophet + KC; IO↑↑ DDR↓ vector |

---

### Group 10: SLFN11 Silencing (1 gene)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| SLFN11 | VALIDATED | methylation | Murai_2016+Stewart_2017 | Mechanistic + clinical | RESISTANCE | SLFN11_SILENCING | PARPi, platinum | Prophet + KC; DDR↓ PI3K↑ VEGF↑ vector |

**Note:** SLFN11 silencing is primarily methylation-driven, not somatic mutation. The current Prophet detector checks for SLFN11 in somatic mutations — methylation input is a gap.

---

### Group 11: MBD4 (Prophet-only, heuristic)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| MBD4 | HEURISTIC | somatic_mutation | Zeta_Protocol_Inference | Internal inference only | SENSITIVITY | NOT_WIRED | PARPi (SL) | Prophet only; sensitivity marker; no KC routing |

**WARNING:** MBD4 is the only HEURISTIC gene in the canonical set. Its validation source (`Zeta_Protocol_Inference`) is an internal inference, not a published cohort. It must NOT be presented to users as validated evidence. All MBD4-driven outputs must carry `evidence_status: "heuristic_only"`.

---

### Group 12: RNA-seq Layer (1 marker)

| Gene | Tier | Signal Modality | Validation Source | Metric | Effect | KC Class | Affected Therapies | Output Behavior |
|------|------|----------------|-------------------|--------|--------|----------|--------------------|-----------------|
| MFAP4 | VALIDATED | rna_seq_expression | GSE63885 | AUROC=0.763 | RESISTANCE | NOT_WIRED | intrinsic resistance | RNA-seq only; signal_type=TRANSCRIPTOMIC_RESISTANCE; threshold=1.5 (log2fc proxy) |

---

## Wiring Status Summary

| Status | Count | Genes |
|--------|-------|-------|
| FULLY_WIRED (Prophet + KC) | 15 | BRCA1, BRCA2, RAD51C, RAD51D, CCNE1, CDK12, TP53BP1, SHLD1, SHLD2, MAD2L2, RB1, ABCB1, B2M, SLFN11, NF1 |
| PROPHET_ONLY_GAP | 1 | MBD4 (needs KC class or explicit DOCS_ONLY) |
| KC_ONLY_GAP | 5 | PALB2, PTEN, KEAP1, CUL3, SLC31A1 (need Prophet entries) |
| RNA_ONLY | 1 | MFAP4 (correct — transcriptomic layer) |
| NOT_WIRED | 0 | — |

---

## Excluded Genes (in Kill Chain code, NOT canonical)

These 7 genes are in `GENE_TO_RESISTANCE_CLASS` for routing purposes but are **not part of the canonical 23-gene exploitation set**. They are labeled DOCS_ONLY.

| Gene | KC Class | Reason for Exclusion |
|------|----------|----------------------|
| CDK2 | CCNE1_AMPLIFICATION | Downstream effector of CCNE1; therapeutic target, not resistance marker |
| AKT1 | PTEN_LOSS_BYPASS | Downstream of PTEN; AKT1 mutations rare in HGSOC (<2%); no OV cohort |
| PIK3CA | PTEN_LOSS_BYPASS | PI3K pathway; validated in endometrial, not HGSOC |
| RBX1 | NRF2_ACTIVATION | NRF2 complex; KEAP1 is canonical driver; RBX1 no OV-specific validation |
| TAP1 | ANTIGEN_PRESENTATION_LOSS | B2M is canonical OV marker; TAP1 no OV cohort data |
| HLA-A | ANTIGEN_PRESENTATION_LOSS | Expression-driven in OV, not mutation-driven; no OV somatic cohort |
| HLA-B | ANTIGEN_PRESENTATION_LOSS | Expression-driven in OV, not mutation-driven; no OV somatic cohort |

---

## Hidden Logit Model Inputs (RES-OV-P0-008 — OPEN)

The Prophet logit model (`signals/ovarian.py` L806) hardcodes these genes as "MAPK mutants" that influence resistance probability:

| Gene | Role in Model | Registry Entry | Validation Tier | Status |
|------|--------------|----------------|-----------------|--------|
| BRAF | MAPK_mutant=1 in logit | NONE | NONE | HIDDEN — must be added to registry |
| KRAS | MAPK_mutant=1 in logit | NONE | NONE | HIDDEN — must be added to registry |
| NRAS | MAPK_mutant=1 in logit | NONE | NONE | HIDDEN — must be added to registry |

**Action required (RES-OV-P0-008):** Add BRAF, KRAS, NRAS to `OV_HIGH_RISK_GENES` as LITERATURE_ONLY entries with explicit `logit_model_input: true` flag. These are MAPK pathway activators that affect platinum resistance probability in the logit model but have no formal registry entry.

---

## Honest Limitations

1. **Gene count:** 22 canonical genes (not 23). The 23rd gene (NF1 → MAPK_BYPASS) is now wired after PATCH 7.
2. **Transcriptomic panel:** Only 1 RNA-seq marker (MFAP4, AUROC=0.763, GSE63885). Not a validated panel.
3. **MBD4:** HEURISTIC tier. Source is internal inference (`Zeta_Protocol_Inference`). Not cohort-validated.
4. **Shieldin complex (SHLD1/SHLD2/MAD2L2/TP53BP1):** LITERATURE_ONLY. No OV cohort RR.
5. **CCNE1:** CNA amplification, not point mutation. Current Prophet checks somatic mutations only — CNA input gap (TF2-SLOP-004).
6. **SLFN11:** Methylation-driven silencing. Current Prophet checks somatic mutations only — methylation input gap.
7. **ctDNA:** Accepted by Kill Chain (`add_ctdna_signal`) but NOT wired into Prophet probability (RES-OV-P0-006 — OPEN).
8. **KELIM:** Local log-linear regression shim (numpy polyfit). Not an API-backed KELIM calculator. `modeling_approach = "local_log_linear_shim"` (honest label after PATCH 5).
9. **Logit model coefficients:** Simulation priors anchored to Colomban et al. Must be re-fitted on real OV cohort data before clinical use.
10. **BRAF/KRAS/NRAS:** Hidden logit model inputs with no registry entry (RES-OV-P0-008 — OPEN).

---

## Test Coverage

| Gene/Subsystem | Test | File | Status |
|----------------|------|------|--------|
| OV_HIGH_RISK_GENES count | test_harness_a_evidence_base | test_resistance_prophet_production.py | PASSING |
| MBD4 heuristic label | test_harness_a_evidence_base | test_resistance_prophet_production.py | PASSING |
| BRAF/KRAS/NRAS not in registry | test_harness_a_evidence_base | test_resistance_prophet_production.py | PASSING |
| olaparib normalization | test_closure_res_ov_p0_003_olaparib_normalization | test_resistance_prophet_production.py | PASSING |
| TRANSCRIPTOMIC_RESISTANCE signal type | test_harness_b_rnaseq_transcriptomic | test_resistance_prophet_production.py | PASSING |
| Kill Chain 2-of-3 | test_harness_c_kill_chain_2of3 | test_resistance_prophet_production.py | PASSING |
| KELIM honest label | test_harness_d_kelim_timing_engine | test_resistance_prophet_production.py | PASSING |
| ctDNA stub label | test_harness_e_ctdna_mrd | test_resistance_prophet_production.py | PASSING |
| NF1 → MAPK_BYPASS | test_harness_a_evidence_base | test_resistance_prophet_production.py | PASSING |
| Full harness suite | All 15 new tests | test_resistance_prophet_production.py | 52/52 PASSING |
