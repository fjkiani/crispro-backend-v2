# Track B Claim Forensics — Final Report

**Audit branch:** `audit/track-b-claim-forensics-v1`
**Data under audit:** `data/track-b-public-cohorts-v1` @ `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2` (byte-unchanged)
**Claim under audit (v3 receipt, sha256 `ae911664…dcfc`, generated 2026-07-20T16:17:16Z):**
518 samples / 52 events / OOF AUC **0.6438038705480565** / Brier **0.22715163413648767** / permutation p **0.004975124378109453** / verdict CALIBRATED_RUO.
**Comparator (v2 receipt, generated 2026-07-20T11:51:53Z):** same 518/52, 14 features, OOF AUC 0.597, Brier 0.2253, p 0.055.

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.

This report answers the eight mandated questions. Every quantitative statement is backed by a
machine-checkable deliverable in this folder; tokens in `BACKTICKS` are the audit's controlled
vocabulary. Workstreams: A provenance graph, B attrition ledger, C CV-scheme counterfactuals,
D endpoint semantics, E duplicate-pair investigation, F calibration, G model reproduction,
H specificity + evidence grade.

---

## Q1. Where do 518 and 52 come from?

**Token: `TRACK_B_518_SAMPLE_ORIGIN = INFERRED_ONLY`** (Workstream B).

- The value `"n": 518` enters the repository in exactly one commit (`361c4765`, 2026-07-20T12:12)
  and is never edited thereafter (Workstream A pickaxe across all refs).
- No 518-sample ID list exists in any swept artifact, bundle, or commit; the generator code that
  produced the receipts was never committed anywhere; no OOF prediction artifacts exist.
- 18/18 prespecified denominator variants recomputed from the pinned package equal their committed
  artifacts exactly, and **0/18 produce n=518** (closest: 548). The derivable analysis populations
  are n=694/63 events (FIVE_COHORT_INTERNAL) and n=668/62 (CURATED_OVARIAN_CANONICAL_COMPATIBLE).
- The repository's own correction layer admits the number is inferred: MODEL_CARD.md §1.5 and
  `track_b_v3_evidence.json`'s `n_total_provenance` describe 518 as propagated from the v2
  comparator receipt on a linkage assumption, not a recorded field.
- Consequence: the repo's own audit gate (`selection_audit_track_b.py`) hard-fails with exit 4
  `BLOCKED_DENOMINATOR_MISMATCH` on every derivable denominator (694/63 and 668/62 vs the expected
  518/52). **The claim is unauditable by the repo's own instrument** (Workstream C, gate arm).

## Q2. Is the claimed AUC consistent with an invalid pooled CV scheme?

**Yes — the claim is bracketed by the prohibited pooled scheme and unreachable by honest
cohort-isolated evaluation of the shipped feature set** (Workstream C).

| Scheme (d183) | FCI AUC | CAN AUC |
|---|---|---|
| 1. Pooled stratified 10-fold (prohibited) | 0.6375 | 0.6604 |
| 2. Pooled, cohort-identity-only features | 0.5150 | 0.5686 |
| 4. Frozen v3 five genes, honest LOCO | 0.5359 | 0.5464 |
| 5. 14-gene panel, honest LOCO (v1.1) | 0.6358 | 0.6423 |

- The claimed 0.6438 sits between the two pooled panel values (0.6375/0.6604).
- The pooled scheme yields "significant" permutation p (0.0030/0.0010) even though the
  cohort-identity-only arm of the same fit reaches 0.5150/0.5686 — i.e., pooled CV converts
  cohort structure into apparent skill.
- The shipped five-gene set under honest LOCO is not distinguishable from chance
  (permutation p 0.236/0.206; bootstrap CI [0.4905, 0.5802]/[0.4889, 0.6066] includes 0.5).
- The receipt's permutation p = 0.004975124378109453 is exactly 1/201, i.e. a 200-permutation
  run — a scheme detail never recorded in the receipt.
- Scheme-5 reproduction check: 320/320 recomputed quantities match the committed v1.1 findings
  bit-exactly (max abs diff 0.0 on the audit reference machine; an independent regeneration on a
  second worker matched to 1.15e-13, confined to the 13th decimal of per-cohort `brier_panel`
  values — cross-machine BLAS last-bit noise, with every AUC, CI, p-value, fold selection, and
  gate result bit-identical). The failure to reach 0.6438 is not an artifact of the audit harness.

## Q3. Was feature selection performed outside the validation loop?

**Yes, by the repository's own admission, and the selected set is not rederivable** (Workstreams A, C).

- The corrected v3 evidence artifact at the pinned commit carries `feature_selection_concern`:
  the repo itself records that the five genes were selected on the same 518/52 evaluation data.
- On derivable data, the repo's own selection rule never reselects the contract five-set:
  0/5 folds (both populations; gate minimum is 4). Global selection on derivable data picks
  KRAS/TP53/KEAP1/BRAF/NRAS — not the v3 five (MFAP4, KRAS, CCNE1, NF1, PTEN).
