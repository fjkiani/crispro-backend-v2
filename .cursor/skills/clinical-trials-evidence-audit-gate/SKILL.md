---
name: clinical-trials-evidence-audit-gate
description: >-
  Audit ClinicalTrials.gov trial extractions, mechanism classifications,
  genotype-stratified responder claims, and trial-failure analyses against live
  NCT metadata and published PMIDs. Use whenever querying ClinicalTrials.gov,
  building trial ledgers, decoding failed or mixed-response trials, or claiming
  biomarker/genotype responder subgroups.
---

# Clinical Trials & Responder Evidence Audit Gate

## Hard Laws (Zero Hallucinated NCTs, Zero Uncited Responder Claims)

1. **Zero Hallucinated NCT IDs (`BAN_FAKE_NCT`).**
   - Every trial MUST carry a valid `NCT\d{8}` identifier fetched from the live ClinicalTrials.gov API v2 (`https://clinicaltrials.gov/api/v2/studies/<NCT>`) or an uploaded verified ledger. Never generate NCT numbers from memory.
2. **Strict Intervention & Track Separation (`BAN_BEHAVIORAL_CONFLATION`).**
   - Never mix behavioral/dietary/device/observational studies into an interventional pharmacological / biological / ASO / gene-therapy trial count.
   - Explicitly record `intervention_type` (`DRUG`, `BIOLOGICAL`, `GENETIC`, `COMBINATION_PRODUCT`, etc.) and `mechanism_track`.
3. **Results-Posted vs Unreported Separation (`BAN_UNREPORTED_RESPONDER`).**
   - Every trial MUST declare `results_status`: `RESULTS_POSTED_CTGOV`, `PUBLISHED_PMID_ONLY`, `NO_RESULTS_POSTED`, or `ONGOING_RECRUITING`.
   - **NEVER** claim a trial showed "mixed responders", "genotype-stratified efficacy", or "failed due to heterogeneity" unless you attach BOTH:
     - `results_status` in `{RESULTS_POSTED_CTGOV, PUBLISHED_PMID_ONLY}`, AND
     - Exact `evidence_citation` (`PMID:...`, `DOI:...`, or `CTGOV_RESULTS:<NCT>`) with the exact primary endpoint + p-value/confidence interval.
4. **Genotype-Stratified vs Unstratified Disclosure.**
   - Explicitly flag `genotype_stratified` (`true` / `false`) and `biomarker_inclusion` (e.g., `SHANK3_22q13`, `FMR1_FXS`, `MECP2_Rett`, `TSC1_TSC2`, `SCN1A_Dravet`, `UNSTRATIFIED_IDIOPATHIC`). Never present an unstratified idiopathic trial as a genetic-subtype proof without citing the exact genetic subgroup `n` and `p_2s`.
5. **Rate-Limit & Truncation Honesty (`CT.gov 429` protection).**
   - When paginating ClinicalTrials.gov API v2, record `pages_fetched`, `http_429_retries`, and `pagination_complete` (`true`/`false`). If pagination truncated early due to rate limits → flag `PARTIAL_TRIAL_EXTRACTION`, never claim "all trials".

## Mandatory Execution Steps

### Step 1 — Export Canonical Trials Ledger CSV
Required columns:
`nct_id,title,status,phase,intervention_type,enrollment,genotype_stratified,biomarker_inclusion,results_status,responder_claim,evidence_citation,source_url`

### Step 2 — Run the Clinical Trials Ledger Validator

```bash
python3 scripts/verify_trials_ledger.py \
  --table /path/to/trials_ledger.csv \
  --out /path/to/trials_gate_verdict.json
```

- Exit `0` (`PASS`): Every NCT ID valid & deduplicated, zero uncited responder claims, zero behavioral contamination in drug/genetic ledgers.
- Exit `1` (`REJECT`): Fix every listed violation before reporting.

### Step 3 — Forced Trials Audit Table in Final Reply

| NCT ID | Phase / Status | Intervention Type | Enrollment | Genotype Stratified? | Results Status | Citation (PMID/DOI/CT.gov) | Conf (H/M/L) |
|---|---|---|---|---|---|---|---|

## Depth Checklist

| # | Gate | Status |
|---|---|---|
| 1 | 100% of `NCT` IDs match `^NCT\d{8}$` and verified from live API/file | |
| 2 | Zero duplicate NCTs; pagination completeness disclosed | |
| 3 | Behavioral/observational studies separated from drug/biological/genetic trials | |
| 4 | Every responder/failure claim backed by `PMID`/`DOI`/`CTGOV_RESULTS` | |
| 5 | `genotype_stratified` explicitly marked on every row | |
| 6 | `scripts/verify_trials_ledger.py` exited `0` | |
