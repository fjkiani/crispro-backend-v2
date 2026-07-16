# SPE runtime truth (repo receipts only)

**Scope:** What “SPE” means in the current backend at runtime and how it is used.  
**Rule:** If the acronym expansion cannot be proven from code, it is **UNVERIFIED**.

---

## 1) What does SPE stand for in this repo?

**Proven facts:**
- The repo implements an **S/P/E** scoring framework (Sequence/Pathway/Evidence) inside `api/services/efficacy_orchestrator/*`. This is referred to in docs and config as “S/P/E” and is executed in `api/services/efficacy_orchestrator/drug_scorer.py::DrugScorer.score_drug` (see formula in §5).
- Separately, there is an `api/services/spe_engine/` package that implements a **deterministic subgroup scoring pipeline** with tiers like `TIER_1_TRIPLE`, `TIER_2_DUAL`, `TIER_3_NONE`, and `UNSCORED`. This engine is invoked by Therapy Fit to enrich the IO risk/benefit gate (`api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`).
- `api/routers/therapy_fit_router.py` uses the label “SPE Repurposing Arsenal” (string label / tagging) but does not prove any one-to-one mapping between “SPE” and either S/P/E or `spe_engine`.

**Acronym expansion:** A single definitive phrase expansion for “SPE” is **UNVERIFIED** (code uses “SPE” in multiple contexts without a unified expansion string).

---

## 2) Is SPE a distinct engine/module, or a label attached to Therapy Fit?

**Distinct engine/module exists:**
- `api/services/spe_engine/scorer.py` defines the core “SPE engine” behavior:
  - `compute_m2_risk_score(expr)`
  - `compute_metformin_score(expr)`
  - `compute_spe_composite(m2_risk, metformin, ccne1_amp, mbd4_silent)`
  - `assign_tier(spe_composite)`
  - `score_patient(expr, ccne1_amp, mbd4_silent)`

**Label also exists:**
- `api/routers/therapy_fit_router.py` uses the tag `"SPE Repurposing Arsenal"` (route family branding).

---

## 3) Which functions/classes implement SPE behavior?

### Authoritative scoring implementation
- **`api/services/spe_engine/scorer.py`**
  - Implements SPE score components and tiering.

### Authoritative consumer schema (policy layer)
- **`api/services/io_engine/io_risk_benefit_gate.py`**
  - `@dataclass SPEContext` (fields: `spe_tier`, `spe_composite`, `m2_risk_score`, `metformin_score`, `mbd4_silent`, `ccne1_amp`, `gate_status`)
  - `evaluate_io_risk_benefit(p_resp, regimen_key, spe_context)` consumes `SPEContext` and may emit `tme_explanation` and `combination_hypothesis`.

### Runtime integration point (Therapy Fit)
- **`api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention(profile, efficacy)`**
  - Calls `spe_engine.scorer.score_patient(...)` and wraps into `io_engine.io_risk_benefit_gate.SPEContext`.

---

## 4) What payload enters SPE?

At runtime, Therapy Fit constructs SPE inputs in `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`:
- `expr_data = profile.get("expression_data")`  
  - If present and `dict`, passed to `score_patient(expr=expr_data, ...)`
  - Else `score_patient(expr=None, ...)`
- `mbd4_silent` is derived from `profile.get("germline")["mutations"]` (pathogenic MBD4 check)
- `ccne1_amp` is hardcoded `False` in this integration path

**Note:** This integration expects `profile["expression_data"]` and `profile["germline"]["mutations"]`. If profiles store these fields under different keys (e.g. `tumor_context["expression"]`, `germline_mutations`), SPE enrichment can silently degrade. The mismatch is evidenced by the implementation of `_compute_io_harm_prevention` vs. the known base profile patterns in `api/services/ayesha_fit/*` (see “False assumptions to kill”).

---

## 5) What payload exits SPE?

`api/services/spe_engine/scorer.py::score_patient` returns `SPEResult` (dataclass defined at `api/services/spe_engine/scorer.py::SPEResult`, L47–L64). Therapy Fit uses:
- `tier`
- `spe_composite`
- `m2_risk_score`
- `metformin_score`
- `mbd4_silent`
- `ccne1_amp`
- `gate_status`

