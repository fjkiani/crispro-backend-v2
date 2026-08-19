# Track B Claim Provenance Graph (Workstream A)

Evidence checks: 13/13 PASS

## Timeline (UTC)

- `2026-07-20T09:45:11Z` — 098a8a63 provenance registry created (v1 mutation-based model_53, DISCOVERY_ONLY); its '518' hits are the float 0.518, not n
- `2026-07-20T11:51:53Z` — model_53_v2_comparator.json generated_at (n=518 first exists anywhere)
- `2026-07-20T12:12:01Z` — 361c4765 v2 block committed to provenance_registry.py + earned_tier_registry.json
- `2026-07-20T16:17:16Z` — model_53_v3.json generated_at (0.6438/0.22715/0.004975 first exist)
- `2026-07-20T16:44:32Z` — 0169ca4b v3 spine commit; claim enters the repo (only on feature/biomarker-subsystem)
- `2026-08-04` — eed2b2c6 receipts + manuscript committed to crispro_ms
- `2026-08-14` — 512ed1ca calibration correction: CALIBRATED_RUO withdrawn in-repo

## Claims

### C01_oof_auc — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: Track B 5-gene classifier OOF AUROC = 0.6438038705480565
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Receipt carries the value but no executable lineage.
  - MODEL_CARD.md section 1.3: scorer fails closed NOT_EVALUABLE_ARTIFACT_INCOMPLETE.
  - v1.1 independent re-analysis (different, corrected denominator) gives LOCO AUC 0.6358/0.6423 - plausibility signal, NOT a reproduction.

### C02_brier — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: Track B OOF Brier = 0.22715163413648767
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - No OOF predictions exist anywhere to recompute it.
  - Arithmetic consequence (2.5153x worse than prevalence baseline) IS reproducible - see C05.

### C03_permutation_p — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: Within-cohort permutation p = 0.004975124378109453
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Value equals 1/201 exactly, consistent with a 200-permutation exceedance count of 1 (or 1000-permutation count of 5 with +1 correction); the permutation design is not recorded.

### C04_oof_auc_ci — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: OOF AUROC bootstrap 95% CI [0.5577603325504418, 0.7206930708061199]
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - No bootstrap code, seed, or resample count shipped.

### C05_verdict_calibrated_ruo — CONTRADICTED_BY_DATA
- **Statement**: verdict = CALIBRATED_RUO
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Category error: verdict rests on two DISCRIMINATION tests (CI excludes 0.5; permutation p); the receipt contains no calibration test.
  - From the receipt's own numbers: Brier 0.22715 vs prevalence-only baseline 0.090309 (52/518) -> 2.5153x WORSE. A model that loses to the constant predictor on Brier cannot be 'calibrated'.
  - Promotion rule itself was mis-specified: PRODUCTION_READINESS_REPORT.md pre-registers 'OOF AUC CI excludes 0.5 -> CALIBRATED_RUO' (a discrimination gate with a calibration name).
  - Corrected in-repo at 512ed1ca (2026-08-14) -> DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED; correction notice payload sha256 b9db6526...
  - Surviving uncorrected sites: 2 receipts + 2 figure SVGs in crispro_ms/crispro_inspect (frozen, non-editable), PLUS live uncorrected docs on unmerged origin/feature/biomarker-subsystem (PRODUCTION_READINESS_REPORT.md section 10.2, CLINICAL_VALIDATION_READINESS.md lines 99-106, earned_tier_registry.json v3.0).

### C06_n_total_518 — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: n_total = 518 pooled samples
- **Source**: receipts/model_53_v2_comparator.json :: model_53_v2_expression_logit
- **First repo commit**: 361c4765 (2026-07-20T12:12:01Z)
- **Evidence**:
  - No file in any swept corpus contains a 518-sample ID list (>=400-GSM-token scan; only excluded non-Track-B files).
  - Repo's own admission: MODEL_CARD.md section 1.5 + track_b_v3_evidence.json n_total_provenance: 518 is INFERRED from the v2 comparator, 'NOT a v3 receipt field'.
  - build_artifacts.py hard-fails if the v2/v3 linkage assumption (events/cohorts match) breaks - the inference is load-bearing.
  - v1.1 prior work: 0 of 18 prespecified denominator variants reproduce 518 (2 hit 52 events).
  - Feeds Workstream B token TRACK_B_518_SAMPLE_ORIGIN.

### C07_n_events_52 — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: n_events = 52 resistant events
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Per-cohort event split recorded nowhere (manifest endpoint_contract.note: 'must be recomputed from restored data; do not assume any split').
  - v1.1: 2 of 18 prespecified denominator variants yield exactly 52 events - value is attainable under specific filter choices, but which choice is undocumented.

