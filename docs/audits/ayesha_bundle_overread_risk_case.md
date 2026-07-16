# Canonical AK/ovarian bundle overread-risk case (L1 trace)

**Purpose:** Trace one canonical AK/ovarian (L1) run end-to-end and identify where a user (or frontend) could over-read the output.  
**Method:** Direct function harness (no FastAPI server), captured to a stable artifact JSON.

**Trace artifact:** `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json`  
**Harness test:** `tests/audit/test_ayesha_bundle_overread_trace.py::test_trace_bundle_l1_overread_case_smoke`

---

## 1) Request (as executed by harness)

The harness simulates the canonical bundle call:
- `endpoint`: `/api/ayesha/therapy-fit/bundle?level=l1`
- `body`: `{}` (empty)

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::request`

---

## 2) Built profile (L1)

Profile built by:
- `api/services/ayesha_fit/builder.py::build_profile_for_level("l1")` → returns `AYESHA_BASE_PROFILE`

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::profile_l1`

Key overread risk:
- This is the *base* profile; it does not imply genomic coordinates exist for scoring.
- Expression data may be absent or not in the shape expected by SPE enrichment (`profile["expression_data"]`).

---

## 3) Efficacy result (L1)

Efficacy computed by:
- `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` → `EfficacyOrchestrator.predict`

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::efficacy_l1`

What is genuinely computed vs defaulted (receipt-backed):
- **Computed / policy-derived:**
  - `confidence` is capped to **0.6** by sporadic gates (confidence cap L1).
    - Receipt: `drugs_with_final_score_l1[*].sporadic_gates_provenance.gates_applied` includes `CONFIDENCE_CAP_L1` and shows `original_confidence` → `capped_confidence`.
- **Heuristic/weak semantics likely present:**
  - `evidence_tier: "insufficient"` and `citations_count: 0` appear across top drugs.
  - `insufficient_signal: true` is set for the top drugs in this run.
  - These can look like a negative result, but can also occur when evidence retrieval is disabled/unavailable and/or sequence scoring is heuristic/degraded.

Concrete excerpt from the captured run (top drug row):

```json
{
  "name": "paclitaxel",
  "efficacy_score": 0.32,
  "confidence": 0.6,
  "evidence_tier": "insufficient",
  "citations_count": 0,
  "insufficient_signal": true,
  "ruo_reasons": ["unknown-label","no-citations","low-evidence"],
  "final_score": 0.32
}
```

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::drugs_with_final_score_l1[0]`

Overread risks:
- `efficacy_score` + `confidence` look comparable across cases but are not unless the engine mode and evidence toggles are disclosed.
- `evidence_tier="insufficient"` can be misread as “evidence says no,” when it may also mean “evidence did not run / did not return.”

---

## 4) Resistance gate (L1)

Resistance gate computed by:
- `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate`

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::resistance_gate_l1`

Overread risks:
- If `profile["sae_features"]` is missing, the gate returns `status="NOT_EVALUATED"` (not “low risk”).  
  Consumers must not treat NOT_EVALUATED as LOW.

---

## 5) SPE + IO harm prevention gate (L1)

In canonical bundle, IO harm prevention is computed by:
- `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention(profile, efficacy)`

In this captured harness run:
- `io_harm_prevention_l1` is `null` (not computed / returned None).

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::io_harm_prevention_l1`

Overread risks:
- A missing IO block can look like “IO not relevant,” but it may actually mean the IO engine module wasn’t available or prerequisites were missing (`io_score` absent → awaiting-data stub; `_io_risk_benefit_gate` not loaded → None).
- SPE failures can be logs-only in `_compute_io_harm_prevention` (no explicit response flag when SPE scoring fails).

---

## 6) Final adjusted ranking (policy overlay)

Final score overlay is computed by:
- `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment`

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::drugs_with_final_score_l1`

Overread risk:
- `final_score` looks like a new model score; it is a **policy overlay** (and a passthrough when resistance is not evaluated).

---

## 7) tests_needed

Computed by:
- `api/services/ayesha_fit/builder.py::determine_required_tests(build_profile_for_level("l1"))`

Receipt: `docs/audits/artifacts/ayesha_bundle_overread_trace_l1.json::tests_needed`

Overread risk:
- Serial CA-125 recommendation is explicitly “mock check for now” and is always emitted as missing once a baseline exists.

---

## 8) What the frontend must not overclaim (from this trace)

1) Do not treat `confidence` as “model certainty” without also showing caps (e.g., L1 confidence cap) and the engine/evidence mode.
2) Do not treat `evidence_tier="insufficient"` as a negative biological claim without disclosing whether evidence retrieval actually ran.
3) Do not treat absence of `io_harm_prevention` as a clinical negative; it can mean “module unavailable” or “awaiting data.”
4) Do not treat `final_score` as a new computed score — it is an overlay and may be a passthrough.

