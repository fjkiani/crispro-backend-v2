# AK Therapy Fit Frontend Audit

**Status:** FRONTEND NOT PRODUCTION-CLOSED

**Scope:** Static audit of the AK-facing frontend Therapy Fit surfaces against the backend production-closed fields in `/api/ayesha/therapy-fit/bundle`.

**Method:** Static source review from `fjkiani/crispro-front-end` references provided in the audit handoff. No frontend code changes are included in this backend audit PR.

---

## Executive Verdict

The backend now emits the honesty, degraded-state, proxy-semantics, and deprecation markers needed to make AK Therapy Fit clinically serious for RUO display. The frontend does not yet consistently render those fields.

Backend closure is real. Product readiness is still blocked by frontend presentation risk: canonical bundle data can be mixed with legacy Targeted Brief output, proxy probabilities can be shown without semantics, and deprecated surfaces can remain patient-facing without warnings.

---

## Finding 1: Canonical Endpoint Usage

**Status:** PARTIAL

**Pass:** `useAyeshaTherapyFitBundle` calls the canonical `POST /api/ayesha/therapy-fit/bundle` endpoint through `buildAyeshaTherapyFitBundleUrl`.

**Pass:** `AyeshaTherapyFit.jsx` and `AyeshaWeaponCompatibility.jsx` use the bundle hook as a primary data source.

**Fail:** `useTargetedTherapyBrief` still calls `POST /api/ayesha/therapy-fit/targeted-brief`. `AyeshaTherapyFit.jsx` uses this legacy Targeted Brief payload to populate prioritized drugs and `topDrug`.

**Production risk:** The hero drug can come from the legacy V1 engine rather than `levels.L1.efficacy.drugs` from the canonical bundle.

**Required frontend fix:** Source the hero drug and prioritized drug list from the canonical bundle. If Targeted Brief remains visible, label it as legacy / non-canonical and keep it out of the primary AK recommendation surface.

---

## Finding 2: Heuristic and Degraded State Visibility

**Status:** PARTIAL / FAIL

**Pass:** `ResistanceGateBanner` renders a `NOT EVALUATED` chip and explicit missing-input language when `data.status === "NOT_EVALUATED"`.

**Fail:** `IOHarmPreventionPanel` does not explicitly style or label `AWAITING_DATA`. It falls through to the `INDETERMINATE` fallback style.

**Fail:** The panel does not display `p_resp_source` or `p_resp_semantics`.

**Fail:** When `p_resp` is null in the `AWAITING_DATA` path, the UI can render `p(response) = NaN%`.

**Fail:** The backend `honesty` object from `run_therapy_fit_analysis` is not rendered by `AyeshaTherapyFit.jsx` or `AyeshaWeaponCompatibility.jsx`. Fields such as `sequence_engine`, `evidence_status`, and `heuristic_sequence_used` are hidden from the user.

**Required frontend fix:** Render a visible honesty/degraded-state block wherever efficacy scores are shown. Explicitly display sequence engine, evidence status, heuristic usage, IO `p_resp_source`, and IO `p_resp_semantics`. Add a first-class `AWAITING_DATA` style and suppress `NaN%` displays.

---

## Finding 3: Legacy Surface Labeling

**Status:** FAIL

**Fail:** Targeted Brief is used inside `AyeshaTherapyFit.jsx` without a deprecation or non-canonical label.

**Fail:** `RepurposingArsenalPage` is routed under `/ayesha/journey/repurposing-arsenal`, making it patient-facing. Its header does not display a deprecation / legacy label.

**Fail:** The backend `get_repurposing_arsenal()` response now includes `meta.deprecated=true` and `meta.use_instead`, but `useRepurposingArsenal` does not surface those markers.

**Required frontend fix:** Read and render backend `meta.deprecated`, `meta.surface_kind`, and `meta.use_instead`. Display a prominent legacy banner on repurposing arsenal and targeted brief surfaces, or remove those surfaces from patient-facing navigation.

---

## Finding 4: Scores Presented as Fully Evaluated

**Status:** PARTIAL / FAIL

**Pass:** `resistance_gate` is passed to `ResistanceGateBanner`, and `NOT_EVALUATED` is handled.

**Fail:** `AyeshaWeaponCompatibility.jsx` displays `final_score ?? efficacy_score ?? 0` as a bare score without the backend honesty labels.

