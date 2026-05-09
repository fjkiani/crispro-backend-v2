# Ayesha bundle/analyze contract honesty audit (canonical surface only)

**Canonical surface under audit:** `api/routers/ayesha_therapy_fit.py::{ayesha_analysis_bundle, ayesha_therapy_fit_analyze}`  
**Rule:** Every statement below is grounded in code receipts (file path + symbol). If a behavior depends on upstream services, it is marked **conditional** or **UNVERIFIED**.

---

## 1) What endpoints exist and what they return (shape)

### `POST /api/ayesha/therapy-fit/bundle`
- **Definition:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle`
- **Top-level return keys** (always set in return literal):
  - `contract_version` (string literal `"v2.0"`)
  - `patient_id` (string literal `"AK"`)
  - `requested_levels` (derived from query `level`)
  - `generated_at` (timestamp)
  - `levels` (dict of per-level payloads; may be partially populated)
  - `tests_needed` (always computed as `determine_required_tests(build_profile_for_level("l1"))`)
  - `patient_context` (derived from `levels["L1"].inputs_used.tumor_context`; partially backfilled)
  - `synthetic_lethality` (aliases `levels["L1"].synthetic_lethality`)
- **Receipt:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (top-level return literal).

### `POST /api/ayesha/therapy-fit/analyze`
- **Definition:** `api/routers/ayesha_therapy_fit.py::ayesha_therapy_fit_analyze`
- **Top-level return keys**:
  - Returns a dict keyed by requested levels (e.g., `{"L1": {...}, "L2": {...}}`), not an envelope.
  - Each level object includes: `analysis_date`, `analysisdate` (alias), `drugs`, pathway scores + meta, `inputs_used`, `provenance`, `completeness`, and optional `contract_warning`.
- **Receipt:** `api/routers/ayesha_therapy_fit.py::ayesha_therapy_fit_analyze`

---

## 2) Field guarantees vs conditionality (bundle)

### Bundle top-level fields

| field | guaranteed? | set by | notes |
|---|---:|---|---|
| `contract_version` | yes | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` | literal `"v2.0"` |
| `patient_id` | yes | same | literal `"AK"` (not derived from request) |
| `requested_levels` | yes | same | derived from query param `level` and validated (`l1/l2/l3/all`) |
| `generated_at` | yes | same | `datetime.now().isoformat()` |
| `levels` | yes | same | may be empty `{}` if all levels fail (loop continues on exception) |
| `tests_needed` | yes | same | computed from **fresh L1 profile**, not from L1 actually used in run |
| `patient_context` | yes | same | derived from `levels["L1"].inputs_used.tumor_context` when present; may be `{}` |
| `synthetic_lethality` | yes | same | aliases `levels["L1"].synthetic_lethality` and can itself be `{error,...}` |

### Bundle `levels.{L1/L2/L3}` object

Each `levels[LEVEL]` entry is created as `_level_out` inside `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` and includes:

| field | guaranteed (per returned level)? | set by | notes |
|---|---:|---|---|
| `is_preview` | yes | `ayesha_analysis_bundle` | `True` for non-L1 |
| `effective_assembly` | yes | `ayesha_analysis_bundle` | derived via `_infer_effective_assembly(profile, mutations_used, tumor_context_used)` |
| `inputs_used` | yes | `ayesha_analysis_bundle` | `{mutations, tumor_context}` from efficacy output |
| `efficacy` | yes | `ayesha_analysis_bundle` | always includes `drugs`, pathway scores + meta, `provenance` (may be empty) |
| `resistance_gate` | yes | `ayesha_analysis_bundle` | always present; can be `NOT_EVALUATED` / `ERROR` |
| `synthetic_lethality` | yes | `ayesha_analysis_bundle` | present if `include_synthetic_lethality=true`; otherwise `None` |
| `completeness` | yes | `ayesha_analysis_bundle` | from efficacy output; may be missing if efficacy errored |
| `rss` | conditional | `ayesha_analysis_bundle` | only attached for L1; values may be null/default if compute failed |
| `io_harm_prevention` | conditional | `ayesha_analysis_bundle` | attached only for L1 *and only when `_compute_io_harm_prevention` returns non-None or raises (then absent)* |

---

## 3) Field guarantees vs conditionality (analyze)

### Analyze top-level

| field | guaranteed? | set by | notes |
|---|---:|---|---|
| `L1`/`L2`/`L3` keys | conditional | `api/routers/ayesha_therapy_fit.py::ayesha_therapy_fit_analyze` | only for levels in `bundle.requested_levels` |

### Analyze per-level object

| field | guaranteed (per returned level)? | set by | notes |
|---|---:|---|---|
| `analysis_date` | yes | `ayesha_therapy_fit_analyze` | timestamp |
| `analysisdate` | yes | `ayesha_therapy_fit_analyze` | legacy alias |
| `drugs` | yes | `ayesha_therapy_fit_analyze` | list (may be empty); optional `contract_warning` if `<3` |
| `pathway_scores` + `pathway_scores_meta` | yes | `ayesha_therapy_fit_analyze` via `_normalize_pathway_scores_with_meta` | meta includes `defaulted_keys` |
| `inputs_used` | yes | `ayesha_therapy_fit_analyze` | copied from bundle level |
| `provenance` | yes | `ayesha_therapy_fit_analyze` | copied from efficacy payload |
| `completeness` | yes | `ayesha_therapy_fit_analyze` | copied from bundle level |
| `contract_warning` | conditional | `ayesha_therapy_fit_analyze` | present if `len(drugs) < 3` |

---

## 4) Where contracts are overloaded / not strict

### `tests_needed` is not tied to the run’s L1 profile
- **Behavior:** `tests_needed` is computed from `determine_required_tests(build_profile_for_level("l1"))`, i.e., a fresh base L1 profile, not necessarily the profile used in the bundle loop.
- **Receipt:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` top-level return.

### `patient_id` is a literal, not request-driven
- **Behavior:** `patient_id` is hardcoded to `"AK"` in bundle output.
- **Receipt:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` top-level return.

### Synthetic lethality panel can be structured even when it failed
- **Behavior:** SL bundle exceptions are caught and SL payload becomes `{ "error": str(e), "provenance": {"status":"failed"} }`.
- **Receipt:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` SL block and `_run_sl_bundle` in `api/services/ayesha_fit/service.py`.

---

## 5) Fields that look stronger than they really are

1) **`efficacy.drugs[*].efficacy_score`**  
   Can be computed with **heuristic sequence scoring** because L1 uses `allow_heuristic_sequence=True` by default in `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` and SequenceProcessor supports a heuristic branch (`engine_used="heuristic"`).  
   - Receipt: `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` (base options) + `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences` (heuristic receipts).

2) **`io_harm_prevention.decision_result.p_resp`**  
   `p_resp` is set directly from `pathway_scores["io"]` (“simple mapping for now”), which is not guaranteed to be a probability.  
   - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`

3) **`resistance_gate.status="EVALUATED"`**  
   This is only possible when `profile["sae_features"]` exists; otherwise it is explicitly `NOT_EVALUATED`.  
   - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate`

4) **`tests_needed[*].status`**  
   Serial CA-125 is always emitted as `status="missing"` once any baseline exists (“mock check for now”).  
   - Receipt: `api/services/ayesha_fit/builder.py::determine_required_tests`

