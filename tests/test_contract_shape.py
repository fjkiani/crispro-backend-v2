"""
Contract Shape Test — Ayesha Therapy-Fit vNext

Validates that the live API responses match the documented contract:
- Correct route prefix (/api/ayesha/therapy-fit, NOT /api/ayesha-therapy-fit)
- Snake_case drug keys (not concatenated)
- Required fields on drug objects (including final_score)
- L2K WorstCase: PARP drugs have therapy_fit_adjustment, non-PARP drugs do not
- AnalyzeLevelResponse includes pathway_scores_meta, completeness, analysis_date

Prerequisite: Server must be running on localhost:8000
Run: python -m pytest tests/test_contract_shape.py -v
"""

import pytest
import httpx
import os

BASE_URL = os.environ.get("AYESHA_TEST_BASE_URL", "http://127.0.0.1:8000")

@pytest.fixture(scope="session")
def http():
    """httpx client for the running server."""
    with httpx.Client(base_url=BASE_URL, timeout=90.0) as client:
        yield client


# ─── Route prefix ────────────────────────────────────────────────────────────

class TestRoutePrefix:
    """Verify the live prefix is /api/ayesha/therapy-fit (slashed), not dashed."""

    def test_slashed_scenarios_200(self, http):
        r = http.get("/api/ayesha/therapy-fit/scenarios")
        assert r.status_code == 200, f"Slashed prefix should return 200, got {r.status_code}"

    def test_dashed_scenarios_404(self, http):
        r = http.get("/api/ayesha-therapy-fit/scenarios")
        assert r.status_code in (404, 405), (
            f"Dashed prefix should be dead (404/405), got {r.status_code}"
        )

    def test_slashed_analyze_200(self, http):
        r = http.post(
            "/api/ayesha/therapy-fit/analyze",
            params={"level": "l1", "efficacy_mode": "fast"},
            json={},
        )
        assert r.status_code == 200, f"Slashed /analyze should return 200, got {r.status_code}"

    def test_dashed_analyze_404(self, http):
        r = http.post(
            "/api/ayesha-therapy-fit/analyze",
            params={"level": "l1", "efficacy_mode": "fast"},
            json={},
        )
        assert r.status_code in (404, 405), (
            f"Dashed /analyze should be dead, got {r.status_code}"
        )


# ─── L1 Baseline: drug key shape ─────────────────────────────────────────────

class TestL1DrugKeys:
    """Validate drug keys are snake_case and include required fields."""

    @pytest.fixture(scope="class")
    def l1_response(self, http):
        r = http.post(
            "/api/ayesha/therapy-fit/analyze",
            params={"level": "l1", "efficacy_mode": "fast"},
            json={},
        )
        assert r.status_code == 200
        return r.json()

    def test_top_level_key_L1(self, l1_response):
        assert "L1" in l1_response, f"Expected 'L1' key, got {list(l1_response.keys())}"

    def test_level_response_keys(self, l1_response):
        l1 = l1_response["L1"]
        required = {"drugs", "pathway_scores", "provenance"}
        assert required.issubset(l1.keys()), f"Missing keys: {required - set(l1.keys())}"

    def test_pathway_scores_meta_present(self, l1_response):
        l1 = l1_response["L1"]
        assert "pathway_scores_meta" in l1, "pathway_scores_meta missing from L1"
        meta = l1["pathway_scores_meta"]
        assert "normalized" in meta
        assert "defaulted_keys" in meta

    def test_analysis_date_dual_alias(self, l1_response):
        l1 = l1_response["L1"]
        assert "analysis_date" in l1, "analysis_date missing"
        assert "analysisdate" in l1, "analysisdate (legacy alias) missing"
        assert l1["analysis_date"] == l1["analysisdate"], "Dual aliases should be equal"

    def test_completeness_present(self, l1_response):
        l1 = l1_response["L1"]
        assert "completeness" in l1, "completeness missing from L1"

    def test_inputs_used_present(self, l1_response):
        l1 = l1_response["L1"]
        assert "inputs_used" in l1, "inputs_used missing from L1"

    def test_drug_has_required_keys(self, l1_response):
        drugs = l1_response["L1"]["drugs"]
        assert len(drugs) > 0, "Expected at least 1 drug"
        drug = drugs[0]

        required_keys = {
            "name", "efficacy_score", "confidence", "evidence_tier",
            "badges", "citations_count", "label_status", "final_score",
        }
        missing = required_keys - set(drug.keys())
        assert not missing, f"Drug missing required keys: {missing}"

    def test_no_concatenated_keys(self, l1_response):
        """Ensure no legacy concatenated keys leak into drug objects."""
        drugs = l1_response["L1"]["drugs"]
        for drug in drugs:
            keys = set(drug.keys())
            assert "efficacyscore" not in keys, "Legacy 'efficacyscore' found on drug"
            assert "citationscount" not in keys, "Legacy 'citationscount' found on drug"
            assert "labelstatus" not in keys, "Legacy 'labelstatus' found on drug"

    def test_final_score_passthrough(self, l1_response):
        """At L1 (no SAE), final_score should equal efficacy_score."""
        drugs = l1_response["L1"]["drugs"]
        for drug in drugs:
            assert "final_score" in drug, f"final_score missing on {drug['name']}"
            assert isinstance(drug["final_score"], (int, float))
            assert drug["final_score"] == drug["efficacy_score"], (
                f"L1 passthrough: final_score ({drug['final_score']}) != "
                f"efficacy_score ({drug['efficacy_score']}) for {drug['name']}"
            )

    def test_no_therapy_fit_adjustment_at_l1(self, l1_response):
        """L1 drugs should NOT have therapy_fit_adjustment."""
        drugs = l1_response["L1"]["drugs"]
        for drug in drugs:
            assert "therapy_fit_adjustment" not in drug, (
                f"L1 drug '{drug['name']}' should not have therapy_fit_adjustment"
            )


