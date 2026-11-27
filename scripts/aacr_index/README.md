# AACR 2026 → Qdrant (`aacr_2026_units`)

Phase 0 ingest for the Brenus RAG path in `api/services/rag_pipeline.py`.

## Defaults (locked)

| Knob | Value |
|---|---|
| Collection | `aacr_2026_units` |
| Embed model | `RAG_EMBED_MODEL` → `all-mpnet-base-v2`, `normalize_embeddings=True` |
| Gate | upsert only `metadata.indexable is true` |
| Point ids | `sha1(f"{unit_type}\|{talk_id}\|{text}")` → UUID (not Python `hash()`) |
| Default chat scope | Brenus `COLLECTIONS` unchanged; AACR via `collections=["aacr_2026_units"]` |

## Corpus (not committed)

From [aacr-2026](https://github.com/fjkiani/aacr-2026) PR #1 branch `cursor/vectorization-ml-audit-6999`:

```bash
mkdir -p data/aacr_2026/embeddings
curl -fsSL -o data/aacr_2026/embeddings/all_units.jsonl \
  "https://raw.githubusercontent.com/fjkiani/aacr-2026/cursor/vectorization-ml-audit-6999/data/embeddings/all_units.jsonl"
# Expect ~5311 lines / ~5287 indexable
```

`data/` is gitignored in this repo — keep the JSONL local.

## Load

```bash
# Mapping + counts only (no QDRANT_* needed)
PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \
  --units data/aacr_2026/embeddings/all_units.jsonl --dry-run

# Cloud Qdrant
export QDRANT_URL=… QDRANT_API_KEY=…
PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \
  --units data/aacr_2026/embeddings/all_units.jsonl

# Embedded local Qdrant (dev / CI without cloud)
PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \
  --units data/aacr_2026/embeddings/all_units.jsonl \
  --local-path /tmp/qdrant_aacr --limit 128
```

## Smoke retrieve

Uses **`RAGPipeline._retrieve`** (no Groq required):

```bash
# With cloud collection already loaded
PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py

# Without QDRANT_*: bootstrap a slice into embedded Qdrant, then retrieve
PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py --bootstrap-local

# Receipt default: docs/proofs/aacr_qdrant_phase0_retrieve_receipt.json
```

Gold probe (from corpus): ALK ORR clinical_fact / talk_id `…::ifraty::1`.

## Tests

```bash
PYTHONPATH=. pytest tests/unit/test_aacr_qdrant_loader.py -v
```
