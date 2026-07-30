# Synthetic lethality — full live context audit (RUO)

**Alpha:** this document is **evidence-first**: raw captures are under `evidence/sl_full_context_audit/` (root copies + `live_2026-03-31/`). **No hidden biology is inferred from code** in sections marked payload-only.

---

## Capture metadata

| Item | Value |
|------|--------|
| URL | `https://crispro-backend-v2-1.onrender.com/api/agents/synthetic_lethality` |
| UTC window | See `CAPTURE_TIMESTAMPS_LOG.txt` (pass1 + pass2 per case) |
| Pass2 bodies | `case_*.pass2.response.json` (audit root) and `live_2026-03-31/` |
| Full path union | `SL_FIELD_INVENTORY.json` (**140** paths) |

---

## Request JSON (exact) — summary

| Case | File | Intent |
|------|------|--------|
| A | `case_A.request.json` | MBD4 frameshift + TP53 missense, `include_explanations: false` |
| B | `case_B.request.json` | TP53 only |
| C | `case_C.request.json` | PDGFRA missense only |
| D | `case_D.request.json` | `ZZZFAKE` chr99 — invalid / excluded control |

---

## Response headers

Full verbatim headers: `case_A.headers.txt` … `case_D.headers.txt` (HTTP 200, `content-type: application/json`, Cloudflare/Render headers).

---

## 1) Payload-proven vs 2) code-inferred vs 3) unproven

### 1) Payload-proven (observed in `case_*.response.json` only)

- Top-level: `synthetic_lethality_detected`, `double_hit_description`, `essentiality_scores`, `broken_pathways`, `essential_pathways`, `recommended_drugs`, `suggested_therapy`, `explanation`, `calculation_time_ms`, `evo2_used`, `provenance`.
- Nested Evo receipts under `essentiality_scores[*].flags.evo2_receipt` and `provenance.sequence_scoring`.
- `provenance.decision_rule` object (SL criteria summary).
- `provenance.hc` (version, flags, `inferred_detection_method`).
- Case **C/D:** `synthetic_lethality_detected: false` but `suggested_therapy: "platinum"` with **empty** `recommended_drugs` — **observable inconsistency**.

### 2) Code-inferred (explicitly labeled — not read from JSON)

- `agents.py` intentionally **drops** `disruption_score` and `genes_affected` when serializing `essential_pathways` (see `SL_PAYLOAD_VS_CODE_TRUTH_TABLE.md` Table 3).
- `v3_adapter` would add `provenance.engine` and possibly `evidence_matrix` — **not observed**, so claiming v3 is live is **inference** (documented in `ENGINE_IDENTITY_NOTES.md`).

### 3) Unproven

- Which Python import path executed on Render (v3 vs legacy fallback) without server logs.
- Clinical truth of any drug recommendation (RUO).

---

## Table 1 — Observed response schema (representative fields)

Full recursive union: **`SL_FIELD_INVENTORY.json`**. Below: high-signal rows for Table 1.

