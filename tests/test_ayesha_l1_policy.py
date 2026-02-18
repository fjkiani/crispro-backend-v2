import pytest


@pytest.fixture
def l1_app(monkeypatch):
    from fastapi import FastAPI

    # Import router module so we can monkeypatch internals (SL runner + dependency).
    from api.routers import ayesha_l1 as mod

    class DummyEfficacyResp:
        def __init__(self, drugs, provenance=None, evidence_tier="insufficient"):
            self.drugs = drugs
            self.provenance = provenance or {"flags": {"evidence_enabled": True}}
            self.evidence_tier = evidence_tier
            self.run_signature = "RUN-TEST"

    class DummyOrchestrator:
        def __init__(self, resp):
            self._resp = resp

        async def predict(self, request):
            return self._resp

    app = FastAPI()
    app.include_router(mod.router)

    # Provide a hook to swap orchestrator response per test
    def _set_orchestrator_response(resp):
        async def _get_orch():
            return DummyOrchestrator(resp)

        app.dependency_overrides[mod.get_efficacy_orchestrator] = _get_orch

    return app, mod, DummyEfficacyResp, _set_orchestrator_response


def test_case1_all_locked_no_actionable(l1_app, monkeypatch):
    """
    Case 1:
    - no citations + no coords → all drugs returned, all locked=true
    - recommendation_status=NO_ACTIONABLE_EVIDENCE, top_drug=None
    - unlock_requirements populated
    """
    from fastapi.testclient import TestClient

    app, mod, DummyEfficacyResp, set_resp = l1_app

    # Efficacy returns drug but doesn't meet gate, no citations.
    set_resp(
        DummyEfficacyResp(
            drugs=[
                {
                    "name": "olaparib",
                    "confidence": 0.45,
                    "efficacy_score": 0.22,
                    "evidence_tier": "consider",
                    "meets_evidence_gate": False,
                    "citations_count": 0,
                    "evidence_strength": 0.0,
                    "badges": [],
                    "rationale": [],
                }
            ],
            provenance={"flags": {"evidence_enabled": True}},
        )
    )

    async def _sl_stub(disease, mutations):
        return {
            "synthetic_lethality_detected": True,
            "double_hit_description": "BER + CHECKPOINT",
            "broken_pathways": [{"pathway_id": "BER", "genes_affected": ["MBD4"], "disruption_score": 0.8}],
            "essential_pathways": [{"pathway_id": "PARP"}],
            "recommended_drugs": [{"drug_name": "Olaparib"}],
            "suggested_therapy": "Olaparib",
            "evo2_used": False,
            "provenance": {"detection_method": "rules_lof_hotspot"},
        }

    monkeypatch.setattr(mod, "_run_sl_agent", _sl_stub)

    payload = {
        "patient_id": "AK",
        "mutations": [{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"}],  # no coords
        "tumor_context": {"disease": "ovarian_cancer", "biomarkers": {}},
        "drugs": ["olaparib"],
        "drug_scope": "requested_plus_related",
    }

    with TestClient(app) as client:
        r = client.post("/api/ayesha/therapy-fit/l1", json=payload)
        assert r.status_code == 200
        js = r.json()

    def by_name(name: str):
        for d in js["drugs"]:
            if d["name"].lower() == name.lower():
                return d
        raise AssertionError(f"drug not found: {name}")

    assert js["recommendation_status"] == "NO_ACTIONABLE_EVIDENCE"
    assert js["top_drug"] is None
    assert len(js["drugs"]) >= 1

    # All returned drugs should be locked
    assert all(d["gate_provenance"]["locked"] is True for d in js["drugs"])

    olap = by_name("olaparib")
    gp = olap["gate_provenance"]
    # Stable lock reason enums (avoid copy-sensitive assertions)
    assert "MISSING_CITATIONS" in gp["lock_reasons"]
    assert "MISSING_VARIANT_COORDS" in gp["lock_reasons"]
    assert "INSUFFICIENT_EVIDENCE_GATE" in gp["lock_reasons"]
    assert gp["display_status"] == "locked_preview"


def test_case2_actionable_top_drug_unlocked(l1_app, monkeypatch):
    """
    Case 2:
    - at least one drug with meets_evidence_gate=True and non-Computational tier
    - ACTIONABLE_EVIDENCE, top_drug equals highest-confidence unlocked
    """
    from fastapi.testclient import TestClient

    app, mod, DummyEfficacyResp, set_resp = l1_app

    set_resp(
        DummyEfficacyResp(
            drugs=[
                {
                    "name": "olaparib",
                    "confidence": 0.72,
                    "efficacy_score": 0.55,
                    "evidence_tier": "supported",
                    "meets_evidence_gate": True,
                    "citations_count": 5,
                    "evidence_strength": 0.6,
                    "badges": ["PathwayAligned"],
                    "rationale": [],
                },
                {
                    "name": "niraparib",
                    "confidence": 0.50,
                    "efficacy_score": 0.40,
                    "evidence_tier": "consider",
                    "meets_evidence_gate": False,
                    "citations_count": 0,
                    "evidence_strength": 0.0,
                    "badges": [],
                    "rationale": [],
                },
            ],
            provenance={"flags": {"evidence_enabled": True}},
        )
    )

    async def _sl_stub(disease, mutations):
        return {
            "synthetic_lethality_detected": True,
            "double_hit_description": "BER + CHECKPOINT",
            "broken_pathways": [],
            "essential_pathways": [{"pathway_id": "PARP"}],
            "recommended_drugs": [{"drug_name": "Olaparib"}, {"drug_name": "Niraparib"}],
            "suggested_therapy": "Olaparib",
            "evo2_used": True,
            "provenance": {"detection_method": "rules_lof_hotspot"},
        }

    monkeypatch.setattr(mod, "_run_sl_agent", _sl_stub)

    payload = {
        "patient_id": "AK",
        "mutations": [{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "chrom": "3", "pos": 1, "ref": "A", "alt": "T"}],
        "tumor_context": {"disease": "ovarian_cancer", "biomarkers": {}},
        "drugs": ["olaparib"],
        "drug_scope": "requested_plus_related",
    }

    with TestClient(app) as client:
        r = client.post("/api/ayesha/therapy-fit/l1", json=payload)
        assert r.status_code == 200
        js = r.json()

    def by_name(name: str):
        for d in js["drugs"]:
            if d["name"].lower() == name.lower():
                return d
        raise AssertionError(f"drug not found: {name}")

    assert js["recommendation_status"] == "ACTIONABLE_EVIDENCE"
    assert js["top_drug"] is not None
    assert js["top_drug"].lower() == "olaparib"

    olap = by_name("olaparib")
    assert olap["gate_provenance"]["locked"] is False
    assert olap["gate_provenance"]["display_status"] == "unlocked"


def test_case3_requested_only_no_expansion(l1_app, monkeypatch):
    """
    Case 3:
    - drug_scope=requested_only with request.drugs provided
    - verify no SL/pathway expansion occurs
    - still returns locked placeholders for requested drugs not in panel output
    """
    from fastapi.testclient import TestClient

    app, mod, DummyEfficacyResp, set_resp = l1_app

    set_resp(
        DummyEfficacyResp(
            drugs=[
                {
                    "name": "olaparib",
                    "confidence": 0.20,
                    "efficacy_score": 0.10,
                    "evidence_tier": "insufficient",
                    "meets_evidence_gate": False,
                    "citations_count": 0,
                    "evidence_strength": 0.0,
                    "badges": [],
                    "rationale": [],
                }
            ],
            provenance={"flags": {"evidence_enabled": True}},
        )
    )

    async def _sl_stub(disease, mutations):
        return {
            "synthetic_lethality_detected": True,
            "double_hit_description": "BER + CHECKPOINT",
            "broken_pathways": [],
            "essential_pathways": [{"pathway_id": "ATR"}],
            "recommended_drugs": [{"drug_name": "Ceralasertib"}],  # would expand if allowed
            "suggested_therapy": "Ceralasertib",
            "evo2_used": False,
            "provenance": {"detection_method": "rules_lof_hotspot"},
        }

    monkeypatch.setattr(mod, "_run_sl_agent", _sl_stub)

    payload = {
        "patient_id": "AK",
        "mutations": [{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"}],
        "tumor_context": {"disease": "ovarian_cancer", "biomarkers": {}},
        "drugs": ["olaparib", "ceralasertib"],
        "drug_scope": "requested_only",
    }

    with TestClient(app) as client:
        r = client.post("/api/ayesha/therapy-fit/l1", json=payload)
        assert r.status_code == 200
        js = r.json()

    names = sorted([d["name"].lower() for d in js["drugs"]])
    assert names == sorted(["olaparib", "ceralasertib"])
    # ceralasertib is requested but not present in panel output → placeholder lock reason
    cer = next(d for d in js["drugs"] if d["name"].lower() == "ceralasertib")
    assert cer["gate_provenance"]["locked"] is True
    assert "NOT_IN_PANEL" in cer["gate_provenance"]["lock_reasons"]
    assert cer["gate_provenance"]["display_status"] == "not_evaluated"


def test_partition_unlocked_before_locked_is_stable_contract(l1_app, monkeypatch):
    """
    Minimal ordering contract:
    - All unlocked drugs appear before any locked drugs.

    This test asserts the partition property only (no intra-block ordering assumptions).
    """
    from fastapi.testclient import TestClient

    app, mod, DummyEfficacyResp, set_resp = l1_app

    # One unlocked + one locked (in any internal order from upstream).
    set_resp(
        DummyEfficacyResp(
            drugs=[
                {
                    "name": "niraparib",
                    "confidence": 0.49,
                    "efficacy_score": 0.40,
                    "evidence_tier": "consider",
                    "meets_evidence_gate": False,
                    "citations_count": 0,
                    "evidence_strength": 0.0,
                    "badges": [],
                    "rationale": [],
                },
                {
                    "name": "olaparib",
                    "confidence": 0.72,
                    "efficacy_score": 0.55,
                    "evidence_tier": "supported",
                    "meets_evidence_gate": True,
                    "citations_count": 5,
                    "evidence_strength": 0.6,
                    "badges": ["PathwayAligned"],
                    "rationale": [],
                },
            ],
            provenance={"flags": {"evidence_enabled": True}},
        )
    )

    async def _sl_stub(disease, mutations):
        return {
            "synthetic_lethality_detected": False,
            "broken_pathways": [],
            "essential_pathways": [],
            "recommended_drugs": [],
            "suggested_therapy": None,
            "evo2_used": False,
            "provenance": {"detection_method": "rules_lof_hotspot"},
        }

    monkeypatch.setattr(mod, "_run_sl_agent", _sl_stub)

    payload = {
        "patient_id": "AK",
        "mutations": [{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "chrom": "3", "pos": 1, "ref": "A", "alt": "T"}],
        "tumor_context": {"disease": "ovarian_cancer", "biomarkers": {}},
        "drugs": ["olaparib", "niraparib"],
        "drug_scope": "requested_only",
    }

    with TestClient(app) as client:
        r = client.post("/api/ayesha/therapy-fit/l1", json=payload)
        assert r.status_code == 200
        js = r.json()

    locked_flags = [bool(d["gate_provenance"]["locked"]) for d in js["drugs"]]
    # Once we encounter the first locked drug, all remaining must be locked.
    seen_locked = False
    for f in locked_flags:
        if seen_locked:
            assert f is True
        if f is True:
            seen_locked = True
