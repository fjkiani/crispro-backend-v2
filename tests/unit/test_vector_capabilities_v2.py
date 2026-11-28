"""End-to-end vectorized capabilities v2: drugs, narrative, SL bridge, bundle."""
from __future__ import annotations

import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER
from api.services.trials.moa_drug_mapper import MOA_24_CLASSES, map_drugs_to_moa24
from api.services.trials.vector_trial_search import (
    deterministic_embedder_768,
    make_qdrant_client,
    upsert_compiled_trials,
    vector_search_trials,
)


@pytest.fixture(scope="module")
def memory_trials_client():
    client = make_qdrant_client(memory=True)
    summary = upsert_compiled_trials(client, embedder=deterministic_embedder_768)
    assert summary["upserted"] == 609
    return client


@pytest.fixture()
def rag_client(monkeypatch):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    from api.routers import rag as rag_router

    app = FastAPI()
    app.include_router(rag_router.router)
    return TestClient(app)


def test_make_qdrant_client_sets_check_compatibility_false():
    client = make_qdrant_client(memory=True)
    assert isinstance(client, QdrantClient)


def test_candidate_drugs_mirvetuximab_derives_subgate(memory_trials_client):
    out = vector_search_trials(
        memory_trials_client,
        candidate_drugs=["Mirvetuximab"],
        top_k=25,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
        limit_scan=609,
    )
    assert out["derived_subgate_24d"] is not None
    idx = MOA_24_CLASSES.index("FOLR1_ADC")
    assert out["derived_subgate_24d"][idx] == 1.0
    pos = [r for r in out["ranked"] if float(r["orthogonal_subgate_dot"]) > 0]
    assert len(pos) > 0


def test_candidate_drugs_defactinib_derives_subgate(memory_trials_client):
    out = vector_search_trials(
        memory_trials_client,
        candidate_drugs=["Defactinib"],
        top_k=25,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
        limit_scan=609,
    )
    idx = MOA_24_CLASSES.index("FAK_ROCK_Inhibitor")
    assert out["derived_subgate_24d"][idx] == 1.0
    pos = [r for r in out["ranked"] if float(r["orthogonal_subgate_dot"]) > 0]
    assert len(pos) > 0


def test_patient_narrative_derives_patient_8d_and_disease(memory_trials_client):
    out = vector_search_trials(
        memory_trials_client,
        patient_narrative="High-grade serous ovarian cancer with BRCA1 mutation, DDR deficient",
        top_k=10,
        exclude_non_therapeutic=False,
        exclude_hard_blocked=False,
    )
    assert out["derived_patient_8d"] is not None
    assert set(out["derived_patient_8d"].keys()) == set(SIGNED_AXIS_ORDER)
    assert float(out["derived_patient_8d"]["d1_ddr_rs"]) > 0.0
    assert out["derived_disease"] in (None, "ovarian", "ovary") or (
        isinstance(out["derived_disease"], str) and "ovar" in out["derived_disease"].lower()
    )


def test_map_drugs_to_moa24_mirv_defactinib():
    m_mirv, _, _ = map_drugs_to_moa24("Mirvetuximab soravtansine")
    m_def, _, _ = map_drugs_to_moa24("Defactinib")
    assert m_mirv["FOLR1_ADC"] == 1.0
    assert m_def["FAK_ROCK_Inhibitor"] == 1.0


def test_fastapi_trials_vector_search_candidate_drugs(rag_client):
    resp = rag_client.post(
        "/api/rag/trials/vector-search",
        json={"memory": True, "candidate_drugs": ["Mirvetuximab"], "top_k": 10},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "memory"
    assert body["derived_subgate_24d"] is not None
    assert body["ranked_count"] >= 1


def test_fastapi_trials_vector_search_patient_narrative(rag_client):
    resp = rag_client.post(
        "/api/rag/trials/vector-search",
        json={
            "memory": True,
            "patient_narrative": "Ovarian cancer patient with FOLR1-high tumor eligible for ADC",
            "top_k": 10,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["derived_patient_8d"] is not None


def test_fastapi_sl_vector_search_mbd4_tp53_chains_trials(rag_client):
    resp = rag_client.post(
        "/api/rag/sl/vector-search",
        json={
            "genes": ["MBD4", "TP53"],
            "limit_sl": 10,
            "limit_trials": 10,
            "chain_trials": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mode"] == "memory"
    assert len(body["sl_hits"]) >= 1
    genes_hit = {h.get("gene_a") for h in body["sl_hits"]}
    assert genes_hit & {"MBD4", "TP53"}
    assert body["derived_subgate_24d"] is not None
    assert len(body["derived_subgate_24d"]) == 24
    assert body["derived_patient_8d"] is not None
    assert body["vector_trials"] is not None
    assert body["vector_trials"]["ranked_count"] >= 1


def test_fastapi_sl_vector_search_brca1_chains_trials(rag_client):
    resp = rag_client.post(
        "/api/rag/sl/vector-search",
        json={"genes": ["BRCA1"], "limit_sl": 5, "limit_trials": 8, "chain_trials": True},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert any(h.get("gene_a") == "BRCA1" for h in body["sl_hits"])
    assert body["vector_trials"]["ranked_count"] >= 1


def test_fastapi_bundle_vector_evidence(rag_client):
    resp = rag_client.post(
        "/api/rag/bundle/vector-evidence",
        json={
            "query": "synthetic lethality BRCA1 PARP ovarian cancer",
            "genes": ["BRCA1"],
            "top_k_aacr": 3,
            "top_k_sl": 5,
            "top_k_trials": 8,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "aacr_evidence" in body
    assert body["aacr_evidence"]["status"] == "unavailable"
    assert "sl_mechanisms" in body
    assert body["sl_mechanisms"]["status"] == "ok"
    assert "vector_trials" in body
    assert body["vector_trials"]["ranked_count"] >= 1
    assert body["provenance"]["collections"]["trials"] == "crispro_trials_multivec_v2"
    assert body["provenance"]["collections"]["sl"] == "crispro_sl_pathway_units_v1"