- Fold-level selections are unstable: every LOCO fold selects a different 5-set.
- Selection optimism measurable on derivable data is ≈0/negative (v1.1 estimator arm
  −0.0057/−0.0156; repo-rule replica arm −0.0020/−0.0113; gate tolerance 0.02). The v3 five's
  advantage exists only on the missing 518-sample set.
- Endpoint-cut sweep: d183 is the best or near-best cut for both the 14-gene panel (spread
  0.0746/0.0573 across five cuts) and the frozen five (0.0770/0.0570) — consistent with
  outcome-aware cut selection, though the cut alone does not prove intent.

## Q4. Was recurrence-from-diagnosis reported as "PFI-6"?

**Yes — token `MISLABELED_ENDPOINT` (claim C10), proven at field level** (Workstream D).

- 764/764 sample IDs, recurrence_status, and days values in the committed artifact match the raw
  curatedOvarianData TSVs exactly; all 764 × 5 cuts × (class+detail) endpoint recomputations match
  the committed `endpoint_class_d*`/`endpoint_detail_d*` exactly. The endpoint machinery is
  faithful — the label is not.
- Package-wide sweep of all 30 curatedOvarianData esets: **zero** platinum-response, PFI, or
  treatment-date fields exist. `primary_therapy_outcome_success` and
  `site_of_tumor_first_recurrence` are 0/N populated in all five cohorts. 314 samples carry
  `flag_platinum_unknown`.
- Separation table: only the diagnosis-anchored recurrence window and OS are structurally
  populatable; PFI-6, PFI-12, RECIST-refractory, and persistent-disease labels are all
  structurally unsupportable from these data.
- Pickaxe: the exact phrase "PFS cohorts" enters at `361c4765` (2026-07-20) and persists at
  `0169ca4b` in PRODUCTION_READINESS_REPORT.md ("518 / 52 (5 independent PFS cohorts; TCGA
  excluded)"). "PFI-6" appears only in correction commits (`b81b5e52`, `1e3fbafd`) that prohibit
  the usage. The v3 evidence artifact contains no endpoint-definition key at any depth.
- The endpoint actually computed is `track_b_public_recurrence_window.v1_1`: days from
  diagnosis/surgery to recurrence, cut at 183 days. That is not PFI-6 (platinum-free interval),
  which requires a treatment date these data do not contain.

## Q5. Are the 26 GSE17260 blacklist exclusions independently verifiable?

**No — token `CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED`**
(Workstream E).

- The package's `patientselection.config` names exactly 292 samples to remove across 11 studies
  (26 in GSE17260) but never names the retained counterparts.
- Channel 1 (ID aliasing): 0 hits. Channel 5 (PMID): no other eset shares GSE17260's PMID
  20300634. Channels 3/4 (cross-study Spearman expression fingerprints + null): the maximum
  cross-study correlation for any blacklisted sample is **0.463** (vs GSE32062.GPL6480, same
  platform; null max median 0.178) — far below the same-sample regime (>0.8 cross-platform,
  >0.95 same-platform). Verdicts: 0 CONFIRMED, 1 CANDIDATE, 25 NO_COUNTERPART_FOUND.
- The blacklist is therefore accepted on package authority. Both audit populations retain the
  blacklisted samples side by side per the v1.1 prescription, so this does not drive any
  audit conclusion.

## Q6. Does the original model reproduce from shipped artifacts?

**No — token `ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS`** (Workstream G).

- The v3 Track B receipt block ships feature_set + metrics only. Absent: coefficients, intercept,
  normalization, fold assignments, seed, sample IDs, endpoint rule, OOF predictions, generator
  code (8 absent elements). The same receipt's Track A block ships locked coefficients and tertile
  cutoffs — the format can carry parameters; Track B carries none.
- The corrected v3 evidence artifact at the pinned commit itself declares
  `deployable_parameters.coefficients = null`, `intercept = None`, `normalization = null`.
- G2 transportability test (not reproduction — the frozen v2 coefficients + intercept −0.2679
  applied to the v1.1 canonical matrix): pooled AUC 0.6783 (FCI) / 0.6877 (CAN) at d183 — higher
  than the v2 receipt's claimed OOF 0.597 — with Brier 0.2208/0.2204 vs prevalence baseline
  0.0825/0.0842 (≈2.7× worse than baseline). The v2 per-cohort claims are irreproducible:
  GSE26193 claimed 0.879 vs transported 0.735; GSE9891 claimed 0.611 vs transported 0.731;
  GSE17260 claimed 0.525 vs transported 0.625/0.664.
- The v2 design string ("Pooled leave-one-cohort-out nested CV … class-balanced") is internally
  contradictory and its class-balanced training differs from the v1.1 estimator — consistent with
  the structural miscalibration both receipts exhibit.

## Q7. Does the signal beat prevalence and clinical baselines?

**Discrimination: yes vs prevalence, no vs a real clinical baseline. Calibration: no, structurally
worse than prevalence.** (Workstreams F, H.)

