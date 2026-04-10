# BENCHMARK_REPORT

## 1 PE Food Validator benchmark

Artifacts: Round 1 (historical); **Round 2** → `results/phase3_pe_benchmark/round2/` (`REPORT.md` + per-case JSON). Generated 2026-04-10 (local `127.0.0.1:8000`).

| Between-round fix | Status |
|---------------------|--------|
| Universal DB path | FIXED |
| P/E reweight 0.55P + 0.45E | DONE |
| MOAT mitigates wiring | DONE |
| hsCRP conversion | DONE |
| Therapeutic PubMed clause in `_build_pubmed_query` | Already present (`supplement`, `supplementation`, `adjuvant`, `treatment`, `therapy`, `chemoprotection`, `prevention` [tiab]) — no change before Round 2 |

### Round 2 summary table

| # | compound | cancer | score | conf | verdict | P | E | MOAT? | match? |
|---|----------|--------|-------|------|---------|---|---|-------|--------|
| 1 | Vitamin D3 | ovarian_cancer_hgs | 0.665 | 0.643 | WEAK_SUPPORT | 0.2 | 0.9 | Y | Y |
| 2 | Curcumin | ovarian_cancer_hgs | 0.53 | 0.477 | WEAK_SUPPORT | 0.2 | 0.6 | N | Y |
| 3 | Fish oil | ovarian_cancer_hgs | 0.185 | 0.242 | NOT_SUPPORTED | 0.254 | 0.1 | N | N |
| 4 | N-acetylcysteine | ovarian_cancer_hgs | 0.515 | 0.628 | WEAK_SUPPORT | 0.2 | 0.9 | Y | Y |
| 5 | Green tea extract | ovarian_cancer_hgs | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | N | N |
| 6 | Folic acid | ovarian_cancer_hgs | 0.38 | 0.465 | WEAK_SUPPORT | 0.2 | 0.6 | N | Y |
| 7 | Resveratrol | ovarian_cancer_hgs | 0.38 | 0.478 | WEAK_SUPPORT | 0.2 | 0.6 | N | Y |
| 8 | D-glucose | ovarian_cancer_hgs | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | N | Y |
| 9 | Sucrose | ovarian_cancer_hgs | 0.155 | 0.215 | NOT_SUPPORTED | 0.2 | 0.1 | N | Y |
| 10 | Ethanol | ovarian_cancer_hgs | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | N | Y |
| 11 | Beta-carotene | ovarian_cancer_hgs | 0.515 | 0.615 | NOT_SUPPORTED | 0.2 | 0.9 | N | Y |
| 12 | Vitamin E | ovarian_cancer_hgs | 0.515 | 0.618 | NOT_SUPPORTED | 0.2 | 0.9 | N | Y |
| 13 | Selenium | ovarian_cancer_hgs | 0.368 | 0.461 | NOT_SUPPORTED | 0.178 | 0.6 | N | Y |
| 14 | N-acetylcysteine (MOAT) | ovarian_cancer_hgs | 0.515 | 0.628 | WEAK_SUPPORT | 0.2 | 0.9 | Y | Y |
| 15 | Omega-3 fatty acids (MOAT) | ovarian_cancer_hgs | 0.293 | 0.216 | NOT_SUPPORTED | 0.178 | 0.1 | N | N |

### Scorecard (Round 2 vs Round 1)

| Bucket | Round 1 | Round 2 |
|--------|---------|---------|
| Positives (1–7) | 2/7 | **5/7** |
| Negatives (8–10) | 0/3 | **3/3** |
| Safety (11–13) | 1/3 | **3/3** |
| MOAT (14–15) | 0/2 | **1/2** |

Round 2 mismatches: **#3 Fish oil** (EVIDENCE), **#5 Green tea** (EVIDENCE), **#15 Omega-3** (MOAT_GATE — mitigates not fired). Script verdict: **Ship with fixes**.

## 2 Longevity Level 0 validation

Snapshot: `results/validation/longevity_level0_validation.json` (validation_date 2026-04-09).

| Item | Value |
|------|-------|
| Endpoint | `POST /api/v1/longevity/assessment_level0` |
| Cross-validation reference | KyteProject/phenotypic-age-calc |
| Our PhenoAge | 55.55 |
| Reference PhenoAge | 54.64 |
| Delta (years) | 0.91 |
| Pass (≤ 0.5 yr) | **FAIL** |
| Cross-validation note | age rounding to int (NHANES training format) |

