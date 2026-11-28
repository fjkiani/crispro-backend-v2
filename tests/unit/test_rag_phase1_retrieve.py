"""Phase-1 RAG retrieve: query_points compat, payload filters, /api/rag/search."""
from __future__ import annotations

from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient


class _FakeHit:
    def __init__(self, score: float, payload: Dict[str, Any]):
        self.score = score
        self.payload = payload


class _FakeQdrant:
    def __init__(self):
        self.calls: List[Dict[str, Any]] = []

    def query_points(self, **kwargs):
        self.calls.append({"api": "query_points", **kwargs})
        return type(
            "Resp",
            (),
            {
                "points": [
                    _FakeHit(
                        0.91,
                        {
                            "text": "ORR 57% ALK NSCLC",
                            "unit_type": "clinical_fact",
                            "corpus": "aacr_2026",
                            "indexable": True,
                            "talk_id": "talk-1",
                        },
                    )
                ]
            },
        )()

    # Intentionally NO search() — forces query_points path.


def test_qdrant_search_falls_back_to_query_points_and_applies_filter():
    from api.services.rag_pipeline import _qdrant_search, build_payload_filter

    client = _FakeQdrant()
    filt = build_payload_filter({"unit_type": "clinical_fact", "indexable": True, "bogus": 1})
    hits = _qdrant_search(
        client,
        collection_name="aacr_2026_units",
        query_vector=[0.1] * 8,
        limit=3,
        query_filter=filt,
    )
    assert len(hits) == 1
    assert client.calls[0]["api"] == "query_points"
    assert client.calls[0]["collection_name"] == "aacr_2026_units"
    assert client.calls[0]["query_filter"] is not None
    # bogus key stripped
    must = client.calls[0]["query_filter"].must
    keys = [c.key for c in must]
    assert "unit_type" in keys and "indexable" in keys and "bogus" not in keys


def test_retrieve_filter_keys_cover_aacr_trial_sl():
    from api.services.rag_pipeline import RETRIEVE_FILTER_KEYS

    for k in (
        "unit_type",
        "nct_id",
        "hgsoc_eligible",
        "hard_blocked",
        "unit_kind",
        "gene_a",
        "moa_class",
        "corpus",
    ):
        assert k in RETRIEVE_FILTER_KEYS


def test_health_and_config_expose_aacr_trial_sl_collections():
    from api.services.rag_pipeline import (
        AACR_COLLECTIONS,
        SL_VECTOR_COLLECTION,
        TRIAL_VECTOR_COLLECTION,
        get_pipeline,
    )

    # reset singleton
    import api.services.rag_pipeline as rp

    rp._pipeline = None
    h = get_pipeline().health()
    assert "aacr_2026_units" in h["aacr_collections"]
    assert h["trial_vector_collection"] == TRIAL_VECTOR_COLLECTION
    assert h["sl_vector_collection"] == SL_VECTOR_COLLECTION
    assert "qdrant_api_key_length" in h


def test_rag_search_route_retrieve_only_no_groq(monkeypatch):
    from api.services import rag_pipeline as rp

    rp._pipeline = None

    class StubPipeline:
        def retrieve_only(self, query, collections=None, filters=None, top_k=None, using=None):
            from api.services.rag_pipeline import RetrievedChunk

            return [
                RetrievedChunk(
                    collection=(collections or ["aacr_2026_units"])[0],
                    score=0.88,
                    text=f"hit for {query}",
                    metadata={"unit_type": "clinical_fact", "corpus": "aacr_2026"},
                )
            ]

        def health(self):
            return {
                "status": "degraded",
                "gen_model": "x",
                "judge_model": "x",
                "embed_model": "all-mpnet-base-v2",
                "collections": rp.COLLECTIONS,
                "aacr_collections": list(rp.AACR_COLLECTIONS),
                "trial_vector_collection": rp.TRIAL_VECTOR_COLLECTION,
                "sl_vector_collection": rp.SL_VECTOR_COLLECTION,
                "top_k": 5,
                "qdrant_configured": False,
                "qdrant_host": None,
                "qdrant_api_key_present": False,
                "qdrant_api_key_length": 0,
                "groq_configured": False,
                "retrieve_filter_keys": sorted(rp.RETRIEVE_FILTER_KEYS),
                "error": None,
            }

    monkeypatch.setattr(rp, "get_pipeline", lambda: StubPipeline())

    from fastapi import FastAPI

    from api.routers import rag as rag_router

    app = FastAPI()
    app.include_router(rag_router.router)
    client = TestClient(app)
    resp = client.post(
        "/api/rag/search",
        json={
            "query": "ORR 57% ALK",
            "collections": ["aacr_2026_units"],
            "filters": {"unit_type": "clinical_fact", "indexable": True},
            "top_k": 3,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hit_count"] == 1
    assert body["groq_required"] is False
    assert body["hits"][0]["text"].startswith("hit for")


def test_sl_pathway_retrieval_memory():
    from qdrant_client import QdrantClient

    from api.services.rag_pipeline import SL_VECTOR_COLLECTION, _qdrant_search
    from scripts.qdrant.build_crispro_sl_pathway_vectors import upsert_sl_units
    from api.services.trials.vector_trial_search import deterministic_embedder_768

    client = QdrantClient(":memory:")
    summary = upsert_sl_units(client, embedder=deterministic_embedder_768)
    assert summary["upserted"] >= 24
    assert summary["moa_classes"] == 24
    assert summary["sl_gene_anchors"] >= 19
    q = deterministic_embedder_768("MBD4 BER glycosylase synthetic lethality")
    hits = list(
        _qdrant_search(client, collection_name=SL_VECTOR_COLLECTION, query_vector=q, limit=5)
    )
    assert len(hits) >= 1
    kinds = {(h.payload or {}).get("unit_kind") for h in hits}
    assert kinds & {"sl_gene_anchor", "moa_class_24d"}
