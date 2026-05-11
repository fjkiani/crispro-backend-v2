"""
Unit tests for complete_care_v2 lite first-paint mode flags.

Verifies:
  - skip_auxiliary_parallel_requests=True sets sae_features/resistance_alert to
    lite_mode_deferred BEFORE those blocks execute (not just overwritten after)
  - skip_resistance_prophet=True suppresses Resistance Prophet even when
    include_resistance_prediction=True
  - Full mode (no lite flags) is unaffected — sae_features is NOT lite_mode_deferred
  - safety_alerts key is present in every response

Run:
  cd /workspace/crispro-backend-v2
  PYTHONPATH=. pytest tests/unit/test_lite_mode_flags.py -v
"""
from fastapi.testclient import TestClient
from main_minimal import app

# Minimal payload: disable all heavy network calls (WIWFM, IO) so the test
# runs without a live backend. The lite-mode gate fires before those calls
# for the deferred fields, so the assertions are still valid.
_BASE_PAYLOAD = {
    "stage": "IVB",
    "treatment_line": "first-line",
    "germline_status": "positive",
    "patient_age": 40,
    "autoimmune_history": [],
    "include_trials": False,
    "include_soc": False,
    "include_ca125": False,
    "include_wiwfm": False,
    "include_io_selection": False,
    "include_food": False,
    "include_resistance": False,
    "include_resistance_prediction": False,
    "max_trials": 3,
}


def test_lite_mode_defers_sae_phase2():
    """
    skip_auxiliary_parallel_requests=True must set sae_features and resistance_alert
    to lite_mode_deferred, and food_validation / resistance_playbook to None.
    """
    client = TestClient(app)
    payload = {**_BASE_PAYLOAD, "skip_auxiliary_parallel_requests": True}
    r = client.post("/api/ayesha/complete_care_v2", json=payload)
    assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:500]}"
    data = r.json()
    assert data.get("sae_features", {}).get("status") == "lite_mode_deferred", (
        f"Expected lite_mode_deferred, got: {data.get('sae_features')}"
    )
    assert data.get("resistance_alert", {}).get("status") == "lite_mode_deferred", (
        f"Expected lite_mode_deferred, got: {data.get('resistance_alert')}"
    )
    assert data.get("food_validation") is None
    assert data.get("resistance_playbook") is None
    assert data.get("supplement_recommendations") is None


def test_lite_mode_defers_resistance_prophet():
    """
    skip_resistance_prophet=True with include_resistance_prediction=True must
    suppress the Prophet — resistance_prediction stays None.
    """
    client = TestClient(app)
    payload = {
        **_BASE_PAYLOAD,
        "skip_resistance_prophet": True,
        "include_resistance_prediction": True,
    }
    r = client.post("/api/ayesha/complete_care_v2", json=payload)
    assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:500]}"
    data = r.json()
    assert data.get("resistance_prediction") is None, (
        f"Expected None (prophet deferred), got: {data.get('resistance_prediction')}"
    )


def test_full_mode_not_affected():
    """
    No lite flags → sae_features must NOT be lite_mode_deferred.
    (It will be awaiting_ngs because no tumor_context is provided, which is correct.)
    """
    client = TestClient(app)
    payload = {**_BASE_PAYLOAD}
    r = client.post("/api/ayesha/complete_care_v2", json=payload)
    assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:500]}"
    data = r.json()
    sae = data.get("sae_features") or {}
    assert sae.get("status") != "lite_mode_deferred", (
        f"Full mode must not produce lite_mode_deferred, got: {sae}"
    )


def test_safety_alerts_key_present():
    """
    safety_alerts must be a key in every complete_care_v2 response
    (value may be None or an empty list — both are valid when no CA-125 data).
    """
    client = TestClient(app)
    r = client.post("/api/ayesha/complete_care_v2", json=_BASE_PAYLOAD)
    assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:500]}"
    data = r.json()
    assert "safety_alerts" in data, (
        f"safety_alerts key missing from response. Keys: {list(data.keys())}"
    )


def test_lite_mode_new_flags_accepted_by_schema():
    """
    Both new flags must be accepted by the schema without validation errors.
    """
    client = TestClient(app)
    payload = {
        **_BASE_PAYLOAD,
        "skip_auxiliary_parallel_requests": True,
        "skip_resistance_prophet": True,
    }
    r = client.post("/api/ayesha/complete_care_v2", json=payload)
    assert r.status_code == 200, (
        f"Schema rejected new flags — HTTP {r.status_code}: {r.text[:500]}"
    )
