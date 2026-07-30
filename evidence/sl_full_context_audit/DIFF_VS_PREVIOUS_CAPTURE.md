# Diff: `include_explanations: true` capture vs prior `include_explanations: false` capture

**Prior responses:** `case_A.response.json` … `case_D.response.json`  
**New responses:** `case_A_expl.response.json` … `case_D_expl.response.json`  
**Constraint:** Diff is **mechanical JSON comparison** of saved files only; causality of every delta is **not** proven to be only `include_explanations` (time, cache, and deploy state may differ).

---

## Universal / all cases

| Aspect | Previous (`case_*.response.json`) | New (`case_*_expl.response.json`) |
|--------|-----------------------------------|-------------------------------------|
| `explanation` | `null` | Object: `audience`, `summary`, `full_explanation`, `key_points`, `generated_at`, `provider` |
| `explanation.summary` / `full_explanation` | N/A | Same string: `AI Service Unavailable (Missing Gemini API Key configuration).` |
| `explanation.key_points` | N/A | `[]` |
| `explanation.provider` | N/A | `"gemini"` |

---

## Case A (MBD4 + TP53)

- **`explanation`:** `null` → non-null object (see universal table).
- **`calculation_time_ms`:** `31157` → `439` (large delta; **not** explained by raw JSON).
- **`evo2_receipt.response.provenance` (MBD4):** prior had `method`, `model`, `assembly`, `flank_used`; new adds `cache_hit`, `cache_layer`.
- **`evo2_receipt.response.provenance` (TP53):** prior had `method`, `delta_only_upstream`, `model`; new adds `cache_hit`, `cache_layer`.
- **Remaining top-level keys and core SL fields** (`synthetic_lethality_detected`, `broken_pathways`, `essential_pathways`, `recommended_drugs`, `suggested_therapy`, etc.): same structure and values as far as compared; no new DepMap/PRISM/CIViC/ChEMBL keys.

---

## Case B (TP53 only)

- **`explanation`:** `null` → non-null object (universal table).
- **`calculation_time_ms`:** `144` → `243`.
- **`evo2_receipt.response.provenance` (TP53):** prior already had `cache_hit` / `cache_layer` in saved `case_B.response.json`; new capture matches that pattern.

---

## Case C (PDGFRA only)

- **`explanation`:** `null` → non-null object (universal table).
- **`calculation_time_ms`:** `2280` → `427`.
- **`evo2_receipt.response.provenance`:** new includes `cache_hit`, `cache_layer` (absent in saved prior `case_C.response.json` provenance blob).

---

## Case D (ZZZFAKE control)

- **`explanation`:** `null` → non-null object (universal table).
- **`calculation_time_ms`:** `2602` → `27948`.
- **`variants_excluded[0].evo2_receipt.response.provenance`:** prior had `fallback`, `model`; new adds `cache_hit`, `cache_layer`.
- **`hc` block:** structure matches prior (`inferred_detection_method` still `"mixed"` in both saved files).

---

## Summary line

The **only consistent semantic change** tied to the mission parameter is **`explanation` no longer null** and carrying a **Gemini misconfiguration fallback** payload. Other numeric and provenance subfield differences appear between file snapshots and should be treated as **environmental/temporal** unless re-tested with a single controlled variable.
