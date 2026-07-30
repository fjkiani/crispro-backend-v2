import pytest
import httpx
from httpx import AsyncClient

import sys
from pathlib import Path

# Ensure we import the oncology-backend-minimal FastAPI app (avoid ambiguity with other `main.py` files).
BACKEND_MINIMAL_ROOT = Path(__file__).resolve().parents[2]  # .../oncology-backend-minimal
sys.path.insert(0, str(BACKEND_MINIMAL_ROOT))

from main import app  # noqa: E402


@pytest.mark.asyncio
async def test_trials_soc_always_has_engine_validation_status():
    """
    Manager-safe regression: trials SOC must never ship without explicit engine_validation_status.
    Trials endpoint does NOT run WIWFM; it must say so explicitly.
    """
    transport = httpx.ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        payload = {
            "stage": "IVB",
            "treatment_line": "either",
            "germline_status": "negative",
            "location_state": "NY",
            "has_ascites": True,
            "has_peritoneal_disease": True,
            "max_results": 3,
        }
        resp = await ac.post("/api/ayesha/trials/search", json=payload)
        assert resp.status_code == 200
        data = resp.json()

        soc = data.get("soc_recommendation") or {}
        assert "engine_validation_status" in soc
        assert soc["engine_validation_status"] in {"wiwfm_not_run", "wiwfm_missing_drugs", "wiwfm_run"}
        assert "guideline_confidence" in soc
        assert "alignment_flag" in soc


def test_soc_service_discordance_flag_alarm_when_fit_low():
    """
    Unit check: if guideline confidence is high but patient fit is low, we flag discordance.
    """
    from api.services.ayesha_care_plan.soc_service import get_ayesha_soc_service

    svc = get_ayesha_soc_service()
    soc = svc.get_soc_recommendation(
        has_ascites=False,
        has_peritoneal_disease=False,
        drug_predictions=[
            {"name": "Carboplatin", "efficacy_score": 0.20, "confidence": 0.60},
            {"name": "Paclitaxel", "efficacy_score": 0.20, "confidence": 0.60},
        ],
    )

    assert soc["engine_validation_status"] == "wiwfm_run"
    assert soc["patient_fit_score"] == 0.2
    assert soc["alignment_flag"]["status"] == "evaluated"
    assert soc["alignment_flag"]["severity"] in {"warn", "alarm"}

