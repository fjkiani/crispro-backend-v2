# Validation Deficit Reports — SPE / Therapy Fit ovarian axes

**Status:** RUO engineering artifact. Generated 2026-07-20.
**Purpose:** For every axis currently labeled *Not Supported / Insufficient / Pending*, state
(a) the exact missing dataset, (b) the exact n required to clear the gate, and (c) a runnable
authenticated pull script for data that demonstrably exists. This does **not** manufacture a
validation claim — it specifies precisely what would be needed to earn one.

> **Framing:** "Production-ready RUO software" (deterministic, receipted, gated) is a *separate bar*
> from "scientifically validated predictor" (needs an independent treatment-context cohort clearing
> frozen thresholds after baselines). These reports are the bridge specification from the first bar
> to the second. None of the scripts below has been executed here — they are the deliverable.

Frozen promotion gate (all four must pass): AUROC ≥ 0.70; AUROC 95% CI lower bound > 0.60;
calibration slope ∈ [0.8, 1.2]; ECE ≤ 0.10.

---

## DEFICIT-01 — Sequence (S) axis: patient-max Evo2 HRR disruption (platinum)

| Field | Value |
|---|---|
| Code location | `efficacy_orchestrator/sequence_processor.py` → `helpers/drug_scoring_loop.py` (quarantined) |
| Current status | `EXTERNALLY_TESTED_NOT_PROMOTED` (AOCS n=77: AUROC 0.595, CI 0.460–0.722; fails all four) |
| Gap type | **Underpowered + effect near null.** Not a missing-data gap alone — the observed effect is not distinguishable from chance at n=77. |
| Exact missing dataset | An **independent, treatment-annotated** HGSOC cohort with platinum response labels and scoreable HRR SNVs, NOT overlapping AOCS or TCGA-OV. |
| Exact n required | **~126 patients** (46/31 pos/neg ratio) to shrink the AUROC 95% CI half-width to 0.10 at the observed 0.595 (Hanley–McNeil); **~104** if the true effect is 0.70. Current n=77 gives half-width ≈0.13 — cannot resolve promote-vs-kill. |
| Best real candidate | **dbGaP `phs003152`** (CPTAC HGSOC, n=242, WGS+RNA-seq, enriched for chemo-refractory exceptional non-responders). Treatment-context, refractory-enriched, independent of AOCS. |
| Access mechanism | dbGaP Authorized Access (controlled). Requires an approved DAR + NIH eRA Commons + dbGaP repository key. |

Pull script → see `scripts/pulls/pull_phs003152_cptac.sh`.

---

## DEFICIT-02 — Sequence (S) axis high-score subgroup (hypothesis)

| Field | Value |
|---|---|
| Artifact | `AOCS_high_score_subgroup_analysis.json` |
| Current status | `HYPOTHESIS_CANDIDATE_SUBGROUP` — **not** validated (threshold selected on the failed cohort = circular) |
| Observed (AOCS) | `sd_max_core` top-15% (n=12): precision 0.750 vs base 0.597 (lift 1.26×), permutation **p=0.195 (n.s.)**, Wilson CI [0.468, 0.911]. Primary `sd_max` top-15%: precision 0.583 < base rate, p=0.68 (no signal). |
| Gap type | Hypothesis needs prospective confirmation on a NEW cohort. |
| Exact n required | **~387** platinum-treated HGSOC patients (so the top-15% slice, n≈58, has 80% power at α=0.05 one-sided to confirm precision 0.75 vs base 0.597). |
| Best real candidate | `phs003152` (CPTAC, n=242) partially powers this; pooling with an open RNA-derivable cohort (see DEFICIT-04) or MOCOG (`EGAS00001005984`) approaches n≈387. |

---

## DEFICIT-03 — CA-125 / KELIM kinetics + KELIM-genotype convergence

| Field | Value |
|---|---|
| Code location | `resistance_prophet/signals/ovarian.py::detect_ca125_kinetics`, `::detect_kelim_genotype_convergence` |
| Current status | `calibration_status: PENDING_REAL_DATA`. Logit coefficients are **simulation-derived priors** anchored to Colomban 2023 (ARIEL2, n=476); K threshold from You et al. 2013, not re-validated on this cohort. Confidence is capped in-code because of this. |
| Gap type | **Calibration gap.** Wiring + runtime chain are verified (issue `RES-OV-P0-009`, real `numpy.polyfit` KELIM); the coefficients are priors, not fitted to a held-out cohort. |
| Exact missing dataset | Longitudinal CA-125 series (≥2 timepoints/patient, ideally serial during first-line platinum) with platinum response labels **and** matched genotype for the convergence signal. |
| Exact n required | To refit KELIM logit coefficients with stable calibration (slope 95% CI within ±0.2 of 1.0): **≥300 patients with serial CA-125** (rule-of-thumb ≥15–20 events per coefficient; convergence model has ~5 predictors → refit + independent calibration split needs ~2× the ARIEL2 anchor). To *calibration-test only* (ECE ≤ 0.10 with tight CI): **≥150** with labels. |
| Real candidate | CA-125 kinetics data are typically trial-derived (ARIEL2/GOG). No fully-open serial-CA125 + response dataset is guaranteed public; the honest gap is **request GOG/ARIEL2-class longitudinal CA-125 via dbGaP or trial data-sharing (e.g., Project Data Sphere / Vivli)**. Flag as *acquisition-required, source not a single public accession*. |

