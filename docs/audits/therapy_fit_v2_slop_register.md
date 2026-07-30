# Therapy Fit v2 slop register (stub/default/fallback audit)

**Scope:** Identify places where Therapy Fit outputs can be (a) stubbed, (b) defaulted, (c) hardcoded, (d) silently degraded, or (e) misleadingly “smart-looking.”  
**Classification:** harmless / technical debt / user-facing deception risk / scientific deception risk.

---

## Highest-risk slop points (ranked)

### 1) Heuristic sequence scoring can fabricate “engine-like” SeqScores without genomic coordinates
- **Location:** `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences` (heuristic fallback branch; `engine_used="heuristic"`).
- **Trigger:** `options.allow_heuristic_sequence=True`, `options.true_scoring_required=False`, mutations present but no coords.
- **Effect:** Produces non-empty `SeqScore` objects with a `scoring_mode="heuristic_hgvs_no_coords"` style path, enabling downstream drug scoring to proceed.
- **Risk:** **user-facing deception risk** (outputs look structurally similar to “true” scoring unless receipts are surfaced).

### 2) SPE enrichment in IO gate reads profile keys that may not exist (silent degradation)
- **Location:** `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` (SPE enrichment block).
- **Trigger:** Profile missing `profile["germline"]["mutations"]` and/or `profile["expression_data"]` (shape mismatch).
- **Effect:** `mbd4_silent` may be false; SPE scorer runs with `expr=None` or fails; IO gate proceeds anyway.
- **Risk:** **scientific deception risk** (claims of subgroup enrichment may silently not apply).

### 3) IO response probability \(p\_resp\) is directly mapped from IO pathway score
- **Location:** `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`.
- **Trigger:** `efficacy["pathway_scores"]["io"]` exists.
- **Effect:** Sets `p_resp = float(io_score)` “simple mapping for now,” then runs `evaluate_io_risk_benefit`.
- **Risk:** **scientific deception risk** (policy layer consumes a value treated as probability, but produced by a heuristic mapping).

### 4) CCNE1 amplification is hardcoded `False` in SPE enrichment
- **Location:** `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`.
- **Trigger:** always.
- **Effect:** SPE composite/tier does not incorporate CCNE1 even if present elsewhere.
- **Risk:** **technical debt** (missing input dimension) → can become user-facing if UI implies otherwise.

### 5) “Resistance modifier” overlay is a no-op unless resistance gate status is `EVALUATED`
- **Location:** `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment`.
- **Trigger:** `resistance_gate` absent or status != `EVALUATED`.
- **Effect:** `final_score == efficacy_score` for all drugs.
- **Risk:** **harmless** if disclosed; **user-facing deception risk** if UI implies resistance-aware ranking when it isn’t evaluated.

### 6) Targeted Brief V1 uses explicit “mock/fallback” grading logic in runtime code
- **Location:** `api/services/therapy_fit/service.py::TargetedTherapyService.generate_brief` (contains `prior_therapy_mock` and evidence-grade logic).
- **Trigger:** Always in `/targeted-brief` flow.
- **Effect:** Evidence grade A/B/C depends on whether fallback paths ran; includes comments indicating “Real vs Heuristic.”
- **Risk:** **user-facing deception risk** if consumers treat `/targeted-brief` as equivalent to `/bundle`.

### 7) CandidateScorer impact fallback defaults to 0.5 when WIWFM fails
- **Location:** `api/services/therapy_fit/scoring.py::CandidateScorer._get_impact` (fallback return with `ScoreProvenance(source="WIWFM_Fallback")`).
- **Trigger:** WIWFM doesn’t know drug / exception / missing.
- **Effect:** Forces neutral impact score, still allowing candidate to rank via access bonus.
- **Risk:** **user-facing deception risk** (ranking may be driven by access bonus and other heuristics).

