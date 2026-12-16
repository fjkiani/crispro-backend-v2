#!/usr/bin/env python3
"""Build / upsert crispro_trials_multivec_v2 into Qdrant (cloud or :memory:).

Never prints QDRANT_API_KEY. Reports host + point counts only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from api.services.rag_pipeline import TRIAL_VECTOR_COLLECTION, qdrant_hostname  # noqa: E402
from api.services.trials.vector_trial_search import (  # noqa: E402
    assert_mechanism_parity_with_ranker,
    default_mpnet_embedder,
    deterministic_embedder_768,
    upsert_compiled_trials,
    vector_search_trials,
)


def _make_client(memory: bool = False, url: Optional[str] = None, api_key: Optional[str] = None):
    from qdrant_client import QdrantClient

    if memory:
        return QdrantClient(":memory:", check_compatibility=False)
    url = url or os.getenv("QDRANT_URL") or ""
    api_key = api_key or os.getenv("QDRANT_API_KEY") or ""
    if not url or not api_key:
        raise RuntimeError("QDRANT_URL and QDRANT_API_KEY required for cloud upsert")
    return QdrantClient(url=url, api_key=api_key, timeout=60.0, check_compatibility=False)


def run(memory: bool = False, use_mpnet: bool = False) -> Dict[str, Any]:
    t0 = time.time()
    client = _make_client(memory=memory)
    embedder = default_mpnet_embedder() if use_mpnet else deterministic_embedder_768
    summary = upsert_compiled_trials(client, embedder=embedder)
    zero_p = [0.0] * 8
    z = vector_search_trials(
        client,
        patient_8d=zero_p,
        query=None,
        subgate_24d=None,
        top_k=609,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
    )
    parity = assert_mechanism_parity_with_ranker(
        client,
        {"d1_ddr_rs": 0.72, "d2_hibernation_sen": 0.18, "d3_rtk_egfr_addiction": 0.10,
         "d4_ras_raf_oncogenic": 0.08, "d5_io_effector": 0.22, "d6_stroma_myeloid_barrier": 0.35,
         "d7_surface_adc_payload": 0.68, "d8_angio_metabolic_safety": 0.40},
    )
    points = None
    try:
        info = client.get_collection(TRIAL_VECTOR_COLLECTION)
        points = getattr(info, "points_count", None)
    except Exception:
        points = summary.get("upserted")

    return {
        "collection": TRIAL_VECTOR_COLLECTION,
        "mode": "memory" if memory else "cloud",
        "qdrant_host": None if memory else qdrant_hostname(),
        "qdrant_api_key_present": bool(os.getenv("QDRANT_API_KEY")) and not memory,
        "qdrant_api_key_length": (len(os.getenv("QDRANT_API_KEY") or "") if not memory else 0),
        "upsert": summary,
        "points_count": points,
        "zero_patient_invariant_ok": z.get("zero_patient_base_dot_invariant_ok"),
        "zero_patient_all_base_dot_zero": all(abs(r["base_dot"]) < 1e-15 for r in z["ranked"]),
        "mechanism_parity": parity,
        "embedder": "all-mpnet-base-v2" if use_mpnet else "deterministic_sha256_768",
        "elapsed_sec": round(time.time() - t0, 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--memory", action="store_true", help="Use QdrantClient(':memory:')")
    ap.add_argument("--mpnet", action="store_true", help="Use real all-mpnet-base-v2 embeddings")
    ap.add_argument("--json-out", type=str, default="")
    args = ap.parse_args()
    memory = args.memory or not (os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY"))
    result = run(memory=memory, use_mpnet=args.mpnet)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if not result.get("zero_patient_all_base_dot_zero") or not result["mechanism_parity"].get("parity_ok"):
        sys.exit(2)


if __name__ == "__main__":
    main()
