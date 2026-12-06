#!/usr/bin/env python3
"""
Phase 0 smoke: prove one RAGPipeline._retrieve hit against aacr_2026_units.

Prefer live QDRANT_URL + QDRANT_API_KEY. If missing, optionally load a small
slice into embedded Qdrant (--local-path / --bootstrap-local) and inject the
client into RAGPipeline so the same `_retrieve` path is exercised.

Example (cloud):
  PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py \\
      --query "ORR 57% in ALK-positive NSCLC" \\
      --expect-talk-id 'a-john-iafrate-integrating-digital-pathology-and-molecular-pathology-for-next-ge::ifraty::1'

Example (local bootstrap when QDRANT_* absent):
  PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py \\
      --bootstrap-local --local-path /tmp/qdrant_aacr_smoke \\
      --units data/aacr_2026/embeddings/all_units.jsonl --limit 128
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.aacr_index.load_units_to_qdrant import (  # noqa: E402
    AACR_COLLECTION,
    run_load,
)

logger = logging.getLogger("aacr_index.smoke")

# Gold probe from aacr-2026 all_units.jsonl (clinical_fact, indexable=true)
DEFAULT_QUERY = "ORR 57% in ALK-positive NSCLC John Ifraty"
DEFAULT_EXPECT_TALK_ID = (
    "a-john-iafrate-integrating-digital-pathology-and-molecular-pathology-for-next-ge::ifraty::1"
)
DEFAULT_EXPECT_UNIT_TYPE = "clinical_fact"


def _qdrant_configured() -> bool:
    return bool(os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY"))


def _pipeline_with_optional_local(local_path: Optional[str]):
    from api.services.rag_pipeline import RAGPipeline
    from scripts.aacr_index.load_units_to_qdrant import make_qdrant_client

    pipeline = RAGPipeline()
    if local_path:
        client = make_qdrant_client(local_path=local_path)
        pipeline._qdrant = client  # inject — bypass URL/API_KEY gate
    return pipeline


def _write_bootstrap_slice(
    units_path: Path,
    out_path: Path,
    *,
    limit: int,
    expect_talk_id: Optional[str],
    expect_unit_type: Optional[str],
) -> Dict[str, Any]:
    """Build a small JSONL that always includes the gold probe when present.

    Full-corpus rank of the ALK clinical_fact is ~930, so a naive --limit 128
    would miss it. Prefer explicit expect_* match, then fill with other indexables.
    """
    import json as _json

    from scripts.aacr_index.load_units_to_qdrant import is_indexable

    gold: Optional[Dict[str, Any]] = None
    fillers: List[Dict[str, Any]] = []
    with units_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            unit = _json.loads(line)
            if not is_indexable(unit):
                continue
            if (
                gold is None
                and expect_talk_id
                and unit.get("talk_id") == expect_talk_id
                and (expect_unit_type is None or unit.get("unit_type") == expect_unit_type)
            ):
                gold = unit
                continue
            if len(fillers) < max(0, limit - 1):
                fillers.append(unit)

    selected = ([gold] if gold else []) + fillers
    if not selected:
        raise RuntimeError(f"No indexable units found in {units_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for unit in selected:
            fh.write(_json.dumps(unit, ensure_ascii=False) + "\n")

    return {
        "slice_path": str(out_path),
        "slice_count": len(selected),
        "gold_included": gold is not None,
        "gold_unit_id": (gold or {}).get("id"),
    }


def run_smoke(
    *,
    query: str,
    collections: Optional[List[str]] = None,
    expect_talk_id: Optional[str] = None,
    expect_unit_type: Optional[str] = None,
    local_path: Optional[str] = None,
    bootstrap_local: bool = False,
    units_path: Optional[Path] = None,
    limit: int = 64,
) -> Dict[str, Any]:
    collections = collections or [AACR_COLLECTION]
    mode = "cloud" if (_qdrant_configured() and not local_path) else "local_embedded"
    receipt: Dict[str, Any] = {
        "phase": "0",
        "goal": "one _retrieve hit against aacr_2026_units",
        "mode": mode,
        "query": query,
        "collections": collections,
        "expect_talk_id": expect_talk_id,
        "expect_unit_type": expect_unit_type,
        "qdrant_env_configured": _qdrant_configured(),
        "timestamp_unix": int(time.time()),
    }

    if mode == "local_embedded":
        if not local_path:
            local_path = "/tmp/qdrant_aacr_smoke"
        receipt["local_path"] = local_path
        if bootstrap_local:
            if units_path is None:
                units_path = (
                    _REPO_ROOT / "data" / "aacr_2026" / "embeddings" / "all_units.jsonl"
                )
            slice_path = Path(local_path).parent / "aacr_smoke_bootstrap_units.jsonl"
            slice_meta = _write_bootstrap_slice(
                units_path,
                slice_path,
                limit=limit,
                expect_talk_id=expect_talk_id,
                expect_unit_type=expect_unit_type,
            )
            receipt["bootstrap_slice"] = slice_meta
            load_summary = run_load(
                slice_path,
                collection=collections[0],
                limit=None,
                dry_run=False,
                local_path=local_path,
                recreate=True,
            )
            receipt["bootstrap_load"] = {
                k: load_summary.get(k)
                for k in (
                    "status",
                    "upserted",
                    "to_load",
                    "indexable",
                    "vector_size",
                    "collection_points",
                    "embed_model",
                )
            }
        elif not Path(local_path).exists():
            raise RuntimeError(
                f"Local Qdrant path {local_path} missing. Pass --bootstrap-local "
                "or set QDRANT_URL + QDRANT_API_KEY for cloud."
            )

    pipeline = _pipeline_with_optional_local(local_path if mode == "local_embedded" else None)
    t0 = time.time()
    hits = pipeline._retrieve(query, collections=collections)
    receipt["latency_ms"] = int((time.time() - t0) * 1000)
    receipt["hit_count"] = len(hits)
    receipt["hits"] = [
        {
            "collection": h.collection,
            "score": h.score,
            "text": (h.text or "")[:400],
            "unit_type": (h.metadata or {}).get("unit_type"),
            "talk_id": (h.metadata or {}).get("talk_id"),
            "unit_id": (h.metadata or {}).get("unit_id"),
            "corpus": (h.metadata or {}).get("corpus"),
        }
        for h in hits[:5]
    ]

    ok = len(hits) > 0
    top = hits[0] if hits else None
    if top and expect_unit_type:
        ok = ok and (top.metadata or {}).get("unit_type") == expect_unit_type
    if top and expect_talk_id:
        ok = ok and (top.metadata or {}).get("talk_id") == expect_talk_id

    # Softer pass: if expect_* set but top misses, accept any hit that matches
    if not ok and hits and (expect_talk_id or expect_unit_type):
        for h in hits:
            meta = h.metadata or {}
            type_ok = (expect_unit_type is None) or meta.get("unit_type") == expect_unit_type
            talk_ok = (expect_talk_id is None) or meta.get("talk_id") == expect_talk_id
            if type_ok and talk_ok:
                ok = True
                receipt["matched_non_top"] = True
                break

    receipt["passed"] = bool(ok)
    receipt["status"] = "pass" if ok else "fail"
    if not hits:
        receipt["error"] = (
            "No hits. If QDRANT_* is unset, re-run with --bootstrap-local. "
            "If cloud is configured, ensure collection was loaded first."
        )
    return receipt


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--query", default=DEFAULT_QUERY)
    p.add_argument("--collection", default=AACR_COLLECTION)
    p.add_argument("--expect-talk-id", default=DEFAULT_EXPECT_TALK_ID)
    p.add_argument("--expect-unit-type", default=DEFAULT_EXPECT_UNIT_TYPE)
    p.add_argument("--local-path", default=None)
    p.add_argument(
        "--bootstrap-local",
        action="store_true",
        help="When QDRANT_* missing: embed+upsert a slice into --local-path then retrieve",
    )
    p.add_argument(
        "--units",
        type=Path,
        default=_REPO_ROOT / "data" / "aacr_2026" / "embeddings" / "all_units.jsonl",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=64,
        help="Bootstrap slice size (gold probe always included when found)",
    )
    p.add_argument(
        "--receipt",
        type=Path,
        default=_REPO_ROOT / "docs" / "proofs" / "aacr_qdrant_phase0_retrieve_receipt.json",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if not _qdrant_configured() and not args.bootstrap_local and not args.local_path:
        receipt = {
            "phase": "0",
            "status": "blocked_missing_qdrant_credentials",
            "passed": False,
            "qdrant_env_configured": False,
            "error": (
                "QDRANT_URL / QDRANT_API_KEY not set. "
                "Re-run with --bootstrap-local for embedded proof, or configure cloud Qdrant."
            ),
            "ops": {
                "dry_run": (
                    "PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py "
                    "--units data/aacr_2026/embeddings/all_units.jsonl --dry-run"
                ),
                "bootstrap_local": (
                    "PYTHONPATH=. python3 scripts/aacr_index/smoke_retrieve.py --bootstrap-local"
                ),
                "cloud_load": (
                    "export QDRANT_URL=… QDRANT_API_KEY=…; "
                    "PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py "
                    "--units data/aacr_2026/embeddings/all_units.jsonl"
                ),
            },
        }
        print(json.dumps(receipt, indent=2))
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        return 2

    try:
        receipt = run_smoke(
            query=args.query,
            collections=[args.collection],
            expect_talk_id=args.expect_talk_id or None,
            expect_unit_type=args.expect_unit_type or None,
            local_path=args.local_path,
            bootstrap_local=args.bootstrap_local or (
                not _qdrant_configured() and bool(args.local_path)
            ),
            units_path=args.units,
            limit=args.limit,
        )
    except Exception as exc:
        logger.exception("Smoke failed")
        receipt = {
            "phase": "0",
            "status": "error",
            "passed": False,
            "error": str(exc),
            "qdrant_env_configured": _qdrant_configured(),
        }
        print(json.dumps(receipt, indent=2))
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        return 1

    print(json.dumps(receipt, indent=2))
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    logger.info("Wrote receipt %s", args.receipt)
    return 0 if receipt.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
