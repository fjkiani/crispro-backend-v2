# Therapy Fit v2 Ground Truth Audit (repo receipts only)

**Repo target (local path):** `oncology-coPilot/oncology-backend-minimal/`  
**Scope:** Audit only. No redesign. No v3 proposals.  
**Evidence rule:** If a claim cannot be proven from runtime code, it is labeled **UNVERIFIED**.

---

## A) Top-level summary

### What Therapy Fit actually is in v2 (one paragraph)
Therapy Fit in v2 is an **Ayesha-scoped FastAPI route family** under the prefix **`/api/ayesha/therapy-fit`** implemented primarily in `api/routers/ayesha_therapy_fit.py` and registered in `api/main.py`. The primary “v2” behavior is the **multi-level bundle/analyze pipeline** (`/bundle`, `/analyze`) that builds L1/L2/L3 profiles via `api/services/ayesha_fit/builder.py::build_profile_for_level`, runs WIWFM-style drug ranking via `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` (which calls `api/services/efficacy_orchestrator/orchestrator.py::EfficacyOrchestrator.predict`), and then applies additional policy layers including a resistance gate overlay (`api/routers/ayesha_therapy_fit.py::_compute_resistance_gate` + `_apply_therapy_fit_adjustment`) and IO risk/benefit gating (`api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`). In the same route family, there is also a **parallel “Targeted Brief V1”** flow (`/targeted-brief`) that uses a separate legacy scorer (`api/services/therapy_fit/*`) returning a `TargetedBriefV1` contract, plus a **repurposing arsenal** asset endpoint (`api/routers/therapy_fit_router.py`), all sharing the same prefix.

### What “SPE” actually is in v2 (one paragraph)
“SPE” is **not a single thing** in this repo; it is used in at least two runtime contexts with different meanings. First, the **S/P/E** framework (Sequence/Pathway/Evidence) is the **drug efficacy scoring approach** inside `api/services/efficacy_orchestrator/*`, where per-drug “likelihood of benefit” is computed as \(0.3·\text{seq\_pct} + 0.4·\text{path\_pct} + 0.3·\text{s\_evd} + \text{clinvar\_prior}\) in `api/services/efficacy_orchestrator/drug_scorer.py::DrugScorer.score_drug` (this is written as code and executed). Separately, “SPE” appears as a **subgroup scoring engine** used to enrich the IO risk/benefit gate via `api/services/spe_engine/scorer.py::score_patient` and `api/services/io_engine/io_risk_benefit_gate.py::SPEContext`, which is invoked from `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`. Additionally, `api/routers/therapy_fit_router.py` labels its endpoints “SPE Repurposing Arsenal” (string label) but does not prove that SPE is the same as S/P/E or the subgroup engine. Where the acronym expands to a specific phrase is **inconsistent across files**; any single unified expansion is **UNVERIFIED**.

---

## B) File map (runtime vs tests vs docs)

