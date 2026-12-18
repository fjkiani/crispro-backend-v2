"""FastAPI contract tests for /api/v1/therapy-fit admissibility, rank-609, and import-order safety."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.ayesha_therapy_fit import router as ayesha_router, v1_therapy_fit_router

_BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _app_client() -> TestClient:
    app = FastAPI()
    app.include_router(ayesha_router)
    app.include_router(v1_therapy_fit_router)
    return TestClient(app)


def _run_subimport(snippet: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=str(_BACKEND_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"


def test_circular_import_three_orders() -> None:
    """Regression: moa_609_ranker must not import therapy_fit_v4 at module load."""
    _run_subimport(
        "import api.ml.unified_ml_bundle_stages; "
        "from api.services.trials.moa_609_ranker import rank_trials_609_signed8d; "
        "assert callable(rank_trials_609_signed8d)"
    )
    _run_subimport(
        "from api.services.trials.moa_609_ranker import rank_trials_609_signed8d; "
        "import api.ml.unified_ml_bundle_stages; "
        "assert callable(rank_trials_609_signed8d)"
    )
    _run_subimport(
        "import api.services.therapy_fit_v4; "
        "from api.services.trials.moa_609_ranker import rank_trials_609_signed8d; "
        "assert callable(rank_trials_609_signed8d)"
    )


def test_v1_admissibility_authorized_compounds() -> None:
    client = _app_client()
    for compound in ("Navitoclax", "ABT-737"):
        r = client.post("/api/v1/therapy-fit/admissibility", json={"compound": compound})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ruo"] is True
        assert body["artifact"] == "door2_empirical_admissibility_v1.json"
        assert len(body["canonical_payload_sha256"]) == 64
        assert body["verdict"]["verdict"] == "AUTHORIZED_DOOR2"


def test_v1_admissibility_rejected_decoys() -> None:
    client = _app_client()
    for compound in ("Venetoclax", "Vorinostat"):
        r = client.post("/api/v1/therapy-fit/admissibility", json={"compound": compound})
        assert r.status_code == 200, r.text
        assert r.json()["verdict"]["verdict"] == "REJECTED_INADMISSIBLE"


def test_v1_admissibility_summary_get() -> None:
    client = _app_client()
    r = client.get("/api/v1/therapy-fit/admissibility")
    assert r.status_code == 200, r.text
    summary = r.json()["summary"]
    assert summary["authorized_door2_count"] == 41
    assert summary["rejected_inadmissible_count"] == 1795
    assert summary["quarantine_assay_discordant_count"] == 9


def test_v1_trials_rank_609() -> None:
    client = _app_client()
    payload = {
        "patient_8d": {"d1_ddr_rs": 0.85, "d2_hibernation_sen": -0.1},
        "active_door": "DOOR_1_DDR_REPLICATION_STRESS",
        "top_k": 3,
    }
    r = client.post("/api/v1/therapy-fit/trials/rank-609", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ruo"] is True
    assert isinstance(body.get("ranked"), list)
    assert len(body["ranked"]) >= 1
    assert "historical_failure_decoder_benchmarks" in body


def test_ayesha_v4_score_endpoint_still_200() -> None:
    client = _app_client()
    payload = {
        "patient_id": "AK",
        "cancer_type": "hgsoc",
        "tier1_dna": {"mbd4_lof": True, "tp53_mut": True, "brca_wt": True, "hrd_score": 22.0},
        "tier3_kinetics": {"ca125_baseline": 2842.0},
    }
    r = client.post("/api/ayesha/therapy-fit/v4/score", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["contract_version"] == "therapy_fit_v4.0"