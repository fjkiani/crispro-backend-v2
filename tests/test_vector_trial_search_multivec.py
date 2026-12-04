"""Multivec clinical trial search: upsert, zero-patient invariant, ranker parity."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER
from api.services.trials.vector_trial_search import (
    TRIAL_VECTOR_COLLECTION,
    assert_mechanism_parity_with_ranker,
    deterministic_embedder_768,
    upsert_compiled_trials,
    vector_search_trials,
)


@pytest.fixture(scope="module")
def memory_trials_client():
    client = QdrantClient(":memory:")
    summary = upsert_compiled_trials(client, embedder=deterministic_embedder_768)
    assert summary["upserted"] == 609
    return client


def test_upsert_609_named_vectors(memory_trials_client):
    info = memory_trials_client.get_collection(TRIAL_VECTOR_COLLECTION)
    assert info.points_count == 609


def test_zero_patient_base_dot_invariant(memory_trials_client):
    zero = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    out = vector_search_trials(
        memory_trials_client,
        patient_8d=zero,
        query=None,
        subgate_24d=None,
        top_k=609,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
    )
    assert out["zero_patient_base_dot_invariant_ok"] is True
    assert out["scanned"] == 609
    assert all(r["base_dot"] == 0.0 for r in out["ranked"])
    assert all(r["match_score"] == 0.0 for r in out["ranked"])


def test_mechanism_parity_with_moa_609_ranker(memory_trials_client):
    p = {
        "d1_ddr_rs": 0.72,
        "d2_hibernation_sen": 0.18,
        "d3_rtk_egfr_addiction": 0.10,
        "d4_ras_raf_oncogenic": 0.08,
        "d5_io_effector": 0.22,
        "d6_stroma_myeloid_barrier": 0.35,
        "d7_surface_adc_payload": 0.68,
        "d8_angio_metabolic_safety": 0.40,
    }
    parity = assert_mechanism_parity_with_ranker(memory_trials_client, p)
    assert parity["native_using"] == "mechanism_8d"
    assert parity["parity_ok"] is True
    assert parity["max_abs_diff"] <= 1e-6
    assert parity["n_compared"] == 609

    # Pure mechanism mode: match_score == base_dot from native Qdrant DOT
    out = vector_search_trials(
        memory_trials_client,
        patient_8d=p,
        query=None,
        subgate_24d=None,
        top_k=50,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
    )
    assert out.get("native_qdrant_dot") is True
    for r in out["ranked"]:
        assert abs(r["match_score"] - r["base_dot"]) < 1e-12
        assert r.get("score_source") == "qdrant_native_named_vector"


def test_vector_search_does_not_call_scroll(memory_trials_client, monkeypatch):
    """Regression: mechanism/moa scores must come from named-vector search, not scroll."""
    calls = {"scroll": 0}

    real_scroll = memory_trials_client.scroll

    def boom(*args, **kwargs):
        calls["scroll"] += 1
        raise AssertionError("client.scroll must not be used for mechanism/moa scoring")

    monkeypatch.setattr(memory_trials_client, "scroll", boom)
    p = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    p["d1_ddr_rs"] = 1.0
    out = vector_search_trials(
        memory_trials_client,
        patient_8d=p,
        subgate_24d=[0.0] * 23 + [1.0],
        top_k=10,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
    )
    assert calls["scroll"] == 0
    assert out["native_qdrant_dot"] is True
    assert out["ranked_count"] == 10
    # silence unused
    del real_scroll


def test_non_therapeutic_and_hard_block_filters(memory_trials_client):
    p = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    p["d1_ddr_rs"] = 1.0
    filtered = vector_search_trials(
        memory_trials_client,
        patient_8d=p,
        top_k=609,
        exclude_non_therapeutic=True,
        exclude_hard_blocked=True,
    )
    assert all(r["non_therapeutic_intervention"] is False for r in filtered["ranked"])
    assert all(r["hard_blocked"] is False for r in filtered["ranked"])
    assert filtered["scanned"] < 609


def test_fastapi_trials_vector_search_memory_route():
    from fastapi import FastAPI

    from api.routers import rag as rag_router

    app = FastAPI()
    app.include_router(rag_router.router)
    client = TestClient(app)
    resp = client.post(
        "/api/rag/trials/vector-search",
        json={
            "memory": True,
            "patient_8d": {ax: 0.0 for ax in SIGNED_AXIS_ORDER},
            "top_k": 10,
            "exclude_non_therapeutic": False,
            "exclude_hard_blocked": False,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "memory"
    assert body["zero_patient_base_dot_invariant_ok"] is True
    assert all(r["base_dot"] == 0.0 for r in body["ranked"])
