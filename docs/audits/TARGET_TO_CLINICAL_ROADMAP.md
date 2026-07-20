# Target-to-Clinical Roadmap — SPE / Therapy Fit ovarian axes

**Status:** RUO engineering artifact. Generated 2026-07-20.
**Companion docs:** `VALIDATION_DEFICIT_REPORTS.md` (datasets + n-counts + pull scripts),
`aocs_ov_platinum_01_S_quarantine.md` (S quarantine receipt),
`aocs_subgroup/AOCS_high_score_subgroup_analysis.json` (subgroup hypothesis record).

## How to read this file

For **every axis** the platform exposes, one row of the contract:

`[Goal] → [Validated Evidence] → [Missing Data Gap] → [Exact Code/Data to bridge] → [30-day verdict]`

- **Validated Evidence** = what is *actually earned today* against the frozen promotion gate
  (AUROC ≥ 0.70; 95% CI lower > 0.60; calibration slope ∈ [0.8, 1.2]; ECE ≤ 0.10). If nothing
  clears the gate, this column says so plainly. "Wired and runnable" is **software** evidence, not
  **validation** evidence, and is labelled as such.
- **30-day verdict** ∈ { `BRIDGEABLE`, `DELETE-RECOMMENDED`, `KEEP-AS-RUO-INFRA` }.
  - `BRIDGEABLE` — a concrete dataset + code path can plausibly move it toward the gate inside ~30 days.
  - `DELETE-RECOMMENDED` — cannot be bridged with data reachable in 30 days **and** carries overclaim
    risk or dead weight. **Flagged, not executed.** No code is deleted by this document; the kill-list
    at the bottom is the review artifact for a human go/no-go.
  - `KEEP-AS-RUO-INFRA` — honest, gated, useful as deterministic RUO plumbing even though it is not a
    validated predictor (e.g., it correctly reports its own absence/lock state).

> **The two bars, restated.** (A) *Production-ready RUO software* = deterministic, receipted, gated,
> no overclaim. (B) *Scientifically validated predictor* = clears the frozen gate on an independent
> treatment-context cohort after baselines. Everything below is honest about which bar it has reached.
> **Nothing in the platform has reached bar (B) for platinum response today.**

---

## Axis 1 — Sequence (S): patient-max Evo2 HRR disruption (platinum)

| Field | Content |
|---|---|
| **Goal** | Predict platinum resistance in HGSOC from patient-level max Evo2 sequence disruption over HRR SNVs. |
| **Validated Evidence** | **NONE at bar (B).** AOCS n=77 external test: AUROC **0.595** (95% CI 0.460–0.722), MW p=0.16, cal slope 0.73, ECE 0.109 — **fails all four** frozen thresholds. CI lower bound is below 0.50, i.e. not distinguishable from chance. HRD secondary AUROC 0.353 (inverted); reported honestly, no post-hoc flip. |
| **Missing Data Gap** | Independent, treatment-annotated HGSOC cohort with platinum labels + scoreable HRR SNVs, non-overlapping AOCS/TCGA. See `DEFICIT-01`. |
| **Exact Code/Data to bridge** | Data: **dbGaP `phs003152`** (CPTAC HGSOC n=242, refractory-enriched). n needed: **~126** to resolve the CI (half-width 0.10) — promote-or-kill decision, not the current limbo. Code: `scripts/pulls/pull_phs003152_cptac.sh` (authenticated pull, DAR-gated); then re-run the frozen OV-PLATINUM-01 harness on the new cohort as a *fresh* holdout. |
| **30-day verdict** | **BRIDGEABLE-CONDITIONAL.** Bridgeable *only if* a `phs003152` DAR is already approved or approvable in-window; dbGaP DAR turnaround is often > 30 days. If no DAR path in 30 days → escalate to `DELETE-CANDIDATE` for the *platinum-prediction claim of this specific candidate* (the quarantine already prevents it from contributing, so deletion here means retiring the candidate, not the S plumbing). |
| **Status now** | `EXTERNALLY_TESTED_NOT_PROMOTED`, weight = 0 in platinum Therapy Fit (quarantined; live in `helpers/drug_scoring_loop.py`). |

---

## Axis 2 — Sequence (S) high-score subgroup (hypothesis)