Pull specification (not a single-command pull) → see `scripts/pulls/README_ca125_acquisition.md`.

---

## DEFICIT-04 — Transcriptomic resistance risk (expression axis)

| Field | Value |
|---|---|
| Code location | `resistance_prophet/signals/ovarian.py::detect_transcriptomic_risk` |
| Current status | `expression_gate_status: LOCKED_NO_EXPRESSION` (returns locked when no expression matrix is supplied) |
| Gap type | **Missing input data at runtime**, and no fitted/validated expression signature. |
| Exact missing dataset | HGSOC tumor RNA-seq (TPM or counts) with platinum response labels. |
| Exact n required | To fit + validate an expression classifier to the 0.70 gate with an independent test split: **≥200 labeled tumors** total (≈150 train / ≈50 test min; more robust at n≈300+). |
| Best real candidate | **GEO `GSE160626`** — platinum-sensitive vs resistant OV RNA-seq, **fully open**, TPM matrix directly downloadable (no controlled access). Ideal first substrate to unlock the locked gate and prototype the signature. Larger: AOCS RNA-seq via EGA `EGAD00001000877` (controlled). |
| Access mechanism | GEO = open HTTP/FTP. No credentials. |

Pull script → see `scripts/pulls/pull_gse160626_expression.sh`.
**VERIFIED RUNNABLE (2026-07-20):** executed successfully — downloaded 59,609 genes × 25 samples
(sha256 `8cf85f888ac7efeb803261f5266c08993e09e22556a91e1717a1a25c4f4ad5be`), sample labels already
encode the endpoint (`Normal_*` / `Resistance_*` / `Sensitive_*`). **Caveat:** this GSE has only
~9 resistant samples — sufficient to *prototype* the locked-gate unlock and pipeline, but below the
n≥200 needed to *validate* a signature; use as the first substrate, pool for validation.

---

## DEFICIT-05 — Genomic resistance (CCNE1 / RB1 / NF1 breakage etc.)

| Field | Value |
|---|---|
| Code location | `resistance_prophet/signals/ovarian.py::detect_genomic_resistance` |
| Current status | Returns `no_mutations` when input lacks the relevant events; rule-based, not calibrated to a response endpoint. |
| Gap type | **Calibration/label gap** (mechanism is literature-supported: CCNE1 amp in primary resistant/refractory, gene breakage of RB1/NF1/RAD51B/PTEN — Patch et al. 2015). |
| Exact missing dataset | HGSOC somatic CNV + structural-variant calls with platinum response labels. |
| Exact n required | **≥150 labeled tumors** to estimate per-event odds ratios with usable CIs; **≥250** for a calibrated multivariable model with a test split. |
| Best real candidate | AOCS/ICGC WGS `EGAD00001000877` (has SV/CNV + response); TCGA-OV GDC (open MAF, controlled CNV). |
| Access mechanism | EGA controlled (ICGC DACO) / GDC open+controlled. |

Pull script (open TCGA-OV MAF via GDC) → see `scripts/pulls/pull_tcga_ov_gdc.sh`.

---

## Summary table

| Deficit | Axis | Gap type | n to clear | Real source | Access |
|---|---|---|---|---|---|
| 01 | S / Evo2 platinum | underpowered + null | ~126 (CI) | phs003152 CPTAC | dbGaP controlled |
| 02 | S subgroup hypothesis | confirm on new cohort | ~387 | phs003152 (+pool) | dbGaP controlled |
| 03 | CA-125/KELIM | calibration | ≥150 test / ≥300 refit | GOG/ARIEL2-class | trial data-sharing |
| 04 | Transcriptomic | missing input + no signature | ≥200 | GSE160626 | **open** |
| 05 | Genomic resistance | calibration | ≥150 | TCGA-OV / AOCS WGS | open + controlled |

**Two axes can start moving with OPEN data today:** DEFICIT-04 (GSE160626) and DEFICIT-05 (TCGA-OV MAF).
The others require controlled-access DARs — the scripts stage the authenticated pull so the only
blocker is approval, not code.
