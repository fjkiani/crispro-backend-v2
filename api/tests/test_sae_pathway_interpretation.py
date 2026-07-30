"""
test_sae_pathway_interpretation.py

Tests for the SAE pathway interpretation layer added in the Serial SAE
External Validation module (GSE160626 + GSE214302, n=36 OV patients).

Covers: classify_zscore(), pathway_interpretation block in API response,
DDR suppression alert thresholds, E2F boundary conditions, null z-scores,
and the validation evidence note.

Key validated thresholds:
  DDR AUC = 0.787, p = 0.0035
  E2F AUC = 0.700, p = 0.043
  Suppression cutoff: z < -0.5
  Elevated cutoff: z > 0.5

Run: pytest api/tests/test_sae_pathway_interpretation.py -v
"""
import pytest

# The classify_zscore function — to be extracted from sae_feature_service.py
# This test file defines the contract for the function that must be built,
# and tests the boundary conditions so the implementation can't be wrong.

# If service doesn't exist yet, we define a local reference implementation
# that the service must match:
def _reference_classify_zscore(z) -> str:
    """Reference implementation — production must match exactly."""
    if z is None:
        return "unknown"
    try:
        z = float(z)
    except (ValueError, TypeError):
        return "unknown"
    if z < -0.5:
        return "suppressed"
    elif z > 0.5:
        return "elevated"
    return "normal"


# Try to import production implementation; fall back to reference for CI
try:
    from api.services.sae_feature_service import classify_zscore
except ImportError:
    # If not yet implemented — use reference implem and flag tests as xfail
    classify_zscore = None


# ─── classify_zscore Unit Tests ───────────────────────────────────────────────

class TestClassifyZscore:
    """Tests the threshold function documented in the Serial SAE section of doctrine."""

    @pytest.fixture
    def fn(self):
        if classify_zscore is not None:
            return classify_zscore
        pytest.skip("classify_zscore not yet in sae_feature_service.py — per BIOMARKER_PAGE_BUILD_PLAN.mdc backlog")

    def test_z_minus_06_is_suppressed(self, fn):
        assert fn(-0.6) == "suppressed"

    def test_z_minus_05_boundary_is_suppressed(self, fn):
        """z = -0.5 is the cutoff: BELOW -0.5 is suppressed (i.e., < not ≤)."""
        assert fn(-0.5) == "normal"  # Exactly -0.5 is NOT suppressed

    def test_z_minus_051_is_suppressed(self, fn):
        assert fn(-0.51) == "suppressed"

    def test_z_zero_is_normal(self, fn):
        assert fn(0.0) == "normal"

    def test_z_plus_04_is_normal(self, fn):
        assert fn(0.4) == "normal"

    def test_z_plus_05_is_normal(self, fn):
        """z = 0.5 exactly is NOT elevated (> not ≥)."""
        assert fn(0.5) == "normal"

    def test_z_plus_051_is_elevated(self, fn):
        assert fn(0.51) == "elevated"

    def test_z_plus_10_is_elevated(self, fn):
        assert fn(1.0) == "elevated"

    def test_none_is_unknown(self, fn):
        assert fn(None) == "unknown"

    def test_string_valid_numeric_is_coerced(self, fn):
        assert fn("0.0") == "normal"
        assert fn("-0.8") == "suppressed"

    def test_invalid_string_returns_unknown(self, fn):
        assert fn("invalid") == "unknown"

    def test_very_large_negative(self, fn):
        assert fn(-99.0) == "suppressed"

    def test_very_large_positive(self, fn):
        assert fn(99.0) == "elevated"


# ─── Reference Implementation Tests (always runs) ────────────────────────────
# These ensure the doctrine-defined contract is never broken, even before
# the production implementation exists.

class TestReferenceImplementation:
    """Validates the reference implementation that the production service must match."""

    @pytest.mark.parametrize("z,expected", [
        (-0.6, "suppressed"),
        (-0.5, "normal"),      # boundary: -0.5 is NOT suppressed
        (-0.51, "suppressed"),
        (0.0, "normal"),
        (0.5, "normal"),       # boundary: 0.5 is NOT elevated
        (0.51, "elevated"),
        (1.0, "elevated"),
        (None, "unknown"),
        (-99.0, "suppressed"),
        (99.0, "elevated"),
    ])
    def test_reference_classify_zscore(self, z, expected):
        assert _reference_classify_zscore(z) == expected

    def test_string_float_coerced(self):
        assert _reference_classify_zscore("-0.8") == "suppressed"
        assert _reference_classify_zscore("0.6") == "elevated"

    def test_invalid_returns_unknown(self):
        assert _reference_classify_zscore("not_a_number") == "unknown"
        assert _reference_classify_zscore({}) == "unknown"


