# Repurposing Arsenal route risk (`api/routers/therapy_fit_router.py`)

**Surface:** `GET /api/ayesha/therapy-fit/repurposing-arsenal`  
**Implementation entry:** `api/routers/therapy_fit_router.py::get_repurposing_arsenal`

This is a **legacy/confusion surface** because it:
- shares the `/api/ayesha/therapy-fit/*` prefix with canonical bundle/analyze
- returns ovarian candidate data that looks like “treatments”
- runs feasibility gating (and emits feasibility-like fields) without being the canonical efficacy+resistance+IO+SPE path

---

## 1) What it does (receipt-backed)

- Loads a static arsenal from `candidates/ovarian.json`
  - Receipt: `api/routers/therapy_fit_router.py::_load_arsenal`
- Applies `compute_feasibility(...)` gate
  - Receipt: `api/services/therapy_fit/feasibility_gate.py::compute_feasibility`
- Returns a list of candidates with scores/flags that can be misread as canonical recommendations

---

## 2) Why it is high-risk to keep under the canonical prefix

### Risk A: Prefix ambiguity (“therapy-fit” means two different engines)
Canonical v2:
- `POST /bundle` and `POST /analyze` in `api/routers/ayesha_therapy_fit.py`

Legacy arsenal:
- `GET /repurposing-arsenal` in `api/routers/therapy_fit_router.py`

Users (and frontend routes) can easily call the wrong one and get plausible looking JSON.

### Risk B: Ovarian-only universe masquerading as general API
Even if caller passes a different disease context elsewhere in the UI, this endpoint still only serves the ovarian.json set unless explicitly replaced.

### Risk C: “Hard gate” semantics can be overread as clinical contraindication
Feasibility gate outputs can feel definitive. In reality, it’s a deterministic heuristic gate used for candidate triage.

---

## 3) Recommendation (audit-only; no code changes)

1) Quarantine this endpoint (docs + UI) as:
   - `surface_kind: "legacy_repurposing_arsenal_v1"`
   - `canonical_use_instead: "/api/ayesha/therapy-fit/bundle"`
2) Consider moving it to a different prefix (`/api/arsenal/*`) to prevent accidental mixing with canonical v2 outputs.

