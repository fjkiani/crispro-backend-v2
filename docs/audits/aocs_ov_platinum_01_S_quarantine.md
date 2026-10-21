# Audit receipt — AOCS OV-PLATINUM-01 sequence (S) quarantine

**Status:** EXTERNALLY_TESTED_NOT_PROMOTED
**Date:** 2026-07-20
**Scope:** Efficacy / Therapy-Fit sequence (S) axis, platinum / ovarian (HGSOC) context
**Consequence in product:** the failed AOCS S *feature* is NOT promoted as a platinum
predictor. Hard-mask (S weight = 0) applies **only** to that recipe (conditional_ll /
patient max-HRR / explicit `s_feature` opt-in), **not** as a blanket kill of the Sequence
channel for all ovarian SPE. Therapy Fit efficacy continues on P+E (+ optional research S).

This is a Research-Use-Only (RUO) software integrity record. It is **not** a clinical or
regulatory validation, and it makes **no** predictive-biomarker claim.

## Candidate definition

- **Feature:** patient-level `max(sequence_disruption)` over HRR-gene SNVs.
- **Aggregation:** per-patient max = primary; gene-restricted max (core HRR) and sum = sensitivity.
- **Direction (pre-registered):** higher disruption → predict platinum resistant/refractory.

## Scorer identity (frozen primitive)

- **Model:** `evo2_1b_base`
- **Method:** `conditional_ll` (conditional log-likelihood), `sequence_disruption = |delta_ll|`
- **Endpoint:** `crispro--score-variant-conditional.modal.run`
- Matches the OV-PLATINUM-01 `frozen_benchmark.pkl` recipe (evo2_model=evo2_1b_base,
  evo2_method=conditional_ll).

## External cohort

- **Cohort:** AOCS (Australian Ovarian Cancer Study), n=77 HGSOC patients; **independent of** the
  TCGA-OV development set.
- **Variants:** 818 Evo2-scoreable HRR SNVs (of 1,872 HRR variant rows; indels/non-ACGT abstain).
  **818/818 MEASURED, 818/818 reference-allele MATCH** (GRCh37).
- **Variant source:** Synapse `syn65463502` (open somatic calls).
- **Label source:** Patch et al. 2015, *Nature*, Suppl. Table 13.2 (DOI 10.1038/nature14410);
  binary platinum response = sensitive (31) vs resistant/refractory (46).

## Result vs frozen promotion thresholds — FAILS ALL FOUR

Primary endpoint (platinum-binary, max-disruption aggregation):

| Criterion | Threshold | Observed | Pass |
|---|---|---|---|
| AUROC | ≥ 0.70 | **0.595** (95% CI 0.4596–0.7222) | ❌ |
| CI lower bound | > 0.60 | **0.460** | ❌ |
| Calibration slope | in [0.8, 1.2] | **0.7313** | ❌ |
| ECE | ≤ 0.10 | **0.1093** | ❌ |

Mann-Whitney p = 0.1605 (n.s.). Sensitivity: sd_max_core AUROC 0.5831 (CI 0.4421–0.7089);
sd_sum AUROC 0.5554 (CI 0.4138–0.6895).

Secondary (HRD axis, mechanistic, no verdict): sd_max AUROC **0.3533** (CI 0.2338–0.4757) — inverted
(below chance). Higher raw disruption does not track HR-deficiency in the expected direction.

**Overall verdict: `overall_pass = false` → DO NOT PROMOTE.** The external-validation requirement of
the OV-PLATINUM-01 promotion policy is not met. Replicates the OV-PLATINUM-01 null (TCGA-OV RECIST
AUROC 0.524; DFS AUROC 0.288).

## Second scorer (evo2_7b multi-window) — INCOMPLETE, no verdict

The 7B multi-window scorer run was interrupted: its Modal workspace
(`ac-jCtunEBMu68dBLRlgBXV4i`, endpoint `testing-123--main-evoservicewrapper-api.modal.run`) was
**disabled mid-run**. Only 53/818 variants scored before the outage (765 API_FAILURE). **No 7B AUROC
is reported or implied.** If the workspace is restored the run can be repeated, but the frozen 1b
conditional-LL primitive above is the defensible headline (a true reproduction of the frozen recipe).

## Product consequence (this repo)

