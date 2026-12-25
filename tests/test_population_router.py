from fastapi.testclient import TestClient

from api.main import app


def test_triage_list_returns_data():
    client = TestClient(app)
    resp = client.get("/api/population/triage_list")
    assert resp.status_code == 200
    assert "data" in resp.json()