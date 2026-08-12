import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import sl_therapy_bridge as endpoint


async def healthy_sl_bundle(*args, **kwargs):
    return {
        "synthetic_lethality_detected": True,
        "recommended_drugs": [],
        "essentiality_scores": [],
        "broken_pathways": [],
        "essential_pathways": [],
        "provenance": {"status": "success", "engine": "synthetic_lethality"},
    }


def client(monkeypatch):
    monkeypatch.setenv("ONCOLOGY_ARBITER_BRIDGE_KEY", "test-secret")
    monkeypatch.setattr(endpoint, "_run_sl_bundle", healthy_sl_bundle)
    app = FastAPI()
    app.include_router(endpoint.router)
    return TestClient(app, raise_server_exceptions=False)


def request(gene, drug, moa):
    return {
        "disease": "non-small cell lung cancer",
        "cancer_type": "nsclc",
        "mutations": [{"gene": gene, "hgvs_p": "test-variant"}],
        "ranked_drugs": [{"name": drug, "moa": moa, "efficacy_score": 0.9}],
    }


def test_bridge_requires_configured_secret(monkeypatch):
    monkeypatch.delenv("ONCOLOGY_ARBITER_BRIDGE_KEY", raising=False)
    app = FastAPI()
    app.include_router(endpoint.router)
    response = TestClient(app).post("/api/ayesha/therapy-fit/sl-bridge", json=request("EGFR", "osimertinib", "EGFR TKI"))
    assert response.status_code == 503
    assert response.json()["detail"] == "bridge_auth_not_configured"


def test_bridge_rejects_invalid_secret(monkeypatch):
    test_client = client(monkeypatch)
    response = test_client.post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "wrong"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert response.status_code == 401


def test_egfr_mutant_egfr_tki_is_allowed(monkeypatch):
    response = client(monkeypatch).post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["bridge_version"] == "v3.1"
    assert body["policy_overlays"][0]["policy_decision"] == "ALLOW"
    assert body["provenance"]["authenticated"] is True
    assert body["provenance"]["interpretation"].endswith("not_treatment_benefit")


def test_kras_mutant_egfr_tki_is_disallowed(monkeypatch):
    response = client(monkeypatch).post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("KRAS", "erlotinib", "EGFR TKI"),
    )
    assert response.status_code == 200
    overlay = response.json()["policy_overlays"][0]
    assert overlay["policy_decision"] == "DISALLOW"
    assert "DOWNSTREAM_DRIVER_MISMATCH" in overlay["policy_flags"]


def test_pten_null_mtor_is_warn(monkeypatch):
    response = client(monkeypatch).post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("PTEN", "everolimus", "mTOR inhibitor"),
    )
    assert response.status_code == 200
    overlay = response.json()["policy_overlays"][0]
    assert overlay["policy_decision"] == "WARN"
    assert "FEEDBACK_LOOP_TRAP_AKT" in overlay["policy_flags"]


def test_total_mutation_limit(monkeypatch):
    payload = request("EGFR", "osimertinib", "EGFR TKI")
    payload["mutations"] = [{"gene": f"G{i}"} for i in range(endpoint.MAX_MUTATIONS + 1)]
    response = client(monkeypatch).post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=payload,
    )
    assert response.status_code == 422
    assert "64" in response.json()["detail"]


def test_timeout_and_engine_failure_remain_isolated(monkeypatch):
    test_client = client(monkeypatch)

    async def slow(*args, **kwargs):
        await asyncio.sleep(0.02)
        return await healthy_sl_bundle()

    monkeypatch.setattr(endpoint, "_run_sl_bundle", slow)
    monkeypatch.setenv("SL_BRIDGE_TIMEOUT_SECONDS", "0.001")
    failed = test_client.post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert failed.status_code == 504
    assert failed.json()["detail"]["code"] == "sl_bridge_timeout"

    monkeypatch.setattr(endpoint, "_run_sl_bundle", healthy_sl_bundle)
    monkeypatch.setenv("SL_BRIDGE_TIMEOUT_SECONDS", "1")
    recovered = test_client.post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert recovered.status_code == 200


def test_engine_error_is_typed_and_process_survives(monkeypatch):
    test_client = client(monkeypatch)

    async def failed_engine(*args, **kwargs):
        return {"error": "not hydrated", "code": "data_not_hydrated", "provenance": {"status": "data_not_hydrated"}}

    monkeypatch.setattr(endpoint, "_run_sl_bundle", failed_engine)
    failed = test_client.post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert failed.status_code == 502
    assert failed.json()["detail"]["code"] == "sl_bridge_failed"

    monkeypatch.setattr(endpoint, "_run_sl_bundle", healthy_sl_bundle)
    recovered = test_client.post(
        "/api/ayesha/therapy-fit/sl-bridge",
        headers={"X-Oncology-Bridge-Key": "test-secret"},
        json=request("EGFR", "osimertinib", "EGFR TKI"),
    )
    assert recovered.status_code == 200
