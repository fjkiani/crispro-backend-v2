"""
Unit tests for the expected mechanism panel (deterministic biomarker → 7D axis mapper).
"""
import pytest
from api.services.ayesha_fit.expected_mechanism import compute_expected_mechanism
from api.services.ayesha_fit.precompute import MECHANISM_AXES


class TestExpectedMechanismBasic:
    """Core mapping rules."""

    def test_empty_context_returns_all_zeros(self):
        result = compute_expected_mechanism(tumor_context={}, somatic_mutations=[])
        assert result["mechanism_axes"] == MECHANISM_AXES
        assert result["expected_mechanism_vector"] == [0.0] * 7
        assert result["top_axes"] == []
        assert result["provenance"]["source"] == "scenario_expected"

    def test_hrd_high_boosts_ddr(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 52},
            somatic_mutations=[{"gene": "TP53"}],
        )
        assert result["mechanism_alignment"]["DDR"] >= 0.7
        assert "hrd_score" in result["inputs_used"]["DDR"]
        assert result["inputs_used"]["DDR"]["hrd_status"] == "HIGH"

    def test_hrd_low_gives_low_ddr(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 12},
        )
        assert result["mechanism_alignment"]["DDR"] <= 0.3

    def test_hrd_indeterminate(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 30},
        )
        ddr = result["mechanism_alignment"]["DDR"]
        assert 0.4 <= ddr <= 0.6

    def test_tmb_high_boosts_io(self):
        result = compute_expected_mechanism(
            tumor_context={"tmb": 25},
        )
        assert result["mechanism_alignment"]["IO"] >= 0.7

    def test_tmb_low_gives_low_io(self):
        result = compute_expected_mechanism(
            tumor_context={"tmb": 5},
        )
        assert result["mechanism_alignment"]["IO"] <= 0.3

    def test_brca1_somatic_boosts_ddr(self):
        result = compute_expected_mechanism(
            tumor_context={},
            somatic_mutations=[{"gene": "BRCA1", "hgvs_p": "p.Gln1756Profs*74"}],
        )
        assert result["mechanism_alignment"]["DDR"] >= 0.85
        assert "somatic_ddr_drivers" in result["inputs_used"]["DDR"]

    def test_ccne1_penalises_ddr(self):
        """CCNE1 amplification should cap DDR low (PARP resistance)."""
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 60},  # normally DDR would be high
            somatic_mutations=[{"gene": "CCNE1"}],
        )
        assert result["mechanism_alignment"]["DDR"] <= 0.30
        assert "resistance_markers" in result["inputs_used"]["DDR"]


class TestExpectedMechanismL3Expression:
    """L3 expression-driven axes."""

    def test_vegfa_high_boosts_vegf(self):
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"VEGFA": 10.2, "KDR": 9.1},
            },
        )
        assert result["mechanism_alignment"]["VEGF"] >= 0.7

    def test_abcb1_high_boosts_efflux(self):
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"ABCB1": 10.1},
            },
        )
        assert result["mechanism_alignment"]["Efflux"] >= 0.7

    def test_cd274_high_boosts_io(self):
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"CD274": 9.5},
            },
        )
        assert result["mechanism_alignment"]["IO"] >= 0.7

    def test_expression_moderate_gives_moderate_score(self):
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"VEGFA": 7.5},
            },
        )
        vegf = result["mechanism_alignment"]["VEGF"]
        assert 0.4 <= vegf <= 0.6


class TestExpectedMechanismProvenance:
    """Provenance and metadata."""

    def test_provenance_source(self):
        result = compute_expected_mechanism(tumor_context={}, somatic_mutations=[])
        assert result["provenance"]["source"] == "scenario_expected"
        assert result["provenance"]["method"] == "deterministic_biomarker_mapping"
        assert "ruo_disclaimer" in result["provenance"]

    def test_scenario_version_hash_passed_through(self):
        result = compute_expected_mechanism(
            tumor_context={},
            scenario_version_hash="abc123",
        )
        assert result["provenance"]["scenario_version_hash"] == "abc123"

    def test_burden_flag_high(self):
        result = compute_expected_mechanism(
            tumor_context={"ca125_value": 2800},
        )
        assert result["burden_flag"] == "high"

    def test_burden_flag_moderate(self):
        result = compute_expected_mechanism(
            tumor_context={"ca125_value": 500},
        )
        assert result["burden_flag"] == "moderate"

    def test_burden_flag_none(self):
        result = compute_expected_mechanism(
            tumor_context={"ca125_value": 50},
        )
        assert result["burden_flag"] is None

    def test_inputs_used_only_contains_used_axes(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 52},
        )
        # Should have DDR in inputs_used, but not VEGF (no vegf inputs)
        assert "DDR" in result["inputs_used"]
        assert "VEGF" not in result["inputs_used"]