| Field | Content |
|---|---|
| **Goal** | Recover a "High-Confidence Mechanistic Subgroup" — the top-15% highest-S patients where precision clears the bar even though the global model does not. |
| **Validated Evidence** | **NONE at bar (B), and the honest result is a near-null.** On AOCS, `sd_max_core` top-15% (n=12) precision 0.750 vs base 0.597 (lift 1.26×) but permutation **p=0.195 (n.s.)**, Wilson CI [0.468, 0.911] (lower bound below base rate). Primary `sd_max` top-15%: precision 0.583 **< base rate**, p=0.68. Selecting the threshold on the same cohort that already failed is circular (threshold optimization on the test set). Recorded as `HYPOTHESIS_CANDIDATE_SUBGROUP` only. |
| **Missing Data Gap** | Prospective confirmation on a NEW cohort; AOCS is now OBSERVED and cannot re-serve as a holdout. See `DEFICIT-02`. |
| **Exact Code/Data to bridge** | n needed: **~387** platinum-treated HGSOC (so top-15% slice n≈58 has 80% power, α=0.05 one-sided, to confirm 0.75 vs 0.597). Data: `phs003152` (n=242) partially powers; pool with an RNA-derivable cohort (Axis 4) or MOCOG `EGAS00001005984` to approach n≈387. Code: pre-register the top-15% rule + threshold *before* touching new labels; artifact `aocs_subgroup/AOCS_high_score_subgroup_analysis.json` already fixes the rule so future confirmation is not p-hacked. |
| **30-day verdict** | **BRIDGEABLE-CONDITIONAL** (same DAR dependency as Axis 1). The hypothesis is legitimate to *carry*; it is **not** legitimate to *ship as a flag* off the failed cohort. Do **not** promote to a UI subgroup flag until confirmed. |

---

## Axis 3 — CA-125 / KELIM kinetics + KELIM-genotype convergence

| Field | Content |
|---|---|
| **Goal** | Use CA-125 elimination-rate kinetics (KELIM) ± genotype convergence to flag early platinum resistance. |
| **Validated Evidence** | **Software: wired + runtime-verified** (real `numpy.polyfit` KELIM, issue `RES-OV-P0-009`). **Bar (B): NOT reached.** Logit coefficients are **simulation-derived priors** anchored to Colomban 2023 (ARIEL2, n=476); K threshold from You et al. 2013, not re-validated here. In-code `calibration_status: PENDING_REAL_DATA` (ovarian.py L891); confidence is capped in-code specifically because of this. This is an honest, self-declaring limitation — not a hidden one. |
| **Missing Data Gap** | Longitudinal CA-125 series (≥2 timepoints/patient) with platinum response labels, plus matched genotype for the convergence variant. See `DEFICIT-03`. |
| **Exact Code/Data to bridge** | n needed: **≥150** labeled patients with serial CA-125 to calibration-test (ECE ≤ 0.10); **≥300** to refit coefficients with a stable independent calibration split. Data: trial-derived (ARIEL2/GOG-class) via dbGaP or Project Data Sphere / Vivli — no single open accession. Code: `scripts/pulls/README_ca125_acquisition.md` (acquisition spec); then swap simulation priors for fitted coefficients and lift the confidence cap only after the calibration split passes. |
| **30-day verdict** | **KEEP-AS-RUO-INFRA.** The KELIM computation is real and honestly capped; keep it running as RUO. Coefficient refit is **BRIDGEABLE-CONDITIONAL** on trial-data access (likely > 30 days). Do not delete — it correctly reports its own PENDING_REAL_DATA state. |

---

## Axis 4 — Transcriptomic resistance risk (expression)

| Field | Content |
|---|---|
| **Goal** | Predict platinum resistance from HGSOC tumor RNA-seq expression. |
| **Validated Evidence** | **NONE, and honestly self-locking.** `detect_transcriptomic_risk` returns `expression_gate_status: LOCKED_NO_EXPRESSION` (ovarian.py L669) whenever no expression matrix is supplied — i.e. it refuses to emit a score rather than fabricate one. No fitted/validated signature exists yet. |
| **Missing Data Gap** | HGSOC tumor RNA-seq (TPM/counts) with platinum response labels — both to unlock the gate at runtime and to fit+validate a signature. See `DEFICIT-04`. |
| **Exact Code/Data to bridge** | Data: **GEO `GSE160626`** — **fully open**, TPM matrix, sample labels encode endpoint (`Sensitive_*`/`Resistance_*`/`Normal_*`). **Pull script proven runnable** (`scripts/pulls/pull_gse160626_expression.sh`; downloaded 59,609 genes × 25 samples, sha256 `8cf85f888…`). n needed: **≥200** labeled tumors to fit+validate to the 0.70 gate (GSE160626 alone has ~9 resistant → prototype only; pool for validation). Larger: AOCS RNA-seq `EGAD00001000877` (controlled). |
| **30-day verdict** | **BRIDGEABLE (open data, starts today).** This is the axis with the clearest 30-day path: open data, runnable pull, no DAR. 30-day target = unlock the locked gate + a *prototype* signature with an internal split, explicitly labelled prototype (not validated) until n≥200 pooled. |

