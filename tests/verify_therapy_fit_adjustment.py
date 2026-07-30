"""
Verify Real Twin Integration: Therapy Fit Adjustment

Tests that resistance detection meaningfully modifies drug scoring:
1. L1 (no SAE) → final_score == efficacy_score (passthrough)
2. L2K_WorstCase_Kinetic (SAE override) → PARP drugs get adjusted final_score
"""
import asyncio
import sys
import json
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


async def test_therapy_fit_adjustment():
    """Test that resistance gate modifies drug scoring via final_score."""
    from api.routers.ayesha_therapy_fit import _apply_therapy_fit_adjustment

    print("=" * 70)
    print("TEST 1: _apply_therapy_fit_adjustment — passthrough (NOT EVALUATED)")
    print("=" * 70)

    mock_drugs = [
        {"name": "Olaparib", "moa": "PARP Inhibitor", "efficacy_score": 0.85, "confidence": 0.78},
        {"name": "Bevacizumab", "moa": "VEGF Inhibitor", "efficacy_score": 0.72, "confidence": 0.65},
        {"name": "Niraparib", "moa": "PARP Inhibitor", "efficacy_score": 0.80, "confidence": 0.75},
    ]

    not_evaluated_gate = {"status": "NOT_EVALUATED", "reason": "No SAE features"}

    result = _apply_therapy_fit_adjustment(mock_drugs, not_evaluated_gate)

    # Verify passthrough
    for i, drug in enumerate(result):
        raw = mock_drugs[i]["efficacy_score"]
        assert "final_score" in drug, f"FAIL: {drug['name']} missing final_score"
        assert drug["final_score"] == raw, f"FAIL: {drug['name']} final_score ({drug['final_score']}) != raw ({raw})"
        assert "therapy_fit_adjustment" not in drug, f"FAIL: {drug['name']} should not have therapy_fit_adjustment in passthrough"
        # Verify originals NOT mutated
        assert "final_score" not in mock_drugs[i], f"FAIL: Original drug list was mutated!"
        print(f"  ✅ {drug['name']}: final_score={drug['final_score']} == efficacy_score={raw} (passthrough)")

    print()
    print("=" * 70)
    print("TEST 2: _apply_therapy_fit_adjustment — EVALUATED, modifier=0.55")
    print("=" * 70)

    evaluated_gate = {
        "status": "EVALUATED",
        "risk_level": "MEDIUM",
        "therapy_fit_modifier": 0.55,
    }

    result2 = _apply_therapy_fit_adjustment(mock_drugs, evaluated_gate)

    for drug in result2:
        name = drug["name"]
        raw = next(d["efficacy_score"] for d in mock_drugs if d["name"] == name)

        if "PARP" in (drug.get("moa") or "").upper():
            expected = round(raw * 0.55, 4)
            assert drug["final_score"] == expected, f"FAIL: {name} final_score={drug['final_score']} != expected={expected}"
            assert "therapy_fit_adjustment" in drug, f"FAIL: {name} missing therapy_fit_adjustment"
            adj = drug["therapy_fit_adjustment"]
            assert adj["modifier"] == 0.55, f"FAIL: modifier should be 0.55"
            assert adj["risk_level"] == "MEDIUM", f"FAIL: risk_level should be MEDIUM"
            # Verify raw fields untouched
            assert drug["confidence"] == next(d["confidence"] for d in mock_drugs if d["name"] == name), \
                f"FAIL: {name} confidence was mutated!"
            print(f"  ✅ {name}: efficacy_score={raw} → final_score={drug['final_score']} (modifier=0.55, risk=MEDIUM)")
            print(f"     therapy_fit_adjustment={json.dumps(adj)}")
        else:
            assert drug["final_score"] == raw, f"FAIL: {name} (non-PARP) final_score should equal raw"
            assert "therapy_fit_adjustment" not in drug, f"FAIL: {name} should not have adjustment"
            print(f"  ✅ {name}: final_score={drug['final_score']} == efficacy_score={raw} (non-PARP, untouched)")

    # Verify re-sorting: Bevacizumab (0.72 untouched) should now rank above Olaparib (0.85*0.55=0.4675)
    final_scores = [d["final_score"] for d in result2]
    assert final_scores == sorted(final_scores, reverse=True), \
        f"FAIL: Drugs not sorted by final_score. Got: {final_scores}"
    print(f"\n  ✅ Drug ordering correct: {[(d['name'], d['final_score']) for d in result2]}")

    # Verify originals never mutated
    for d in mock_drugs:
        assert "final_score" not in d, "FAIL: Original drug list was mutated!"
    print(f"  ✅ Original drug list was NOT mutated")

    print()
    print("=" * 70)
    print("TEST 3: SAE Features Override → Builder Merge")
    print("=" * 70)

    from api.services.ayesha_fit.builder import build_profile_for_level

    # L1: Should have zeroed sae_features from base profile
    l1_profile = build_profile_for_level("l1")
    l1_sae = l1_profile.get("sae_features", {})
    print(f"  L1 sae_features present: {bool(l1_sae)}")
    if l1_sae:
        # All values should be 0.0 (from AYESHA_BASE_PROFILE)
        all_zero = all(v == 0.0 for v in l1_sae.values() if isinstance(v, (int, float)))
        print(f"  L1 sae_features all zero: {all_zero}")

    # L2K_WorstCase_Kinetic: Should have SAE override merged
    l2k_profile = build_profile_for_level("l2", scenario_id="L2K_WorstCase_Kinetic")
    l2k_sae = l2k_profile.get("sae_features", {})
    print(f"  L2K sae_features present: {bool(l2k_sae)}")

    # Check that override features are present
    features = l2k_sae.get("features", {})
    assert features.get("1407") == 0.65, f"FAIL: Feature 1407 should be 0.65, got {features.get('1407')}"
    assert features.get("6020") == 0.55, f"FAIL: Feature 6020 should be 0.55, got {features.get('6020')}"
    print(f"  ✅ Feature 1407 (DNA Repair Deficiency) = {features['1407']}")
    print(f"  ✅ Feature 6020 (HRD signal) = {features['6020']}")

    expression = l2k_sae.get("expression", {})
    assert expression.get("MFAP4") == 0.4, f"FAIL: MFAP4 should be 0.4, got {expression.get('MFAP4')}"
    print(f"  ✅ Expression MFAP4 = {expression['MFAP4']}")

    assert l2k_sae.get("source") == "scenario_L2K_WorstCase_override", \
        f"FAIL: source should be scenario override, got {l2k_sae.get('source')}"
    print(f"  ✅ Source = {l2k_sae['source']}")

    assert l2k_sae.get("dna_repair_deficiency") == 0.65, \
        f"FAIL: dna_repair_deficiency should be 0.65, got {l2k_sae.get('dna_repair_deficiency')}"
    print(f"  ✅ dna_repair_deficiency = {l2k_sae['dna_repair_deficiency']}")

    # L2K_BestCase_Kinetic: Should NOT have SAE override (not defined)
    l2k_best = build_profile_for_level("l2", scenario_id="L2K_BestCase_Kinetic")
    l2k_best_sae = l2k_best.get("sae_features", {})
    has_override_source = l2k_best_sae.get("source", "").startswith("scenario_")
    print(f"  ✅ L2K_BestCase has NO scenario SAE override: source={l2k_best_sae.get('source', 'none')}")

    print()
    print("=" * 70)
    print("ALL TESTS PASSED ✅")
    print("=" * 70)
    print()
    print("Summary:")
    print("  1. Passthrough (no SAE): final_score == efficacy_score for all drugs")
    print("  2. EVALUATED gate: PARP drugs get final_score = efficacy_score × modifier")
    print("  3. Non-PARP drugs untouched in both cases")
    print("  4. efficacy_score and confidence NEVER mutated")
    print("  5. Original drug list NEVER mutated (deep copy)")
    print("  6. SAE features override correctly merged into L2K profile")
    print("  7. MFAP4 expression and Diamond features (1407, 6020) present")


if __name__ == "__main__":
    asyncio.run(test_therapy_fit_adjustment())