| file path | purpose | imported by | runtime active? | evidence |
|---|---|---:|:---:|---|
| `api/main.py` | FastAPI app + router registration | Render entrypoint imports app | **Yes** | `app.include_router(...)` includes therapy-fit routers |
| `api/routers/ayesha_therapy_fit.py` | Primary Therapy Fit v2 route family (`/bundle`, `/analyze`, `/drug/*`, `/scenarios`, etc.) | `api/main.py` | **Yes** | Provides router + endpoints; referenced by tests and call sites |
| `api/services/ayesha_fit/builder.py` | Builds L1/L2/L3 profiles + mutations/tumor_context payloads + tests_needed | `api/routers/ayesha_therapy_fit.py`, `api/services/ayesha_fit/service.py` | **Yes** | `build_profile_for_level`, `build_mutations_for_api`, `build_tumor_context_for_api`, `determine_required_tests` |
| `api/services/ayesha_fit/service.py` | Runs per-level Therapy Fit analysis (calls efficacy orchestrator; adds post-processing) | `api/routers/ayesha_therapy_fit.py` | **Yes** | `run_therapy_fit_analysis` is used in bundle/analyze flows |
| `api/services/efficacy_orchestrator/orchestrator.py` | WIWFM S/P/E orchestrator used by Therapy Fit | `api/services/ayesha_fit/service.py`, other routers | **Yes** | `EfficacyOrchestrator.predict` is called with `EfficacyRequest` |
| `api/services/efficacy_orchestrator/models.py` | dataclass request/response for efficacy | `efficacy_orchestrator/orchestrator.py` + callers | **Yes** | `EfficacyRequest`, `EfficacyResponse` |
| `api/services/efficacy_orchestrator/drug_scorer.py` | Per-drug scoring math (lob + confidence + tier) | `efficacy_orchestrator/orchestrator.py` | **Yes** | `raw_lob = 0.3*seq_pct + 0.4*path_pct + 0.3*s_evd + clinvar_prior` |
| `api/services/efficacy_orchestrator/sequence_processor.py` | Fusion/Evo scoring + strict allele-complete SNV gating + heuristic fallback | `efficacy_orchestrator/orchestrator.py` | **Yes** | `SequenceProcessor.score_sequences` |
| `api/config.py` | feature flags + env var defaults + Evo endpoints config | many modules | **Yes** | `get_feature_flags()` used by EfficacyOrchestrator/SequenceProcessor |
| `api/services/spe_engine/scorer.py` | SPE subgroup scoring (M2 risk + metformin + composite + tier) | `api/routers/ayesha_therapy_fit.py` (lazy import), tests | **Yes** | `score_patient` invoked in IO harm prevention; unit tests exist |
| `api/services/io_engine/io_risk_benefit_gate.py` | deterministic IO risk/benefit policy + `SPEContext` | `api/routers/ayesha_therapy_fit.py`, tests | **Yes** | `evaluate_io_risk_benefit` called in IO harm prevention |
| `api/schemas/ayesha_target.py` | Pydantic contracts for Targeted Brief V1 + scoring ledgers | `api/services/therapy_fit/service.py` | **Yes** | Defines `CandidateQuery`, `RankedOptionV1`, `TargetedBriefV1` used in `/targeted-brief` |
| `api/services/therapy_fit/service.py` | TargetedTherapyService (legacy/parallel) + clinical overrides | `api/routers/ayesha_therapy_fit.py` | **Yes** | `TargetedTherapyService.generate_brief` used by `/targeted-brief` |
| `api/services/therapy_fit/scoring.py` | CandidateScorer math + trial count fallback | `api/services/therapy_fit/service.py` | **Yes** | `final_score = (impact*safety)+access_bonus` + multiple fallbacks |
| `api/services/therapy_fit/feasibility_gate.py` | PK feasibility gate for repurposing candidates | `api/services/therapy_fit/scoring.py`, `api/routers/therapy_fit_router.py` | **Yes** | `compute_feasibility(...)` called in multiple flows |
| `api/routers/therapy_fit_router.py` | Repurposing Arsenal endpoints under same prefix | `api/main.py` | **Yes** | Defines `/repurposing-arsenal*` endpoints |
| `api/routers/ayesha_soc_spe.py` | SOC S/P/E analysis endpoint | `api/main.py` | **Yes** | Calls `EfficacyOrchestrator.predict` |
| `tests/verify_therapy_fit_adjustment.py` | direct function test harness for `_apply_therapy_fit_adjustment` and builder scenario merges | executed only via test runner or `__main__` | **No** | Test harness; not part of runtime |
| `tests/test_spe_engine.py` | unit tests proving SPE scorer + IO gate accept SPEContext | test runner only | **No** | test-only |
| `tests/test_ayesha_scenario_previews.py` | tests for scenario precompute + preview extraction | test runner only | **No** | test-only |
| `tests/test_ayesha_l1_policy.py` | tests for older `/api/ayesha/therapy-fit/l1` router (`api/routers/ayesha_l1.py`) | test runner only | **No** | tests reference different router than `/bundle`/`/analyze` |

---

## C) Call graph (ASCII)

Authoritative call graph is in:
- `docs/audits/therapy_fit_v2_call_graph.txt`

