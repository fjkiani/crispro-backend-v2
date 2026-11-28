# AACR 2026 → Qdrant (`aacr_2026_units`) — Phase 0

## Clean clone

```bash
# 1) Fetch corpus (gitignored under data/; ~5.9MB). Verifies sha256 vs CORPUS_MANIFEST.json
bash scripts/aacr_index/fetch_corpus.sh

# 2) Dry-run mapping (no Qdrant / no embed)
PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \
  --units data/aacr_2026/embeddings/all_units.jsonl --dry-run

# 3) Optional local Qdrant via compose
docker compose -f scripts/aacr_index/docker-compose.qdrant.yml up -d
export QDRANT_URL=http://127.0.0.1:6333 QDRANT_API_KEY=aacr-phase0-local
PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \
  --units data/aacr_2026/embeddings/all_units.jsonl
PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py
```

Without `fetch_corpus.sh`, load/smoke that need the full JSONL must **BLOCK**. Unit tests use `tests/fixtures/aacr_units_sample.jsonl` only.

## Defaults

| Knob | Value |
|---|---|
| Collection | `aacr_2026_units` |
| Embed | `RAG_EMBED_MODEL` → `all-mpnet-base-v2`, normalize=True |
| Gate | `metadata.indexable is true` |
| Point ids | sha1 → UUID (not Python `hash()`) |
| Chat default | Brenus `COLLECTIONS` unchanged; AACR via `collections=["aacr_2026_units"]` |

## Tests

```bash
PYTHONPATH=. python3 -m pytest tests/unit/test_aacr_qdrant_loader.py -v
```

Integration against live Qdrant is opt-in (`QDRANT_URL` + `QDRANT_API_KEY` + fetched corpus).
