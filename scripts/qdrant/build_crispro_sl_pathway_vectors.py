#!/usr/bin/env python3
"""Build crispro_sl_pathway_units_v1 from SL feature store + bilinear MoA columns.

Indexes:
  - structural_domain_catalog gene anchors (19) + 5-layer pair summaries
  - 24 MoA class definitions with learned 8D W_MoA column weights
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from api.services.rag_pipeline import SL_VECTOR_COLLECTION, qdrant_hostname  # noqa: E402
from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER  # noqa: E402
from api.services.trials.moa_drug_mapper import MOA_24_CLASSES  # noqa: E402
from api.services.trials.vector_trial_search import deterministic_embedder_768  # noqa: E402

EXPECTED_PORTABLE_SHA = "1274e85222fbf8e8a3878e6a7bd0437e5bd2e52f01c03aab22399befda295ca0"
EXPECTED_FSTORE_SHA = "cf91fc2f68f58ba33a8ec77f070454d6a987fdfc2a23bbc38b57d42eec71a6f4"
EXPECTED_BILINEAR_SHA = "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"

EmbedderFn = Callable[[str], List[float]]
_NS = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _unit_id(kind: str, key: str) -> str:
    return str(uuid.uuid5(_NS, f"{kind}:{key}"))


def load_artifacts() -> Dict[str, Any]:
    models = _REPO / "api" / "resources" / "models"
    fstore_path = models / "sl_5layer_feature_store_v1.json"
    portable_path = models / "crispro_sl_ml_v1_portable.json"
    bilinear_path = (
        _REPO / "api" / "services" / "trials" / "models" / "crispro_8d_bilinear_decoder_v2.json"
    )
    for path, expected, label in (
        (fstore_path, EXPECTED_FSTORE_SHA, "feature_store"),
        (portable_path, EXPECTED_PORTABLE_SHA, "portable"),
        (bilinear_path, EXPECTED_BILINEAR_SHA, "bilinear"),
    ):
        got = _sha(path)
        if got != expected:
            raise RuntimeError(f"{label} SHA mismatch: expected {expected}, got {got}")
    return {
        "feature_store": json.loads(fstore_path.read_text(encoding="utf-8")),
        "portable": json.loads(portable_path.read_text(encoding="utf-8")),
        "bilinear": json.loads(bilinear_path.read_text(encoding="utf-8")),
        "shas": {
            "feature_store": EXPECTED_FSTORE_SHA,
            "portable": EXPECTED_PORTABLE_SHA,
            "bilinear": EXPECTED_BILINEAR_SHA,
        },
    }


def build_sl_pathway_records(artifacts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Public builder used by upsert scripts and the SL→trial bridge."""
    return build_units(artifacts or load_artifacts())


def build_units(artifacts: Dict[str, Any]) -> List[Dict[str, Any]]:
    fs = artifacts["feature_store"]
    bilinear = artifacts["bilinear"]
    portable = artifacts["portable"]
    units: List[Dict[str, Any]] = []

    catalog = fs.get("structural_domain_catalog") or {}
    anchors_meta = fs.get("anchors_meta") or {}
    pairs = fs.get("pairs") or {}
    feature_columns = fs.get("feature_columns") or []
    partners_meta = {
        (p.get("partner_id") if isinstance(p, dict) else None): p
        for p in (fs.get("partners_meta") or [])
        if isinstance(p, dict) and p.get("partner_id")
    }

    # LOAO OOF hint from portable parity block (if present)
    parity = portable.get("parity_verification") or {}
    oof_auroc = parity.get("loao_auroc") or parity.get("SL_Ensemble_LOAO_auroc")

    for gene, meta in catalog.items():
        am = anchors_meta.get(gene) or {}
        gene_pairs = pairs.get(gene) or {}
        pair_names = list(gene_pairs.keys())[:12]
        # Prefer first partner drug → MoA mapping for bridge aggregation
        moa_class = None
        moa_24d_slot = None
        if pair_names:
            partner = partners_meta.get(pair_names[0]) or {}
            drug = str(partner.get("drug_name") or pair_names[0].split("__")[0])
            try:
                from api.services.trials.moa_drug_mapper import map_drugs_to_moa24

                moa_w, _e, _m = map_drugs_to_moa24(drug)
                for cls, w in moa_w.items():
                    if float(w) > 0:
                        moa_class = cls
                        moa_24d_slot = cls
                        break
            except Exception:
                moa_class = None
        text = (
            f"SL anchor gene {gene}. Pathway={am.get('anchor_pathway')}. "
            f"Mode={am.get('anchor_mode')}. UniProt={(meta or {}).get('uniprot_id')}. "
            f"Feature columns ({len(feature_columns)}). "
            f"Example partners: {', '.join(pair_names)}. "
            f"LOAO OOF AUROC={oof_auroc}."
        )
        units.append(
            {
                "id": _unit_id("sl_anchor", gene),
                "text": text,
                "payload": {
                    "unit_kind": "sl_gene_anchor",
                    "gene_a": gene,
                    "gene_b": None,
                    "moa_class": moa_class,
                    "moa_24d_slot": moa_24d_slot,
                    "corpus": "crispro_sl_v1",
                    "indexable": True,
                    "anchor_pathway": am.get("anchor_pathway"),
                    "n_pairs": len(gene_pairs),
                    "partner_ids": pair_names,
                    "loao_oof_auroc": oof_auroc,
                },
            }
        )

    w_by = bilinear.get("W_MoA_by_axis_and_moa") or {}
    matrix = bilinear.get("W_MoA_matrix")
    for j, moa in enumerate(MOA_24_CLASSES):
        weights_8d = []
        if isinstance(matrix, list) and len(matrix) == 8:
            weights_8d = [float(matrix[i][j]) for i in range(8)]
        else:
            # fallback via by_axis map
            for ax in SIGNED_AXIS_ORDER:
                cell = (w_by.get(ax) or {}).get(moa)
                weights_8d.append(float(cell) if cell is not None else 0.0)
        axis_bits = ", ".join(f"{ax}={weights_8d[i]:.4f}" for i, ax in enumerate(SIGNED_AXIS_ORDER))
        text = (
            f"MoA class {moa} (24D column {j}). Learned signed-8D column weights: {axis_bits}. "
            f"Corpus crispro_8d_bilinear_decoder_v2."
        )
        units.append(
            {
                "id": _unit_id("moa24", moa),
                "text": text,
                "payload": {
                    "unit_kind": "moa_class_24d",
                    "gene_a": None,
                    "gene_b": None,
                    "moa_class": moa,
                    "corpus": "crispro_sl_v1",
                    "indexable": True,
                    "learned_signed_8d_column": {
                        ax: weights_8d[i] for i, ax in enumerate(SIGNED_AXIS_ORDER)
                    },
                },
            }
        )
    return units


