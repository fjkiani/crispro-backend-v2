"""
v3 bridge contract: agent/consumer source-of-truth + live API spine.

Fixture `case_a_v3_bridge_contract.json` encodes the documented wire contract
(short matrix_axis_tiers keys, root primary_sl_gene, nested modalities shape).

Live `/api/agents/synthetic_lethality` may differ in incidental keys (e.g.
CandidateAxis.* tier labels, flags snake_case); spine tests assert semantics.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import httpx

SL_ENGINE = "sl_v3_five_layer_matrix_bridge:v4.3.1"
_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "case_a_v3_bridge_contract.json"
CASE_A_BODY = {
    "disease": "ovarian_cancer",
    "mutations": [
        {
            "gene": "MBD4",
            "consequence": "frameshift_variant",
            "chrom": "3",
            "pos": 129433949,
            "ref": "AT",
            "alt": "A",
            "hgvs_p": "p.K431Nfs*54",
        },
        {
            "gene": "TP53",
            "consequence": "missense_variant",
            "chrom": "17",
            "pos": 7674220,
            "ref": "C",
            "alt": "T",
            "build": "GRCh38",
            "hgvs_c": "c.743G>A",
            "hgvs_p": "p.R248Q",
        },
    ],
    "options": {
        "model_id": "evo2_1b",
        "include_explanations": False,
    },
}


def _load_fixture() -> dict:
    with _FIXTURE.open(encoding="utf-8") as f:
        return json.load(f)


def assert_sl_detection_matches_gated_drugs(payload: dict) -> None:
    """SL flag follows post-gating drug list, not evidence_matrix positivity alone."""
    drugs = payload.get("recommended_drugs") or []
    assert payload.get("synthetic_lethality_detected") == (len(drugs) > 0), (
        "synthetic_lethality_detected must align to gated recommended_drugs, "
        "not validated matrix axes alone"
    )


def test_case_a_v3_bridge_contract_fixture_spine():
    payload = _load_fixture()

    assert payload["primary_sl_gene"] == "MBD4"
    assert payload["gating"]["primary_sl_gene"] == "MBD4"
    assert "MBD4" in payload["gating"]["request_genes"]
    assert "TP53" in payload["gating"]["request_genes"]
    # Multi-gene partner list is normal; tests must not assume len == 1.
    assert len(payload["essentiality_scores"]) > 1
    assert payload["provenance"]["engine"] == SL_ENGINE
    assert "evidence_matrix" in payload
    assert isinstance(payload["evidence_matrix"], dict)
    assert "rows" in payload["evidence_matrix"]

    assert_sl_detection_matches_gated_drugs(payload)
    assert payload["recommended_drugs"] == []
    assert payload["synthetic_lethality_detected"] is False

    tiers = payload["gating"]["matrix_axis_tiers"]
    assert tiers["CYTIDINE_ANALOGS"] == "Validated SL therapeutic lever"

    cyt_row = next(
        (r for r in payload["evidence_matrix"]["rows"] if r.get("axis") == "cytidine_analogs"),
        None,
    )
    assert cyt_row is not None
    assert cyt_row.get("recommendation_tier") == "Validated SL therapeutic lever"


@pytest.fixture
def asgi_client():
    from api.main import app

    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_case_a_http_v3_bridge_contract_spine(asgi_client):
    """Live Case A (MBD4+TP53): request_genes, multi essentiality, SL vs empty drugs."""
    response = await asgi_client.post(
        "/api/agents/synthetic_lethality",
        json=CASE_A_BODY,
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["gating"]["primary_sl_gene"] == "MBD4"
    req = {g.upper() for g in (data.get("gating") or {}).get("request_genes") or []}
    assert "MBD4" in req
    assert "TP53" in req
    assert len(data.get("essentiality_scores") or []) >= 1
    assert data.get("provenance", {}).get("engine") == SL_ENGINE
    assert "evidence_matrix" in data and isinstance(data["evidence_matrix"], dict)
    assert "rows" in (data.get("evidence_matrix") or {})

    assert_sl_detection_matches_gated_drugs(data)

    rows = data["evidence_matrix"].get("rows") or []
    cyt = next((r for r in rows if r.get("axis") == "cytidine_analogs"), None)
    assert cyt is not None
    assert cyt.get("recommendation_tier") == "Validated SL therapeutic lever"

    tiers = (data.get("gating") or {}).get("matrix_axis_tiers") or {}
    validated_keys = [k for k, v in tiers.items() if v == "Validated SL therapeutic lever"]
    assert any("CYTIDINE" in k.upper() for k in validated_keys)
