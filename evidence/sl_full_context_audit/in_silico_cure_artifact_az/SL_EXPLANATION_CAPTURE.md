# SL live capture — `include_explanations: true`

**Endpoint:** `POST https://crispro-backend-v2-1.onrender.com/api/agents/synthetic_lethality`  
**Capture UTC:** 2026-04-04 (see per-case `date` / `generated_at` in raw JSON and header `date` lines)  
**Single request delta vs prior audit:** `options.include_explanations` set to `true` (see `case_*_expl.request.json`).

**Layout:** Gemini-default `case_*_expl.*` JSON lives in the **parent** directory [`../`](../). **This folder** (`in_silico_cure_artifact_az/`) holds Llama-class `case_*_expl_llama.*`, this note, and `IN_SILICO_CURE_ARTIFACT_AZ_SILVER_PAYLOAD.mdc`.

**Artifacts (parent `sl_full_context_audit/`):**

| Case | Request JSON | Response JSON | Response headers | Client timing |
|------|----------------|----------------|------------------|---------------|
| A | `case_A_expl.request.json` | `case_A_expl.response.json` | `case_A_expl.headers.txt` | `case_A_expl.timing.txt` |
| B | `case_B_expl.request.json` | `case_B_expl.response.json` | `case_B_expl.headers.txt` | `case_B_expl.timing.txt` |
| C | `case_C_expl.request.json` | `case_C_expl.response.json` | `case_C_expl.headers.txt` | `case_C_expl.timing.txt` |
| D | `case_D_expl.request.json` | `case_D_expl.response.json` | `case_D_expl.headers.txt` | `case_D_expl.timing.txt` |

**Full raw response bodies** are exactly as stored in `case_*_expl.response.json` (not duplicated here).

---

## Per-case: exact request JSON

Identical to prior `case_*.request.json` except `include_explanations: true`. Canonical copies: `case_A_expl.request.json` … `case_D_expl.request.json`.

---

## Per-case: response HTTP headers (full)

Captured with `curl -D` into `case_*_expl.headers.txt`. Representative lines (full file on disk):

- **HTTP status:** `HTTP/2 200` (all four cases).
- **date:** A/B/C `Sat, 04 Apr 2026 02:49:53 GMT` or `02:49:54 GMT`; D `Sat, 04 Apr 2026 02:50:23 GMT`.
- **content-type:** `application/json`
- **x-render-origin-server:** `uvicorn`
- **server:** `cloudflare`
- **rndr-id:** varies per response (e.g. A `a25751c9-12a6-4409`, D `ce28724b-2c3d-4962`).

---

## Per-case: timestamps (client + JSON)

| Case | `case_*_expl.timing.txt` | `explanation.generated_at` (if present) |
|------|---------------------------|----------------------------------------|
| A | start `2026-04-04T02:49:53Z`, `curl_time_total_s` 0.622254 | `2026-04-04T02:49:53.967115` |
| B | start `2026-04-04T02:49:53Z`, total 0.371247 | `2026-04-04T02:49:54.366109` |
| C | start `2026-04-04T02:49:54Z`, total 0.550744 | `2026-04-04T02:49:54.958275` |
| D | start `2026-04-04T02:49:54Z`, end `2026-04-04T02:50:23Z`, total 28.081353 | `2026-04-04T02:50:23.059316` |

---

## Runtime / “which SL engine” (from wire only)

**Server process stdout/stderr:** **NOT RETURNED** over HTTP (no log line in headers or body beyond structured fields).

**From raw JSON only (examples, all cases):**

- `provenance.agent`: `"SyntheticLethalityAgent"`
- `provenance.sequence_scoring.engine_used`: `"evo2_via_api_evo_score_variant_multi"`
- Nested `evo2_receipt.engine`: `"evo_proxy"` where present
- `explanation.provider`: `"gemini"` (with error text indicating missing API key)

---

## Answers from raw JSON only

### 1. Did `explanation` become non-null?

**Yes** for A, B, C, D. In each `case_*_expl.response.json`, `explanation` is an **object** (not `null`), with `summary` / `full_explanation` set to the same string: `AI Service Unavailable (Missing Gemini API Key configuration).`

### 2. Did any new top-level or nested fields appear (vs prior `case_*.response.json` with `include_explanations: false`)?

**Yes — `explanation` populated:** previously `null`; now an object with at least: `audience`, `summary`, `full_explanation`, `key_points`, `generated_at`, `provider`.

**Other diffs observed between saved old vs new files** (see `DIFF_VS_PREVIOUS_CAPTURE.md`; not attributed to the flag without a controlled re-run): e.g. optional `cache_hit` / `cache_layer` inside some `evo2_receipt.response.provenance` objects, and numeric `calculation_time_ms` differences.

### 3. Did dependency evidence become first-class?

**NOT RETURNED** as a dedicated top-level dependency/evidence matrix in any `case_*_expl.response.json`. (No new first-class dependency bundle keyed in raw JSON beyond existing nested structures.)

### 4. Did any DepMap / PRISM / CIViC / ChEMBL fields appear?

**NOT RETURNED** in raw JSON (no keys/strings matching those names in the captured bodies).

### 5. Did `essential_pathways` gain richer context?

**No additional richness vs prior capture** in the stored JSON: same shape (`pathway_name`, `pathway_id`, `status`, `description`, `essentiality_metadata`); `essentiality_metadata` remains `{}` where present.

### 6. Is the payload `FULL_EXPLANATION` or still `PARTIAL_BIOLOGY`?

Those literal tokens are **NOT RETURNED** in raw JSON.

From the **`explanation` object content only:** both `summary` and `full_explanation` are the **same** Gemini-configuration error string; `key_points` is `[]`. There is **no** biology-expanded narrative in the returned explanation fields — so relative to a hypothetical “full biology explanation,” the wire payload is **not** a substantive full explanation; it is a **provider-unavailable fallback** string repeated in two fields.

---

## Llama-class capture (`case_*_expl_llama.*`)

**Delta vs `case_*_expl`:** same mutations; `options` adds `"explanation_provider": "llama"`.

**Backend routing** (`api/services/llm_service.py`): if `GROQ_API_KEY` is set → **Groq** (`GROQ_MODEL`, default `llama-3.3-70b-versatile`, non-streaming). Otherwise → **Ollama** at `OLLAMA_BASE_URL` / `OLLAMA_MODEL`. Response still has `explanation.provider: "llama"`.

**Artifacts:** `case_{A,B,C,D}_expl_llama.request.json`, `case_*_expl_llama.response.json`, `case_*_expl_llama.timing.txt`.

**2026-04-04 local re-POST:** All four updated on disk; without `GROQ_API_KEY` and without Ollama, bodies stayed: `AI Service Unavailable (Llama/Ollama: All connection attempts failed).` Set `GROQ_API_KEY` in backend `.env` and restart to capture real Groq explanations in those JSON files.

**MDC:** `.cursor/rules/ayesha/SL_LIVE_PAYLOAD_INCLUDE_EXPLANATIONS.mdc` — LLM/env table + artifact naming (Gemini-default JSON in MDC unchanged; Llama family files live in this folder).
