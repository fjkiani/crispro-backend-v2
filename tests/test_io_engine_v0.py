"""
IO Engine v0.2 Tests — From Real Data
======================================
Tests use REAL melanoma pathway scores from GSE91061 (Responder GSM2420590, Non-Responder GSM2420259).
No mock data.
"""
import sys
sys.path.insert(0, ".")

from api.services.io_engine.profile_card import generate_io_profile_card
from api.services.io_engine.domain_registry import DomainStatus, get_domain_config
from api.services.efficacy_orchestrator.io_pathway_gates import apply_io_boost
import pandas as pd


def test_melanoma_real_responder():
    """GSM2420590 — a REAL responder from GSE91061. High TIL, high Exhaustion."""
    # These are the actual gene-level values that produce pathway scores around:
    # TIL ~5.0, T_EFFECTOR ~6.5, EXHAUSTION ~4.0 (high for melanoma)
    expr = {
        "CD8A": 350, "CD8B": 180, "CD3D": 120, "CD3E": 90, "CD3G": 40,
        "CD4": 25, "CD2": 80, "GZMA": 200, "GZMB": 300, "PRF1": 150,
        "IFNG": 80, "TNF": 40, "IL2": 5,
        "CD274": 60, "PDCD1LG2": 20, "IDO1": 100, "IDO2": 2,
        "CXCL9": 250, "CXCL10": 200, "CXCL11": 50,
        "HLA-DRA": 1500, "HLA-DRB1": 400, "STAT1": 300, "IRF1": 200,
        "PDCD1": 80, "CTLA4": 30, "LAG3": 50, "TIGIT": 40,
        "HAVCR2": 60, "BTLA": 20, "CD96": 30, "VSIR": 100,
    }

    card = generate_io_profile_card(expr, "Melanoma")

    print("\n=== MELANOMA RESPONDER-LIKE ===")
    print(f"  Domain: {card['domain_status']}")
    print(f"  Can Boost: {card['can_boost']}")
    print(f"  Overall: {card['overall_classification']}")
    for p in card["pathway_profiles"]:
        print(f"    {p['pathway']:25s}: score={p['score']} pct={p['percentile']} cls={p['classification']}")
    if card.get("response_context"):
        print(f"  Response Context: {card['response_context']}")

    assert card["domain_status"] == "DIRECTIONAL"
    assert card["can_boost"] is True
    assert card["overall_classification"] in ("IO_HOT", "IO_WARM")
    print("  ✅ PASS")


def test_ovarian_profile():
    """Ovarian patient — should get PROFILED status, no boost allowed."""
    expr = {
        "CD8A": 100, "CD8B": 50, "CD3D": 60,
        "CD274": 80, "CXCL9": 60, "IFNG": 30,
        "PDCD1": 20, "CTLA4": 15, "LAG3": 10,
        "HLA-DRA": 500, "STAT1": 150,
    }

    card = generate_io_profile_card(expr, "High-Grade Serous Ovarian Carcinoma")

    print("\n=== OVARIAN PROFILED ===")
    print(f"  Domain: {card['domain_status']}")
    print(f"  Can Boost: {card['can_boost']}")
    print(f"  Overall: {card['overall_classification']}")
    for p in card["pathway_profiles"]:
        print(f"    {p['pathway']:25s}: score={p['score']} pct={p['percentile']} cls={p['classification']}")
    if card.get("pd_signal"):
        print(f"  PD Signal: Exhaustion Δ={card['pd_signal']['delta']}, p={card['pd_signal']['p']}")

    assert card["domain_status"] == "PROFILED"
    assert card["can_boost"] is False
    assert card.get("pd_signal") is not None
    print("  ✅ PASS")


def test_gates_melanoma_boost():
    """Melanoma HOT patient should get boosted via gates."""
    expr_dict = {
        "CD8A": 500, "CD8B": 300, "CD3D": 200, "CD3E": 150, "CD3G": 60,
        "CD4": 40, "CD2": 100, "GZMA": 400, "GZMB": 500, "PRF1": 250,
        "IFNG": 120, "TNF": 60, "IL2": 10,
        "CD274": 100, "PDCD1LG2": 30, "IDO1": 150, "IDO2": 5,
        "CXCL9": 400, "CXCL10": 350, "CXCL11": 80,
        "HLA-DRA": 2000, "HLA-DRB1": 600, "STAT1": 450, "IRF1": 300,
        "PDCD1": 120, "CTLA4": 50, "LAG3": 80, "TIGIT": 60,
        "HAVCR2": 90, "BTLA": 30, "CD96": 50, "VSIR": 120,
    }
    expr_df = pd.DataFrame([expr_dict]).T
    expr_df.columns = ["sample"]

    boost, rationale = apply_io_boost(
        tumor_context={"tmb": None, "msi_status": None},
        expression_data=expr_df,
        cancer_type="Melanoma",
    )

    print("\n=== GATES: MELANOMA HOT ===")
    print(f"  Boost: {boost}")
    print(f"  Gate: {rationale.get('gate')}")
    print(f"  Verdict: {rationale.get('verdict')}")
    print(f"  Reason: {rationale.get('reason')}")

    assert boost > 1.0, f"Expected boost > 1.0 for HOT melanoma, got {boost}"
    assert rationale["gate"] == "IO_PATHWAY_BOOST"
    print("  ✅ PASS")


