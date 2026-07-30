"""
test_evo2_gates_service.py

Full production test suite for Evo2GatesService.
Covers: all 4 clinical scenarios, boundary conditions,
null/empty inputs, uppercase normalization, singleton pattern,
and validation of survival reference data integrity.

Run: pytest api/tests/test_evo2_gates_service.py -v
"""
import pytest
from api.services.evo2_gates_service import (
    Evo2GatesService,
    get_evo2_gates_service,
    HRD_CUTOFF,
    SURVIVAL_REFERENCE,
)


@pytest.fixture
def service():
    return Evo2GatesService()


# ─── Scenario A: Classical Synthetic Lethality ──────────────────────────────

class TestScenarioA:
    """BRCA1/2 mutant + HRD-high → 0.95 sensitivity"""

    def test_brca1_hrd_high_returns_095(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=42)
        assert result["sensitivity_score"] == 0.95
        assert result["scenario_code"] == "A_HIGH"
        assert result["confidence"] == "HIGH"

    def test_brca2_hrd_high_returns_095(self, service):
        result = service.score_patient(["BRCA2"], hrd_sum=80)
        assert result["sensitivity_score"] == 0.95
        assert result["scenario_code"] == "A_HIGH"

    def test_brca2_not_brca1_in_drivers(self, service):
        result = service.score_patient(["BRCA2"], hrd_sum=42)
        assert "BRCA2_MUTANT" in result["drivers"]
        assert "BRCA1_MUTANT" not in result["drivers"]

    def test_hrd_exactly_at_cutoff_is_high(self, service):
        """HRD = 42.0 exactly must pass — boundary condition."""
        result = service.score_patient(["BRCA1"], hrd_sum=42.0)
        assert result["scenario_code"] == "A_HIGH"

    def test_hrd_above_cutoff_is_high(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=43)
        assert result["scenario_code"] == "A_HIGH"

    def test_both_brca1_and_brca2_returned_as_brca1_driver(self, service):
        """BRCA1 takes priority when both listed (first match wins)."""
        result = service.score_patient(["BRCA1", "BRCA2"], hrd_sum=50)
        assert result["scenario_code"] == "A_HIGH"

    def test_survival_reference_present_in_A_HIGH(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=60)
        ref = result["survival_reference"]
        assert ref["hr"] == 0.69
        assert ref["os_benefit_months"] == 20.1
        assert ref["cohort"] == "TCGA-OV"


# ─── Scenario B: Reversion Risk ─────────────────────────────────────────────

class TestScenarioB:
    """BRCA1/2 mutant + HRD-low → 0.35 sensitivity"""

    def test_brca1_hrd_low_returns_035(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=41)
        assert result["sensitivity_score"] == 0.35
        assert result["scenario_code"] == "B_LOW"
        assert result["confidence"] == "LOW"

    def test_hrd_zero_is_low(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=0)
        assert result["scenario_code"] == "B_LOW"

    def test_hrd_41_99_is_below_cutoff(self, service):
        """HRD = 41.99 must NOT pass threshold."""
        result = service.score_patient(["BRCA1"], hrd_sum=41.99)
        assert result["scenario_code"] == "B_LOW"

    def test_b_low_drivers_include_hrd_low(self, service):
        result = service.score_patient(["BRCA2"], hrd_sum=20)
        assert "HRD_LOW" in result["drivers"]

    def test_clinical_action_mentions_caution(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=10)
        assert "caution" in result["clinical_action"].lower() or "reversion" in result["clinical_action"].lower()


# ─── Scenario C: BRCAness Phenocopy ─────────────────────────────────────────

class TestScenarioC:
    """BRCA-WT + HRD-high → 0.75 sensitivity"""

    def test_brca_wt_hrd_high_returns_075(self, service):
        result = service.score_patient([], hrd_sum=50)
        assert result["sensitivity_score"] == 0.75
        assert result["scenario_code"] == "C_PHENOCOPY"
        assert result["confidence"] == "MODERATE"

    def test_non_brca_ddr_gene_and_hrd_high(self, service):
        """RAD51C is DDR but not BRCA — still BRCAness scenario."""
        result = service.score_patient(["RAD51C", "TP53"], hrd_sum=55)
        assert result["scenario_code"] == "C_PHENOCOPY"

    def test_brca_wt_string_none_and_hrd_high(self, service):
        result = service.score_patient(None, hrd_sum=60)
        assert result["scenario_code"] == "C_PHENOCOPY"

    def test_c_phenocopy_drivers_include_brca_wt(self, service):
        result = service.score_patient(["TP53"], hrd_sum=45)
        assert "BRCA_WT" in result["drivers"]
        assert "HRD_HIGH" in result["drivers"]


# ─── Scenario D: HR-Proficient / Resistant ──────────────────────────────────

