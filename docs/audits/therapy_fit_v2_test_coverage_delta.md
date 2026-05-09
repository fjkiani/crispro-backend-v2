# Therapy Fit v2 — Test Coverage Delta (Audit Tests)

**Artifact:** `tests/audit/test_therapy_fit_v2_high_risk_behaviors.py`

## What these tests now cover (receipt-backed paths)

| Test | Behavior |
|------|----------|
| `test_validate_disease_type_empty_defaults_multiple_myeloma` | Empty disease → MM fallback (`config.validate_disease_type`) |
| `test_validate_disease_type_unmapped_brain_string` | Unmapped disease string preserved as normalized key |
| `test_validate_disease_type_mm_abbreviation_maps` | `mm` → `multiple_myeloma` |
| `test_bundle_request_variant_genes_dict_shape` | `BundleRequest.variant_genes` accepts `List[Dict]` |
| `test_apply_therapy_fit_not_evaluated_passthrough_final_score` | Non-`EVALUATED` gate → `final_score == efficacy_score` |
| `test_apply_therapy_fit_evaluated_parp_gets_modifier` | PARP MoA + `EVALUATED` + modifier < 1 → scaled `final_score` |
| `test_apply_therapy_fit_evaluated_non_parp_unmodified` | Non-PARP unchanged under modifier |
| `test_extract_biomarkers_ovarian_adds_platinum_resistant_tag` | Ovarian disease adds `Platinum_Resistant` without lab |
| `test_extract_biomarkers_breast_no_platinum_resistant_from_disease_branch` | Non-ovarian does not add that tag |
| `test_spe_score_patient_empty_expression_locked_gate` | SPE gate `LOCKED_NO_EXPRESSION` / tier `UNSCORED` |

## What remains untestable here (architecture / runtime gaps)

- **Full HTTP bundle** (`ayesha_analysis_bundle`) without `TestClient` + app — async integration and env-dependent services not exercised.
- **`TargetedTherapyService.generate_brief`** — requires async scoring, optional real orchestrator/trials calls unless heavily mocked.
- **Resistance prophet loop** inside `service.py` — external service and async.
- **Kill chain + IO panels** in `ayesha_therapy_fit.py` — multi-step assembly; no single-unit function for “full bundle honesty.”
- **Efficacy orchestrator** inside `CandidateScorer._get_impact` — network/model dependent without mocks.

## How to run

```bash
cd oncology-coPilot/oncology-backend-minimal && PYTHONPATH=. pytest tests/audit/test_therapy_fit_v2_high_risk_behaviors.py -v
```

---

*End.*
