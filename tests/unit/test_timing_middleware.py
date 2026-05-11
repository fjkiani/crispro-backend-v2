"""
Unit tests for TimingMiddleware.

Verifies:
  - X-Run-Id header is present on every response
  - X-Process-Time-Ms is a parseable non-negative float
  - Caller-supplied X-Run-Id is echoed back unchanged

Run:
  cd /workspace/crispro-backend-v2
  PYTHONPATH=. pytest tests/unit/test_timing_middleware.py -v
"""
from fastapi.testclient import TestClient
from main_minimal import app


def test_x_run_id_injected():
    """Every response must carry X-Run-Id."""
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    assert "x-run-id" in r.headers, (
        f"X-Run-Id missing. Headers: {dict(r.headers)}"
    )


def test_x_process_time_ms_is_numeric():
    """X-Process-Time-Ms must be a parseable non-negative float."""
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    val = r.headers.get("x-process-time-ms")
    assert val is not None, "X-Process-Time-Ms header missing"
    parsed = float(val)
    assert parsed >= 0.0, f"Expected non-negative ms, got {parsed}"


def test_caller_run_id_is_echoed():
    """If caller sends X-Run-Id, the same value must be echoed back."""
    client = TestClient(app)
    r = client.get("/health", headers={"x-run-id": "test-abc123"})
    assert r.status_code == 200
    echoed = r.headers.get("x-run-id")
    assert echoed == "test-abc123", (
        f"Expected 'test-abc123', got '{echoed}'"
    )


def test_timing_on_post_endpoint():
    """Timing headers must also appear on POST endpoints."""
    client = TestClient(app)
    r = client.post(
        "/api/ayesha/complete_care_v2",
        json={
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
        },
    )
    assert r.status_code == 200
    assert "x-run-id" in r.headers
    assert "x-process-time-ms" in r.headers
