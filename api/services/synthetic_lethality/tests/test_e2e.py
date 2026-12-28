"""
E2E / in-process API tests for Synthetic Lethality (v3 contract).

HTTP tests use ASGI transport (no live server). Orchestrator tests import the app package.
"""
import pytest
import httpx

SL_ENGINE = "sl_v3_five_layer_matrix_bridge:v4.3.1"


@pytest.fixture
def asgi_client():
    from api.main import app

    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_api_endpoint(asgi_client):
    """POST /api/agents/synthetic_lethality returns v3-shaped JSON."""
    response = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json={
            "disease": "ovarian_cancer",
            "mutations": [
                {
                    "gene": "BRCA1",
                    "hgvs_p": "p.C61G",
                    "consequence": "stop_gained",
                    "chrom": "17",
                    "pos": 43044295,
                    "ref": "T",
                    "alt": "G",
                }
            ],
            "options": {
                "model_id": "evo2_7b",
                "include_explanations": False,
                "explanation_audience": "clinician",
            },
        },
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert "synthetic_lethality_detected" in data
    assert "essentiality_scores" in data
    assert "broken_pathways" in data
    assert "recommended_drugs" in data
    assert "gating" in data
    assert "evidence_matrix" in data
    assert "evo2_used" in data
    assert isinstance(data["evo2_used"], bool)
    prov = data.get("provenance") or {}
    if data["evo2_used"] is True:
        evo2 = prov.get("evo2")
        assert isinstance(evo2, dict), "evo2_used True requires provenance.evo2 dict"
        assert (
            "patient_variant_scoring_attempts" in evo2
            or "patientVariantScoringAttempts" in evo2
        )
    assert prov.get("engine") == SL_ENGINE
    assert "BRCA1" in (data["gating"].get("request_genes") or [])
    assert len(data["essentiality_scores"]) >= 1
    assert data["synthetic_lethality_detected"] == (len(data["recommended_drugs"]) > 0)
    em = data.get("evidence_matrix") or {}
    assert isinstance(em, dict)
    assert "rows" in em


@pytest.mark.asyncio
async def test_api_health_check(asgi_client):
    response = await asgi_client.get("/api/agents/synthetic_lethality/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["agent"] == "SyntheticLethalityAgent"


@pytest.mark.asyncio
async def test_api_sl_agent_timeout_fail_closed(monkeypatch, asgi_client):
    """Direct SL endpoint must not hang unbounded; timeout returns explicit 504."""
    import asyncio
    import api.routers.agents as agents_router

    class _SlowAgent:
        def __init__(self, *_args, **_kwargs):
            pass

        async def analyze(self, _request):
            await asyncio.sleep(60)

    monkeypatch.setenv("AYESHA_BUNDLE_SL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setattr(agents_router, "SyntheticLethalityAgent", _SlowAgent)

    response = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json={"mutations": [{"gene": "BRCA1", "hgvs_p": "p.C61G"}]},
    )
    assert response.status_code == 504, response.text
    detail = response.json().get("detail")
    if isinstance(detail, dict):
        assert "synthetic_lethality_timeout" in detail.get("error", "")
        assert (detail.get("provenance") or {}).get("status") == "timeout"
    else:
        assert "timeout" in str(detail).lower()


@pytest.mark.asyncio
async def test_api_error_handling(monkeypatch, asgi_client):
    # Cold DepMap/offline CI can exceed the production 120s budget; widen only in this test.
    monkeypatch.setenv("AYESHA_BUNDLE_SL_TIMEOUT_SECONDS", "600")
    # Missing mutations → 400
    r = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json={"disease": "ovarian_cancer"},
    )
    assert r.status_code == 400

    r2 = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json={"disease": "ovarian_cancer", "mutations": []},
    )
    assert r2.status_code == 400

    # Disease optional when mutations present — should not 400
    r3 = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json={"mutations": [{"gene": "BRCA1", "hgvs_p": "p.C61G"}]},
    )
    assert r3.status_code == 200


@pytest.mark.asyncio
async def test_orchestrator_integration():
    from api.services.orchestrator.orchestrator import Orchestrator
    from api.services.orchestrator.state import PatientState

    orchestrator = Orchestrator()

    state = PatientState(
        patient_id="TEST-PT-001",
        disease="ovarian_cancer",
        mutations=[
            {
                "gene": "BRCA1",
                "hgvs_p": "p.C61G",
                "consequence": "stop_gained",
                "chrom": "17",
                "pos": 43044295,
                "ref": "T",
                "alt": "G",
            }
        ],
    )

    state = await orchestrator._run_synthetic_lethality_phase(state)

    assert state.synthetic_lethality_result is not None
    result = state.synthetic_lethality_result

    assert "synthetic_lethality_detected" in result
    assert "essentiality_scores" in result
    assert len(result["essentiality_scores"]) >= 1
    assert "BRCA1" in (result.get("gating") or {}).get("request_genes", [])
    assert result["synthetic_lethality_detected"] == (len(result.get("recommended_drugs") or []) > 0)

    executions = [e for e in state.agent_executions if e.agent_id == "synthetic_lethality"]
    assert len(executions) > 0
    assert executions[0].status == "complete"


@pytest.mark.asyncio
async def test_orchestrator_two_mutations_v3_gating():
    """Orchestrator SL phase: both query genes appear in gating.request_genes (v3 contract)."""
    from api.services.orchestrator.orchestrator import Orchestrator
    from api.services.orchestrator.state import PatientState

    orchestrator = Orchestrator()

    state = PatientState(
        patient_id="TEST-PT-002",
        disease="ovarian_cancer",
        mutations=[
            {
                "gene": "BRCA1",
                "hgvs_p": "p.C61G",
                "consequence": "stop_gained",
            },
            {
                "gene": "TP53",
                "hgvs_p": "p.R175H",
                "consequence": "missense_variant",
            },
        ],
    )

    state = await orchestrator._run_synthetic_lethality_phase(state)
    assert state.synthetic_lethality_result is not None

    result = state.synthetic_lethality_result
    req = {g.upper() for g in (result.get("gating") or {}).get("request_genes") or []}
    assert "BRCA1" in req
    assert "TP53" in req
    assert len(result["essentiality_scores"]) >= 1
    assert result.get("provenance", {}).get("engine") == SL_ENGINE
    evo_used = result.get("evo2_used")
    assert isinstance(evo_used, bool)
    prov = result.get("provenance") or {}
    if evo_used:
        assert isinstance(prov.get("evo2"), dict)
        assert prov["evo2"].get("evo2_used") is True
    assert result["synthetic_lethality_detected"] == (len(result.get("recommended_drugs") or []) > 0)
