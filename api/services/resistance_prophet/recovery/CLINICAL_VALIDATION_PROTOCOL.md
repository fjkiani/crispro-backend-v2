# Resistance Prophet external clinical-validation package

## Current disposition

- Original Track B v3: retired as irreproducible from available artifacts.
- Successor model: not earned; all evaluated candidates have non-positive held-out Brier skill.
- Current endpoint: diagnosis-to-recurrence research proxy, not PFI-6.
- S3: precomputed-input research stratification only; end-to-end assay reproduction is not established.
- Clinical use: not authorized.

## Intended-use candidate

Retrospective research stratification of HGSOC recurrence after platinum therapy. The intended use cannot be finalized until a genuine last-platinum-dose endpoint and a locked assay-specific single-patient input contract exist.

## Required external retrospective validation

1. Lock model, coefficients, preprocessing reference, threshold, artifact SHA and code SHA before accessing outcomes.
2. Enroll an untouched multi-site HGSOC cohort with diagnostic specimens, confirmed platinum regimen, last-dose date, response, progression, death and censoring.
3. Primary endpoint: PFI-6 from last platinum dose. Diagnosis-to-recurrence is prohibited as a substitute.
4. Primary metrics: AUROC, AUPRC, Brier skill versus cohort prevalence, calibration intercept/slope and decision-curve net benefit.
5. Promotion requires positive Brier skill overall and in each prespecified site, calibration slope 0.8-1.2, intercept -0.1 to 0.1, and net benefit above treat-all/treat-none.
6. Missing data, multiplicity, subgroup and drift analyses are prespecified before outcome access.

## Prospective sequence

1. Untouched external retrospective validation.
2. Prospective silent validation with no care influence and monitoring of assay failure, OOD rate, calibration and subgroup transport.
3. Interventional utility study only after the first two gates pass.

## Minimum evidence package

- Assay/specimen contract and analytical reproducibility.
- PFI-6 endpoint contract.
- Eligibility and exclusion criteria.
- Event-driven sample-size calculation based on CI precision.
- Locked SAP, missing-data plan and multiplicity plan.
- Model card, change control, audit trail, kill switch and post-deployment surveillance.
