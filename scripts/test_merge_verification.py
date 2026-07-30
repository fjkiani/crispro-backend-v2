"""
Merge Verification — Agent 2 Wins + 3 Gaps
===========================================
Run: python3 scripts/test_merge_verification.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.therapy_fit.feasibility_gate import (
    compute_feasibility,
    build_display_card,
    enforce_quarantine_override,
    QuarantineOverrideException,
)

CANDIDATES_PATH = os.path.join(
    os.path.dirname(__file__),
    "..", "api", "services", "therapy_fit", "candidates", "ovarian.json"
)


def load_drug(name):
    with open(CANDIDATES_PATH) as f:
        for c in json.load(f):
            if c.get("drug_name") == name:
                return c
    raise ValueError(f"{name} not in panel")


def test_pmid_35334396_merged():
    """Agent 2 Win: PMID 35334396 (precipitation artifact) merged into ivermectin."""
    ivm = load_drug("ivermectin")
    pmids = ivm["evidence_manifest"]["pubmed_ids"]
    assert "35334396" in pmids, f"FAIL: PMID 35334396 not in ivermectin PMIDs: {pmids}"
    assert len(pmids) == 4, f"FAIL: expected 4 PMIDs, got {len(pmids)}"

    # Check artifact summary exists
    summaries = ivm["evidence_manifest"]["outcome_summaries"]
    artifact_flag = [s for s in summaries if s.get("pmid") == "35334396"]
    assert len(artifact_flag) == 1, "FAIL: PMID 35334396 outcome summary missing"
    assert "ARTIFACT FLAG" in artifact_flag[0]["summary"], "FAIL: precipitation artifact not flagged"

    print("✅ Agent 2 Win: PMID 35334396 merged (precipitation artifact flag)")


def test_gap2_ui_display_card():
    """Gap 2: UI display contract generates correct badges and labels."""
    # Quarantined drug (ivermectin)
    ivm = load_drug("ivermectin")
    feas = compute_feasibility(ivm)
    card = build_display_card(ivm, feas)

    assert card["display_badge"] == "⛔ Insufficient", f"FAIL: badge = {card['display_badge']}"
    assert card["show_combined_score"] is False, "FAIL: quarantined drug should hide score"
    assert card["show_mechanism_fit"] is False, "FAIL: quarantined drug should hide mechanism"
    assert "250" in card["feasibility_label"], f"FAIL: label = {card['feasibility_label']}"
    assert card["ruo_badge"] is not None, "FAIL: ruo_badge missing"
    assert card["quarantine_reason"] is not None, "FAIL: quarantine_reason missing"
    print(f"  ✅ Ivermectin card: {card['display_badge']} | {card['feasibility_label']}")

    # Non-quarantined drug (metformin)
    met = load_drug("metformin")
    feas_m = compute_feasibility(met)
    card_m = build_display_card(met, feas_m)

    assert card_m["display_badge"] == "🟢 Phase II", f"FAIL: badge = {card_m['display_badge']}"
    assert card_m["show_combined_score"] is True, "FAIL: metformin should show score"
    assert card_m["show_mechanism_fit"] is True, "FAIL: metformin should show mechanism"
    assert card_m["quarantine_reason"] is None, "FAIL: metformin should not be quarantined"
    print(f"  ✅ Metformin card:  {card_m['display_badge']} | {card_m['feasibility_label']}")

    # Conditional drug (disulfiram)
    dis = load_drug("disulfiram")
    feas_d = compute_feasibility(dis)
    card_d = build_display_card(dis, feas_d)

    assert "Borderline" in card_d["feasibility_label"], f"FAIL: label = {card_d['feasibility_label']}"
    print(f"  ✅ Disulfiram card: {card_d['display_badge']} | {card_d['feasibility_label']}")

    print("✅ Gap 2 CLOSED: UI display contract verified")


def test_gap3_override_enforcement():
    """Gap 3: Override enforcement blocks unauthorized access."""
    ivm = load_drug("ivermectin")

    # No override requested — should return quarantine info
    result = enforce_quarantine_override(ivm)
    assert result["override_granted"] is False, "FAIL: should not grant without request"
    print("  ✅ No override requested → denied")

    # Override requested WITHOUT authorization → should raise
    try:
        enforce_quarantine_override(ivm, override_requested=True)
        assert False, "FAIL: should have raised QuarantineOverrideException"
    except QuarantineOverrideException as e:
        assert "IND number or IRB approval" in str(e), f"FAIL: wrong message: {e}"
    print("  ✅ Override without auth → QuarantineOverrideException raised")

    # Override with IND number → should grant
    result = enforce_quarantine_override(ivm, override_requested=True, ind_number="IND-2025-001")
    assert result["override_granted"] is True, "FAIL: should grant with IND"
    assert result["authorization_type"] == "IND", "FAIL: should be IND type"
    print("  ✅ Override with IND → granted")

    # Override with IRB → should grant
    result = enforce_quarantine_override(ivm, override_requested=True, irb_approval="IRB-MGH-2025")
    assert result["override_granted"] is True, "FAIL: should grant with IRB"
    assert result["authorization_type"] == "IRB", "FAIL: should be IRB type"
    print("  ✅ Override with IRB → granted")

    # Non-quarantined drug → no enforcement needed
    met = load_drug("metformin")
    result = enforce_quarantine_override(met)
    assert result["override_granted"] is True, "FAIL: metformin not quarantined"
    assert result["authorization_type"] == "not_required", "FAIL: should be not_required"
    print("  ✅ Non-quarantined drug → no enforcement")

    print("✅ Gap 3 CLOSED: Override enforcement verified")


if __name__ == "__main__":
    print("=" * 65)
    print("MERGE + GAP CLOSURE VERIFICATION")
    print("=" * 65)
    print()

    test_pmid_35334396_merged()
    print()
    test_gap2_ui_display_card()
    print()
    test_gap3_override_enforcement()
    print()

    print("=" * 65)
    print("ALL MERGE + GAP TESTS PASSED ✅ 💀🔱")
    print("=" * 65)
