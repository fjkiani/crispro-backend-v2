# Therapy Fit v2 → v3 — Migration Guardrails (No v3 Design)

**Precondition:** Ground-truth audit exists (`therapy_fit_v2_ground_truth.md`, `spe_runtime_truth.md`, `therapy_fit_v2_call_graph.txt`). This memo is **only** preserve vs do-not-import lists with file evidence.

---

## List A — Preserve in v3 (if migrating)

| Name | Path | Why preserve | Risk if mishandled |
|------|------|--------------|-------------------|
| Passthrough contract for efficacy fields | `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment` L817–823, L841–860 | Explicit: `efficacy_score` / `confidence` not overwritten; `final_score` derived | Collapsing with raw efficacy breaks consumers expecting split fields |
| Disease normalization table pattern | `api/services/therapy_fit/config.py::DISEASE_MAPPINGS`, `validate_disease_type`, `get_default_model` | Typed, testable normalization + model pick | Dropping empty-disease fallback changes MM default behavior |
| SPE engine pure functions + `SPEResult` | `api/services/spe_engine/scorer.py` (`score_patient`, `SPEResult`, thresholds) | Deterministic, documented, gate statuses (`LOCKED_NO_EXPRESSION`, etc.) | Renaming tiers/thresholds breaks RUO receipts |
| Bundle request optional body | `api/routers/ayesha_therapy_fit.py::BundleRequest` | Stable extension point for longitudinal labs | Breaking optional fields breaks FE |
| Kill / gate transparency (quarantine discard shape) | `api/services/therapy_fit/scoring.py::_create_discard`, feasibility/score_floor gates | Auditable discard path with provenance fields | Silent discard without `gates_fired` hides honesty |
| Lazy service loading in router | `api/routers/ayesha_therapy_fit.py::_lazy_load_services` | Boot resilience | Removing may reintroduce import-time failures |

---

## List B — Do not import into v3 (unless explicitly rebuilt)

| Name | Path | Why kill / quarantine | Risk if imported |
|------|------|------------------------|------------------|
| Ovarian-only candidate path | `api/services/therapy_fit/service.py::TargetedTherapyService` (`candidates/ovarian.json` L10–14) | **Proven** universe lock | BrM / other tumors get ovarian drugs |
| Heuristic trial counts | `service.py::_get_trials_adapter` L31–34 | Hardcoded PARP/ADC counts | Looks data-backed |
| Stub adapters | `service.py::_get_safety_adapter`, `_get_wiwfm_adapter` L28–37 | Return `None` | Downstream may still show “wired” labels in older docs |
| Ovarian `Platinum_Resistant` tag without lab | `scoring.py::_extract_biomarkers` L346–347 | Tag from `disease == ovarian_cancer` only | Misread as measured resistance |
| Default histology `"Ovarian"` | `service.py` resistance call L155 | Leaks ovarian default | Wrong disease in prophet |
| Mars Phase 5 score / histology overrides | `service.py` L187+ (print + loop) | Hand-tuned ranking | Not transferable |
| MM fallback on empty disease | `config.py::validate_disease_type` L67–68 | Arbitrary default | Silent wrong tumor type |
| Ayesha demo profile as production truth | `api/services/ayesha_fit/constants.py::AYESHA_BASE_PROFILE` | Demo L1 fixture | Shipping as global default |
| SPE threshold copy as “all tumors” | `spe_engine/scorer.py` header + `DISCOVERY_THRESHOLDS` | **Proven** HGSOC-frozen | Overfitting claims outside OV |

---

*End of memo.*
