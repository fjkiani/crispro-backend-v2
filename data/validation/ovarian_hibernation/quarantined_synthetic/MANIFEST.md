# Quarantined synthetic patient tables (DO NOT INGEST)

**Status:** RUO audit closeout — retain for provenance only.  
**Date quarantined:** 2026-11-16

Ingest pipelines (`train_ov_prophet_ml_v1.py`, therapy-fit empirical benchmarks, Prophet ML trainers) must **not** load these artifacts as clinical ground truth.

## Artifacts

| Basename | Original / expected paths (when present on disk) | Reason | On disk now |
|----------|---------------------------------------------------|--------|-------------|
| `GSE131978_ARIEL2_PARP_Dormancy_Table.csv` | `data/validation/ovarian_hibernation/hibernation_v7_ariel2_parp_output/GSE131978_ARIEL2_PARP_Dormancy_Table.csv`; repo root `data/validation/...` mirror | RNG/synthetic “ARIEL2” cohort (N≈192); not verified clinical IPD | **ABSENT** (deleted or never committed) |
| `TCGA_OV_Master_Door_Senolytic_Table.csv` | `data/validation/ovarian_hibernation/TCGA_OV_Master_Door_Senolytic_Table.csv`; `senolytic_validation_output/` (historical) | RNG/synthetic Door senolytic table (N≈417); imputed labels, not trial Y | **ABSENT** (deleted or never committed) |

## Generator scripts

| Script | Original path | Reason |
|--------|---------------|--------|
| *(none located in repo)* | — | No committed `.py` writer found for these basenames; likely ad-hoc notebook/cache generation (see `.specstory` / hibernation v7 audit notes). **Do not recreate** without verified source data. |

## Code enforcement

- `api/services/resistance_prophet/synthetic_data_quarantine.py` — basename blocklist + `filter_ingest_candidate_paths`
- `scripts/ml/train_ov_prophet_ml_v1.py` (monorepo root) — fail-closed when only quarantined paths would match
- `predict_prophet_ml_head()` — hard error on `QUARANTINED_*` promotion status

## Operator rule

**Do not ingest.** Move rediscovered copies here only; update this manifest with `sha256` and deletion source if required.