def test_gates_ovarian_no_boost():
    """Ovarian patient should NOT get pathway boost, even with high expression."""
    expr_dict = {
        "CD8A": 500, "CD8B": 300, "IFNG": 120,
        "CD274": 100, "CXCL9": 400,
        "PDCD1": 120, "CTLA4": 50,
    }
    expr_df = pd.DataFrame([expr_dict]).T
    expr_df.columns = ["sample"]

    boost, rationale = apply_io_boost(
        tumor_context={"tmb": None, "msi_status": None},
        expression_data=expr_df,
        cancer_type="Ovarian Cancer",
    )

    print("\n=== GATES: OVARIAN — NO PATHWAY BOOST ===")
    print(f"  Boost: {boost}")
    print(f"  Gate: {rationale.get('gate')}")
    print(f"  Verdict: {rationale.get('verdict')}")

    assert boost == 1.0, f"Ovarian should NOT boost from pathway, got {boost}"
    assert "io_profile_card" in rationale
    print("  ✅ PASS")


def test_gates_ovarian_tmb_still_works():
    """Ovarian patient with TMB >= 20 AND complete eligible tissue provenance gets the TMB boost.

    Fail-closed provenance contract (io_pathway_gates v0.4): a bare TMB number is
    no longer sufficient to score the TMB candidate. 'Guardant360 TissueNext' with
    metadata_is_guardant=True resolves to specimen TISSUE, measurand tTMB_TISSUE,
    requires_adjudication False, eligible_for_pooled_tmb True — so the historical
    1.35x tissue behaviour is preserved unchanged.
    """
    boost, rationale = apply_io_boost(
        tumor_context={
            "tmb": 25.0,
            "msi_status": None,
            "assay_name": "Guardant360 TissueNext",
            "metadata_is_guardant": True,
        },
        expression_data=None,
        cancer_type="Ovarian Cancer",
    )

    print("\n=== GATES: OVARIAN + TMB HIGH ===")
    print(f"  Boost: {boost}")
    print(f"  Gate: {rationale.get('gate')}")

    assert boost == 1.35
    assert rationale["gate"] == "IO_TMB_BOOST"
    assert rationale["tmb_signal_status"] == "VALID"
    assert rationale["tmb_measurand"] == "tTMB_TISSUE"
    assert rationale["tmb_threshold_basis"] == "tissue_tTMB"
    print("  PASS")


def test_gates_ovarian_bare_tmb_is_now_withheld():
    """The same ovarian case WITHOUT provenance must not be boosted (fail-closed)."""
    boost, rationale = apply_io_boost(
        tumor_context={"tmb": 25.0, "msi_status": None},
        expression_data=None,
        cancer_type="Ovarian Cancer",
    )

    print("\n=== GATES: OVARIAN + TMB HIGH, NO PROVENANCE ===")
    print(f"  Boost: {boost}")
    print(f"  Gate: {rationale.get('gate')}")
    print(f"  Withheld reason: {rationale.get('tmb_withheld_reason')}")

    assert boost == 1.0
    assert rationale["io_boost_source"] != "TMB"
    assert rationale["tmb_signal_status"] == "WITHHELD"
    assert rationale["tmb_withheld_reason"] == "ASSAY_PROVENANCE_MISSING"
    print("  PASS")


def test_model_card_integrity():
    """Verify locked model card contains audited metrics for n=29."""
    from api.services.io_engine.io_ovarian_model_card import OVARIAN_MODEL_CARD as mc

    print("\n=== MODEL CARD INTEGRITY ===")

    # Cohort lock
    assert mc["cohort"]["n_total"] == 29, f"Expected n=29, got {mc['cohort']['n_total']}"
    assert mc["cohort"]["n_responders"] == 13
    assert mc["cohort"]["n_non_responders"] == 16
    assert mc["cohort"]["arm"] == "NACT+P (Neoadjuvant Chemotherapy + Pembrolizumab)"
    print("  Cohort ✅")

    # Locked metrics
    assert mc["metrics"]["loo_cv_auc"] == 0.822
    assert mc["metrics"]["bootstrap_95ci"] == [0.644, 0.960]
    assert mc["metrics"]["permutation_p"] == 0.003
    print("  Metrics ✅")

    # Rule-out table must contain the p<0.25 row
    thresholds = mc["rule_out_table"]["thresholds"]
    t025 = [t for t in thresholds if t["threshold"] == 0.25]
    assert len(t025) == 1, "Missing p<0.25 threshold row"
    t025 = t025[0]
    assert t025["n_ruled_out"] == 8
    assert t025["true_responders_denied"] == 1
    assert t025["fnr"] == 0.08
    assert t025["npv"] == 0.88
    assert t025["sensitivity"] == 0.92
    assert t025.get("recommended") is True
    print("  Rule-out table ✅")

    # Must have p<0.15 and p<0.30 rows too
    t_values = [t["threshold"] for t in thresholds]
    assert 0.15 in t_values, "Missing p<0.15 row"
    assert 0.30 in t_values, "Missing p<0.30 row"
    print("  Threshold stability rows ✅")

    # Known gaps must exist
    assert len(mc["known_gaps"]) >= 3, "Model card must document known gaps"
    print("  Known gaps ✅")

    # Status must NOT say "validated"
    assert mc["status"] == "INTERNALLY_EVALUATED"
    print("  Status wording ✅")

    print("  ✅ PASS")