class TestExpectedMechanismCombinedScenarios:
    """Full scenario-like inputs matching L2K_BestCase_Kinetic and L2K_WorstCase_Kinetic."""

    def test_best_case_kinetic(self):
        """L2K_BestCase_Kinetic: TP53+BRCA1, HRD=72, TMB=25 → high DDR + IO."""
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 72, "tmb": 25},
            somatic_mutations=[
                {"gene": "TP53", "hgvs_p": "p.R273H"},
                {"gene": "BRCA1", "hgvs_p": "p.Gln1756Profs*74"},
            ],
        )
        assert result["mechanism_alignment"]["DDR"] >= 0.85
        assert result["mechanism_alignment"]["IO"] >= 0.70
        # These should be the top axes
        top_axis_names = [a["axis"] for a in result["top_axes"][:2]]
        assert "DDR" in top_axis_names

    def test_worst_case_kinetic(self):
        """L2K_WorstCase_Kinetic: TP53+CCNE1, HRD=18, TMB=3 → low DDR, low IO."""
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 18, "tmb": 3},
            somatic_mutations=[
                {"gene": "TP53", "hgvs_p": "p.R248W"},
                {"gene": "CCNE1"},
            ],
        )
        assert result["mechanism_alignment"]["DDR"] <= 0.30
        assert result["mechanism_alignment"]["IO"] <= 0.30

    def test_best_vs_worst_are_clearly_different(self):
        """The whole point: best and worst cases should produce visibly different vectors."""
        best = compute_expected_mechanism(
            tumor_context={"hrd_score": 72, "tmb": 25},
            somatic_mutations=[{"gene": "TP53"}, {"gene": "BRCA1"}],
        )
        worst = compute_expected_mechanism(
            tumor_context={"hrd_score": 18, "tmb": 3},
            somatic_mutations=[{"gene": "TP53"}, {"gene": "CCNE1"}],
        )
        best_vec = best["expected_mechanism_vector"]
        worst_vec = worst["expected_mechanism_vector"]
        # Sum of absolute differences should be large (>= 1.0)
        total_diff = sum(abs(b - w) for b, w in zip(best_vec, worst_vec))
        assert total_diff >= 1.0, f"Vectors too similar: diff={total_diff}, best={best_vec}, worst={worst_vec}"

    def test_l3_expression_scenario(self):
        """L3A_VEGFhigh scenario: VEGFA=10.2, KDR=9.1, CA125=2800."""
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"VEGFA": 10.2, "KDR": 9.1},
                "ca125_value": 2800,
            },
        )
        assert result["mechanism_alignment"]["VEGF"] >= 0.70
        assert result["burden_flag"] == "high"

    def test_l3_efflux_scenario(self):
        """L3B_EffluxHigh scenario: ABCB1=10.1, CA125=3200."""
        result = compute_expected_mechanism(
            tumor_context={
                "expression": {"ABCB1": 10.1},
                "ca125_value": 3200,
            },
        )
        assert result["mechanism_alignment"]["Efflux"] >= 0.70
        assert result["burden_flag"] == "high"


class TestExpectedMechanismVectorShape:
    """Structural invariants."""

    def test_vector_length_matches_axes(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 50, "tmb": 20},
            somatic_mutations=[{"gene": "BRCA1"}],
        )
        assert len(result["expected_mechanism_vector"]) == len(MECHANISM_AXES)
        assert len(result["mechanism_alignment"]) == len(MECHANISM_AXES)

    def test_all_values_clamped_01(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 999, "tmb": 999},
            somatic_mutations=[{"gene": "BRCA1"}, {"gene": "KRAS"}, {"gene": "PIK3CA"}],
        )
        for v in result["expected_mechanism_vector"]:
            assert 0.0 <= v <= 1.0

    def test_top_axes_sorted_descending(self):
        result = compute_expected_mechanism(
            tumor_context={"hrd_score": 72, "tmb": 25},
            somatic_mutations=[{"gene": "BRCA1"}],
        )
        values = [a["value"] for a in result["top_axes"]]
        assert values == sorted(values, reverse=True)
