"""
Phase 1: AACR allow-list advertising + payload filters + retrieve-only search.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from api.services.rag_pipeline import (
    AACR_COLLECTIONS,
    COLLECTIONS,
    RAGPipeline,
    RETRIEVE_FILTER_KEYS,
    build_payload_filter,
)


def test_default_collections_remain_brenus_only():
    assert all(c.startswith("brenus_") for c in COLLECTIONS)
    assert "aacr_2026_units" not in COLLECTIONS


def test_aacr_collections_default_includes_units():
    assert "aacr_2026_units" in AACR_COLLECTIONS


def test_health_advertises_aacr_without_changing_default_scope():
    h = RAGPipeline().health()
    assert h["collections"] == COLLECTIONS
    assert h["aacr_collections"] == AACR_COLLECTIONS
    assert h["default_scope"] == "brenus"
    assert "unit_type" in h["retrieve_filter_keys"]


def test_build_payload_filter_none_and_unknown_keys():
    assert build_payload_filter(None) is None
    assert build_payload_filter({}) is None
    assert build_payload_filter({"not_allowed": "x"}) is None


def test_build_payload_filter_unit_type_and_indexable():
    pytest.importorskip("qdrant_client")
    f = build_payload_filter({"unit_type": "clinical_fact", "indexable": True})
    assert f is not None
    assert len(f.must) == 2


def test_build_payload_filter_match_any_list():
    pytest.importorskip("qdrant_client")
    f = build_payload_filter({"tumor_types": ["NSCLC", "breast cancer"]})
    assert f is not None
    assert len(f.must) == 1


def test_retrieve_passes_filter_to_qdrant_search():
    pipeline = RAGPipeline()
    pipeline._embed = MagicMock(return_value=[0.1, 0.2, 0.3])  # type: ignore[method-assign]
    client = MagicMock()
    pipeline._qdrant = client

    hit = SimpleNamespace(
        score=0.9,
        payload={"text": "ORR 57%", "unit_type": "clinical_fact", "indexable": True},
    )

    with patch("api.services.rag_pipeline._qdrant_search", return_value=[hit]) as search:
        chunks = pipeline._retrieve(
            "ALK ORR",
            collections=["aacr_2026_units"],
            filters={"unit_type": "clinical_fact", "indexable": True},
        )

    assert len(chunks) == 1
    assert chunks[0].metadata["unit_type"] == "clinical_fact"
    kwargs = search.call_args.kwargs
    assert kwargs["collection_name"] == "aacr_2026_units"
    assert kwargs["query_filter"] is not None


def test_search_retrieve_only_shape():
    pipeline = RAGPipeline()
    pipeline._retrieve = MagicMock(  # type: ignore[method-assign]
        return_value=[
            __import__("api.services.rag_pipeline", fromlist=["RetrievedChunk"]).RetrievedChunk(
                collection="aacr_2026_units",
                score=0.8,
                text="hit",
                metadata={"unit_type": "clinical_fact"},
            )
        ]
    )
    out = pipeline.search(
        "q",
        collections=["aacr_2026_units"],
        filters={"unit_type": "clinical_fact", "bogus": 1},
        top_k=3,
    )
    assert out["query"] == "q"
    assert out["collections"] == ["aacr_2026_units"]
    assert out["filters"] == {"unit_type": "clinical_fact"}
    assert len(out["citations"]) == 1
    assert "latency_ms" in out
    pipeline._retrieve.assert_called_once()
    assert pipeline._retrieve.call_args.kwargs["top_k"] == 3


def test_retrieve_filter_keys_allowlist():
    assert "unit_type" in RETRIEVE_FILTER_KEYS
    assert "join_status" in RETRIEVE_FILTER_KEYS
    assert "indexable" in RETRIEVE_FILTER_KEYS
