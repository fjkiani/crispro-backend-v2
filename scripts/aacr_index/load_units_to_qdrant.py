#!/usr/bin/env python3
"""
Load AACR 2026 embedding units into Qdrant collection `aacr_2026_units`.

Reuses crispro Brenus RAG defaults from `api.services.rag_pipeline`:
  - embed model: RAG_EMBED_MODEL (default all-mpnet-base-v2)
  - normalize_embeddings=True (same as RAGPipeline._embed)
  - QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)

Does NOT add AACR to the default COLLECTIONS list — Brenus-only chat
scope stays unchanged; callers opt in with collections=["aacr_2026_units"].

Corpus (not committed; ~5.9MB):
  Fetch from aacr-2026 PR #1 branch cursor/vectorization-ml-audit-6999:
    data/embeddings/all_units.jsonl

Examples:
  # Dry-run mapping + counts (no embed / no Qdrant)
  PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \\
      --units data/aacr_2026/embeddings/all_units.jsonl --dry-run

  # Upsert to configured Qdrant
  PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \\
      --units data/aacr_2026/embeddings/all_units.jsonl

  # Local embedded Qdrant (no cloud credentials)
  PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py \\
      --units … --local-path /tmp/qdrant_aacr --limit 64
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

# Allow `python3 scripts/aacr_index/load_units_to_qdrant.py` from repo root
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

logger = logging.getLogger("aacr_index.load")

AACR_COLLECTION = "aacr_2026_units"
CORPUS_TAG = "aacr_2026"
DEFAULT_BATCH = 64


# ---------------------------------------------------------------------------
# Pure mapping helpers (unit-tested; no Qdrant / ST deps)
# ---------------------------------------------------------------------------


def stable_point_id(unit_type: str, talk_id: str, text: str) -> str:
    """Stable Qdrant point id from unit_type|talk_id|text (sha1 → UUID).

    Do NOT use Python's builtin hash() — PYTHONHASHSEED makes it unstable.
    """
    digest = hashlib.sha1(
        f"{unit_type}|{talk_id}|{text}".encode("utf-8")
    ).hexdigest()
    return str(uuid.UUID(digest[:32]))


def is_indexable(unit: Dict[str, Any]) -> bool:
    meta = unit.get("metadata") or {}
    return meta.get("indexable") is True


def build_payload(unit: Dict[str, Any]) -> Dict[str, Any]:
    """Map one AACR unit to a Qdrant payload accepted by RAGPipeline._retrieve."""
    meta = dict(unit.get("metadata") or {})
    payload: Dict[str, Any] = {
        "text": unit.get("text") or "",
        "unit_id": unit.get("id"),
        "unit_type": unit.get("unit_type"),
        "talk_id": unit.get("talk_id"),
        "source": unit.get("source"),
        "corpus": CORPUS_TAG,
    }
    # Flatten metadata; do not overwrite canonical keys above
    reserved = set(payload.keys())
    for key, value in meta.items():
        if key in reserved:
            continue
        payload[key] = value
    # Keep indexable explicitly even if already in meta
    if "indexable" in meta:
        payload["indexable"] = meta["indexable"]
    return payload


def iter_units(
    path: Path,
    *,
    indexable_only: bool = True,
    limit: Optional[int] = None,
) -> Iterator[Dict[str, Any]]:
    count = 0
    with path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                unit = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if indexable_only and not is_indexable(unit):
                continue
            yield unit
            count += 1
            if limit is not None and count >= limit:
                return


def unit_to_point_parts(unit: Dict[str, Any]) -> Tuple[str, Dict[str, Any], str]:
    """Return (point_id, payload, text_to_embed)."""
    unit_type = str(unit.get("unit_type") or "")
    talk_id = str(unit.get("talk_id") or "")
    text = str(unit.get("text") or "")
    return stable_point_id(unit_type, talk_id, text), build_payload(unit), text


# ---------------------------------------------------------------------------
# Embed / Qdrant (thin wrap of rag_pipeline patterns)
# ---------------------------------------------------------------------------


def _embed_model_name() -> str:
    # Prefer live module constant so env changes after import still match RAG
    try:
        from api.services.rag_pipeline import EMBED_MODEL

        return EMBED_MODEL
    except Exception:
        return os.getenv("RAG_EMBED_MODEL", "all-mpnet-base-v2")


def load_embedder():
    from sentence_transformers import SentenceTransformer

    name = _embed_model_name()
    logger.info("Loading embed model %s (normalize=True at encode)", name)
    return SentenceTransformer(name)


def embed_texts(model, texts: Sequence[str]) -> List[List[float]]:
    """Match RAGPipeline._embed: normalize_embeddings=True."""
    vectors = model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
    if hasattr(vectors, "tolist"):
        return vectors.tolist()
    return [list(v) for v in vectors]


def make_qdrant_client(
    *,
    local_path: Optional[str] = None,
    url: Optional[str] = None,
    api_key: Optional[str] = None,
):
    """Same remote pattern as RAGPipeline._ensure_qdrant, plus local path mode."""
    from qdrant_client import QdrantClient

    if local_path:
        logger.info("Using local embedded Qdrant at %s", local_path)
        return QdrantClient(path=local_path)

    url = url if url is not None else os.getenv("QDRANT_URL", "")
    api_key = api_key if api_key is not None else os.getenv("QDRANT_API_KEY", "")
    if not url or not api_key:
        raise RuntimeError(
            "QDRANT_URL and QDRANT_API_KEY are required (or pass --local-path). "
            "Dry-run with --dry-run to validate mapping without credentials."
        )
    logger.info("Connecting to Qdrant at %s", url)
    return QdrantClient(url=url, api_key=api_key, timeout=60.0)


def ensure_collection(client, collection: str, vector_size: int) -> None:
    from qdrant_client.http import models as qm

    existing = {c.name for c in client.get_collections().collections}
    if collection in existing:
        info = client.get_collection(collection)
        # Best-effort size check across client versions
        try:
            size = info.config.params.vectors.size  # type: ignore[attr-defined]
        except Exception:
            size = None
        if size is not None and int(size) != int(vector_size):
            raise RuntimeError(
                f"Collection {collection} exists with vector size {size}, "
                f"expected {vector_size}"
            )
        logger.info("Collection %s already exists (vector_size=%s)", collection, size)
        ensure_payload_indexes(client, collection)
        return

    client.create_collection(
        collection_name=collection,
        vectors_config=qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
    )
    logger.info("Created collection %s (size=%d, Cosine)", collection, vector_size)
    ensure_payload_indexes(client, collection)


def ensure_payload_indexes(client, collection: str) -> None:
    """Keyword/bool indexes required for Qdrant Cloud filtered retrieve (Phase 1)."""
    from qdrant_client.http import models as qm

    keyword_fields = (
        "unit_type",
        "join_status",
        "corpus",
        "opportunity_type",
        "priority",
        "tumor_types",
    )
    for field in keyword_fields:
        try:
            client.create_payload_index(
                collection_name=collection,
                field_name=field,
                field_schema=qm.PayloadSchemaType.KEYWORD,
            )
            logger.info("Payload index KEYWORD %s.%s", collection, field)
        except Exception as exc:
            logger.debug("Payload index %s.%s: %s", collection, field, exc)
    try:
        client.create_payload_index(
            collection_name=collection,
            field_name="indexable",
            field_schema=qm.PayloadSchemaType.BOOL,
        )
        logger.info("Payload index BOOL %s.indexable", collection)
    except Exception as exc:
        logger.debug("Payload index %s.indexable: %s", collection, exc)


def upsert_batches(
    client,
    collection: str,
    units: Iterable[Dict[str, Any]],
    model,
    *,
    batch_size: int = DEFAULT_BATCH,
    dry_run: bool = False,
) -> Dict[str, Any]:
    from qdrant_client.http import models as qm

    buffered_units: List[Dict[str, Any]] = []
    upserted = 0
    skipped_empty = 0
    point_ids: List[str] = []

    def flush(buf: List[Dict[str, Any]]) -> None:
        nonlocal upserted, skipped_empty
        if not buf:
            return
        parts = [unit_to_point_parts(u) for u in buf]
        texts = [t for _, _, t in parts]
        empty_idx = {i for i, t in enumerate(texts) if not t.strip()}
        if empty_idx:
            skipped_empty += len(empty_idx)
            parts = [p for i, p in enumerate(parts) if i not in empty_idx]
            texts = [t for i, t in enumerate(texts) if i not in empty_idx]
        if not parts:
            return
        if dry_run:
            point_ids.extend(pid for pid, _, _ in parts)
            upserted += len(parts)
            return

        vectors = embed_texts(model, texts)
        points = [
            qm.PointStruct(id=pid, vector=vec, payload=payload)
            for (pid, payload, _), vec in zip(parts, vectors)
        ]
        client.upsert(collection_name=collection, points=points, wait=True)
        point_ids.extend(pid for pid, _, _ in parts)
        upserted += len(points)
        logger.info("Upserted batch → total %d", upserted)

    for unit in units:
        buffered_units.append(unit)
        if len(buffered_units) >= batch_size:
            flush(buffered_units)
            buffered_units = []
    flush(buffered_units)

    return {
        "upserted": upserted,
        "skipped_empty_text": skipped_empty,
        "sample_point_ids": point_ids[:5],
    }


def run_load(
    units_path: Path,
    *,
    collection: str = AACR_COLLECTION,
    batch_size: int = DEFAULT_BATCH,
    limit: Optional[int] = None,
    dry_run: bool = False,
    local_path: Optional[str] = None,
    recreate: bool = False,
) -> Dict[str, Any]:
    if not units_path.is_file():
        raise FileNotFoundError(
            f"Units file not found: {units_path}. "
            "Fetch aacr-2026 data/embeddings/all_units.jsonl from branch "
            "cursor/vectorization-ml-audit-6999 (see scripts/aacr_index/README.md)."
        )

    # Count pass
    total_lines = 0
    indexable = 0
    with units_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            total_lines += 1
            if is_indexable(json.loads(line)):
                indexable += 1

    to_load = indexable if limit is None else min(indexable, limit)
    summary: Dict[str, Any] = {
        "units_path": str(units_path),
        "collection": collection,
        "total_lines": total_lines,
        "indexable": indexable,
        "to_load": to_load,
        "batch_size": batch_size,
        "dry_run": dry_run,
        "embed_model": _embed_model_name(),
        "local_path": local_path,
    }
    logger.info(
        "JSONL %s — lines=%d indexable=%d loading=%d dry_run=%s",
        units_path,
        total_lines,
        indexable,
        to_load,
        dry_run,
    )

    if dry_run:
        # Mapping-only: no embedder / no network
        stats = upsert_batches(
            client=None,
            collection=collection,
            units=iter_units(units_path, indexable_only=True, limit=limit),
            model=None,
            batch_size=batch_size,
            dry_run=True,
        )
        summary.update(stats)
        summary["status"] = "dry_run_ok"
        return summary

    model = load_embedder()
    # Probe dim from a tiny encode
    probe = embed_texts(model, ["dimension probe"])[0]
    vector_size = len(probe)

    client = make_qdrant_client(local_path=local_path)
    try:
        if recreate:
            try:
                client.delete_collection(collection)
                logger.info("Deleted existing collection %s", collection)
            except Exception as exc:
                logger.info("delete_collection skipped: %s", exc)

        ensure_collection(client, collection, vector_size)
        stats = upsert_batches(
            client,
            collection,
            iter_units(units_path, indexable_only=True, limit=limit),
            model,
            batch_size=batch_size,
            dry_run=False,
        )
        summary.update(stats)
        summary["vector_size"] = vector_size

        try:
            info = client.get_collection(collection)
            summary["collection_points"] = getattr(info, "points_count", None)
        except Exception as exc:
            summary["collection_points_error"] = str(exc)

        summary["status"] = "upserted"
        return summary
    finally:
        # Embedded local storage locks the path; always release for smoke/_retrieve.
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception as exc:
                logger.debug("Qdrant client close: %s", exc)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "--units",
        type=Path,
        default=_REPO_ROOT / "data" / "aacr_2026" / "embeddings" / "all_units.jsonl",
        help="Path to all_units.jsonl (or type-split JSONL)",
    )
    p.add_argument("--collection", default=AACR_COLLECTION)
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    p.add_argument("--limit", type=int, default=None, help="Max indexable units to upsert")
    p.add_argument("--dry-run", action="store_true", help="Map + count only; no embed/Qdrant")
    p.add_argument(
        "--local-path",
        default=None,
        help="Embedded Qdrant storage path (skips QDRANT_URL/API_KEY)",
    )
    p.add_argument("--recreate", action="store_true", help="Delete collection before create")
    p.add_argument("--receipt", type=Path, default=None, help="Write JSON receipt to this path")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        summary = run_load(
            args.units,
            collection=args.collection,
            batch_size=args.batch_size,
            limit=args.limit,
            dry_run=args.dry_run,
            local_path=args.local_path,
            recreate=args.recreate,
        )
    except Exception as exc:
        logger.error("Load failed: %s", exc)
        print(json.dumps({"status": "error", "error": str(exc)}, indent=2))
        return 1

    print(json.dumps(summary, indent=2))
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        logger.info("Wrote receipt %s", args.receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
