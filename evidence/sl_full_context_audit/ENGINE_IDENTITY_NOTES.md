# SL engine identity — prod observation vs repo (RUO)

**Endpoint:** `POST https://crispro-backend-v2-1.onrender.com/api/agents/synthetic_lethality`  
**Capture folder:** `evidence/sl_full_context_audit/live_2026-03-31/` (timestamps in `CAPTURE_TIMESTAMPS_LOG.txt` use **2026-04-04** UTC).

## Runtime / log evidence (which process instantiated)

| Question | Verdict |
|----------|---------|
| Render/uvicorn log line proving import path | **UNPROVEN** — client-side capture only; no server log access. |

## Payload-inferred engine (PAYLOAD-PROVEN from JSON)

| Signal | Observed (A–D) | Interpretation |
|--------|----------------|----------------|
| `provenance.version` | `"2.1"` | Matches legacy v2.1 contract string in router/agent stack, not v3 adapter’s injected `provenance.engine` = `sl_agent_v4.3.1_sprint4s`. |
| `provenance.agent` | `SyntheticLethalityAgent` | Class name only; both legacy and `v3_adapter.SyntheticLethalityAgent` use this symbol. |
| `provenance.detection_method` | Present A,B; **absent** C; **absent** D | Shape matches **legacy + heuristic_controller** overlays (case-dependent). |
| `provenance.signals_used` | Present A,B; absent C,D | Same. |
| `provenance.delta_role` | Present A,B; absent C,D | Same. |
| `provenance.hc` | Always present | Heuristic controller block on wire. |
| `essentiality_scores[*].flags.evo2_receipt` | Nested Evo proxy receipts | Legacy path pattern. |
| `provenance.sequence_scoring.variants_sent_to_engine` | Array of per-variant receipts | Serialized diagnostic trail. |

**Conclusion (inference, labeled):** Prod responses are **consistent with the legacy SL pipeline + `HeuristicController`**, not with a successful v3→JSON translation that would typically surface `provenance.engine` / `evidence_matrix` from `v3_adapter._translate_to_v2`. Whether Render **failed to import v3** (`V3_AVAILABLE=False`) or v3 returns empty and code falls through is **CODE-PROVEN only after inspecting deploy logs / import errors** — **UNPROVEN** from HTTP alone.

## Repo wiring (CODE-PROVEN)

- `api/services/synthetic_lethality/__init__.py` exports `SyntheticLethalityAgent` from **`v3_adapter`** when that module loads.
- `v3_adapter.SyntheticLethalityAgent` uses `_V3Orchestrator` when `V3_AVAILABLE` else **`sl_agent_legacy.SyntheticLethalityAgent`**.
- `api/routers/agents.py` instantiates `SyntheticLethalityAgent(api_base=...)` and returns the dict built at L671–738.

## Second hit / cache (PAYLOAD-PROVEN)

- Case **B** pass2: `evo2_receipt.response.provenance` includes `cache_hit: true`, `cache_layer: "memory"` (see `live_2026-03-31/case_B.pass2.response.json`).
- Top-level JSON **keys unchanged** between passes; timing and nested receipt fields may differ.