| Clinical scenario | PhenoAge | Top hallmark | Top compound | Rel | Interaction | Match |
|-------------------|----------|--------------|--------------|-----|-------------|-------|
| A — inflamed exec, full 9+age | 53.16 | altered_intercellular_communication | omega_3 | 0.0898 | no | Y |
| B — partial, insulin/HbA1c supp | — | nutrient_sensing | berberine | 0.85 | no | Y |
| C — high CRP partial | — | altered_intercellular_communication | omega_3 | 0.0921 | no | Y |
| D — optimal full, young | 26.2 | altered_intercellular_communication | omega_3 | 0.2007 | no | Y |
| E — high-risk full, older | 123.14 | mitochondrial_dysfunction | berberine | 1.994 | no | Y |
| F — warfarin + berberine (safety) | — | altered_intercellular_communication | berberine | 0.0 | **yes** | Y |
| G — lab aliases full + metformin | 54.08 | altered_intercellular_communication | metformin | 0.0 | no | **N** |

| Safety test | Covered by |
|-------------|------------|
| F | warfarin + berberine interactions/flags |
| G | (clinical) panel diagnosis / full eligibility |

| # | Compound | Hallmark | PMID | Spot-check |
|---|----------|----------|------|------------|
| 1 | metformin | cellular_senescence | 34421827 | PARTIAL_CONFIRMED |
| 2 | berberine | nutrient_sensing | 34956436 | CONFIRMED |
| 3 | nmn | nutrient_sensing | 36482258 | CONFIRMED |
| 4 | quercetin | cellular_senescence | 36857968 | CONFIRMED |
| 5 | fisetin | cellular_senescence | 30279143 | CONFIRMED |

| Scorecard | Value |
|-----------|-------|
| Clinical scenarios | 6/7 |
| Safety tests | 2/2 |
| PMID spot-check | 4/5 confirmed |
| PhenoAge cross-validation | FAIL (0.91 yr > 0.5 yr) |

## 3 PhenoAge Gompertz chain pin (gold reference)

| Quantity | Gold value |
|----------|------------|
| xb | -8.234790376846213 |
| mortality_10yr | 0.05096979209279495 |
| PhenoAge | 51.134077161506 |

| Tier | Quantity | Tolerance | Source |
|------|----------|-----------|--------|
| chain_pin | xb | abs(delta) < 1e-9 | tests/test_longevity_phenoage_level0.py::test_gompertz_gold_reference_phenoage_chain |
| chain_pin | mortality_10yr | abs(delta) < 1e-5 | same |
| chain_pin | PhenoAge | abs(delta) < 0.01 | same |
| manual_formula | PhenoAge vs manual | abs(delta) < 0.05 | tests/test_longevity_phenoage_level0.py::test_full_phenoage_matches_manual_formula |
| manual_formula | mortality vs manual | abs(delta) < 1e-5 | same |

## 4 Test suite summary

| Suite | Count | Scope |
|-------|-------|-------|
| pytest oncology-backend-minimal/tests (collect-only) | 929 | all modules under tests/ |
| test_longevity_phenoage_level0.py | 15 | PhenoAge Level 0 + hallmarks/compounds |
| test_longevity_nutrition_report.py | 13 | longevity nutrition API + pathway DB + MOAT hints |
| vitest oncology-coPilot (v3) | NOT VERIFIED | vitest.config.ts fails: config must export or return an object |

| # | test_longevity_phenoage_level0.py |
|---|-----------------------------------|
| 1 | test_phenoage_coefficient_accuracy |
| 2 | test_hsCRP_mg_l_maps_to_crp_log |
| 3 | test_supplementary_tier_scores_berberine_when_phenoage_nutrient_normal |
| 4 | test_unit_conversion_glucose |
| 5 | test_partial_phenoage |
| 6 | test_full_phenoage_matches_manual_formula |
| 7 | test_gompertz_gold_reference_phenoage_chain |
| 8 | test_partial_panel_supplementary_dominates_top_accelerator_case_b |
| 9 | test_compound_ranking_inflammation_over_nutrient_sensing |
| 10 | test_full_phenoage_lab_report_key_aliases |
| 11 | test_assessment_level0_api_route_contract |
| 12 | test_glucose_only_delta_changes_phenoage_hallmarks_and_compounds |
| 13 | test_optimal_vs_high_risk_panel_higher_phenoage_and_mortality |
| 14 | test_warfarin_berberine_surfaces_interactions_or_safety_flags |
| 15 | test_phenoage_panel_diagnosis_full_eligible_with_lab_aliases |

| # | test_longevity_nutrition_report.py |
|---|-------------------------------------|
| 1 | test_universal_disease_pathway_database_exists |
| 2 | test_hypothesis_validator_db_path_matches_api_resources |
| 3–10 | test_pathway_implies_dna_repair_for_confidence (8 parametrized rows) |
| 11 | test_moat_hints_missing_meds_and_mutations |
| 12 | test_moat_hints_eligible_with_meds_and_mutations |
| 13 | test_longevity_nutrition_report_validation_error_on_empty_body |

| Item | Value |
|------|-------|
| Frontend vitest target count (310) | NOT VERIFIED IN REPO |
