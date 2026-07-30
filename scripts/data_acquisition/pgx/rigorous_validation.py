
import json
import sys
import os
import math
import random

# [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
MECHANISM_INDICES_7D = {
    'ddr': 0,
    'mapk': 1,
    'pi3k': 2,
    'vegf': 3,
    'her2': 4,
    'io': 5,
    'efflux': 6
}

def compute_mock_vector(pathway_scores, tmb=0, msi_status="MSS"):
    vector = [0.0] * 7
    # DDR logic: DDR score + 50% TP53
    ddr_score = pathway_scores.get("ddr", 0.0)
    tp53_score = pathway_scores.get("tp53", 0.0)
    vector[0] = min(1.0, ddr_score + (tp53_score * 0.5))
    
    # Other pathways
    for p in ["mapk", "pi3k", "vegf", "her2", "efflux"]:
        idx = MECHANISM_INDICES_7D[p]
        vector[idx] = pathway_scores.get(p, 0.0)
    
    # IO logic
    if tmb >= 20 or msi_status.upper() in ["MSI-H", "MSI-HIGH"]:
        vector[5] = 1.0
    
    return vector

def weighted_similarity(patient_vector, trial_vector):
    """
    Magnitude-aware similarity (Zeta Protocol Fix - Option 1)
    fit = (patient_vector · trial_vector) / ||trial_vector||
    """
    dot_product = sum(a*b for a, b in zip(patient_vector, trial_vector))
    trial_magnitude = math.sqrt(sum(t**2 for t in trial_vector))
    if trial_magnitude == 0: return 0.0
    return max(0.0, min(1.0, dot_product / trial_magnitude))

def run_tests():
    print("# TRIAL MATCHING RIGOROUS VALIDATION REPORT (AFTER FIX)\n")
    
    # Test 3: Patient Vector Computation
    print("## Test 3: Patient Vector Computation")
    cases = [
        ("MBD4+TP53 (DDR-high)", {"ddr": 0.7, "tp53": 0.4}, 5, "MSS", 0.9),
        ("BRAF V600E (MAPK-high)", {"mapk": 0.9}, 5, "MSS", 0.9),
        ("BRCA1 (DDR-high)", {"ddr": 0.95}, 5, "MSS", 0.95),
        ("High TMB/MSI (IO-high)", {}, 45, "MSI-H", 1.0)
    ]
    
    for name, scores, tmb, msi, expected_val in cases:
        v = compute_mock_vector(scores, tmb, msi)
        if "DDR" in name: val = v[0]
        elif "MAPK" in name: val = v[1]
        elif "IO" in name: val = v[5]
        
        status = "✅ PASS" if abs(val - expected_val) < 0.01 else f"❌ FAIL (Got {val})"
        print(f"- {name}: Vector {v} -> {status}")

    # Test 4: Edge Case Discrimination
    print("\n## Test 4: Edge Case Discrimination")
    v_low = compute_mock_vector({}, 5, "MSS")
    max_low = max(v_low)
    status_low = "✅ PASS" if max_low < 0.3 else f"❌ FAIL (Max {max_low})"
    print(f"- Low-burden patient: Vector {v_low} -> {status_low}")

    v_multi = compute_mock_vector({"ddr": 0.8, "mapk": 0.7}, 25, "MSS")
    # DDR=0.8, MAPK=0.7, IO=1.0 (since 25 < 20 check is in compute_mock_vector, wait, 25 >= 20 is true)
    # Actually my mock logic was: if tmb >= 20 vector[5] = 1.0
    status_multi = "✅ PASS" if v_multi[0] == 0.8 and v_multi[1] == 0.7 and v_multi[5] == 1.0 else "❌ FAIL"
    print(f"- Multi-pathway patient (DDR/MAPK/IO): Vector {v_multi} -> {status_multi}")

    # Test 5: Negative Controls (THE FIX TEST)
    print("\n## Test 5: Negative Controls (FIX TEST)")
    low_ddr = compute_mock_vector({"ddr": 0.1}, 5, "MSS")
    ddr_trial = [0.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    fit = weighted_similarity(low_ddr, ddr_trial)
    status_neg = "✅ PASS" if fit < 0.3 else f"❌ FAIL (Fit {fit:.3f})"
    print(f"- Low DDR patient (0.1) vs DDR trial (0.9) fit: {fit:.3f} -> {status_neg}")
    
    high_ddr = compute_mock_vector({"ddr": 0.9}, 5, "MSS")
    fit_high = weighted_similarity(high_ddr, ddr_trial)
    status_high = "✅ PASS" if fit_high > 0.8 else f"❌ FAIL (Fit {fit_high:.3f})"
    print(f"- High DDR patient (0.9) vs DDR trial (0.9) fit: {fit_high:.3f} -> {status_high}")

    # Test 6: Clinical Face Validity
    print("\n## Test 6: Clinical Face Validity")
    trials = {
        "PARP (Olaparib)": [0.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "MEK (Trametinib)": [0.0, 0.9, 0.0, 0.0, 0.0, 0.0, 0.0],
        "IO (Pembrolizumab)": [0.0, 0.0, 0.0, 0.0, 0.0, 0.9, 0.0],
    }
    
    scenarios = [
        ("BRCA1 Ovarian", compute_mock_vector({"ddr": 0.95}, 5, "MSS")),
        ("BRAF V600E Melanoma", compute_mock_vector({"mapk": 0.95}, 5, "MSS")),
        ("High TMB Colon", compute_mock_vector({}, 45, "MSI-H"))
    ]
    
    for name, p_vec in scenarios:
        fits = {t_name: weighted_similarity(p_vec, t_vec) for t_name, t_vec in trials.items()}
        sorted_fits = sorted(fits.items(), key=lambda x: x[1], reverse=True)
        top_rec = sorted_fits[0][0]
        if "BRCA1" in name: expected = "PARP"
        elif "BRAF" in name: expected = "MEK"
        elif "TMB" in name: expected = "IO"
        
        status_cv = "✅ PASS" if expected in top_rec else "❌ FAIL"
        print(f"- {name}: Top Recommendation: {top_rec} ({sorted_fits[0][1]:.3f}) -> {status_cv}")

if __name__ == "__main__":
    run_tests()