**Fail:** IO `p_resp` is shown as a response probability without labeling `p_resp_semantics="proxy_probability"`.

**Fail:** SPE `spe_gate_status` is not surfaced.

**Required frontend fix:** Any displayed score must sit next to its truth label: canonical source, sequence engine, heuristic flag, evidence status, SPE gate status, IO proxy semantics, and resistance evaluation status.

---

## Frontend SOB Assignment

**Mission:** Close AK Therapy Fit frontend production-readiness gaps.

**Required changes:**
1. Make canonical `/api/ayesha/therapy-fit/bundle` the sole source for hero drug and primary drug ranking.
2. Render `levels.L1.efficacy.honesty` beside every score.
3. Render IO `p_resp_source` and `p_resp_semantics`; handle `AWAITING_DATA` explicitly and never show `NaN%`.
4. Render `spe_gate_status` wherever SPE/IO confidence is discussed.
5. Surface `meta.deprecated`, `meta.surface_kind`, and `meta.use_instead` for repurposing arsenal.
6. Add a visible legacy / non-canonical label to Targeted Brief if it remains accessible.

**Acceptance tests / checks:**
1. AK Therapy Fit hero drug comes from `levels.L1.efficacy.drugs`, not Targeted Brief.
2. A low-signal L1 payload visibly displays `heuristic_sequence_used` and `evidence_status`.
3. An `AWAITING_DATA` IO payload displays `AWAITING DATA`, no `NaN%`, and includes proxy semantics.
4. Repurposing Arsenal shows a deprecation banner using backend metadata.
5. Targeted Brief is either removed from the primary page or labeled legacy / non-canonical.

---

## Product Readiness Verdict

Backend AK Therapy Fit is production-closed for the five P0 SLOP issues, but the AK frontend is **not production-closed** until the UI renders the backend honesty and deprecation fields. Without those fixes, users can still overread heuristic, proxy, or legacy outputs as fully evaluated canonical recommendations.

---

## Open issue register (frontend)

| ID | File | Description | Severity |
|---|---|---|---|
| FE-AK-001 | `src/pages/ayesha/AyeshaTherapyFit.jsx` | Hero drug sourced from legacy `targeted-brief` engine via `useTargetedTherapyBrief`, not from `levels.L1.efficacy.drugs` in bundle | P0 — canonical surface contamination |
| FE-AK-002 | `src/components/ayesha/IOHarmPreventionPanel.jsx` | `AWAITING_DATA` silently renders as `INDETERMINATE`; `p_resp=null` shows `NaN%`; `p_resp_source`/`p_resp_semantics` not displayed | P0 — deceptive IO display |
| FE-AK-003 | `src/pages/ayesha/AyeshaWeaponCompatibility.jsx`, `AyeshaTherapyFit.jsx` | `levels.L1.efficacy.honesty` not read; heuristic scores shown as bare numbers with no `sequence_engine` or `evidence_status` label | P0 — heuristic scoring not disclosed |
| FE-AK-004 | `src/components/ayesha/IOHarmPreventionPanel.jsx` | `decision_result.spe_gate_status` not read; SPE locked state invisible to user | P1 — silent SPE degradation |
| FE-AK-005 | `src/hooks/ayesha/useRepurposingArsenal.js`, `src/pages/ayesha/phases/RepurposingArsenalPage.jsx` | Backend `meta.deprecated=true` not surfaced; no legacy label on patient-facing `/ayesha/journey/repurposing-arsenal` route | P0 — legacy surface unlabeled |

## Backend fields available but not yet consumed by frontend

| Backend field | Location in response | Frontend status |
|---|---|---|
| `levels.L1.efficacy.honesty.sequence_engine` | bundle | NOT READ |
| `levels.L1.efficacy.honesty.heuristic_sequence_used` | bundle | NOT READ |
| `levels.L1.efficacy.honesty.evidence_status` | bundle | NOT READ |
| `io_harm_prevention.decision_result.p_resp_source` | bundle | NOT READ |
| `io_harm_prevention.decision_result.p_resp_semantics` | bundle | NOT READ |
| `io_harm_prevention.decision_result.spe_gate_status` | bundle | NOT READ |
| `meta.deprecated` | repurposing-arsenal response | NOT READ |
| `meta.use_instead` | repurposing-arsenal response | NOT READ |
