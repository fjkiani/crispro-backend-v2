"""Route parity + hematologic safety hold smoke tests (AK backend)."""
import pytest
from fastapi.testclient import TestClient

from api.main import app


client = TestClient(app)

EXPECTED_ROUTE_METHODS = [
    ("GET", "/api/patients"),
    ("POST", "/api/patients"),
    ("PUT", "/api/patients/{patient_id}"),
    ("GET", "/api/patients/{patient_id}/tumor-board-decisions"),
    ("POST", "/api/patients/{patient_id}/tumor-board-decision"),
    ("POST", "/api/patients/{patient_id}/regimen-hazard"),
    ("GET", "/api/population/triage_list"),
    ("POST", "/api/doctor/case-resolution"),
]


def _route_exists(method: str, path: str) -> bool:
    for route in app.routes:
        if getattr(route, "path", None) != path:
            continue
        methods = getattr(route, "methods", None) or set()
        if method in methods:
            return True
    return False


def test_eight_mounted_routes_registered():
    missing = [(m, p) for m, p in EXPECTED_ROUTE_METHODS if not _route_exists(m, p)]
    assert not missing, f"Missing routes: {missing}"


def test_legacy_get_patient_does_not_collide_with_put_emr():
    get_paths = [
        r.path
        for r in app.routes
        if getattr(r, "methods", set()) and "GET" in r.methods and "/api/patients/" in r.path
    ]
    assert "/api/patients/{patient_id}" in get_paths
    put_emr = [
        r
        for r in app.routes
        if r.path == "/api/patients/{patient_id}" and "PUT" in getattr(r, "methods", set())
    ]
    assert len(put_emr) == 1


@pytest.mark.parametrize("method,path,kwargs", [
    ("GET", "/api/patients", {}),
    ("POST", "/api/patients", {"json": {"patient_id": "PT-SMOKE-001", "disease": "ovarian_cancer"}}),
    ("GET", "/api/population/triage_list", {}),
])
def test_route_smoke_no_404(method, path, kwargs):
    resp = client.request(method, path, **kwargs)
    assert resp.status_code != 404


def test_hematologic_hold_blasts_pct_14():
    payload = {
        "stage": "IVB",
        "germline_status": "negative",
        "treatment_line": "either",
        "blasts_pct": 14.0,
        "max_results": 5,
    }
    resp = client.post("/api/ayesha/trials/search", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("hematologic_safety_hold") is True
    assert body.get("clinical_safety_banner", {}).get("code") == "HOLD_FOR_HEMATOLOGY_CLEARANCE"
    assert body.get("trials") == []


def test_pinned_registry_excludes_closed_nct05239143():
    from api.routers.ayesha_trials.discovery import PINNED_TRIAL_REGISTRY

    assert "NCT05239143" not in PINNED_TRIAL_REGISTRY


def test_active_not_recruiting_excluded_by_default():
    from api.routers.ayesha_trials.recruiting_safety import is_open_recruiting_status

    assert is_open_recruiting_status("RECRUITING") is True
    assert is_open_recruiting_status("Enrolling by Invitation") is True
    assert is_open_recruiting_status("ACTIVE_NOT_RECRUITING") is False
    assert is_open_recruiting_status("ACTIVE_NOT_RECRUITING", include_closed=True) is True