- Discrimination vs prevalence: 14-gene honest LOCO wmean AUC 0.6358/0.6423 (prevalence-only
  baseline is 0.5 by construction); permutation p 0.0040/0.0020; cluster-bootstrap CI
  [0.5731, 0.7121]/[0.5874, 0.7016] excludes 0.5 in both populations; transport 5/5 cohorts.
- Calibration: d183 Brier 0.08536 vs fold-train-prevalence baseline 0.08331 (FCI, BSS −0.0247)
  and 0.09003 vs 0.08520 (CAN, BSS −0.0567) — the model is **worse than the prevalence baseline**
  on the probability scale, with calibration intercept −1.63/−1.67 and slope 0.290/0.273
  (severe overfitting of the intercept; the same signature as the original receipts' 2.5–2.7×
  Brier ratios). Workstream F reproduced the committed aggregate d183 Brier targets exactly.
- Clinical baselines (H1, identical honest LOCO): stage+grade alone 0.5079/0.5225 (near chance;
  stage is constant in 2/5 cohorts); **debulking+age+stage+grade 0.6656/0.6612 — beats the panel**
  (0.6358/0.6423); the no-missingness-indicator sensitivity arm (0.6701/0.6676) shows this is not
  a missingness-as-cohort-proxy artifact. Adding stage+grade to the panel does not improve it
  (0.6285/0.6403).
- Specificity (H2): the same panel predicts late stage (0.6724) at least as strongly as the
  resistance endpoint (0.6358), and carries signal for OS (0.5835) and grade (0.5950) — the
  expression signal is substantially generic tumor-burden/prognosis signal, not
  resistance-specific. Only 2/14 genes have sign-concordant univariate effects across all five
  cohorts (NF1 positive; KEAP1 negative).

## Q8. What is the strongest supportable claim?

**Six-level evidence grade (Workstream H):**

- **Original claim (518/52, AUC 0.6438, Brier 0.22715, p 0.004975, CALIBRATED_RUO): L1.**
  Not reproducible from shipped artifacts (G); denominator not derivable (B); metric bracketed by
  the prohibited pooled scheme and unreachable by the shipped feature set under honest LOCO (C);
  endpoint mislabeled (D); calibration contradicted by the receipt's own arithmetic (F).
- **Strongest supportable claim: L2 (capped; L3 unreachable).** "A 14-gene expression panel shows
  statistically significant, cohort-isolated discrimination of 183-day recurrence-window status in
  five public HGSOC cohorts (wmean AUC 0.636/0.642, permutation p ≤ 0.004, bootstrap CI excludes
  0.5, transport 5/5), research-use-only." It fails L3 (calibration: BSS < 0, slope ≈ 0.29), does
  not beat a debulking+age clinical baseline, and is not endpoint-specific — so no
  probability-facing, clinical-baseline-superior, or resistance-specific claim is supportable.

---

## Error, leakage, missing provenance, or deliberate construction?

Established by commit history + executable evidence:

1. **Missing provenance (proven):** generator code never committed; no 518-sample ID list; no OOF
   artifacts; denominator inferred and propagated by linkage assumption (A, B, G).
2. **Leakage-affected evaluation (proven as classification C08):** the repo's own correction layer
   records feature selection on the evaluation data; the claimed metric is bracketed by the
   prohibited pooled scheme and unreachable otherwise (A, C).
3. **Mislabeled endpoint (proven at field level):** diagnosis-anchored recurrence window framed as
   PFS; platinum-anchored labels structurally unsupportable (D).
4. **Error (proven, uncorrected in the receipt):** the receipt's own arithmetic shows Brier 2.5153×
   worse than the prevalence baseline while the verdict reads CALIBRATED_RUO (F).
5. **Post-hoc construction (consistent, intent not provable):** the single-commit introduction of
   518, the non-rederivable five-gene set, the best-cut endpoint, and the 1/201 permutation p are
   jointly consistent with outcome-aware assembly of the claim. The commit history does not
   establish *intent to deceive*: an alternative the evidence cannot exclude is that results from
   an unrecorded local pipeline were pasted into the receipt. The audit therefore classifies the
   claim line as post-hoc construction with missing provenance and leakage-affected metrics, and
   assigns no deception/manipulation/fabrication label.

## Deliverables in this folder

| File | Workstream |
|---|---|
| `claim_provenance_graph.{json,md}` | A — 14 claims classified, timeline, pickaxe |
| `sample_attrition_ledger.{json,md}` | B — 18 denominator variants, 518 origin token |
| `cv_scheme_comparison.{json,md}` | C — 7 counterfactual schemes, gate run, cut sweep |
| `endpoint_semantics_audit.{json,md}` | D — field-level endpoint trace, separation table |
| `duplicate_pair_investigation.{json,md}` | E — 26-sample blacklist, 5 channels |
| `calibration_brier_analysis.json` + `oof_predictions_v1_1.csv` + `fig_reliability_d183.*` + `fig_dca_d183.*` | F — calibration, OOF artifact, figures |
| `model_reproduction_package.{json,md}` | G — reproduction + transportability tests |
| `specificity_evidence_grade.{json,md}` | H — clinical baselines, specificity, grade |
| `FORENSIC_REPORT.md` | this report |
