# Ayesha bundle score truth labels (computed vs defaulted vs policy-adjusted)

**Canonical surface under audit:** `api/routers/ayesha_therapy_fit.py::{ayesha_analysis_bundle, ayesha_therapy_fit_analyze}`  
**Goal:** Field-by-field map of every score-like value returned by canonical bundle/analyze, with its provenance class:
- `MODEL_COMPUTED`: derived from a model/service call (Evo2/Fusion/Massive, etc.) with receipts
- `HEURISTIC`: derived from heuristic rules or heuristic scoring engines
- `DEFAULTED`: inserted because input/service missing; not an evaluation
- `POLICY_OVERLAY`: deterministic post-processing that modifies ranking/interpretation (without changing the underlying computed score)
- `NOT_EVALUATED`: subsystem did not run by design or due to missing prerequisites

**Important constraint:** This doc proposes **labels only** (no redesign). It cites where values are set today.

---

## 1) Bundle/analyze score-like fields map (receipt-backed)

### A) Efficacy: per-drug scores

| response field | where set | computed from model? | default/fallback? | policy-adjusted? | recommended label(s) | safe to compare across cases? |
|---|---|---:|---:|---:|---|---|
| `levels.*.efficacy.drugs[*].efficacy_score` | produced by `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` from `EfficacyOrchestrator.predict` | yes (sometimes) | yes | no | `MODEL_COMPUTED` **or** `HEURISTIC` (when SeqScore heuristic branch used) | **no** unless engine + flags comparable |
| `levels.*.efficacy.drugs[*].confidence` | from `EfficacyOrchestrator` | yes | yes | no | `MODEL_COMPUTED`/`HEURISTIC` | **no** (depends on evidence availability/flags) |
| `levels.*.efficacy.drugs[*].evidence_tier` | `EfficacyOrchestrator` (`DrugScorer`) | partially | yes | no | `MODEL_COMPUTED` when evidence retrieved; else `DEFAULTED`/`NOT_EVALUATED` | **no** |
| `levels.*.efficacy.drugs[*].final_score` | `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment` | no | yes | **yes** | `POLICY_OVERLAY` | **only** within same policy regime |
| `levels.*.efficacy.drugs[*].therapy_fit_adjustment.modifier` | same | no | yes | yes | `POLICY_OVERLAY` | yes (if present) |

**Receipts:**
- Policy overlay: `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment`
- Heuristic sequence scoring possibility: `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences` (engine receipts include `engine_used="heuristic"`).

### B) Pathway scores (bundle + analyze)

| response field | where set | computed from model? | default/fallback? | policy-adjusted? | recommended label(s) | safe to compare across cases? |
|---|---|---:|---:|---:|---|---|
| `levels.*.efficacy.pathway_scores` | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (wraps efficacy output via `_normalize_pathway_scores_with_meta`) | maybe | yes | no | `MODEL_COMPUTED`/`HEURISTIC`/`DEFAULTED` (per-key) | **no** without meta |
| `levels.*.efficacy.pathway_scores_meta.defaulted` | same | n/a | yes | n/a | `DEFAULTED` indicator | yes |
| `levels.*.efficacy.pathway_scores_meta.defaulted_keys` | same | n/a | yes | n/a | `DEFAULTED` indicator | yes |

**Receipt:** `api/routers/ayesha_therapy_fit.py::_normalize_pathway_scores_with_meta` and bundle assembly.

### C) Resistance gate + kill chain + policy scores