Key observation (receipt-backed): there are **three** distinct flows sharing the `/api/ayesha/therapy-fit` prefix:
1. **Bundle/Analyze** (v2 pipeline): `api/routers/ayesha_therapy_fit.py::{ayesha_analysis_bundle, ayesha_therapy_fit_analyze}`
2. **Targeted Brief V1** (parallel/legacy): `api/routers/ayesha_therapy_fit.py::generate_targeted_brief` → `api/services/therapy_fit/*`
3. **Repurposing Arsenal** (asset display + feasibility): `api/routers/therapy_fit_router.py::{get_repurposing_arsenal, get_drug_detail}`

---

## D) Contracts (request/response schemas, fields, and where consumed)

### D1) Targeted Brief V1 contracts (used by `/targeted-brief`)

**Request:** `api/schemas/ayesha_target.py::CandidateQuery`
- `patient_id: str` (**required**) — consumed by `api/services/therapy_fit/service.py::TargetedTherapyService.generate_brief`
- `disease_context: Dict[str, Any]` (**required**) — consumed by `CandidateScorer` for biomarker extraction (see `api/services/therapy_fit/scoring.py`, **UNVERIFIED** exact keys used without reading full file context here)
- `simulate_prognosis: Optional[str]` — consumed by `TargetedTherapyService.generate_brief` (simulation mode)

**Response envelope:** `api/schemas/ayesha_target.py::TargetedBriefV1`
- `patient_id: str` — set by service
- `timestamp: str`
- `completeness_level: str` — “L1/L2/L3” label
- `options: List[RankedOptionV1]` — ranked list
- `engine_call_summary: Optional[EngineCallSummary]` — includes `fallback_used` boolean
- `provenance_list: List[ProvenanceItem]`
- `evidence_grade: str` — “A/B/C” grade
- `metadata: Dict[str, Any]`

**Ranked option:** `api/schemas/ayesha_target.py::RankedOptionV1`
- `rank: int`
- `drug_name: str`
- `final_score: float`
- UI facade: `rationale: str`, `safety_flag: str`, `trials_count: int`, `evidence_tier: str`
- Ledger: `impact_score: ScoreProvenance`, `safety_mult: ScoreProvenance`, `access_bonus: ScoreProvenance`
- `gates_fired: List[GateEvent]` (default empty)
- metadata: `drug_class: str`, `mechanism: str`, `targets: List[str]`
- optional: `mechanism_strip: Optional[MechanismStrip]`
- optional: `clinical_band: Optional[str]`
- optional: `ruo_reasons: List[str]`
- optional: `evidence_manifest: Optional[Dict[str, Any]]`
- optional: `feasibility_result: Optional[Dict[str, Any]]`

**Ledger components:** `api/schemas/ayesha_target.py::ScoreProvenance`, `GateEvent`, `MechanismStrip`

### D2) Bundle/Analyze contracts (used by `/bundle` and `/analyze`)

**Request body:** `api/routers/ayesha_therapy_fit.py::BundleRequest` (Pydantic)
- `ca125_history: Optional[List[Dict[str, Any]]] = None`
- `hrd_history: Optional[List[Dict[str, Any]]] = None`
- `rss_inputs: Optional[Dict[str, Any]] = None`
- `ctdna_data: Optional[Dict[str, Any]] = None`
- `variant_genes: Optional[List[Dict[str, str]]] = None` (each item `{gene, variant_type}` per `Field` description in `BundleRequest`)
- `slfn11_methylation_beta: Optional[float] = None`
- `expression_data: Optional[Dict[str, float]] = None`
- `nrf2_pathway_active: Optional[bool] = None`
- `repair_capacity_history: Optional[List[Dict[str, Any]]] = None`
- `ca125_baseline_date: Optional[str] = None`

**Response shape (bundle):** Assembled in `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` → `return { ... }` (approx. L502–L512). Top-level keys: `contract_version`, `patient_id`, `requested_levels`, `generated_at`, `levels`, `tests_needed`, `patient_context`, `synthetic_lethality`. Per-level object `_level_out` (L466–L488) includes: `is_preview`, `effective_assembly`, `inputs_used`, `efficacy` (with `drugs`, pathway scores + meta, `provenance`), `resistance_gate`, `synthetic_lethality`, `completeness`, optional `rss`, optional `io_harm_prevention`. Invalid `level` query raises `HTTPException(400)` (L284–L285); invalid `efficacy_mode` raises `HTTPException(400)` (L288–L289).