These fields are mapped into `api/services/io_engine/io_risk_benefit_gate.py::SPEContext` and passed to `evaluate_io_risk_benefit(...)`.

---

## 6) What score components come from SPE vs non-SPE layers?

**From SPE engine (`api/services/spe_engine/*`):**
- `m2_risk_score`
- `metformin_score`
- `spe_composite`
- `tier` (e.g., `TIER_1_TRIPLE`)
- gate status (`SCORED`, `PARTIAL`, `LOCKED_NO_EXPRESSION`, etc.)

**Not from SPE engine (other layers):**
- Drug ranking scores (`efficacy_score`, `confidence`, `evidence_tier`) — from `api/services/efficacy_orchestrator/*`
- IO decision `p_resp` — derived from efficacy pathway score mapping in `_compute_io_harm_prevention` (not from SPE)
- Resistance modifier — from `_compute_resistance_gate` / `_apply_therapy_fit_adjustment`

---

## 7) Does Therapy Fit call SPE, or is Therapy Fit itself part of SPE?

**Therapy Fit calls SPE (as an enrichment step):**
- `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` calls `spe_engine.scorer.score_patient` and constructs `SPEContext`.

Therapy Fit is not “part of SPE” in code structure; SPE is imported and used as an optional enrichment.

---

## 8) Which tests prove SPE is live?

**Unit-level proofs:**
- `tests/test_spe_engine.py`
  - Directly imports and tests `api/services/spe_engine/scorer.py::*` functions.
  - Tests `io_engine.io_risk_benefit_gate.evaluate_io_risk_benefit(..., spe_context=spe_ctx)` accepts SPEContext and returns enrichment fields.

**Integration-level proof:**
- There is no end-to-end test in the evidence reviewed here that hits `/api/ayesha/therapy-fit/bundle` and asserts SPE enrichment is present in the returned IO harm prevention panel. That integration is therefore **UNVERIFIED** as an HTTP contract.

---

## 9) Which parts are mocked/stubbed/degraded?

**Degraded by design:**
- SPE scoring can run with `expr=None` and returns `gate_status == "LOCKED_NO_EXPRESSION"` in tests (`tests/test_spe_engine.py::test_score_patient_no_expression`).
- `ccne1_amp` is hardcoded `False` in the Therapy Fit integration path, with a comment “Not available without CNA data” (`api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`).

---

## 10) Which comments/docs misdescribe SPE?

The most important runtime risk is not a single misdescriptive comment, but an *overloaded term*:
- “S/P/E” (Sequence/Pathway/Evidence) is the efficacy framework.
- `spe_engine` is a subgroup engine used for IO gate enrichment.
- `therapy_fit_router.py` uses “SPE” as a label for repurposing arsenal.

Any comment or plan that treats “SPE” as a single, unified engine across all three contexts is **not supported by code**.

---

## False assumptions to kill

1) **Assumption:** “SPE” always means “S/P/E” (Sequence/Pathway/Evidence).  
   **Why false:** S/P/E is implemented in `api/services/efficacy_orchestrator/*`, while `api/services/spe_engine/*` is a separate subgroup scorer and is used for IO gate enrichment.

2) **Assumption:** Therapy Fit output is produced by one unified engine.  
   **Why false:** `/api/ayesha/therapy-fit` includes multiple distinct flows: bundle/analyze (v2), targeted-brief (legacy), and repurposing-arsenal (asset endpoint), implemented in different modules.

3) **Assumption:** SPE enrichment will always detect MBD4 status and expression status from the profile.  
   **Why false:** `_compute_io_harm_prevention` expects `profile["germline"]["mutations"]` and `profile["expression_data"]`; if the real profile shape differs, SPE context can silently degrade.

4) **Assumption:** ccne1_amp is computed today.  
   **Why false:** Therapy Fit hardcodes `ccne1_amp = False` in SPE enrichment.

5) **Assumption:** Tests prove SPE appears in the HTTP Therapy Fit responses.  
   **Why false:** tests validate SPE scorer math and the IO gate consumer, but do not prove the HTTP bundle/analyze response contains SPE-enriched IO output.