### C08_feature_set — LEAKAGE_AFFECTED
- **Statement**: 5-gene set {MFAP4, KRAS, CCNE1, NF1, PTEN} selected from the 14-gene v2 pool
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Repo's own admission (MODEL_CARD.md section 1.4): the 5 genes were selected from the 14 v2 features on the SAME 518 samples / 52 events later used for evaluation.
  - Selection rule UNRESOLVED: the 5 are not the v2 top-5 by |coefficient| (KRAS ranks 8/14 at 0.0866).
  - AUROC moved 0.597 -> 0.6438 and permutation p 0.055 -> 0.004975 on that reselection - the exact signature of selection-induced optimism.
  - Quantification deferred to Workstream C counterfactuals (scheme 7 minus scheme 6).

### C09_cv_design_string — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: design = 'Pooled leave-one-cohort-out nested CV; EXPRESSION features (z-scored per cohort); L2 logistic, class-balanced'
- **Source**: receipts/model_53_v2_comparator.json :: model_53_v2_expression_logit
- **First repo commit**: 361c4765 (2026-07-20T12:12:01Z)
- **Evidence**:
  - 'Nested' is unsupported: no inner-fold artifacts, fold assignments, or selection records exist.
  - 'Pooled' is ambiguous: if OOF predictions were pooled across cohorts for a single AUC, between-cohort prevalence confounding is re-introduced (v1.1 measured pooled-vs-within-cohort gaps of this kind).
  - v2 per-cohort AUCs (GSE26193 0.879, GSE49997 0.756) exceed every per-cohort LOCO value obtained in v1.1 (panel max 0.7460) - unexplained discrepancy flagged for Workstream C.

### C10_endpoint_framing — MISLABELED_ENDPOINT
- **Statement**: '518 / 52 (5 independent PFS cohorts; TCGA excluded)' - endpoint framed as PFS
- **Source**: docs/resistance_biomarker/PRODUCTION_READINESS_REPORT.md (origin/feature/biomarker-subsystem), section 4.1b
- **First repo commit**: 361c4765 (2026-07-20T12:12:01Z)
- **Evidence**:
  - v1.1 field-level audit: curatedOvarianData carries no PFI/PFS or last-platinum-date field for these cohorts; the only constructible progression proxy is recurrence-from-diagnosis within a window.
  - 314 samples in the v1.1 populations carry flag_platinum_unknown, making PFI-anchored variants structurally unsupportable.
  - Field-to-source trace and usage classification finalized in Workstream D.

### C11_v2_comparator_metrics — UNRECONCILED_MISSING_ARTIFACT
- **Statement**: v2 14-feature comparator: OOF AUC 0.597 [0.508,0.684], Brier 0.2253, permutation p 0.055, verdict CALIBRATED_RUO_BORDERLINE
- **Source**: receipts/model_53_v2_comparator.json :: model_53_v2_expression_logit
- **First repo commit**: 361c4765 (2026-07-20T12:12:01Z)
- **Evidence**:
  - Metrics not reproducible (no folds/OOF/IDs), BUT final_coefficients_expr (14) + final_intercept (-0.2679) ARE present -> the v2 model is transportable onto v1.1 data as a transportability test (Workstream G), not a reproduction.
  - v2 Brier 0.2253 is also worse than the prevalence baseline (0.0903): the BORDERLINE verdict's own honesty statement concedes 'Brier 0.225 indicates modest calibration'.

### C12_raw_epv — REPRODUCED
- **Statement**: raw_epv = 10.4
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Arithmetic: 52 events / 5 features = 10.4 exactly. Recomputed at build time.

### C13_prevalence_and_baselines — REPRODUCED
- **Statement**: prevalence 0.10038610038610038; prevalence-only Brier 0.09030873123537216; ratio 2.515278766838846
- **Source**: derived in-repo by evidence.py from C06/C07
- **First repo commit**: 512ed1ca (2026-08-14)
- **Evidence**:
  - 52/518 = 0.10038610038610038; p(1-p) = 0.09030873123537216; 0.22715163413648767/0.09030873123537216 = 2.515278766838846. All recomputed at build time.
  - NOTE: these inherit the C06 inference (518) - they are internally consistent arithmetic on an unproven denominator.

### C14_locked_threshold — SUPPORTED_NOT_REPRODUCED
- **Statement**: locked_threshold = 0.5
- **Source**: receipts/model_53_v3.json :: track_B_parsimonious_resistance_classifier
- **First repo commit**: 0169ca4b (2026-07-20T16:44:32Z, only on origin/feature/biomarker-subsystem)
- **Evidence**:
  - Value carried verbatim; never applied anywhere (MODEL_CARD: 'a threshold on an uncalibrated probability has no defined operating characteristics').
  - No sensitivity/specificity at 0.5 was ever shipped, so the threshold's operating point is unevaluable.