### D3) Efficacy (WIWFM S/P/E) contracts (used inside both Therapy Fit flows)

**Request:** `api/services/efficacy_orchestrator/models.py::EfficacyRequest` (dataclass)
- `mutations: List[Dict[str, Any]]` (**required**)
- `model_id: str = "evo2_7b"` (default)
- `options: Dict[str, Any] = {"adaptive": True, "ensemble": True}` (default in `__post_init__`)
- `api_base: str = "http://127.0.0.1:8000"`
- `disease: Optional[str]`
- `moa_terms: Optional[List[str]]`
- flags: `include_trials_stub`, `include_fda_badges`, `include_cohort_overlays`, `include_calibration_snapshot`
- `ablation_mode: Optional[str]`
- `treatment_history: Optional[Dict[str, Any]]`
- sporadic: `germline_status: Optional[str] = "unknown"`, `tumor_context: Optional[Dict[str, Any]]`

**Response:** `api/services/efficacy_orchestrator/models.py::EfficacyResponse` (dataclass)
- `drugs: List[Dict[str, Any]]`
- `run_signature: str`
- `scoring_strategy: Dict[str, Any]`
- `evidence_tier: str`
- `provenance: Dict[str, Any]`
- optional: `cohort_signals`, `calibration_snapshot`, `sae_features`
- `schema_version: str = "v1"`

---

## E) SPE role (what “SPE” is and how Therapy Fit depends on it)

### E1) Is SPE an engine, service layer, schema, route family, or concept?
**Proven from code:**
- **S/P/E** is a **scoring framework** implemented by `api/services/efficacy_orchestrator/*` and executed in `DrugScorer.score_drug`.
- **SPE (subgroup engine)** is an **engine module** (`api/services/spe_engine/*`) that produces `SPEResult` and is used to build `SPEContext` for the IO risk/benefit gate (`api/services/io_engine/io_risk_benefit_gate.py`).
- **“SPE Repurposing Arsenal”** is a **route label** (`api/routers/therapy_fit_router.py`) and does not, by itself, prove any shared implementation with the subgroup engine or S/P/E efficacy orchestrator.

### E2) Authoritative SPE implementations
- `api/services/spe_engine/scorer.py` — authoritative subgroup scoring (`compute_m2_risk_score`, `compute_metformin_score`, `compute_spe_composite`, `assign_tier`, `score_patient`)
- `api/services/io_engine/io_risk_benefit_gate.py` — authoritative consumer contract (`SPEContext`) and policy gate (`evaluate_io_risk_benefit`)

### E3) Which parts of Therapy Fit directly depend on SPE?
- **Bundle/Analyze** depends on SPE **only through IO harm prevention enrichment**:
  - `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` calls `spe_engine.scorer.score_patient` (lazy-loaded) to build `io_engine.io_risk_benefit_gate.SPEContext`, then calls `evaluate_io_risk_benefit(..., spe_context=spe_ctx)`.
- **Targeted Brief V1** (`api/services/therapy_fit/*`) does not reference `api/services/spe_engine/*` in the evidence reviewed here (**UNVERIFIED** without deeper read of that subtree).

---

## F) Scoring math (what is executed)

### F1) Efficacy Orchestrator per-drug “likelihood of benefit” (executed)
**Component:** `efficacy_score`  
**Formula (code):** `raw_lob = 0.3 * seq_pct + 0.4 * path_pct + 0.3 * s_evd + clinvar_prior`  
**Location:** `api/services/efficacy_orchestrator/drug_scorer.py::DrugScorer.score_drug`  
**Inputs:**
- `seq_pct`: from `SeqScore.calibrated_seq_percentile` (primary variant) (`DrugScorer.score_drug`)
- `path_pct`: derived by linear normalization of `s_path / 0.005`, where `s_path = sum(pathway_scores[pathway] * drug_weights[pathway])` and `0.005` is a hardcoded max range (`DrugScorer.score_drug`)
- `s_evd`: evidence strength when available, else 0.0 (`DrugScorer.score_drug`)
- `clinvar_prior`: from ClinVar deep analysis when available, else 0.0 (`DrugScorer.score_drug`)
**Fallback / gating behavior:**
- If `tier == "insufficient"`:
  - `lob = raw_lob * 0.5` when `confidence_config.allow_insufficient_efficacy` is True
  - else `lob = raw_lob * 0.5 if confidence_config.fusion_active else 0.0` (`DrugScorer.score_drug`)
