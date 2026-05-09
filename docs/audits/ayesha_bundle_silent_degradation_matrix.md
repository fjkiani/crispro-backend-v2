# Ayesha bundle silent degradation matrix (canonical path only)

**Canonical surface under audit:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle`  
**Goal:** For each subsystem used by canonical bundle L1, determine whether it can fail silently, whether it can return defaults, whether the response can still look “complete,” and whether there is a distinct response field exposing degradation.

Legend:
- **silent fail?**: exceptions caught and only logged, with no response-level error marker
- **defaults?**: code explicitly inserts fallback values / sentinel objects
- **response can look complete?**: caller still returns full envelope and many sibling fields, potentially masking partial failures
- **distinct field exposes degradation?**: a response field exists that a client can inspect without parsing logs

---

## Subsystem-by-subsystem table (L1 bundle)

| subsystem | where invoked (receipt) | silent fail? | defaults? | response can look complete? | distinct field exposes degradation? | notes (receipt-backed) |
|---|---|---:|---:|---:|---:|---|
| **Profile builder** | `api/services/ayesha_fit/builder.py::build_profile_for_level` called by `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` | no | yes | yes | partial | Invalid level/scenario raises → caught by bundle loop `try/except` and level is skipped; profile itself is dict built from `AYESHA_BASE_PROFILE`. |
| **Variant resolution (HGVS→GRCh38)** | `api/services/ayesha_fit/service.py::run_therapy_fit_analysis` | **yes** | yes | yes | partial | Wrapped in `try/except` and “never fail therapy-fit due to resolution” (logs only). Receipts may be attached under `efficacy.provenance.variant_resolution` when available. |
| **Sequence scoring** | `api/services/efficacy_orchestrator/sequence_processor.py::SequenceProcessor.score_sequences` via `EfficacyOrchestrator.predict` | partial | yes | yes | yes (receipts) | Engine receipts include `engine_used`, `heuristic_used`, `variants_excluded` etc. Heuristic branch can fabricate SeqScores when `allow_heuristic_sequence=True` and no coords. |
| **Evidence retrieval (E)** | `api/services/efficacy_orchestrator/drug_scorer.py::DrugScorer.score_drug` (called inside orchestrator) | likely | yes | yes | unclear | When evidence providers are disabled/unavailable, tier becomes `insufficient` and citations empty; whether a top-level “evidence_fallback” flag is exposed is **UNVERIFIED** without inspecting orchestrator provenance schema. |
| **Synthetic lethality side-bundle** | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` → `_run_sl_bundle` | **no (explicit error payload)** | yes | yes | **yes** | Exceptions caught and returned as `synthetic_lethality={"error":..., "provenance":{"status":"failed"}}`. Also `_run_sl_bundle` returns structured degraded panel when DepMap missing. |
| **Resistance gate** | `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate` | no | yes | yes | yes | If `profile["sae_features"]` missing → returns `status="NOT_EVALUATED"` with boardroom_outcome. If prophet call fails → `status="ERROR"`. |
| **Kill Chain policy attachment (CA-125 etc)** | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (KillChainPolicy block) | **yes** | yes | yes | partial | Many exceptions only `logger.warning`; response-level exposure is via keys injected into `resistance_gate` (e.g. `resistance_risk_policy_ran`, `kill_chain_state`). If kill chain unavailable, it logs and continues. |
| **RSS injection** | `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (RSS block) | **yes** | yes | yes | partial | Failures logged; response includes `rss` object for L1 with nulls when compute fails / not provided. |
| **SPE enrichment** | `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` | **yes** | yes | yes | no | SPE scoring wrapped in `try/except` that only logs `[IO/SPE] SPE scoring failed`. No explicit “spe_degraded” field is returned; only indirect via decision fields. |
| **IO risk/benefit gate** | `api/routers/ayesha_therapy_fit.py::_compute_io_harm_prevention` | partial | yes | yes | yes | If `io_score` missing → returns explicit `decision="AWAITING_DATA"` stub payload. Gate failure returns `decision="ERROR"` stub. |
| **Tests-needed recommender** | `api/services/ayesha_fit/builder.py::determine_required_tests` called in bundle top-level return | no | yes | yes | n/a | Serial CA-125 is always emitted as missing once baseline exists (“mock check for now”). |
| **Therapy-fit adjustment overlay (final_score)** | `api/routers/ayesha_therapy_fit.py::_apply_therapy_fit_adjustment` | no | yes | yes | yes | If resistance not evaluated → passthrough final_score==efficacy_score. If evaluated → modifier applied only to PARP-like drugs then list resorted. |

---

## Bottom line (canonical bundle)

1) The bundle path is resilient: many subsystems either (a) return explicit degraded payloads, or (b) fail open with logs and partial receipts.  
2) The largest silent-degradation risk at the response layer is **SPE enrichment** (logs-only failure) and any evidence-provider failure modes that collapse into `tier="insufficient"` without an explicit “provider unavailable” flag.  
3) Several “defaults” are intentional and can make the response look complete even when upstream signals did not run (e.g., heuristic sequence scoring, kill-chain defaults, IO awaiting-data stubs).

