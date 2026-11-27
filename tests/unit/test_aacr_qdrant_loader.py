"""
Unit tests for AACR → Qdrant Phase 0 loader mapping.

Uses mocked Qdrant; no live network / embed model required for core asserts.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.aacr_index.load_units_to_qdrant import (
    AACR_COLLECTION,
    CORPUS_TAG,
    build_payload,
    is_indexable,
    iter_units,
    run_load,
    stable_point_id,
    unit_to_point_parts,
    upsert_batches,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "aacr_units_sample.jsonl"


def _load_fixture_units():
    units = []
    with FIXTURE.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                units.append(json.loads(line))
    return units


def test_fixture_exists_and_has_indexable_and_skipped():
    units = _load_fixture_units()
    assert len(units) >= 3
    assert any(is_indexable(u) for u in units)
    assert any(not is_indexable(u) for u in units)


def test_stable_point_id_is_uuid_and_deterministic():
    a = stable_point_id("clinical_fact", "talk::a::1", "ORR 57%")
    b = stable_point_id("clinical_fact", "talk::a::1", "ORR 57%")
    c = stable_point_id("clinical_fact", "talk::a::1", "ORR 58%")
    assert a == b
    assert a != c
    # UUID canonical form
    assert a.count("-") == 4
    assert len(a.replace("-", "")) == 32


def test_stable_point_id_not_python_hash():
    """Builtin hash() is seed-dependent; our ids must come from hashlib."""
    pid = stable_point_id("t", "id", "text")
    # Python hash of same triple is an int and unstable across processes —
    # just assert our id is a hex-ish UUID string, not an int cast.
    assert isinstance(pid, str)
    int(pid.replace("-", ""), 16)  # parses as hex


def test_build_payload_shape_for_retrieve():
    units = [u for u in _load_fixture_units() if is_indexable(u)]
    gold = next(u for u in units if u["unit_type"] == "clinical_fact")
    payload = build_payload(gold)
    assert payload["text"] == gold["text"]
    assert payload["unit_id"] == gold["id"]
    assert payload["unit_type"] == "clinical_fact"
    assert payload["talk_id"] == gold["talk_id"]
    assert payload["corpus"] == CORPUS_TAG
    assert payload["source"] == gold["source"]
    assert payload["indexable"] is True
    # Flattened metadata present
    assert "join_status" in payload
    assert "speaker" in payload


def test_iter_units_filters_indexable_only():
    all_units = list(iter_units(FIXTURE, indexable_only=False))
    indexable = list(iter_units(FIXTURE, indexable_only=True))
    assert len(all_units) > len(indexable)
    assert all(is_indexable(u) for u in indexable)


def test_dry_run_load_counts(tmp_path):
    receipt = tmp_path / "dry.json"
    summary = run_load(FIXTURE, dry_run=True)
    assert summary["status"] == "dry_run_ok"
    assert summary["collection"] == AACR_COLLECTION
    assert summary["indexable"] == summary["upserted"]
    assert summary["indexable"] >= 2
    # non-indexable excluded
    raw = len(_load_fixture_units())
    assert summary["total_lines"] == raw
    assert summary["indexable"] < raw


def test_upsert_batches_mocked_qdrant():
    indexable = [u for u in _load_fixture_units() if is_indexable(u)]
    client = MagicMock()
    model = MagicMock()
    # one vector per text; dim=4 stub
    model.encode.return_value = [[0.1, 0.2, 0.3, 0.4] for _ in indexable]

    with patch("scripts.aacr_index.load_units_to_qdrant.embed_texts") as emb:
        emb.side_effect = lambda _m, texts: [[0.1] * 4 for _ in texts]
        stats = upsert_batches(
            client,
            AACR_COLLECTION,
            indexable,
            model,
            batch_size=2,
            dry_run=False,
        )

    assert stats["upserted"] == len(indexable)
    assert client.upsert.called
    # Point ids stable UUID strings
    call_kw = client.upsert.call_args
    points = call_kw.kwargs.get("points") or call_kw[1].get("points")
    assert points
    for pt in points:
        assert isinstance(pt.id, str)
        assert pt.payload["corpus"] == CORPUS_TAG
        assert "text" in pt.payload


def test_unit_to_point_parts_roundtrip():
    unit = next(u for u in _load_fixture_units() if is_indexable(u))
    pid, payload, text = unit_to_point_parts(unit)
    assert text == unit["text"]
    assert pid == stable_point_id(unit["unit_type"], unit["talk_id"], unit["text"])
    assert payload["text"] == text


def test_qdrant_search_shim_query_points():
    """RAGPipeline._retrieve must work when client.search is absent (qdrant-client 1.12+)."""
    pytest.importorskip("qdrant_client")
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qm

    from api.services.rag_pipeline import _qdrant_search

    client = QdrantClient(":memory:")
    client.create_collection(
        "shim_test",
        vectors_config=qm.VectorParams(size=3, distance=qm.Distance.COSINE),
    )
    client.upsert(
        "shim_test",
        points=[qm.PointStruct(id=1, vector=[1.0, 0.0, 0.0], payload={"text": "alk orr"})],
    )
    hits = _qdrant_search(
        client,
        collection_name="shim_test",
        query_vector=[1.0, 0.0, 0.0],
        limit=1,
    )
    assert len(hits) == 1
    assert hits[0].payload["text"] == "alk orr"