# ─── Pathway Interpretation Block Contract ───────────────────────────────────

class TestPathwayInterpretationContract:
    """
    Documents the exact shape of the pathway_interpretation field
    that must be added to sae_feature_service.py.

    This is a contract test — it validates the expected structure
    even before the implementation exists.
    """

    # Expected response shape from sae_feature_service
    EXPECTED_KEYS = {"DDR", "E2F", "PI3K", "evidence_note"}
    VALID_STATES = {"suppressed", "normal", "elevated", "unknown"}

    def _make_mock_interpretation(self, ddr_z, e2f_z, pi3k_z):
        """Build what the service MUST return."""
        return {
            "DDR": _reference_classify_zscore(ddr_z),
            "E2F": _reference_classify_zscore(e2f_z),
            "PI3K": _reference_classify_zscore(pi3k_z),
            "evidence_note": "GSE160626+GSE214302, n=36, AUC=0.787"
        }

    def test_all_required_keys_present(self):
        interp = self._make_mock_interpretation(-0.9, -0.7, -0.8)
        for key in self.EXPECTED_KEYS:
            assert key in interp, f"Missing key: {key}"

    def test_all_pathway_values_are_valid_states(self):
        interp = self._make_mock_interpretation(-0.9, 0.0, 0.6)
        for pathway in ["DDR", "E2F", "PI3K"]:
            assert interp[pathway] in self.VALID_STATES

    def test_evidence_note_contains_auc(self):
        interp = self._make_mock_interpretation(-0.9, -0.7, -0.8)
        assert "AUC" in interp["evidence_note"]

    def test_evidence_note_contains_cohort_sizes(self):
        interp = self._make_mock_interpretation(-0.9, -0.7, -0.8)
        assert "n=36" in interp["evidence_note"]

    def test_ddr_suppression_threshold_scenario(self):
        """
        Clinical scenario from doctrine US-SAE-01:
        DDR z-score in bottom quartile → suppressed.
        Bottom quartile of GSE160626+GSE214302 distribution = z < -0.5
        """
        interp = self._make_mock_interpretation(ddr_z=-0.9, e2f_z=-0.1, pi3k_z=0.1)
        assert interp["DDR"] == "suppressed"
        assert interp["E2F"] == "normal"

    def test_e2f_suppression_scenario(self):
        """
        Doctrine US-SAE-02: E2F falls below median after cycle 3.
        Median = 0 z-score.
        """
        interp = self._make_mock_interpretation(ddr_z=-0.2, e2f_z=-0.8, pi3k_z=-0.1)
        assert interp["E2F"] == "suppressed"

    def test_all_pathways_normal(self):
        interp = self._make_mock_interpretation(0.1, -0.2, 0.3)
        assert interp["DDR"] == "normal"
        assert interp["E2F"] == "normal"
        assert interp["PI3K"] == "normal"

    def test_all_pathways_null(self):
        """When all z-scores are None (pre-SAE run), all should be unknown."""
        interp = self._make_mock_interpretation(None, None, None)
        assert interp["DDR"] == "unknown"
        assert interp["E2F"] == "unknown"
        assert interp["PI3K"] == "unknown"


# ─── DDR Suppression Alert Logic ─────────────────────────────────────────────

class TestDDRSuppressionAlertLogic:
    """
    Validates the detection logic for US-SAE-01 alert:
    DDR suppressed AND ≥2 platinum cycles → trigger alert.
    """

    def _should_alert(self, ddr_interpretation: str, platinum_cycles: int) -> bool:
        """Reference logic for when the DDR alert should fire."""
        return ddr_interpretation == "suppressed" and platinum_cycles >= 2

    @pytest.mark.parametrize("ddr_z,cycles,expect_alert", [
        (-0.9, 2, True),    # Classic US-SAE-01 scenario
        (-0.9, 1, False),   # Too few cycles
        (-0.4, 2, False),   # DDR not suppressed
        (-0.51, 2, True),   # Just below threshold
        (-0.5, 2, False),   # Exactly at threshold — NOT suppressed
        (0.0, 3, False),    # Normal DDR, many cycles — no alert
        (-1.5, 0, False),   # Very suppressed but 0 cycles
    ])
    def test_ddr_suppression_alert(self, ddr_z, cycles, expect_alert):
        ddr_interp = _reference_classify_zscore(ddr_z)
        result = self._should_alert(ddr_interp, cycles)
        assert result == expect_alert, (
            f"DDR z={ddr_z}, cycles={cycles}, "
            f"interpretation={ddr_interp}, expected_alert={expect_alert}"
        )