| response field | where set | computed from model? | default/fallback? | policy-adjusted? | recommended label(s) | safe to compare across cases? |
|---|---|---:|---:|---:|---|---|
| `levels.L1.resistance_gate.status` | `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate` | yes (if sae_features) | yes | no | `MODEL_COMPUTED` vs `NOT_EVALUATED` | yes |
| `levels.L1.resistance_gate.resistance_probability` | same | yes | yes | no | `MODEL_COMPUTED` (when evaluated) | **no** without mode disclosure |
| `levels.L1.resistance_gate.therapy_fit_modifier` | same | no | yes | yes | `POLICY_OVERLAY` (derived as `1-probability`) | yes |
| `levels.L1.resistance_gate.kill_chain_score` | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` KillChain block | yes (policy computation) | yes | yes | `POLICY_OVERLAY` or `NOT_EVALUATED` | **no** across differing inputs |
| `levels.L1.resistance_gate.kill_chain_state` | same | yes | yes | no | `POLICY_OVERLAY`/`DEFAULTED` | yes |

**Receipts:** `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate` and kill-chain injection block in `ayesha_analysis_bundle`.

### D) IO harm prevention gate scores

| response field | where set | computed from model? | default/fallback? | policy-adjusted? | recommended label(s) | safe to compare across cases? |
|---|---|---:|---:|---:|---|---|
| `levels.L1.io_harm_prevention.decision_result.p_resp` | `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` | no | yes | yes | `HEURISTIC` (mapped from pathway IO score) or `NOT_EVALUATED` | **no** |
| `levels.L1.io_harm_prevention.decision_result.ncb_score` | same | policy | yes | yes | `POLICY_OVERLAY` | no |
| `levels.L1.io_harm_prevention.decision_result.spe_tier` | same (via IO engine decision object) | heuristic | yes | yes | `HEURISTIC`/`DEFAULTED` | no |
| `levels.L1.io_harm_prevention.safety_gate.io_boost_allowed` | same | policy | defaultable | yes | `POLICY_OVERLAY` | yes |

**Receipt:** `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`

### E) RSS axis

| response field | where set | computed from model? | default/fallback? | policy-adjusted? | recommended label(s) | safe to compare across cases? |
|---|---|---:|---:|---:|---|---|
| `levels.L1.rss.rss` | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` RSS block | yes (service) | yes | no | `MODEL_COMPUTED` or `NOT_EVALUATED` | no |
| `levels.L1.rss.rs_high` | same | yes | yes | no | `MODEL_COMPUTED`/`NOT_EVALUATED` | yes |

---

## 2) Minimum “honesty labels” the API should expose (no redesign)

These are the minimum labels that can be added to responses to make degraded/heuristic states explicit:

### Top-level per-level status
- `levels.L1.status.overall`: `OK | DEGRADED | ERROR`
- `levels.L1.status.labels`: array of enum labels, e.g.:
  - `SEQ_ENGINE_EVO2` / `SEQ_ENGINE_FUSION` / `SEQ_ENGINE_HEURISTIC` / `SEQ_ENGINE_NONE`
  - `EVIDENCE_DISABLED` / `EVIDENCE_UNAVAILABLE` / `EVIDENCE_RETRIEVED`
  - `SPE_LOCKED_NO_EXPRESSION` / `SPE_FAILED` / `SPE_OK`
  - `RESISTANCE_NOT_EVALUATED` / `RESISTANCE_OK` / `RESISTANCE_ERROR`
  - `IO_AWAITING_DATA` / `IO_OK` / `IO_ERROR`

### Per-field label (score semantics)
- `score_semantics` per score-like field:
  - `MODEL_COMPUTED`
  - `HEURISTIC`
  - `DEFAULTED`
  - `POLICY_OVERLAY`
  - `NOT_EVALUATED`

---

## 3) Quick “truth” observations (receipt-backed)

1) L1 efficacy defaults to allowing heuristic sequence scoring (`allow_heuristic_sequence=True`) unless overridden.  
   - Receipt: `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` base options.

2) IO `p_resp` is directly taken from pathway `io` score (“simple mapping for now”).  
   - Receipt: `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention`

3) Therapy-fit adjustment is a deterministic overlay that does not mutate `efficacy_score` or `confidence`.  
   - Receipt: `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment` contract docstring + implementation.

