# DEFICIT-03 — CA-125 / KELIM longitudinal data acquisition (no single public accession)

Unlike the other deficits, serial CA-125 kinetics with platinum-response labels is **not** available
as one open download. It is trial-derived. Honest acquisition paths (in order of least friction):

1. **Project Data Sphere** (https://data.projectdatasphere.org) — comparator-arm patient-level data
   from oncology trials; several ovarian first-line platinum trials include serial CA-125. Free
   research account + data use agreement (no NIH DAR).
2. **Vivli** (https://vivli.org) — cross-sponsor clinical-trial data sharing; request ARIEL2/GOG-class
   trials with longitudinal CA-125. Requires a research proposal + DUA.
3. **dbGaP** for any GOG/NRG trial with a deposited phenotype set containing serial CA-125
   (search "GOG ovarian platinum CA-125"); controlled — same DAR mechanics as `pull_phs003152_cptac.sh`.

**Why no script here:** there is no authenticated CLI endpoint that returns these data on approval the
way SRA/pyega3 do — access is via a per-request curated export after proposal approval. The engineering
readiness item is: once the export lands (CSV of patient_id, days_from_C1, CA125_value, platinum_label,
optional genotype), run `resistance_prophet` KELIM refit and re-test calibration. The calibration-refit
harness is the code deliverable; the data is an approval, not a URL.

**n targets (from VALIDATION_DEFICIT_REPORTS.md DEFICIT-03):** ≥150 labeled patients with serial CA-125
to calibration-test (ECE ≤ 0.10, tight CI); ≥300 to refit the KELIM-genotype-convergence logit
coefficients away from their current simulation-derived priors (Colomban 2023 ARIEL2 anchor).
