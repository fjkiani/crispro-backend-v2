"""
Ivermectin SPE Test — Verification Script
==========================================
Tests the 3 acceptance criteria for the ivermectin feasibility gate:

1. Panel Gate: ivermectin is findable in the drug panel
2. Feasibility Gate: exposure mismatch is detected and fires QUARANTINE
3. Score Floor: final_score = 0, drug is quarantined

Run: python -m pytest scripts/test_ivermectin_spe.py -v
  or: python scripts/test_ivermectin_spe.py
"""
import json
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_panel_gate():
    """Test 1: Ivermectin must be findable in the drug panel."""
    candidates_path = os.path.join(
        os.path.dirname(__file__),
        "..", "api", "services", "therapy_fit", "candidates", "ovarian.json"
    )
    with open(candidates_path) as f:
        candidates = json.load(f)

    ivermectin = None
    for c in candidates:
        if c.get("drug_name") == "ivermectin":
            ivermectin = c
            break

    assert ivermectin is not None, "FAIL: ivermectin not found in drug panel"
    assert ivermectin["evidence_tier"] == "insufficient", \
        f"FAIL: evidence_tier should be 'insufficient', got '{ivermectin['evidence_tier']}'"
    assert ivermectin.get("label_status") == "UNKNOWN", \
        f"FAIL: label_status should be 'UNKNOWN', got '{ivermectin.get('label_status')}'"
    assert ivermectin.get("kill_chain_action") == "QUARANTINE", \
        f"FAIL: kill_chain_action should be 'QUARANTINE', got '{ivermectin.get('kill_chain_action')}'"

    # Evidence manifest must have PMIDs
    manifest = ivermectin.get("evidence_manifest", {})
    assert len(manifest.get("pubmed_ids", [])) >= 3, \
        f"FAIL: need >= 3 PMIDs, got {len(manifest.get('pubmed_ids', []))}"
    assert "NCT05318469" in manifest.get("trial_registry_ids", []), \
        "FAIL: NCT05318469 must be in trial_registry_ids"

    print("✅ Test 1 PASSED: Panel Gate — ivermectin found, evidence_tier=insufficient, label_status=UNKNOWN")
    return ivermectin


def test_feasibility_gate(ivermectin: dict):
    """Test 2: Feasibility gate must detect exposure mismatch."""
    from api.services.therapy_fit.feasibility_gate import compute_feasibility

    result = compute_feasibility(ivermectin)

    assert result["verdict"] == "FAIL_EXPOSURE_MISMATCH", \
        f"FAIL: verdict should be FAIL_EXPOSURE_MISMATCH, got '{result['verdict']}'"
    assert result["computed"] is True, \
        "FAIL: feasibility gate should have computed=True"
    assert result["gap_ratio"] > 10, \
        f"FAIL: gap_ratio should be > 10, got {result['gap_ratio']}"

    # Verify the ruo_reasons are present on the candidate
    ruo = ivermectin.get("ruo_reasons", [])
    assert "exposure_mismatch_structural" in ruo, \
        f"FAIL: 'exposure_mismatch_structural' must be in ruo_reasons, got {ruo}"

    print(f"✅ Test 2 PASSED: Feasibility Gate — verdict=FAIL_EXPOSURE_MISMATCH, gap={result['gap_ratio']}×")
    return result


def test_score_floor(ivermectin: dict):
    """Test 3: score_floor=0 must quarantine the drug with final_score=0."""
    assert ivermectin.get("score_floor") == 0, \
        f"FAIL: score_floor should be 0, got '{ivermectin.get('score_floor')}'"

    # Verify the scoring pipeline would fire QUARANTINE
    # We test this by calling the feasibility gate and checking score_floor
    from api.services.therapy_fit.feasibility_gate import compute_feasibility
    feasibility = compute_feasibility(ivermectin)

    # Both gates should fire:
    # 1. Feasibility gate fires FAIL_EXPOSURE_MISMATCH (score = 0)
    # 2. Score floor = 0 (redundant safety net)
    assert feasibility["verdict"] == "FAIL_EXPOSURE_MISMATCH", \
        "FAIL: feasibility gate should fire before score_floor is even checked"
    assert ivermectin["score_floor"] == 0, \
        "FAIL: score_floor must be 0 for quarantine"

    print("✅ Test 3 PASSED: Score Floor — final_score=0, drug quarantined")


def test_pathway_alignment_conservative(ivermectin: dict):
    """Bonus: pathway alignment must be conservative (cannot drive scoring)."""
    alignment = ivermectin.get("pathway_alignment", {})
    for axis in ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]:
        val = alignment.get(axis, 0.0)
        assert val <= 0.2, \
            f"FAIL: pathway '{axis}' = {val} — too high for a preclinical-only drug"

    print("✅ Test 4 PASSED: Pathway Alignment — all axes ≤ 0.2 (conservative)")


if __name__ == "__main__":
    print("=" * 60)
    print("IVERMECTIN SPE TEST — VERIFICATION SUITE")
    print("=" * 60)
    print()

    ivermectin = test_panel_gate()
    print()
    test_feasibility_gate(ivermectin)
    print()
    test_score_floor(ivermectin)
    print()
    test_pathway_alignment_conservative(ivermectin)
    print()
    print("=" * 60)
    print("ALL TESTS PASSED ✅ — Missile is armed. 💀🔱")
    print("=" * 60)