def ensure_collection(client, collection: str = SL_VECTOR_COLLECTION) -> None:
    from qdrant_client.http import models as qmodels

    try:
        client.get_collection(collection)
        return
    except Exception:
        pass
    client.create_collection(
        collection_name=collection,
        vectors_config=qmodels.VectorParams(size=768, distance=qmodels.Distance.COSINE),
    )
    for field_name, schema in (
        ("unit_kind", qmodels.PayloadSchemaType.KEYWORD),
        ("gene_a", qmodels.PayloadSchemaType.KEYWORD),
        ("gene_b", qmodels.PayloadSchemaType.KEYWORD),
        ("moa_class", qmodels.PayloadSchemaType.KEYWORD),
        ("corpus", qmodels.PayloadSchemaType.KEYWORD),
        ("indexable", qmodels.PayloadSchemaType.BOOL),
    ):
        try:
            client.create_payload_index(
                collection_name=collection, field_name=field_name, field_schema=schema
            )
        except Exception:
            pass


def upsert_sl_units(
    client,
    *,
    embedder: Optional[EmbedderFn] = None,
    collection: str = SL_VECTOR_COLLECTION,
) -> Dict[str, Any]:
    from qdrant_client.http import models as qmodels

    artifacts = load_artifacts()
    units = build_units(artifacts)
    embed = embedder or deterministic_embedder_768
    ensure_collection(client, collection)
    points = []
    for u in units:
        vec = embed(u["text"])
        payload = dict(u["payload"])
        payload["text"] = u["text"]
        points.append(qmodels.PointStruct(id=u["id"], vector=vec, payload=payload))
    client.upsert(collection_name=collection, points=points)
    n_anchors = sum(1 for u in units if u["payload"]["unit_kind"] == "sl_gene_anchor")
    n_moa = sum(1 for u in units if u["payload"]["unit_kind"] == "moa_class_24d")
    return {
        "collection": collection,
        "upserted": len(points),
        "sl_gene_anchors": n_anchors,
        "moa_classes": n_moa,
        "shas": artifacts["shas"],
    }


def _make_client(memory: bool = False):
    from qdrant_client import QdrantClient

    if memory:
        return QdrantClient(":memory:", check_compatibility=False)
    url = os.getenv("QDRANT_URL") or ""
    key = os.getenv("QDRANT_API_KEY") or ""
    if not url or not key:
        raise RuntimeError("QDRANT_URL and QDRANT_API_KEY required for cloud upsert")
    return QdrantClient(url=url, api_key=key, timeout=60.0, check_compatibility=False)


def run(memory: bool = False, use_mpnet: bool = False) -> Dict[str, Any]:
    t0 = time.time()
    client = _make_client(memory=memory)
    if use_mpnet:
        from api.services.trials.vector_trial_search import default_mpnet_embedder

        embedder = default_mpnet_embedder()
    else:
        embedder = deterministic_embedder_768
    summary = upsert_sl_units(client, embedder=embedder)
    # smoke retrieve
    from api.services.rag_pipeline import _qdrant_search

    q = embedder("MBD4 synthetic lethality BER glycosylase ATR WEE1")
    hits = _qdrant_search(
        client, collection_name=SL_VECTOR_COLLECTION, query_vector=q, limit=5
    )
    points = None
    try:
        info = client.get_collection(SL_VECTOR_COLLECTION)
        points = getattr(info, "points_count", None)
    except Exception:
        points = summary.get("upserted")
    return {
        "collection": SL_VECTOR_COLLECTION,
        "mode": "memory" if memory else "cloud",
        "qdrant_host": None if memory else qdrant_hostname(),
        "qdrant_api_key_present": bool(os.getenv("QDRANT_API_KEY")) and not memory,
        "qdrant_api_key_length": (len(os.getenv("QDRANT_API_KEY") or "") if not memory else 0),
        "upsert": summary,
        "points_count": points,
        "smoke_hit_count": len(list(hits)),
        "smoke_top_kinds": [
            (getattr(h, "payload", None) or {}).get("unit_kind") for h in list(hits)[:5]
        ],
        "embedder": "all-mpnet-base-v2" if use_mpnet else "deterministic_sha256_768",
        "elapsed_sec": round(time.time() - t0, 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--memory", action="store_true")
    ap.add_argument("--mpnet", action="store_true")
    ap.add_argument("--json-out", type=str, default="")
    args = ap.parse_args()
    memory = args.memory or not (os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY"))
    result = run(memory=memory, use_mpnet=args.mpnet)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if int(result.get("points_count") or 0) < 24:
        sys.exit(2)


if __name__ == "__main__":
    main()
