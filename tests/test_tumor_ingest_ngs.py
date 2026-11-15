"""POST /api/tumor/ingest_ngs — kill HTTP 501; real NGS JSON + flat variant ingest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[3]
FIXTURE = REPO / ".cursor" / "ayesha" / "test_data" / "ayesha_tumor_ngs.json"


@pytest.fixture(scope="module")
def client():
    from api.main import app

    return TestClient(app)


def test_ingest_ngs_empty_payload_422(client: TestClient):
    r = client.post("/api/tumor/ingest_ngs", json={"report_source": "Foundation"})
    assert r.status_code == 422, r.text


def test_ingest_ngs_pdf_only_422(client: TestClient):
    r = client.post(
        "/api/tumor/ingest_ngs",
        json={"report_source": "Foundation", "report_file": "dGVzdA=="},
    )
    assert r.status_code == 422
    assert "PDF" in r.json()["detail"] or "report_json" in r.json()["detail"]


def test_ingest_ngs_flat_variant_list(client: TestClient):
    payload = {
        "report_source": "Foundation",
        "somatic_mutations": [
            {
                "gene": "TP53",
                "hgvs_p": "R248W",
                "chrom": "17",
                "pos": 7674220,
                "ref": "C",
                "alt": "T",
                "vaf": 0.42,
                "consequence": "missense",
            },
            {
                "gene": "BRCA1",
                "hgvs_p": "Q1756fs",
                "variant_class": "frameshift",
                "vaf": 0.55,
            },
        ],
        "copy_number_alterations": {"CCNE1_amp": True, "del_17p": False, "ERBB2_amp": False},
        "tmb": 6.8,
        "msi_status": "MSS",
        "hrd_score": 58.0,
        "expression_data": {"VEGFA": 1.2},
        "ca125_history": [{"date": "2025-01-01", "value": 2842}],
    }
    r = client.post("/api/tumor/ingest_ngs", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    tc = body["tumor_context"]
    assert tc["level"] == "L2"
    assert tc["tmb"] == 6.8
    assert tc["msi_status"] == "MSS"
    assert tc["hrd_score"] == 58.0
    genes = {m["gene"] for m in tc["somatic_mutations"]}
    assert "TP53" in genes and "BRCA1" in genes
    cna_genes = {c["gene"] for c in tc["copy_number_alterations"]}
    assert "CCNE1" in cna_genes
    assert body["provenance"]["therapy_fit_v4_ready"] is True
    assert body["therapy_fit_v4_payload"]["hrd_score"] == 58.0
    assert body["provenance"]["allele_coords"]


def test_ingest_ngs_real_ayesha_fixture(client: TestClient):
    if not FIXTURE.exists():
        pytest.skip(f"fixture missing: {FIXTURE}")
    report = json.loads(FIXTURE.read_text())
    r = client.post(
        "/api/tumor/ingest_ngs",
        json={"report_source": "Foundation", "report_json": report},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    tc = body["tumor_context"]
    assert tc["level"] == "L2"
    assert tc.get("hrd_score") is not None or tc.get("tmb") is not None
    assert len(tc.get("somatic_mutations") or []) >= 1
    # Must NOT be the old 501 stub
    assert r.status_code != 501


def test_normalize_ngs_payload_unit():
    from api.services.tumor_ngs_ingest import NGSIngestError, normalize_ngs_payload

    with pytest.raises(NGSIngestError):
        normalize_ngs_payload({}, "Foundation")

    tc, prov = normalize_ngs_payload(
        None,
        "Tempus",
        somatic_mutations=[{"gene": "KRAS", "hgvs_p": "G12D", "consequence": "missense"}],
        tmb=12.0,
        msi_status="MSI-H",
    )
    assert tc.level == "L2"
    assert tc.tmb == 12.0
    assert tc.msi_status == "MSI-H"
    assert prov["n_somatic_mutations"] == 1
