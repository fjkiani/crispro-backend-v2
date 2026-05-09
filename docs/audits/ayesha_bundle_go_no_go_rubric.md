# Ayesha bundle go/no-go rubric (production seriousness; no redesign)

**Canonical surface:** `POST /api/ayesha/therapy-fit/bundle` and `POST /api/ayesha/therapy-fit/analyze` in `api/routers/ayesha_therapy_fit.py`.  
**Purpose:** Define minimum criteria for calling the current bundle/analyze path:
- **demo-safe**
- **internal RUO-safe**
- **clinically serious**
- **externally presentable**

This rubric does not propose architecture changes; it evaluates the current behavior and required disclosures based on receipts.

---

## 1) Provenance transparency

- **Current state:** `EfficacyOrchestrator` provenance is passed through as `levels.*.efficacy.provenance` (bundle) and `provenance` (analyze). Variant resolution receipts may be attached under `provenance.variant_resolution` when successful.  
  - Receipt: `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (passes efficacy provenance) + `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` (attaches variant_resolution receipts).

**Verdict:** **PASS_WITH_WARNINGS**  
- Warning: not all degraded states are elevated to a clear top-level status; some are logs-only (notably SPE scoring failure).

---

## 2) Silent degradation

- **Current state:** Multiple subsystems catch exceptions and only log warnings while returning structurally complete responses (e.g., IO SPE scoring failure; variant resolution).  
  - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` (`except Exception as spe_e: logger.warning(...)`)  
  - Receipt: `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` (variant resolution “non-fatal”)

**Verdict:** **FAIL** for “clinically serious” and “externally presentable”  
**PASS_WITH_WARNINGS** for “demo-safe” / “internal RUO-safe” if UI clearly labels “awaiting data / not evaluated”.

---

## 3) Score semantics (computed vs heuristic vs overlay)

- **Current state:** L1 enables heuristic sequence scoring by default (`allow_heuristic_sequence=True`) which can fabricate SeqScores without genomic coordinates. Therapy-fit adjustment overlays `final_score` but does not mutate base scores.  
  - Receipt: `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` (base options)  
  - Receipt: `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences` (engine receipts + heuristic branch)  
  - Receipt: `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment` (overlay + resort)

**Verdict:** **PASS_WITH_WARNINGS**  
- Warning: Heuristic and policy-overlay states are not consistently labeled as such at the top-level response.

---

## 4) SPE correctness (wiring + prerequisites)

- **Current state:** SPE enrichment exists inside IO harm prevention; it expects `profile["germline"]["mutations"]` and `profile["expression_data"]`. Builder uses `germline_mutations` top-level and tumor_context `expression`, so this can silently degrade to `expr=None`.  
  - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` (SPE block)  
  - Receipt: `api/services/ayesha_fit/builder.py::calculate_completeness_level` (expression presence tracked as `tumor_context["expression"]`) and `build_mutations_for_api` uses `profile["germline_mutations"]`.

**Verdict:** **FAIL** for “clinically serious” until shape-consistency is enforced and SPE failures are explicit in response.

---

## 5) Evidence retrieval integrity

- **Current state:** Bundle supports `efficacy_mode=fast|comprehensive` and in comprehensive sets `include_evidence=True`, `fast=False`. Evidence failure can collapse to “insufficient” tier.  
  - Receipt: `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (efficacy_mode override)

**Verdict:** **PASS_WITH_WARNINGS**  
- Warning: “insufficient evidence” vs “evidence unavailable/disabled” must be explicitly distinguishable for clinical seriousness.

---

## 6) Route clarity (canonical vs legacy)

- **Current state:** `/api/ayesha/therapy-fit` prefix hosts multiple distinct semantics: canonical bundle/analyze, targeted-brief (V1), drug query, and repurposing-arsenal.  
  - Receipt: `api/routers/ayesha_therapy_fit.py` (bundle/analyze + targeted-brief) and `api/routers/therapy_fit_router.py` (repurposing-arsenal under same prefix).

**Verdict:** **FAIL** for “externally presentable” unless legacy surfaces are clearly labeled/quarantined.

---

## 7) Test coverage

- **Current state:** There are audit tests for passthrough/overlay behavior and some SPE gate status (`tests/audit/test_therapy_fit_v2_high_risk_behaviors.py`). Full end-to-end bundle degraded states are not yet comprehensively asserted.  
  - Receipt: `tests/audit/test_therapy_fit_v2_high_risk_behaviors.py`

**Verdict:** **PASS_WITH_WARNINGS**

---

## 8) Disease contamination

- **Current state:** Default IO regimen key assumes HGSOC; repurposing and targeted brief use ovarian candidate JSON. Some disease-specific tags/heuristics exist.  
  - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` (default regimen_key)  
  - Receipt: `api/routers/therapy_fit_router.py` and `api/services/therapy_fit/service.py` (ovarian.json)

**Verdict:** **PASS_WITH_WARNINGS** for “AK ovarian demo”; **FAIL** for any claim of disease-generic behavior.

---

## Summary decision table

| readiness tier | overall | rationale |
|---|---|---|
| demo-safe | **PASS_WITH_WARNINGS** | works as RUO if UI surfaces “awaiting data / not evaluated” and distinguishes canonical vs legacy routes |
| internal RUO-safe | **PASS_WITH_WARNINGS** | acceptable if consumers read provenance and degraded flags; SPE/IO silent degradation must be monitored |
| clinically serious | **FAIL** | silent degradation + shape mismatch risks (SPE) + heuristic scoring default without explicit surface label |
| externally presentable | **FAIL** | route-family ambiguity + heuristic-heavy legacy endpoints share prefix and can be confused for canonical |

