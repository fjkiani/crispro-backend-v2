"""Contract tests for the canonical CA-125 / KELIM reference module.

Guards the P0 unit-confusion defect: raw K (day^-1) must never be compared
against the standardised-score thresholds (1.0 / 0.5).
"""

import math

import pytest

from api.services.ca125_reference import (
    CA125_ULN_U_PER_ML,
    CAT_FAVORABLE,
    CAT_INSUFFICIENT,
    CAT_INTERMEDIATE,
    CAT_UNFAVORABLE,
    K_REFERENCE,
    STD_KELIM_FAVORABLE,
    STD_KELIM_UNFAVORABLE,
    categorize_kelim,
    classify_burden,
    is_resistance_signal,
    normalize_category,
    resolve_k_reference,
    standardize_kelim,
)

# Physiologically attainable raw K values (day^-1). Half-lives 3.5 d .. 139 d.
PHYSIOLOGICAL_K = [0.005, 0.010, 0.020, 0.0315, 0.050, 0.0631, 0.080, 0.100, 0.150, 0.200]


def test_raw_k_never_reaches_standardised_cutoff():
    """K >= 1.0 day^-1 implies a 16.6-hour half-life: impossible for CA-125.

    This is the exact comparison the old ca125_kelim_ovarian made.
    """
    for k in PHYSIOLOGICAL_K:
        assert k < STD_KELIM_FAVORABLE
        half_life_hours = math.log(2) / k * 24
        assert half_life_hours > 24


def test_category_discriminates_across_physiological_range():
    cats = {categorize_kelim(k)["kelim_category"] for k in PHYSIOLOGICAL_K}
    assert CAT_FAVORABLE in cats
    assert CAT_UNFAVORABLE in cats
    assert len(cats) >= 3, f"category collapsed to {cats}"


def test_gog0218_median_responder_is_not_unfavorable():
    """K = 0.0631 day^-1 is the GOG-0218 adjuvant median (std KELIM = 1.0)."""
    out = categorize_kelim(K_REFERENCE["adjuvant"], "adjuvant")
    assert out["kelim_category"] != CAT_UNFAVORABLE
    assert out["std_kelim"] == pytest.approx(1.0, abs=1e-6)


def test_standardisation_is_context_specific():
    k = 0.020
    assert standardize_kelim(k, "adjuvant") < standardize_kelim(k, "parp_sensitive")
    assert resolve_k_reference("parp_resistant") < resolve_k_reference("adjuvant")


def test_unknown_context_falls_back_without_raising():
    out = categorize_kelim(0.05, "not_a_real_context")
    assert out["kelim_category"] in {CAT_FAVORABLE, CAT_INTERMEDIATE, CAT_UNFAVORABLE}
    assert out["k_reference"] > 0


def test_none_k_is_insufficient_not_unfavorable():
    out = categorize_kelim(None)
    assert out["kelim_category"] == CAT_INSUFFICIENT
    assert out["std_kelim"] is None


def test_non_declining_marker_is_unfavorable():
    for k in (0.0, -0.01, -0.5):
        assert categorize_kelim(k)["kelim_category"] == CAT_UNFAVORABLE


def test_threshold_boundaries():
    ref = K_REFERENCE["adjuvant"]
    assert categorize_kelim(ref * 1.01)["kelim_category"] == CAT_FAVORABLE
    assert categorize_kelim(ref * 0.75)["kelim_category"] == CAT_INTERMEDIATE
    assert categorize_kelim(ref * 0.25)["kelim_category"] == CAT_UNFAVORABLE
    assert STD_KELIM_UNFAVORABLE < STD_KELIM_FAVORABLE


def test_normalize_category_is_case_insensitive():
    """The producer emitted lowercase; a consumer compared against 'Unfavorable'."""
    for variant in ("Unfavorable", "UNFAVORABLE", "unfavorable", " Unfavorable "):
        assert normalize_category(variant) == CAT_UNFAVORABLE
    assert normalize_category("Favorable") == CAT_FAVORABLE
    assert normalize_category(None) == CAT_INSUFFICIENT
    assert normalize_category("") == CAT_INSUFFICIENT


def test_resistance_signal_does_not_fire_on_median_responder():
    """Regression: the old rule `k_val < 0.1` fired on every real patient."""
    std = standardize_kelim(K_REFERENCE["adjuvant"], "adjuvant")
    assert is_resistance_signal(std, K_REFERENCE["adjuvant"]) is False


def test_resistance_signal_fires_on_poor_responder_and_rising_marker():
    assert is_resistance_signal(standardize_kelim(0.010, "adjuvant"), 0.010) is True
    assert is_resistance_signal(standardize_kelim(-0.02, "adjuvant"), -0.02) is True


def test_resistance_signal_absent_data_is_not_a_signal():
    assert is_resistance_signal(None, None) is False


def test_uln_is_single_sourced():
    assert CA125_ULN_U_PER_ML == 35.0


def test_burden_ladder_is_monotonic():
    labels = [classify_burden(v) for v in (5, 34, 60, 300, 900, 5000)]
    assert labels[0] != labels[-1]
    assert classify_burden(34) != classify_burden(60)