# ─── L2K WorstCase: resistance adjustment ────────────────────────────────────

class TestL2KResistanceAdjustment:
    """Validate PARP drugs get therapy_fit_adjustment in L2K WorstCase."""

    @pytest.fixture(scope="class")
    def l2k_response(self, http):
        r = http.post(
            "/api/ayesha/therapy-fit/analyze",
            params={
                "level": "l2",
                "scenario_id": "L2K_WorstCase_Kinetic",
                "efficacy_mode": "fast",
            },
            json={},
        )
        assert r.status_code == 200
        return r.json()

    def test_parp_drugs_have_adjustment(self, l2k_response):
        drugs = l2k_response["L2"]["drugs"]
        parp_drugs = [d for d in drugs if "parp" in (d.get("moa") or "").lower()]
        assert len(parp_drugs) >= 1, "Expected at least 1 PARP drug"

        for drug in parp_drugs:
            assert "therapy_fit_adjustment" in drug, (
                f"PARP drug '{drug['name']}' missing therapy_fit_adjustment"
            )
            adj = drug["therapy_fit_adjustment"]
            assert "modifier" in adj, "therapy_fit_adjustment missing 'modifier'"
            assert "risk_level" in adj, "therapy_fit_adjustment missing 'risk_level'"
            assert "reason" in adj, "therapy_fit_adjustment missing 'reason'"
            assert isinstance(adj["modifier"], (int, float))
            assert isinstance(adj["risk_level"], str)
            # Enum must be a plain string, not repr
            assert "ResistanceRiskLevel." not in adj["risk_level"], (
                f"Enum not serialized: {adj['risk_level']}"
            )

    def test_parp_final_score_adjusted(self, l2k_response):
        drugs = l2k_response["L2"]["drugs"]
        parp_drugs = [d for d in drugs if "parp" in (d.get("moa") or "").lower()]

        for drug in parp_drugs:
            assert drug["final_score"] < drug["efficacy_score"], (
                f"PARP drug '{drug['name']}': final_score ({drug['final_score']}) "
                f"should be < efficacy_score ({drug['efficacy_score']})"
            )

    def test_non_parp_drugs_no_adjustment(self, l2k_response):
        drugs = l2k_response["L2"]["drugs"]
        non_parp = [d for d in drugs if "parp" not in (d.get("moa") or "").lower()]
        assert len(non_parp) >= 1, "Expected at least 1 non-PARP drug"

        for drug in non_parp:
            assert "therapy_fit_adjustment" not in drug, (
                f"Non-PARP drug '{drug['name']}' should NOT have therapy_fit_adjustment"
            )
            assert drug["final_score"] == drug["efficacy_score"], (
                f"Non-PARP drug '{drug['name']}': final_score should equal efficacy_score"
            )


# ─── Scenarios endpoint ──────────────────────────────────────────────────────

class TestScenariosEndpoint:
    """Validate /scenarios returns expected shape."""

    @pytest.fixture(scope="class")
    def scenarios_response(self, http):
        r = http.get("/api/ayesha/therapy-fit/scenarios")
        assert r.status_code == 200
        return r.json()

    def test_top_level_keys(self, scenarios_response):
        required = {"l2_scenarios", "l3_scenarios", "preview_cache"}
        assert required.issubset(scenarios_response.keys())

    def test_l2_scenarios_is_list(self, scenarios_response):
        l2 = scenarios_response["l2_scenarios"]
        assert isinstance(l2, list), f"l2_scenarios should be list, got {type(l2)}"
        assert len(l2) >= 1, "Expected at least 1 L2 scenario"

    def test_l2_scenarios_have_ids(self, scenarios_response):
        l2 = scenarios_response["l2_scenarios"]
        for scen in l2:
            assert "id" in scen, f"L2 scenario missing 'id': {scen}"

    def test_kinetic_scenarios_present(self, scenarios_response):
        l2 = scenarios_response["l2_scenarios"]
        ids = [s["id"] for s in l2]
        assert "L2K_WorstCase_Kinetic" in ids, (
            f"L2K_WorstCase_Kinetic not in scenarios: {ids}"
        )

    def test_preview_cache_shape(self, scenarios_response):
        pc = scenarios_response["preview_cache"]
        assert "status" in pc
        assert "ttl_seconds" in pc