---

## Axis 5 — Genomic resistance (CCNE1 / RB1 / NF1 breakage)

| Field | Content |
|---|---|
| **Goal** | Flag platinum resistance from CCNE1 amplification and RB1/NF1/RAD51B/PTEN gene breakage. |
| **Validated Evidence** | **Software: rule-based, literature-anchored** (CCNE1 amp in primary refractory; gene breakage — Patch et al. 2015). **Bar (B): NOT reached** — not calibrated to a response endpoint. Returns `no_mutations` honestly when events are absent. |
| **Missing Data Gap** | HGSOC somatic CNV + structural-variant calls with platinum response labels. See `DEFICIT-05`. |
| **Exact Code/Data to bridge** | n needed: **≥150** labeled tumors for per-event odds ratios with usable CIs; **≥250** for a calibrated multivariable model + test split. Data: **TCGA-OV open MAF via GDC** (`scripts/pulls/pull_tcga_ov_gdc.sh`) for SNV/indel; controlled GDC CNV or AOCS `EGAD00001000877` for the SV/CNV breakage events. Code: join events to labels, fit per-event ORs, then a calibrated model gated at 0.70. |
| **30-day verdict** | **BRIDGEABLE (partially open).** Open MAF unblocks SNV-level work in-window; full breakage model needs controlled CNV/SV (DAR-dependent). Keep as RUO infra meanwhile. |

---

## Axis 6 — ATR / WEE1 (ARID1A-context) — **RESURRECTED, NOT SANDBAGGED**

> This axis is called out explicitly because it was alleged to be "sandbagged." The opposite is true —
> it was a **dead** signal that has been **repaired to fire**. The evidence is in the source diff, not a claim.

| Field | Content |
|---|---|
| **Goal** | Boost ATR inhibitor (ceralasertib) and WEE1 inhibitor (adavosertib) recommendations in ARID1A-loss context (ARID1A loss is classically ATR/WEE1-sensitive). |
| **Validated Evidence** | **Software: LIVE and firing** as of the repair below. Mechanistic literature support (ARID1A→ATR/WEE1 synthetic lethality) is established; **bar (B) platinum-outcome validation is not claimed** — this is a mechanism-aligned RUO boost, gated and receipted. |
| **Why it looked "sandbagged" (the real cause)** | `drug_scorer.py:253` previously read `is_at=` (a typo) instead of `is_atr =`. Result: `is_atr` was **undefined** at the check on the next line → a `NameError` was raised and **swallowed** → the ARID1A→ATR/WEE1 boost **never fired in production**. It was silently dead, not deliberately suppressed. |
| **The fix (live in source)** | `drug_scorer.py:253` now reads `is_atr = (drug_name or "").lower() == "ceralasertib" or ("atr" in moa_l)` with the inline repair note `REPAIR 2026-07-17: was is_at= (typo) -> is_atr undefined at check -> NameError swallowed -> ARID1A/ATR boost never fired`. Companion `is_wee1` (L254), ARID1A branch (L255–258), sub-pathway routing in `helpers/sequence_scorer.py` (L63–77) steer toward ATR/WEE1 and away from the PARP axis. |
| **Missing Data Gap** | To move from mechanism-aligned RUO boost → validated predictor: an ARID1A-stratified cohort with ATR/WEE1-inhibitor outcomes. Not required for the boost to be *correct software*; required only for a *validation* claim. |
| **Exact Code/Data to bridge** | Data: ARID1A-mutant ovarian/endometrioid cohorts with ceralasertib/adavosertib response (trial-derived; e.g. ATARI-class). Code: the boost is already wired; a validation harness would score ARID1A+ vs ARID1A− response separation. |
| **30-day verdict** | **KEEP-AS-RUO-INFRA (resurrected).** The signal is now live and mechanism-honest. Do not delete. Validation is a longer-horizon, trial-data-dependent effort. |

---

## Contract axes 7 & 8 — IMMUNE_ACCESS + PLATINUM_WINDOW (declared, unbacked)

