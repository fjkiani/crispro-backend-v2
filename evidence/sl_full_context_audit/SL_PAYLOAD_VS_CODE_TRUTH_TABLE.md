# Synthetic lethality: payload-proven vs code-proven vs serialization losses

Artifacts: `case_{A,B,C,D}.request.json`, `case_*.response.json`, `case_*.headers.txt`, `CAPTURE_TIMESTAMPS_LOG.txt`, `SL_FIELD_INVENTORY.json`.

---

## Table 2: Claims — payload vs code vs unproven

| Claim | Payload-proven | Code-proven | Unproven | Evidence source |
|-------|----------------|-------------|----------|-----------------|
| API returns HTTP 200 for all four cases | yes | — | — | `case_*.headers.txt` |
| `provenance.version` is `2.1` | yes | — | — | All `case_*.response.json` |
| `explanation` is null for A–D | yes | — | — | Requests set `include_explanations: false` in `case_*.request.json`; responses `explanation: null` |
| Evo2 proxy called for resolved coords (A,B,C) | yes | — | — | `evo2_called: true`, receipts in JSON |
| Evo2 not used for D (excluded variant) | yes | — | — | `evo2_used: false`, `variants_excluded` populated |
| SL boolean true for MBD4+TP53 and TP53-only | yes | — | — | `synthetic_lethality_detected: true` |
| SL boolean false for PDGFRA-only and ZZZFAKE | yes | — | — | `synthetic_lethality_detected: false` |
| `essential_pathways` omits `disruption_score` and `genes_affected` vs `broken_pathways` | yes | yes | — | Compare arrays in JSON; `agents.py` L701–709 |
| `suggested_therapy: "platinum"` when SL false (C,D) | yes | — | — | **Cross-field inconsistency** vs empty `recommended_drugs` |
| `provenance.detection_method` missing on C,D | yes | — | — | Raw JSON |
| `provenance.signals_used` / `delta_role` missing on C,D | yes | — | — | Raw JSON |
| No `evidence_matrix` key on wire | yes | — | — | Grep / inventory |
| No structured DepMap / PRISM / CIViC / ChEMBL objects | yes | — | — | No keys in union paths (`SL_FIELD_INVENTORY.json`) |
| Drug rationale is short template strings | yes | — | — | `recommended_drugs[*].rationale` in A,B |
| Deploy runs `v3_adapter` vs legacy only | — | partial | **yes** | HTTP suggests legacy-shaped output; **no deploy log** |
| v3 would inject `provenance.engine` = `sl_agent_v4.3.1_sprint4s` | — | yes | — | `v3_adapter._translate_to_v2` |

---

## Table 3: Computed (or modeled) but not fully serialized to HTTP

| Concept | Computed where (CODE-PROVEN) | Visible in object graph | Visible in HTTP JSON | Dropped where |
|---------|------------------------------|-------------------------|----------------------|---------------|
| Full pathway disruption on “essential” backups | `PathwayAnalysis` dataclass in services | Model may have `disruption_score`, `genes_affected` | **Partial** — only `pathway_name`, `pathway_id`, `status`, `description`, `essentiality_metadata` | `agents.py` essential_pathways loop |
| LLM / structured explanation | `sl_agent_legacy` when `include_explanations` true | `result.explanation` | **No** for this capture | Request forced `false`; router returns `null` |
| `evidence_matrix` (v3 path) | `v3_adapter._translate_to_v2` | Would attach to `provenance` | **No** in prod capture | v3 not evidenced on wire |
| Gating predicate detail | Heuristic + SL rules | Partially as `provenance.decision_rule` | **Partial** — criteria object only, not full branch trace | Internal booleans |
| DepMap / lineage normalization | `v3_adapter.analyze` (if v3) | N/A in legacy capture | **No** | Not in legacy response path observed |

---

## Table 4: Legacy vs v3 shape

| Dimension | Legacy expected | v3 adapter expected (repo) | Observed (fresh capture) | Verdict |
|-----------|-----------------|----------------------------|----------------------------|---------|
| `provenance.version` | `"2.1"` | Still translated to v2-style body; v3 adds `engine` string | `"2.1"` only | **Legacy-shaped** |
| `provenance.evidence_matrix` | Absent | Present if v3 returns matrix | Absent | **Legacy** |
| `essentiality_scores[*].flags` Evo receipts | Yes | May differ | Yes | **Legacy-compatible** |
| `detection_method` / `signals_used` / `delta_role` | HC + legacy | Unclear if same keys after translate | Present A,B; absent C,D | **Mixed / partial** |
| `recommended_drugs` provenance | Template rationale | v3 uses `gene_drug_pairs` translation | Template-like strings | **Legacy-like** |

---

## Code trace (after JSON inventory) — hop summary

Label legend: **P** = PAYLOAD-PROVEN (this capture), **C** = CODE-PROVEN (repo), **U** = UNPROVEN.

| Hop | Module::function (C) | Output field(s) | Survives HTTP? | Label |
|-----|----------------------|-----------------|----------------|-------|
| variant input | `agents.synthetic_lethality_agent` | `MutationInput` list | Indirect | C |
| HGVS / coords | `sl_agent_legacy` (resolve loop) | chrom/pos/ref/alt on receipt | `sequence_scoring`, `flags.evo2_receipt` | P+C |
| Evo2 call | `evo` proxy via API | `min_delta`, provenance.method | Yes (nested) | P |
| Sequence disruption normalization | legacy essentiality | `sequence_disruption`, `essentiality_score` | Yes | P |
| Essentiality composition | legacy | `essentiality_scores[]` | Yes | P |
| Pathway mapping | legacy pathway mapper | `broken_pathways`, `essential_pathways` | Yes (trimmed for essential) | P+C |
| Dependency / backup mapping | legacy “synthetic lethal map” | `essential_pathways` text, drugs | Partial (no separate dep graph) | P |
| Drug recommendation | legacy | `recommended_drugs`, `suggested_therapy` | Yes | P |
| SL boolean | legacy + rule | `synthetic_lethality_detected` | Yes | P |
| Heuristic overlay | `heuristic_controller` | `provenance.hc`, `detection_method`, … | Partial (case-dependent) | P+C |
| Router serialization | `agents.py` L671+ | Final JSON | — | C |

**Drug “why” on wire:** **PAYLOAD-PROVEN:** only `rationale` strings + `mechanism` + `target_pathway` — not a separate evidence object (no DepMap/PRISM/CIViC/ChEMBL blocks).

---

## Final verdict lines (required)

1. **RESPONSE_SHAPE = PARTIAL_BIOLOGY**
2. **DEPENDENCY_LAYER = PARTIAL**
3. **ENGINE_ON_WIRE = LEGACY**
4. **FULL_CONTEXT_STATUS = NOT_CAPTURED**