- Evidence timeout sets tier to `"insufficient"` directly (`DrugScorer.score_drug`)

### F2) Efficacy Orchestrator sequence scoring engine selection (executed)
**Component:** `seq_scores` and engine receipts  
**Location:** `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences`  
**Key runtime rules:**
- Only allele-complete SNVs with single-base `ref/alt` in `{A,C,G,T}` are sent to engines. Others are excluded with receipts (`variants_excluded`) (`SequenceProcessor.score_sequences`)
- Fusion is attempted first, but only if it can score *all* scorable SNVs and all are GRCh38 missense (`SequenceProcessor.score_sequences`)
- Evo2 is attempted next for allele-complete SNVs (`SequenceProcessor.score_sequences`)
- **Heuristic fallback** is allowed only if request `options.allow_heuristic_sequence=True` and `options.true_scoring_required=False` and there are mutations but no genomic coordinates (`SequenceProcessor.score_sequences`, heuristic path: `engine_used="heuristic"`)

### F3) CandidateScorer (Targeted Brief V1) final score (executed)
**Formula (code):** `final_score = (impact_val * safety_val) + access_bonus`  
**Location:** `api/services/therapy_fit/scoring.py::CandidateScorer.score_candidates`  
**Subcomponents:**
- `impact_val`: via WIWFM (`EfficacyOrchestrator.predict`) or fallback to 0.5 (`CandidateScorer._get_impact`, see heuristic inventory)
- `safety_val`: default 1.0 when missing (`CandidateScorer._get_safety_mult`)
- `access_bonus`: derived from trials count and capped (`CandidateScorer._get_access_bonus`)
- feasibility is computed and can veto/quarantine depending on upstream consumer behavior (`compute_feasibility`)

### F4) IO risk/benefit gate decision (executed)
**Policy decision:** RULE_OUT / INDETERMINATE / JUSTIFIED  
**Location:** `api/services/io_engine/io_risk_benefit_gate.py::evaluate_io_risk_benefit`  
**Inputs (as fed by Therapy Fit):**
- `p_resp` derived from efficacy IO pathway score (see heuristics table)
- `regimen_key` selected by cancer_type string matching (see heuristics table)
- optional `SPEContext` produced from `spe_engine.scorer.score_patient`

---

## G) Heuristic inventory (user-facing vs internal)

Authoritative table:
- `docs/audits/therapy_fit_v2_heuristics_table.csv`

Notes (receipt-backed):
- There are runtime heuristics in **both** the “legacy” scorer (`api/services/therapy_fit/*`) and the “v2 bundle” layers (tests_needed, IO p_resp mapping, resistance passthrough behavior).
- There are additional “research-mode” conditional behaviors driven by env vars in `DrugScorer` (e.g., `RESEARCH_USE_CLINVAR_CANONICAL`, `RESEARCH_DDR_CLASS_GATING`) that directly change badges/confidence/tier.

---

## H) External dependency inventory (runtime deps + failure behavior)

### H1) Local assets / files
- `api/services/therapy_fit/candidates/ovarian.json`  
  - **Used by:** `api/services/therapy_fit/service.py::TargetedTherapyService._load_candidates`  
  - **Required?** Required for `/targeted-brief` to return any candidates.  
  - **Failure behavior:** **UNVERIFIED** (needs read of `_load_candidates` exception handling).

- `api/routers/candidates/ovarian.json`  
  - **Used by:** `api/routers/therapy_fit_router.py` (repurposing arsenal)  
  - **Required?** Required for `/repurposing-arsenal*`.  
  - **Failure behavior:** **UNVERIFIED** without reading full router code.