| Field | Content |
|---|---|
| **Goal** | Expose a TME Access Index (IMMUNE_ACCESS) and a Platinum Window (PLATINUM_WINDOW) as first-class Tumor Board contract fields. |
| **Validated Evidence** | **NONE — and no engine exists.** A repo-wide grep (`.py`/`.json`/`.md`) finds these tokens *only* in the S-quarantine "do-not-relabel" line. There is no metric definition, no engine, and no cohort computing either score anywhere in the codebase. |
| **Missing Data Gap** | Everything: (1) a pre-registered numeric metric definition for each; (2) a validated cohort. IMMUNE_ACCESS needs HGSOC RNA-seq/multiplex-IF with outcomes (overlaps DEFICIT-03/04 substrate); PLATINUM_WINDOW needs platinum-free-interval/PFI labels (overlaps DEFICIT-01/02) and must be **distinct** from the quarantined AOCS max-Evo2 S candidate. |
| **Exact Code/Data to bridge** | Code (**done this session**): both are now emitted as first-class keys under `provenance.axes` in `v3_contract/translate.py` with explicit `status: NOT_IMPLEMENTED`, `score: null`, and `reason`/`definition_needed`/`data_needed` — so the Tumor Board UI receives a **definite "axis absent + what it needs"** signal instead of a missing key or a fabricated number. Tests: `tests/efficacy/test_v3_contract_axes.py`. Bridge to a real value = define metric → acquire cohort (see linked deficits) → clear frozen gate. |
| **30-day verdict** | **KEEP-AS-CONTRACT-STUB, feature DELETE-RECOMMENDED as *scored* axes.** The honest NOT_IMPLEMENTED fields stay (they are correct RUO behavior). But there is **no 30-day path** to a *validated score* for either — they require both a metric definition and a cohort. Per the "if it can't work in 30 days it's slop" rule, the *scored feature* is flagged for the kill-list review; the *honest stub* is not slop and stays. |

---

## DELETE-RECOMMENDED kill-list (FLAG ONLY — human go/no-go required)

> **No code is deleted by this document.** Per the delegated decision this run, unbridgeable/overclaim-risk
> items are *flagged with a verdict + reason* for the user to review before any `rm`. Deletion is a
> separate, explicit, human-authorized step.

| # | Module / feature | Verdict | Reason | Safer alternative to deletion |
|---|---|---|---|---|
| K1 | S platinum-prediction **claim** for the AOCS max-Evo2 candidate (not the S plumbing) | **DELETE-CANDIDATE** if no `phs003152` DAR path in 30 days | Effect is near-null at n=77 (AUROC 0.595, CI crosses 0.50); cannot be validated without a new cohort. | Already neutralized: quarantined at weight 0. "Deletion" = formally retire the candidate; keep S infra for other indications. |
| K2 | "High-Confidence Mechanistic Subgroup" **as a shippable UI flag** | **DELETE-CANDIDATE** (do NOT ship now) | Permutation p=0.195/0.68; threshold picked on the failed cohort = circular. Shipping it = an overfit number. | Keep as `HYPOTHESIS_CANDIDATE_SUBGROUP` JSON record only; promote only after n≈387 confirmation. |
| K3 | IMMUNE_ACCESS / PLATINUM_WINDOW **as scored axes** | **DELETE-RECOMMENDED (scored feature)** | No metric definition + no cohort → no 30-day path to a validated score. | Keep the `NOT_IMPLEMENTED` contract stubs (honest, useful to UI); delete only any expectation of a *number*. |

**Not on the kill-list (explicitly keep):** `detect_ca125_kinetics`/`detect_kelim_genotype_convergence`
(real, honestly capped), `detect_transcriptomic_risk` (self-locks, open-data bridge exists),
`detect_genomic_resistance` (literature-anchored, partial open-data bridge), ATR/WEE1 boost
(resurrected + live), and the S quarantine plumbing (the integrity control itself).

## 30-day scoreboard (what actually moves)

| Axis | 30-day reachable? | Gating factor |
|---|---|---|
| 4 — Transcriptomic | **YES** (open `GSE160626`, pull proven) | none — starts today |
| 5 — Genomic (SNV level) | **YES (partial)** (open TCGA-OV MAF) | CNV/SV needs DAR |
| 1 / 2 — S + subgroup | **CONDITIONAL** | `phs003152` DAR turnaround |
| 3 — CA-125/KELIM refit | **CONDITIONAL** | trial-data access (Vivli/PDS) |
| 6 — ATR/WEE1 | **already live** (software); validation longer-horizon | trial data |
| 7 / 8 — IMMUNE_ACCESS / PLATINUM_WINDOW | **NO** (as scored axes) | needs metric definition **and** cohort |