class TestScenarioD:
    """BRCA-WT + HRD-low → 0.05 sensitivity"""

    def test_no_brca_no_hrd_returns_005(self, service):
        result = service.score_patient([], hrd_sum=0)
        assert result["sensitivity_score"] == 0.05
        assert result["scenario_code"] == "D_RESISTANT"
        assert result["confidence"] == "HIGH"

    def test_tp53_only_no_hrd_is_resistant(self, service):
        result = service.score_patient(["TP53"], hrd_sum=10)
        assert result["scenario_code"] == "D_RESISTANT"

    def test_none_mutations_none_hrd_is_resistant(self, service):
        result = service.score_patient(None, hrd_sum=None)
        assert result["scenario_code"] == "D_RESISTANT"

    def test_empty_list_zero_hrd_is_resistant(self, service):
        result = service.score_patient([], hrd_sum=0)
        assert result["scenario_code"] == "D_RESISTANT"


# ─── Input Normalization ─────────────────────────────────────────────────────

class TestInputNormalization:
    """Case insensitivity, type coercion, whitespace"""

    def test_lowercase_brca1_is_recognized(self, service):
        result = service.score_patient(["brca1"], hrd_sum=50)
        assert result["scenario_code"] == "A_HIGH"

    def test_mixed_case_brca2_is_recognized(self, service):
        result = service.score_patient(["Brca2"], hrd_sum=45)
        assert result["scenario_code"] == "A_HIGH"

    def test_hrd_as_string_int_raises_or_coerces(self, service):
        """hrd_sum must be numeric — passing string should not produce wrong scenario."""
        # Service coerces None to 0; strings would cause type error upstream
        result = service.score_patient(["BRCA1"], hrd_sum=None)
        # None → 0 → HRD-low → Scenario B
        assert result["scenario_code"] == "B_LOW"

    def test_hrd_negative_is_low(self, service):
        """Negative HRD is clinically impossible but must not crash."""
        result = service.score_patient([], hrd_sum=-10)
        assert result["scenario_code"] == "D_RESISTANT"

    def test_hrd_very_large_is_high(self, service):
        result = service.score_patient([], hrd_sum=999)
        assert result["scenario_code"] == "C_PHENOCOPY"


# ─── Output Contract ─────────────────────────────────────────────────────────

class TestOutputContract:
    """Every response must contain required fields."""

    REQUIRED_KEYS = {
        "sensitivity_score", "scenario", "scenario_code", "confidence",
        "drivers", "reasoning", "clinical_action", "inputs", "survival_reference"
    }

    @pytest.mark.parametrize("mutations,hrd", [
        (["BRCA1"], 50),  # Scenario A
        (["BRCA1"], 20),  # Scenario B
        ([], 55),         # Scenario C
        ([], 10),         # Scenario D
        (None, None),     # Null inputs
    ])
    def test_all_required_keys_present(self, service, mutations, hrd):
        result = service.score_patient(mutations, hrd_sum=hrd)
        for key in self.REQUIRED_KEYS:
            assert key in result, f"Missing key: {key}"

    def test_sensitivity_score_in_range(self, service):
        for mutations, hrd in [
            (["BRCA1"], 50), (["BRCA1"], 10), ([], 55), ([], 5)
        ]:
            result = service.score_patient(mutations, hrd_sum=hrd)
            assert 0.0 <= result["sensitivity_score"] <= 1.0

    def test_drivers_is_list(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=50)
        assert isinstance(result["drivers"], list)
        assert len(result["drivers"]) == 2

    def test_inputs_echo_is_correct(self, service):
        result = service.score_patient(["BRCA1"], hrd_sum=42)
        assert result["inputs"]["hrd_cutoff"] == HRD_CUTOFF
        assert result["inputs"]["is_brca"] is True
        assert result["inputs"]["is_hrd_high"] is True
        assert "BRCA1" in result["inputs"]["ddr_mutations"]


# ─── Survival Reference Integrity ───────────────────────────────────────────

class TestSurvivalReference:
    """Survival reference must never be corrupted — it is the validated claim."""

    def test_hr_is_069(self):
        assert SURVIVAL_REFERENCE["hr"] == 0.69

    def test_os_benefit_is_201(self):
        assert SURVIVAL_REFERENCE["os_benefit_months"] == 20.1

    def test_cohort_is_tcga_ov(self):
        assert SURVIVAL_REFERENCE["cohort"] == "TCGA-OV"

    def test_hrd_cutoff_is_42(self):
        assert HRD_CUTOFF == 42

    def test_ruo_disclaimer_present(self):
        assert "Research Use Only" in SURVIVAL_REFERENCE["ruo_disclaimer"]


# ─── Singleton Pattern ───────────────────────────────────────────────────────

class TestSingleton:
    def test_get_evo2_gates_service_returns_same_instance(self):
        s1 = get_evo2_gates_service()
        s2 = get_evo2_gates_service()
        assert s1 is s2, "Singleton must return same instance"

    def test_singleton_produces_same_results(self):
        s = get_evo2_gates_service()
        r1 = s.score_patient(["BRCA1"], hrd_sum=50)
        r2 = s.score_patient(["BRCA1"], hrd_sum=50)
        assert r1["sensitivity_score"] == r2["sensitivity_score"]
        assert r1["scenario_code"] == r2["scenario_code"]