### 8) CandidateScorer “trials count” can fall back to local SQLite or 0 (silent)
- **Location:** `api/services/therapy_fit/scoring.py::{_get_trials,_query_trials_sql_fallback}`.
- **Trigger:** trials service returns 0, or exception.
- **Effect:** Uses SQL fallback if available; else 0 trials; affects access_bonus and displayed `trials_count`.
- **Risk:** **user-facing deception risk** (trial availability appears precise; can be 0 due to failure).

### 9) Access bonus is a fixed linear rule with a hard cap
- **Location:** `api/services/therapy_fit/scoring.py::CandidateScorer._get_access_bonus`.
- **Trigger:** trials_count present.
- **Effect:** `access_bonus = min(0.2, 0.05 * trials_count)` (hardcoded).
- **Risk:** **technical debt** (hand-tuned heuristic) that can dominate rankings if impact defaults.

### 10) Therapy Fit v2 shares one URL prefix across multiple implementations
- **Location:** `api/main.py` includes both `api/routers/ayesha_therapy_fit.py` and `api/routers/therapy_fit_router.py` under `/api/ayesha/therapy-fit`.
- **Trigger:** Always.
- **Effect:** “Therapy Fit” API surface is a mixture of bundle/analyze, targeted brief, and repurposing arsenal.
- **Risk:** **user-facing deception risk** (consumers may assume all endpoints share one scoring truth).

### 11) Evidence fallback forces evidence tier to “insufficient” on timeouts (without a distinct status)
- **Location:** `api/services/efficacy_orchestrator/drug_scorer.py::DrugScorer.score_drug`.
- **Trigger:** `evidence_result` is exception or None.
- **Effect:** Sets tier = `"insufficient"` and may zero or halve `efficacy_score` depending on config.
- **Risk:** **harmless** if surfaced; **user-facing deception risk** if UI doesn’t distinguish “no evidence retrieved” vs “evidence says insufficient.”

### 12) Treatment-line integration depends on `.cursor/` filesystem injection
- **Location:** `api/services/efficacy_orchestrator/orchestrator.py` (adds `../../../../.cursor/ayesha/treatment_lines` to `sys.path` if it exists).
- **Trigger:** Running in environments where that path exists.
- **Effect:** `TREATMENT_LINE_AVAILABLE=True` only when non-repo path import succeeds.
- **Risk:** **technical debt** / **deception risk** if behavior changes across deploys.

### 13) Engine selection behavior: Fusion short-circuits only if it can score all SNVs
- **Location:** `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences`.
- **Trigger:** mixture of missense and non-missense SNVs.
- **Effect:** Fusion may be skipped even when one mutation is Fusion-eligible; engine_used becomes Evo2 or heuristic/none.
- **Risk:** **harmless** (protects coverage), but impacts provenance and model expectations.

### 14) “tests_needed” serial CA-125 recommendation is hard-coded missing
- **Location:** `api/services/ayesha_fit/builder.py::determine_required_tests` (comment “mock check… snapshot only”).
- **Trigger:** baseline CA-125 present.
- **Effect:** Always appends “Serial CA-125 (>=2 timepoints)” with `status="missing"`.
- **Risk:** **harmless** (explicitly labeled), but can be misleading if UI treats status as verified.

### 15) Repurposing Arsenal uses ovarian-only candidate JSON
- **Location:** `api/routers/therapy_fit_router.py` reads `api/routers/candidates/ovarian.json`.
- **Trigger:** Always.
- **Effect:** Candidate universe is ovarian-specific for those endpoints.
- **Risk:** **user-facing deception risk** if routed for non-ovarian indications.

---

## Additional slop signals (unranked, receipt-backed)

- Multiple “research-mode” env toggles in `api/services/efficacy_orchestrator/drug_scorer.py` can change badges/tier/confidence (e.g., `RESEARCH_USE_CLINVAR_CANONICAL`, `RESEARCH_USE_COHORT_OVERLAY`, `RESEARCH_DDR_CLASS_GATING`).
- `api/services/therapy_fit/service.py` includes explicit simulation scaffolding (`prior_therapy_mock`) and evidence-grade logic that references “fallback” adapters.

