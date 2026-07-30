"""
test_resistance_simulate_endpoint.py

Integration tests for POST /api/ayesha/resistance/simulate
Tests the full Evo2+Gates pipeline from HTTP request to scored response.

Covers: all 4 PARP scenarios via API, required response fields,
gene_toggles logic, germline fallback, null payloads, logic_steps
structure, recommended_tests, and error handling.

Run: pytest api/tests/test_resistance_simulate_endpoint.py -v
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)
ENDPOINT = "/api/ayesha/resistance/simulate"


# ─── Helpers ─────────────────────────────────────────────────────────────────

def simulate(payload: dict):
    return client.post(ENDPOINT, json=payload)


def assert_response_contract(data: dict):
    """Every simulate response must contain these top-level keys."""
    required = {"prediction", "evo2_prediction", "trigger_events", "logic_steps", "recommended_tests"}
    for key in required:
        assert key in data, f"Missing top-level key: {key}"


def assert_evo2_contract(evo2: dict):
    """Every evo2_prediction block must be complete."""
    required = {"sensitivity_score", "scenario_code", "scenario", "confidence", "drivers",
                "reasoning", "clinical_action", "inputs", "survival_reference"}
    for key in required:
        assert key in evo2, f"Missing evo2_prediction key: {key}"


# ─── Happy Path — 4 Scenarios ────────────────────────────────────────────────

class TestFourScenarios:

    def test_scenario_a_brca1_hrd_high(self):
        """Classic SL: BRCA1 mutant toggle + HRD ≥ 42 → 0.95"""
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        assert r.status_code == 200
        data = r.json()
        assert_response_contract(data)
        assert data["evo2_prediction"]["scenario_code"] == "A_HIGH"
        assert data["evo2_prediction"]["sensitivity_score"] == 0.95

    def test_scenario_b_brca1_hrd_low(self):
        """Reversion risk: BRCA1 + HRD < 42 → 0.35"""
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 30})
        assert r.status_code == 200
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "B_LOW"
        assert data["evo2_prediction"]["sensitivity_score"] == 0.35

    def test_scenario_c_brcawt_hrd_high(self):
        """BRCAness phenocopy: no BRCA, HRD ≥ 42 → 0.75"""
        r = simulate({"gene_toggles": {}, "simulate_hrd": 55})
        assert r.status_code == 200
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "C_PHENOCOPY"
        assert data["evo2_prediction"]["sensitivity_score"] == 0.75

    def test_scenario_d_brcawt_hrd_low(self):
        """HR-proficient: no BRCA, HRD low → 0.05"""
        r = simulate({"gene_toggles": {}, "simulate_hrd": 10})
        assert r.status_code == 200
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "D_RESISTANT"
        assert data["evo2_prediction"]["sensitivity_score"] == 0.05


# ─── Germline Fallback ───────────────────────────────────────────────────────

class TestGermlineFallback:

    def test_simulate_germline_brca1_without_toggle(self):
        """simulate_germline='BRCA1' should activate BRCA1 even with empty gene_toggles."""
        r = simulate({"simulate_germline": "BRCA1", "simulate_hrd": 50, "gene_toggles": {}})
        assert r.status_code == 200
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "A_HIGH"

    def test_simulate_germline_negative_no_effect(self):
        """simulate_germline='negative' should not add any BRCA mutation."""
        r = simulate({"simulate_germline": "negative", "simulate_hrd": 20, "gene_toggles": {}})
        assert r.status_code == 200
        data = r.json()
        # No BRCA + HRD low → Scenario D
        assert data["evo2_prediction"]["scenario_code"] == "D_RESISTANT"

    def test_germline_brca1_not_double_added_if_also_toggled(self):
        """If BRCA1 in both germline and gene_toggles, should not duplicate in DDR list."""
        r = simulate({"simulate_germline": "BRCA1", "simulate_hrd": 42, "gene_toggles": {"BRCA1": True}})
        assert r.status_code == 200
        data = r.json()
        ddr_mutations = data["evo2_prediction"]["inputs"]["ddr_mutations"]
        assert ddr_mutations.count("BRCA1") == 1


# ─── Prediction Block ────────────────────────────────────────────────────────

class TestPredictionBlock:

    def test_prediction_risk_level_low_when_sensitivity_high(self):
        """HIGH sensitivity → LOW resistance risk."""
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        assert data["prediction"]["risk_level"] == "LOW"

    def test_prediction_probability_complements_score(self):
        """prediction.probability should equal 1 - sensitivity_score."""
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        score = data["evo2_prediction"]["sensitivity_score"]
        prob = data["prediction"]["probability"]
        assert abs(prob - (1.0 - score)) < 0.001

    def test_prediction_provenance_engine_is_clinical_heuristic(self):
        r = simulate({"simulate_hrd": 42})
        data = r.json()
        assert data["prediction"]["provenance"]["engine"] == "ClinicalHeuristicEngine"


# ─── Logic Steps Contract ────────────────────────────────────────────────────

class TestLogicSteps:
    """The glass-box logic stream must always have 4 steps with required fields."""

    def test_logic_steps_has_4_steps(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        assert len(data["logic_steps"]) == 4

    def test_logic_steps_contain_required_fields(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        for step in data["logic_steps"]:
            assert "step" in step
            assert "finding" in step
            assert "implication" in step

    def test_logic_step_1_is_mutation_profile(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 50})
        data = r.json()
        assert data["logic_steps"][0]["step"] == "Mutation Profile"

    def test_logic_step_2_mentions_hrd_cutoff(self):
        r = simulate({"simulate_hrd": 42})
        data = r.json()
        assert "42" in data["logic_steps"][1]["finding"]

    def test_logic_step_3_mentions_scenario_from_evo2(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        assert "Classical Synthetic Lethality" in data["logic_steps"][2]["finding"]


# ─── Recommended Tests ───────────────────────────────────────────────────────

class TestRecommendedTests:

    def test_recommended_tests_is_list(self):
        r = simulate({})
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data["recommended_tests"], list)

    def test_recommended_tests_not_empty(self):
        r = simulate({"simulate_hrd": 0})
        data = r.json()
        assert len(data["recommended_tests"]) >= 1

    def test_recommended_tests_contain_ca125(self):
        r = simulate({})
        data = r.json()
        tests = [t["test"] for t in data["recommended_tests"]]
        assert any("CA-125" in t for t in tests)


# ─── Trigger Events ──────────────────────────────────────────────────────────

class TestTriggerEvents:

    def test_trigger_events_is_list(self):
        r = simulate({})
        data = r.json()
        assert isinstance(data["trigger_events"], list)

    def test_trigger_events_initially_empty(self):
        """Phase N+1: TriggerEngine not wired yet — should be empty list."""
        r = simulate({})
        data = r.json()
        assert data["trigger_events"] == []  # Placeholder pending wiring


# ─── Null and Edge Payloads ───────────────────────────────────────────────────

class TestNullAndEdge:

    def test_empty_payload_returns_200(self):
        r = simulate({})
        assert r.status_code == 200

    def test_null_hrd_defaults_to_zero(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": None})
        assert r.status_code == 200
        data = r.json()
        # BRCA1 + HRD=0 → Scenario B
        assert data["evo2_prediction"]["scenario_code"] == "B_LOW"

    def test_all_gene_toggles_false_is_brca_wt(self):
        r = simulate({"gene_toggles": {"BRCA1": False, "BRCA2": False, "TP53": False}, "simulate_hrd": 55})
        assert r.status_code == 200
        data = r.json()
        # No BRCA toggled on → BRCAness if HRD high
        assert data["evo2_prediction"]["scenario_code"] == "C_PHENOCOPY"

    def test_hrd_boundary_41(self):
        """HRD = 41 must be below cutoff — explicit boundary test."""
        r = simulate({"gene_toggles": {}, "simulate_hrd": 41})
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "D_RESISTANT"

    def test_hrd_boundary_42(self):
        """HRD = 42 must meet cutoff — explicit boundary test."""
        r = simulate({"gene_toggles": {}, "simulate_hrd": 42})
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "C_PHENOCOPY"

    def test_unknown_gene_only_is_not_brca(self):
        r = simulate({"gene_toggles": {"KRAS": True}, "simulate_hrd": 55})
        data = r.json()
        # KRAS is not BRCA — BRCAness phenocopy
        assert data["evo2_prediction"]["scenario_code"] == "C_PHENOCOPY"

    def test_large_gene_list_with_one_brca(self):
        r = simulate({
            "gene_toggles": {"TP53": True, "KRAS": True, "PTEN": True, "BRCA1": True},
            "simulate_hrd": 42
        })
        data = r.json()
        assert data["evo2_prediction"]["scenario_code"] == "A_HIGH"


# ─── Survival Reference in API Response ─────────────────────────────────────

class TestSurvivalReferenceViaAPI:

    def test_survival_reference_hr_is_069(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        ref = data["evo2_prediction"]["survival_reference"]
        assert ref["hr"] == 0.69

    def test_survival_reference_os_is_201(self):
        r = simulate({"gene_toggles": {"BRCA1": True}, "simulate_hrd": 42})
        data = r.json()
        ref = data["evo2_prediction"]["survival_reference"]
        assert ref["os_benefit_months"] == 20.1

    def test_survival_reference_present_in_all_scenarios(self):
        """Even scenario D must return the reference for transparency."""
        r = simulate({"gene_toggles": {}, "simulate_hrd": 0})
        data = r.json()
        assert "survival_reference" in data["evo2_prediction"]
        assert data["evo2_prediction"]["survival_reference"]["cohort"] == "TCGA-OV"
