import sys
import os
import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Add project root to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from api.routers.doctor_portal import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)

def run_tests():
    print("--- Test 1: Reject Raw Biomarkers (Invalid Vector Keys) ---")
    bad_payload = {
        "disease": "Ovarian Cancer",
        "mechanism_vector": {
            "TP53": 1.0,
            "BRCA1": 0.8
        }
    }
    response = client.post("/api/doctor/case-resolution", json=bad_payload)
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 400
    assert "Raw biomarker arrays rejected" in response.json()["detail"]

    print("\n--- Test 2: Valid 8D Vector with Explicit Missingness Tracking ---")
    good_payload_tracked = {
        "disease": "Ovarian Cancer",
        "mechanism_vector": {
            "ddr": 0.8,
            "mapk": 0.2
        },
        "tested_axes": ["ddr", "mapk", "pi3k"] # Tested 3, provided 2 non-zero
    }
    response = client.post("/api/doctor/case-resolution", json=good_payload_tracked)
    print(f"Status: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        print(f"Missingness Active: {data['missingness_tracking_active']}")
        print(f"Missing Warning: {data['missingness_warning']}")
        print(f"Observed: {data['vector_inputs_observed']}")
        print(f"Missing: {data['vector_inputs_missing']}")
        assert data["missingness_tracking_active"] is True
        assert data["missingness_warning"] is None
        assert set(data["vector_inputs_observed"]) == {"ddr", "mapk", "pi3k"}
        assert "vegf" in data["vector_inputs_missing"]

    print("\n--- Test 3: Legacy Missingness (No tested_axes provided) ---")
    legacy_payload = {
        "disease": "Ovarian Cancer",
        "mechanism_vector": {
            "ddr": 0.8,
            "mapk": 0.2
        }
    }
    response = client.post("/api/doctor/case-resolution", json=legacy_payload)
    print(f"Status: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        print(f"Missingness Active: {data['missingness_tracking_active']}")
        print(f"Missing Warning: {data['missingness_warning']}")
        print(f"Observed: len {len(data['vector_inputs_observed'])}")
        print(f"Missing: len {len(data['vector_inputs_missing'])}")
        assert data["missingness_tracking_active"] is False
        assert "Legacy Vector Mode" in data["missingness_warning"]

    print("\nAll tests passed!")

if __name__ == "__main__":
    run_tests()