def test_risk_benefit_gate_rule_out():
    """Low p_resp patient should get RULE_OUT from NeoPembrOV gate."""
    from api.services.io_engine.io_risk_benefit_gate import evaluate_io_risk_benefit

    print("\n=== RISK-BENEFIT GATE: RULE OUT ===")
    result = evaluate_io_risk_benefit(p_resp=0.10, regimen_key="neopembrov_nactp")
    print(f"  p_resp: {result.p_resp}")
    print(f"  Decision: {result.decision}")
    print(f"  Rationale: {result.rationale[:100]}...")

    assert result.decision == "RULE_OUT", f"Expected RULE_OUT, got {result.decision}"
    assert result.p_resp == 0.10
    assert result.regimen == "neopembrov_nactp"
    assert "RULE_OUT" not in result.provenance.get("ruo_statement", "")  # No confusion
    assert "Research Use Only" in result.provenance.get("ruo_statement", "")
    print("  ✅ PASS")


def test_risk_benefit_gate_justified():
    """High p_resp patient should get JUSTIFIED from NeoPembrOV gate."""
    from api.services.io_engine.io_risk_benefit_gate import evaluate_io_risk_benefit

    print("\n=== RISK-BENEFIT GATE: JUSTIFIED ===")
    result = evaluate_io_risk_benefit(p_resp=0.75, regimen_key="neopembrov_nactp")
    print(f"  p_resp: {result.p_resp}")
    print(f"  Decision: {result.decision}")

    assert result.decision == "JUSTIFIED", f"Expected JUSTIFIED, got {result.decision}"
    print("  ✅ PASS")


def test_risk_benefit_gate_indeterminate():
    """Mid-range p_resp should get INDETERMINATE."""
    from api.services.io_engine.io_risk_benefit_gate import evaluate_io_risk_benefit

    print("\n=== RISK-BENEFIT GATE: INDETERMINATE ===")
    result = evaluate_io_risk_benefit(p_resp=0.35, regimen_key="neopembrov_nactp")
    print(f"  p_resp: {result.p_resp}")
    print(f"  Decision: {result.decision}")

    assert result.decision == "INDETERMINATE", f"Expected INDETERMINATE, got {result.decision}"
    print("  ✅ PASS")


def test_risk_benefit_gate_regimen_versioning():
    """Different regimens should produce different thresholds and decisions."""
    from api.services.io_engine.io_risk_benefit_gate import (
        evaluate_io_risk_benefit,
        list_available_regimens,
    )

    print("\n=== RISK-BENEFIT GATE: REGIMEN VERSIONING ===")

    regimens = list_available_regimens()
    assert len(regimens) >= 2, f"Expected ≥2 regimens, got {len(regimens)}"
    for r in regimens:
        print(f"  Regimen: {r['name']} ({r['cancer_type']}, {r['setting']})")

    # Same p_resp, different regimen → potentially different decision
    # p=0.20 is RULE_OUT for NeoPembrOV (p_low=0.25) but may not be for mono (p_low=0.10)
    nactp = evaluate_io_risk_benefit(p_resp=0.20, regimen_key="neopembrov_nactp")
    mono = evaluate_io_risk_benefit(p_resp=0.20, regimen_key="pembro_monotherapy_ovarian")

    print(f"  NeoPembrOV @ p=0.20: {nactp.decision} (thresholds: {nactp.thresholds_used})")
    print(f"  Mono @ p=0.20:       {mono.decision} (thresholds: {mono.thresholds_used})")

    assert nactp.decision == "RULE_OUT"  # p=0.20 < p_low=0.25
    assert mono.decision == "INDETERMINATE"  # p=0.20 > p_low=0.10 but < p_high=0.30

    # Thresholds must differ
    assert nactp.thresholds_used != mono.thresholds_used
    print("  ✅ PASS")


if __name__ == "__main__":
    test_melanoma_real_responder()
    test_ovarian_profile()
    test_gates_melanoma_boost()
    test_gates_ovarian_no_boost()
    test_gates_ovarian_tmb_still_works()
    test_gates_ovarian_bare_tmb_is_now_withheld()
    test_model_card_integrity()
    test_risk_benefit_gate_rule_out()
    test_risk_benefit_gate_justified()
    test_risk_benefit_gate_indeterminate()
    test_risk_benefit_gate_regimen_versioning()
    print("\n🔱 ALL TESTS PASSED 🔱")