- `api/services/efficacy_orchestrator/helpers/drug_scoring_loop.py`:
  - `AOCS_S_QUARANTINE_ACTIVE` (default on) **stamps** `EXTERNALLY_TESTED_NOT_PROMOTED` in
    platinum/ovarian context.
  - Hard `use_S=False` is **feature-scoped** (`_aocs_failed_feature_hard_mask`): failed
    conditional_ll / max-HRR recipe, or `options.s_feature` in the AOCS key set, or
    `AOCS_S_BLANKET_MASK=true` (legacy blunt switch, default off).
  - Default multi-window / Fusion research S may still contribute to SPE ranking; stamped
    as `research_unpromoted` (not an externally promoted platinum claim).
  - No heuristic fake S is substituted. Per-drug `s_quarantine` provenance includes
    `hard_masked`, `efficacy_mode`, and AOCS null metrics.
- `api/services/efficacy_orchestrator/ruo_honesty.py` + `helpers/response_assembler.py`: a top-level
  `ruo_status` provenance block carries the RUO disclaimer, honest sequence status, and AOCS null
  summary; a structure-agnostic guard bans overclaim language (`clinically validated`,
  `predictive biomarker`, `Evo2 validated for platinum`, patient-level predicted-OS mapping).
- P (pathway), E (evidence), SL, treatment ranking, and confidence caps (L0 0.4 / L1 0.6 / L2 uncapped)
  remain the efficacy backbone.
- Tests: `tests/efficacy/test_aocs_s_quarantine.py` (research-S preserved; failed-recipe hard-mask;
  DDR pathway contrast moves Olaparib under PE).
- Reversibility: set `AOCS_S_QUARANTINE_ACTIVE=false` (or promote a future S candidate that clears the
  frozen bar on a new independent treatment-context cohort). Legacy blanket mask:
  `AOCS_S_BLANKET_MASK=true`.

## Deliverable provenance (SHA256)

| File | SHA256 |
|---|---|
| AOCS_evo2_scores_A.jsonl (818 receipts, scorer A) | `773b4c0fdcf3b39141375d23d7b4a2bec1a2e8cd8ff6f4a2e6c61071fb41a1d2` |
| AOCS_evo2_scores_B.jsonl (53 measured / 765 fail, incomplete) | `e2bfdc909ed0297d77346596baee150aab269c466108a0e64b01aa70c809431c` |
| AOCS_patient_scores_A.csv (77 patients) | `cf14bb255b3ce7edad451c39defc3870a25ffec5988972088e5c66b88519a589` |
| AOCS_external_test_results_A.json | `2616f636cd8dce4f9c6c2d3bb9d82dc790b0ab8191f260292d128e1c64991778` |
| EVO2_EXTERNAL_TEST_REPORT.md | `5896b8b536e7058ca99c422f9f75c660adea2396be561b5e88d9b8c90f5b5a6b` |

Deliverables live in the SPE production evidence wall under `.../AOCS_INDEPENDENT/`.

## Out of scope (explicitly not done)

- No re-run of AOCS as a fresh holdout (it is now OBSERVED).
- No fabricated scorer-B AUROCs.
- No promotion of `conditional_ll` on "historical faithfulness" grounds.
- No relabeling of Artistry7 / IMMUNE_ACCESS / PLATINUM_WINDOW KM as S validation.
- The `spe_engine` CCNE1/MBD4/metformin composite is untouched (it does not consume Evo2 S).

## Strike 1 follow-up (2026-10-21) — Core-HRD aggregation (NOT promoted)

Engineering fix for passenger VUS hijack (Fanconi/ATM/CHEK2 dominating blunt `max()`):

- **Recipe:** `options.s_feature = core_hrd_weighted_max`
- **Core genes (weight 1.0):** BRCA1, BRCA2, PALB2, RAD51C, RAD51D
- **Peripheral HRR (weight 0.5):** ATM, CHEK2, Fanconi panel, …
- **Code:** `api/services/efficacy_orchestrator/s_feature_core_hrd.py`
- **Receipt:** `docs/audits/aocs_core_hrd_strike1_receipt.json`
- **Prior pure-core max AUROC (same cohort):** 0.5831 — still fails 0.70 gate
- **New weighted cohort AUROC:** NOT COMPUTABLE until per-variant JSONL receipts
  (`AOCS_evo2_scores_A.jsonl`) are restored to this working tree
- **Scorer B:** Modal Evo endpoints 404; no `evo2` / `score-variant` app in current
  `modal app list` (MedGemma/LUNA only). Ensemble blocked.
- **Promotion:** HOLD — do not replace this quarantine.