- `data/clinical_trials.db` (SQLite)  
  - **Used by:** `api/services/therapy_fit/scoring.py::CandidateScorer._query_trials_sql_fallback`  
  - **Optional?** Optional. It is explicitly a fallback path when trial search fails.
  - **Degraded-mode behavior:** returns 0 trials when DB missing/exception (via fallback handling).

### H2) External APIs / services (best-effort)
- Evo2 scoring service (Modal)  
  - **Config:** `api/config.py::{EVO_SERVICE_URL,EVO_URL_1B,EVO_URL_7B,EVO_URL_40B,DEFAULT_EVO_MODEL}` and `get_model_url()`  
  - **Used by:** sequence scorers inside `SequenceProcessor` (Evo2Scorer)  
  - **Optional?** Optional if heuristics allowed; otherwise can lead to empty seq_scores.  
  - **Degraded mode:** sequence scoring can fall back to heuristic (explicit opt-in) or return empty.

- Fusion / AlphaMissense service  
  - **Env:** `FUSION_AM_URL` read by `SequenceProcessor.score_sequences` and used as `fusion_active` in orchestrator provenance (`api/services/efficacy_orchestrator/orchestrator.py`)  
  - **Optional?** Optional; gated by GRCh38 missense-only requirement.

- Literature / ClinVar evidence providers  
  - **Env flag:** `DISABLE_LITERATURE` (feature flag) and `EVIDENCE_ENABLED` (orchestrator provenance flag)  
  - **Failure behavior:** evidence timeout results in `evidence_fallback=True`, tier forced to `"insufficient"` in `DrugScorer.score_drug`.

### H3) Environment variables / feature flags (non-exhaustive, receipt-backed)
From `api/config.py::get_feature_flags()`:
- `DISABLE_EVO2`, `DISABLE_LITERATURE`, `DISABLE_FUSION`
- `EVO_USE_DELTA_ONLY` (included in flags dict)
- `ENABLE_*` API exposure flags
- Evo spam-safety knobs: `EVO_SPAM_SAFE`, `EVO_MAX_MODELS`, `EVO_MAX_FLANKS`, `EVO_DISABLE_TRANSCRIPT_SWEEP`, `EVO_DISABLE_SYMMETRY`

From `api/services/efficacy_orchestrator/orchestrator.py` provenance:
- `FUSION_AM_URL`, `EVO_USE_DELTA_ONLY`, `EVIDENCE_ENABLED`, `CONFIDENCE_V2`

From `api/services/efficacy_orchestrator/drug_scorer.py` (behavioral toggles):
- `SL_PUBLICATION_MIN_PATH_PCT`, `SL_PATHWAY_GATE_MAX_CONF`, `ENABLE_PATHWAY_DEBUG`
- `RESEARCH_USE_CLINVAR_CANONICAL`, `RESEARCH_USE_COHORT_OVERLAY`, `RESEARCH_DDR_CLASS_GATING`, `RESEARCH_USE_PATHWAY_PRIOR`

---

## I) Test truth (what is actually covered)

### Tests touching Therapy Fit/SPE (observed)
- `tests/verify_therapy_fit_adjustment.py`
  - Covers `_apply_therapy_fit_adjustment` behavior for “NOT_EVALUATED passthrough” and “EVALUATED modifier applies to PARP only”
  - Also covers `build_profile_for_level` scenario SAE overrides merging
  - **Note:** This file is runnable as a script (`__main__`) and is not a strict pytest suite structure in its current form.

- `tests/test_spe_engine.py`
  - Covers SPE engine scorer math invariants (gene panel sizes, boosts, tier thresholds) and confirms IO gate accepts `SPEContext`.

- `tests/test_ayesha_scenario_previews.py`
  - Covers preview extraction `_preview_from_efficacy_result` and mechanism panel targeted escape warning logic via `api/services/ayesha_fit/precompute.py::compute_mechanism_panel`.
  - Includes a “live invariant” test gated behind `AYESHA_PREVIEW_INVARIANT_LIVE=1`.

- `tests/test_ayesha_l1_policy.py`
  - Covers a different router (`api/routers/ayesha_l1.py`) and endpoint `/api/ayesha/therapy-fit/l1` via mocked efficacy orchestrator and SL runner.
  - This is adjacent to Therapy Fit but not the `/bundle`/`/analyze` v2 pipeline.