| Field path | A | B | C | D | Null / empty pattern | Bucket | UI-ready |
|------------|---|---|---|---|------------------------|--------|----------|
| `synthetic_lethality_detected` | true | true | false | false | — | execution | safe now |
| `double_hit_description` | string | string | null | null | null when SL false | narrative | safe when non-null |
| `essentiality_scores` | 2 | 1 | 1 | 1 | — | variant_disruption | safe now |
| `essentiality_scores[*].flags.evo2_receipt` | object | object | object | object | D: ok false | validation | safe now |
| `broken_pathways[*].disruption_score` | present | present | present | present | — | pathway_biology | safe now |
| `essential_pathways[*].disruption_score` | **absent** | **absent** | **absent** | **absent** | always omitted | pathway_biology | under-populated |
| `essential_pathways[*].genes_affected` | **absent** | **absent** | **absent** | **absent** | always omitted | pathway_biology | under-populated |
| `recommended_drugs` | 2 | 2 | [] | [] | empty C,D | recommendation | safe when non-empty |
| `suggested_therapy` | string | string | platinum | platinum | **vs** SL false C,D | recommendation | not trustworthy yet (C,D) |
| `explanation` | null | null | null | null | all null (request flag) | narrative | under-populated |
| `evo2_used` | true | true | true | false | — | execution | safe now |
| `provenance.version` | 2.1 | 2.1 | 2.1 | 2.1 | — | provenance | safe now |
| `provenance.sequence_scoring` | object | object | object | object | — | provenance | safe now |
| `provenance.hc` | object | object | object | object | — | provenance | safe now |
| `provenance.detection_method` | rules_lof_hotspot | rules_lof_hotspot | **missing** | **missing** | absent C,D | provenance | partial |
| `provenance.signals_used` | array | array | **missing** | **missing** | absent C,D | provenance | partial |
| `provenance.delta_role` | string | string | **missing** | **missing** | absent C,D | provenance | partial |
| `provenance.hgvs_resolution` | [] | [] | [] | [] | always empty this run | provenance | under-populated |
| `provenance.true_scoring_required` | false | false | false | false | — | provenance | safe now |
| `evidence_matrix` | — | — | — | — | **key absent** | dependency_evidence | not on wire |
| depmap / PRISM / CIViC / ChEMBL (any case) | — | — | — | — | **no keys** | dependency_evidence | not on wire |

---

## Second task — answers from raw JSON only

1. **Full explanatory payload?** **No** — `explanation` is null for all cases (requests disabled it); no `evidence_matrix`; no external evidence objects.
2. **Partial biology object only?** **Yes** — pathways + essentiality + template drug rows + provenance receipts; not a full narrative or evidence bundle.
3. **Dependency evidence first-class?** **No** — no DepMap/PRISM/CIViC/ChEMBL structures; dependency is implied via pathway **text** and `decision_rule`, not a dedicated evidence array.
4. **Gating serialized?** **Partial** — `provenance.decision_rule` encodes high-level criteria; full internal gating trace is not serialized.
5. **`explanation` returned?** **No** — always `null` in A–D (because `include_explanations: false` in requests).
6. **Structured DepMap/PRISM/CIViC/ChEMBL on wire?** **No** (for these captures).
7. **Why drugs chosen — on wire or reconstructed?** **On wire only as** `rationale` (short strings), `mechanism`, `target_pathway`, `evidence_tier: "Computational"` — **no** separate structured “because DepMap says …” object.

---

## Pass1 vs Pass2 (shape / cache)

- **Case A:** Same top-level schema; pass2 faster (`calculation_time_ms` drops); nested Evo receipt may show cache fields on repeat (see case B pass2 for explicit `cache_hit`).
- **Case B pass2:** `evo2_receipt.response.provenance.cache_hit: true`, `cache_layer: "memory"` — **PAYLOAD-PROVEN**.

---

## Required field families audit (quick)

| Family | A | B | C | D |
|--------|---|---|---|---|
| `synthetic_lethality_detected` | true | true | false | false |
| `double_hit_description` | non-null | non-null | null | null |
| `essentiality_scores[*]` | populated | populated | populated | populated |
| `broken_pathways[*]` | populated | populated | populated | populated |
| `essential_pathways[*]` | populated | populated | empty | empty |
| `recommended_drugs[*]` | populated | populated | empty | empty |
| `suggested_therapy` | Ceralasertib | Ceralasertib | platinum | platinum |
| `explanation` | null | null | null | null |
| `evo2_used` | true | true | true | false |
| `provenance.sequence_scoring` | yes | yes | yes | yes (excluded list) |
| `provenance.hc` | yes | yes | yes | yes |
| `provenance.detection_method` | yes | yes | no | no |
| `provenance.signals_used` | yes | yes | no | no |
| `provenance.delta_role` | yes | yes | no | no |
| `provenance.hgvs_resolution` | [] | [] | [] | [] |
| `provenance.true_scoring_required` | false | false | false | false |

---

## Final verdict lines (required)

1. **RESPONSE_SHAPE = PARTIAL_BIOLOGY**
2. **DEPENDENCY_LAYER = PARTIAL**
3. **ENGINE_ON_WIRE = LEGACY**
4. **FULL_CONTEXT_STATUS = NOT_CAPTURED**
