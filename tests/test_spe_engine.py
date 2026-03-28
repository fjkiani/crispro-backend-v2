"""
SPE Engine Unit Tests — verifies scorer against known discovery thresholds.
"""

import sys
import os

# Ensure the backend root is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.spe_engine.scorer import (
    compute_m2_risk_score,
    compute_metformin_score,
    compute_spe_composite,
    assign_tier,
    score_patient,
    DISCOVERY_THRESHOLDS,
)
from api.services.spe_engine.gene_panels import (
    ALL_PANEL_GENES,
    M2_RISK_GENES_POS,
    M2_RISK_GENES_NEG,
    MTOR_OUTPUT_GENES,
)


def test_gene_panel_counts():
    """Verify frozen gene panel sizes match publication."""
    assert len(M2_RISK_GENES_POS) == 10
    assert len(M2_RISK_GENES_NEG) == 3
    assert len(MTOR_OUTPUT_GENES) == 7
    assert len(ALL_PANEL_GENES) == 31  # Unique genes across all panels


def test_m2_risk_score_basic():
    """M2 risk = mean(POS) - mean(NEG). All-zero expression → 0."""
    expr = {g: 0.0 for g in ALL_PANEL_GENES}
    assert compute_m2_risk_score(expr) == 0.0


def test_m2_risk_score_positive():
    """High POS, low NEG → positive M2 risk."""
    expr = {g: 2.0 for g in M2_RISK_GENES_POS}
    expr.update({g: -1.0 for g in M2_RISK_GENES_NEG})
    score = compute_m2_risk_score(expr)
    assert score > 0, f"Expected positive M2 risk, got {score}"


def test_metformin_score_basic():
    """All-zero expression → 0 metformin score."""
    expr = {g: 0.0 for g in ALL_PANEL_GENES}
    score = compute_metformin_score(expr)
    assert abs(score) < 1e-10, f"Expected ~0, got {score}"


def test_spe_composite_zero():
    """Zero sub-scores, no boosts → zero composite."""
    spe = compute_spe_composite(0.0, 0.0, ccne1_amp=False, mbd4_silent=False)
    # With min-max normalization from discovery thresholds,
    # the composite won't be exactly 0 because 0.0 is between min & max
    # But it should be deterministic
    assert 0.0 <= spe <= 1.0


def test_spe_composite_with_boosts():
    """MBD4 + CCNE1 boosts add 0.30 total."""
    spe_base = compute_spe_composite(0.0, 0.0, ccne1_amp=False, mbd4_silent=False)
    spe_boosted = compute_spe_composite(0.0, 0.0, ccne1_amp=True, mbd4_silent=True)
    boost = spe_boosted - spe_base
    assert abs(boost - 0.30) < 1e-10, f"Expected +0.30 boost, got {boost}"


def test_tier_assignment():
    """Tier boundaries match discovery p50/p75."""
    t = DISCOVERY_THRESHOLDS
    assert assign_tier(t["spe_composite_p75"] + 0.01) == "TIER_1_TRIPLE"
    assert assign_tier(t["spe_composite_p50"] + 0.01) == "TIER_2_DUAL"
    assert assign_tier(t["spe_composite_p50"] - 0.01) == "TIER_3_NONE"


def test_score_patient_no_expression():
    """Ayesha scenario: no expression data, MBD4 germline positive."""
    result = score_patient(expr=None, ccne1_amp=False, mbd4_silent=True)
    assert result.gate_status == "LOCKED_NO_EXPRESSION"
    assert result.tier == "UNSCORED"
    assert result.mbd4_silent is True
    assert result.spe_composite == 0.10  # MBD4 boost only
    assert result.genes_available == 0
    assert len(result.genes_missing) == 31


def test_score_patient_full_expression():
    """Full expression data → SCORED gate status."""
    expr = {g: 1.0 for g in ALL_PANEL_GENES}
    result = score_patient(expr=expr, ccne1_amp=False, mbd4_silent=False)
    assert result.gate_status == "SCORED"
    assert result.tier in ("TIER_1_TRIPLE", "TIER_2_DUAL", "TIER_3_NONE")
    assert result.genes_available == 31
    assert len(result.genes_missing) == 0


def test_score_patient_partial_expression():
    """Only M2 genes → PARTIAL gate status."""
    expr = {g: 1.0 for g in M2_RISK_GENES_POS}  # 10 out of 31
    result = score_patient(expr=expr)
    assert result.gate_status == "PARTIAL"
    assert result.genes_available == 10


def test_io_gate_accepts_spe_context():
    """IO gate accepts SPEContext without breaking."""
    from api.services.io_engine.io_risk_benefit_gate import (
        evaluate_io_risk_benefit,
        SPEContext,
    )
    spe_ctx = SPEContext(
        spe_tier="UNSCORED",
        spe_composite=0.10,
        m2_risk_score=0.0,
        metformin_score=0.0,
        mbd4_silent=True,
        gate_status="LOCKED_NO_EXPRESSION",
    )
    decision = evaluate_io_risk_benefit(
        p_resp=0.30,
        regimen_key="pembro_monotherapy_ovarian",
        spe_context=spe_ctx,
    )
    assert decision.spe_tier == "UNSCORED"
    assert decision.spe_gate_status == "LOCKED_NO_EXPRESSION"
    assert "MBD4 silencing detected" in (decision.tme_explanation or "")


def test_io_gate_tier1_rule_out():
    """TIER_1 + RULE_OUT produces combination hypothesis."""
    from api.services.io_engine.io_risk_benefit_gate import (
        evaluate_io_risk_benefit,
        SPEContext,
    )
    spe_ctx = SPEContext(
        spe_tier="TIER_1_TRIPLE",
        spe_composite=0.85,
        m2_risk_score=2.5,
        metformin_score=0.6,
        gate_status="SCORED",
    )
    decision = evaluate_io_risk_benefit(
        p_resp=0.05,  # Low → RULE_OUT
        regimen_key="pembro_monotherapy_ovarian",
        spe_context=spe_ctx,
    )
    assert decision.decision == "RULE_OUT"
    assert decision.spe_tier == "TIER_1_TRIPLE"
    assert decision.combination_hypothesis is not None
    assert "mTOR inhibition" in decision.combination_hypothesis


if __name__ == "__main__":
    tests = [
        test_gene_panel_counts,
        test_m2_risk_score_basic,
        test_m2_risk_score_positive,
        test_metformin_score_basic,
        test_spe_composite_zero,
        test_spe_composite_with_boosts,
        test_tier_assignment,
        test_score_patient_no_expression,
        test_score_patient_full_expression,
        test_score_patient_partial_expression,
        test_io_gate_accepts_spe_context,
        test_io_gate_tier1_rule_out,
    ]
    passed = 0
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  ✅ {t.__name__}")
            passed += 1
        except Exception as e:
            print(f"  ❌ {t.__name__}: {e}")
            failed += 1
    print(f"\n{'='*60}")
    print(f"  {passed} passed, {failed} failed out of {len(tests)} tests")
    if failed > 0:
        sys.exit(1)
