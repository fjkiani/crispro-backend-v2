# Targeted Brief (V1) exposure risk (legacy surface under `/api/ayesha/therapy-fit/*`)

**Surface:** `POST /api/ayesha/therapy-fit/targeted-brief`  
**Implementation entry:** `api/routers/ayesha_therapy_fit.py::generate_targeted_brief`  
**Downstream stack:** `api/services/therapy_fit/*` (V1 candidate scorer + feasibility gate + “Mars fix” overrides)

This document explains why this surface is **non-canonical** and should be quarantined/demoted relative to bundle/analyze.

---

## 1) Why it is confusing beside canonical bundle/analyze

This endpoint shares a prefix with canonical v2 (`/bundle` + `/analyze`) but:
- it uses a different scoring model (`CandidateScorer` / `TargetedTherapyService`)
- it loads a fixed ovarian candidate universe (`candidates/ovarian.json`)
- it applies feasibility gating that can hard reject options (IC50 vs free Cmax) in a way that looks “clinical”

Receipt anchors:
- Router: `api/routers/ayesha_therapy_fit.py::generate_targeted_brief`
- Service: `api/services/therapy_fit/service.py::TargetedTherapyService.generate_brief`
- Candidate set: `api/services/therapy_fit/service.py` loads `candidates/ovarian.json`
- Feasibility gate: `api/services/therapy_fit/feasibility_gate.py::compute_feasibility`

---

## 2) Exposure-risk assessment (what can be overread)

### Risk A: “clinical-looking” hard gate without canonical provenance
- Feasibility gate produces structured reasons and can create a strong “do not use” impression.
- But the gate depends on coarse pharmacology assumptions (free Cmax heuristics, IC50 mapping).

Receipt: `api/services/therapy_fit/feasibility_gate.py`

### Risk B: Mars Fix / overrides can silently distort ranks
- V1 layer includes “Mars Fix” overrides that boost/cap certain options.
- This is fine for a sandbox, but high-risk as a sibling to canonical outputs without explicit labeling.

Receipt: `api/services/therapy_fit/service.py` (“Mars Fix” block).

### Risk C: Ovarian-only candidate universe
- The endpoint appears generic because request is `CandidateQuery`, but candidate list is ovarian-only.
- If user changes disease context, results are still constrained to ovarian.json unless explicitly changed.

Receipt: `api/services/therapy_fit/service.py`

### Risk D: Different meaning of “S/P/E”
- This surface’s “S/P/E” (if present) is not the same as the canonical efficacy orchestrator S/P/E with insights + evidence.
- It can lead to users thinking they are seeing the same science with different rendering.

---

## 3) Recommendation (audit-only; no code changes)

1) Treat `targeted-brief` as **legacy/non-canonical** in docs and UI.  
2) If it must remain live, ensure response includes an explicit marker:
   - `surface_kind: "legacy_targeted_brief_v1"`
   - `canonical_use_instead: "/api/ayesha/therapy-fit/bundle"`
3) Do not let frontend default to this endpoint for “Ayesha therapy fit” flows.

