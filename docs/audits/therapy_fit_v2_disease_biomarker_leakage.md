# Therapy Fit v2 — Disease / Biomarker / Candidate-Universe Leakage Audit

**Scope:** Receipt-backed from `oncology-coPilot/oncology-backend-minimal/` only. No redesign.

**Related:** `therapy_fit_v2_ground_truth.md`, `spe_runtime_truth.md`, `therapy_fit_v2_slop_register.md`.

---

## Plain answers (required)

**Can Therapy Fit v2 honestly support BrM today?** **No.** (Receipt: no `BrM`, `brain_metastasis`, or equivalent appears in `api/services/therapy_fit/config.py::DISEASE_MAPPINGS`. Unknown disease strings fall through `validate_disease_type` to `(False, disease_lower)` per `api/services/therapy_fit/config.py::validate_disease_type` L82–83. Primary “targeted brief” path loads **only** `api/services/therapy_fit/candidates/ovarian.json` via `api/services/therapy_fit/service.py::TargetedTherapyService` L10–14. SPE engine docstring and thresholds are HGSOC-tagged in `api/services/spe_engine/scorer.py` L1–6, L31–41.)

**What exactly would break or mislead?**

| Risk | Evidence |
|------|----------|
| Wrong default disease | `validate_disease_type("")` → `(False, "multiple_myeloma")` (`config.py` L67–68). Empty disease becomes MM, not BrM or generic. |
| BrM typed as unmapped string | `(False, normalized_lower)` — downstream may treat as valid key elsewhere if code only checks truthiness inconsistently. |
| Ovarian candidate universe for all `CandidateQuery` | `TargetedTherapyService._load_candidates` always uses `candidates/ovarian.json` (`service.py` L10–14). |
| Ovarian-tagged biomarker tag on any `context["disease"] == "ovarian_cancer"` | `CandidateScorer._extract_biomarkers` appends `Platinum_Resistant` (`scoring.py` L346–347). Other diseases do not get that tag from this branch; if `disease` is missing, tag not added — **not** “leakage,” but **ovarian-only** semantics. |
| Resistance prophet default histology | `service.py` L155 `disease_type=dc.get("histology", "Ovarian")` — non-ovarian callers without `histology` get `"Ovarian"`. |
| Bundle / Ayesha path ovarian defaults | `AYESHA_BASE_PROFILE["disease"]` is `ovarian_cancer` (`api/services/ayesha_fit/constants.py` L8). `_compute_io_harm_prevention` uses `profile.get("disease", "ovarian_cancer")` (`ayesha_therapy_fit.py` L1089 per grep context). |
| SPE (expression subgroup) | Frozen TCGA-HGSOC thresholds (`spe_engine/scorer.py`); not a generic BrM module. |

---

## Table A — Disease map

| Disease value | Where accepted | Where used | Candidate file loaded | Scoring differences | Confidence |
|---------------|----------------|------------|------------------------|---------------------|------------|
| Keys in `DISEASE_MAPPINGS` (e.g. `mm`, `ovarian`, `breast_cancer`, …) | `validate_disease_type` exact match after lower+underscore (`config.py` L71–76) | `get_default_model`; any caller importing `validate_disease_type` | **Targeted brief path:** always `ovarian.json` regardless (`service.py`) — **not** per-disease file | `DEFAULT_MODELS` all `evo2_1b` today (`config.py` L39–48) | **Proven** for config + service |
| Values that are already normalized (e.g. `multiple_myeloma`) | `if disease_lower in DISEASE_MAPPINGS.values()` (`config.py` L78–80) | same | same ovarian.json | same | **Proven** |
| Empty string / falsy | `validate_disease_type` → `(False, "multiple_myeloma")` (`config.py` L67–68) | same | same | MM fallback label | **Proven** |
| Any unmapped string (e.g. `brain_mets`, `brm`) | `(False, disease_lower)` (`config.py` L82–83) | UNVERIFIED per-consumer | same ovarian.json | UNVERIFIED unless traced per endpoint | **Partial** |
| `ovarian_cancer` (as `context["disease"]`) | Set by profile / caller | `_extract_biomarkers` adds `Platinum_Resistant` (`scoring.py` L346–347) | ovarian.json | Tag affects patient biomarker set for gates/matching in scorer | **Proven** |

---

## Table B — Biomarker map

| Biomarker / tag | Source field | Extraction location | Effect | Disease specificity | Evidence |
|-----------------|-------------|---------------------|--------|---------------------|----------|
| `{gene}_MUT`, `MBD4_Loss`, `BRCA_MUT` | `context["germline_mutations"]` | `CandidateScorer._extract_biomarkers` (`scoring.py` L326–332) | Tags used for negative biomarker filter + matching | Generic (structure) | **Proven** |
| `HRD_POSITIVE` / `HRD_High` / `HRD_NEGATIVE` | `tumor_context["hrd_score"]` | `_extract_biomarkers` L334–340 | Tags | Generic | **Proven** |
| `TMB_HIGH` | `tumor_context["tmb"]` | L341–342 | Tags | Threshold `>= 10` | **Proven** |
| `MSI_H` | `tumor_context["microsatellite_status"] == "MSI-H"` | L343–344 | Tags | Generic | **Proven** |
| `Platinum_Resistant` | **Only** if `context.get("disease") == "ovarian_cancer"` | L346–347 | Tag added without separate lab field | **Ovarian-only** | **Proven** |
| Bundle: `hrd_history`, `expression_data` (SLC31A1), etc. | `BundleRequest` body | `ayesha_therapy_fit.py` (e.g. kill chain / bundle assembly) | Kill chain + IO paths — **not** the same as `_extract_biomarkers` | Ovarian-leaning defaults in profile | **Proven** partial (grep + builder usage) |
| `tumor_context` IHC / PD-L1 / ER | `AYESHA_BASE_PROFILE["tumor_context"]` | `constants.py` | Consumed in bundle/IO helpers per router | Ayesha L1 demo shape | **Proven** for constants; **UNVERIFIED** for every consumer without line-by-line trace |

---

## Table C — Candidate source map

| File | Diseases using it | Candidate count | Disease-specific fields | Stale assumptions |
|------|-------------------|-----------------|---------------------------|-------------------|
| `api/services/therapy_fit/candidates/ovarian.json` | **All** `TargetedTherapyService.generate_brief` callers | **UNVERIFIED** count without JSON parse (load at runtime) | Encoded in JSON + scorer | **Proven:** path hardcoded `ovarian.json` (`service.py` L10–13) |

---

## Migration / honesty notes (not recommendations)

- “Generic Therapy Fit” in the **router/bundle** sense (`ayesha_therapy_fit`, `ayesha_fit`) is separate from the **targeted brief** service, which is **ovarian-file–locked** in code above.
- BrM honesty requires proving a disease-specific candidate universe and biomarker rules — **absent** in the targeted therapy service file map.

---

*End of audit.*