### What critical behavior is not covered (receipt-backed)
- No tests in the evidence reviewed here validate end-to-end `/bundle` response shape (full envelope keys) against a schema.
- No tests prove that external Evo2/Fusion/Literature services are reachable; live tests are explicitly gated or mocked.
- No tests validate the correctness of disease-generalization (BrM) because candidate universes and scenarios are ovarian-first (see §J).

---

## J) Hidden assumptions / dead branches / contradictions (runtime risks)

### J1) “SPE context” extraction expects profile keys that may not exist
In `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`, SPE enrichment reads `profile.get("germline")["mutations"]` and `profile.get("expression_data")`. In the base profile shown in `api/services/ayesha_fit/constants.py` (not reprinted here), germline mutations are stored under `germline_mutations`, and expression is typically nested under `tumor_context["expression"]`. The mismatch implies `mbd4_silent` and expression-driven SPE scoring may be silently absent depending on the actual profile shape at runtime. (**Receipt:** `_compute_io_harm_prevention` implementation around the SPE enrichment block.)

### J2) Multiple implementations share one route prefix
`api/routers/ayesha_therapy_fit.py` and `api/routers/therapy_fit_router.py` both mount under `/api/ayesha/therapy-fit`. This makes “Therapy Fit” ambiguous at the API level (bundle/analyze vs targeted brief vs repurposing arsenal).

### J3) Heuristic pathways exist explicitly and can be user-facing
`SequenceProcessor.score_sequences` contains a full heuristic scoring mode (`engine_used="heuristic"`) that can produce apparently well-formed `SeqScore` objects when coordinates are missing, but only when explicitly opted-in via `options.allow_heuristic_sequence`. This is not dead code.

### J4) “Mock” and “fallback” signals are explicitly part of the legacy brief grading
`api/services/therapy_fit/service.py` includes grading logic for evidence_grade A/B/C based on “fallback_used” and adapter sources (the file contains explicit `prior_therapy_mock` and “Real vs Heuristic” comments). This is runtime logic for `/targeted-brief`.

---

## K) Final verdict (3-part conclusion)

### What is definitely real in v2
- The `/bundle` and `/analyze` endpoints exist and run a real pipeline that calls `EfficacyOrchestrator.predict` and applies post-processing layers (`api/routers/ayesha_therapy_fit.py`, `api/services/ayesha_fit/service.py`, `api/services/efficacy_orchestrator/*`).
- The per-drug efficacy scoring math is explicitly implemented and executed: `raw_lob = 0.3*seq_pct + 0.4*path_pct + 0.3*s_evd + clinvar_prior` (`api/services/efficacy_orchestrator/drug_scorer.py`).
- SPE subgroup scoring functions and their unit tests exist and run (`api/services/spe_engine/scorer.py`, `tests/test_spe_engine.py`).

### What is probably heuristic / placeholder / degraded-mode
- “tests_needed” recommendations are rule-based and include an explicit “mock check” for CA-125 kinetics (serial CA-125 always marked missing in snapshot profiles) (`api/services/ayesha_fit/builder.py::determine_required_tests`).
- IO harm prevention uses a simple mapping `p_resp = io_pathway_score` and returns `AWAITING_DATA` when missing, with a hardcoded “RNA sequencing required” message (`api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`).
- The “Targeted Brief V1” path contains explicit “mock/fallback” grading and hardcoded simulation hooks (`api/services/therapy_fit/service.py`).

### What is dangerous to carry into v3 unchanged
- The term “SPE” is overloaded (S/P/E scoring vs SPE subgroup engine vs route label), and the shared route prefix contains multiple pipelines; these ambiguities can mislead downstream consumers that assume a single unified engine.
- Profile key mismatches in IO SPE enrichment (expecting `profile.germline.mutations` and `profile.expression_data`) can silently disable SPE enrichment without an error, producing outputs that appear complete but are missing intended signals.
- Heuristic sequence scoring can generate non-empty results without true coordinate-based scoring; if downstream UI/provenance does not surface engine receipts, this can create “looks real” outputs under missing-data conditions.

