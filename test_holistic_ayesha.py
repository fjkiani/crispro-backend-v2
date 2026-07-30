
import requests
import json
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AyeshaTest")

API_URL = "http://localhost:8000/api/holistic-score/compute"

# 1. Ayesha's Profile (from Document)
ayesha_profile = {
    "disease": "Ovarian Cancer",
    "age": 40,
    "location": {"state": "NY"},
    "mutations": [
        {"gene": "MBD4", "variant": "c.1293delA"},
        {"gene": "TP53", "variant": "dysfunction"}
    ],
    "germline_variants": [
        {"gene": "MBD4", "variant": "c.1293delA"}, # Not a standard pharmagene but included
        {"gene": "PDGFRA", "variant": "c.2263T>C"}
    ],
    "mechanism_vector": [0.88, 0.12, 0.15, 0.10, 0.05, 0.20, 0.0], # DDR High
    "sae_features": {"dnab": 0.8, "p53": -1.0} # Dummy SAE for Prophet
}

# 2. Trial 1: PARP Inhibitor (Targeted)
trial_parp = {
    "nctId": "NCT_PARP_001",
    "title": "Phase III Trial of Olaparib in HGSOC",
    "moa_vector": [0.90, 0.0, 0.1, 0.0, 0.0, 0.0, 0.0], # DDR Focused
    "conditions": ["Ovarian Cancer", "Fallopian Tube Cancer"],
    "overall_status": "RECRUITING",
    "minimum_age": "18 Years",
    "locations": [{"state": "NY"}, {"state": "MA"}]
}

# 3. Trial 2: Anti-VEGF (Mismatch)
trial_vegf = {
    "nctId": "NCT_VEGF_001",
    "title": "Phase II Trial of Bevacizumab",
    "moa_vector": [0.0, 0.0, 0.0, 0.95, 0.0, 0.05, 0.0], # VEGF Focused
    "conditions": ["Ovarian Cancer"],
    "overall_status": "RECRUITING",
    "minimum_age": "18 Years"
}

def test_trial(trial, drug_name):
    payload = {
        "patient_profile": ayesha_profile,
        "trial": trial,
        "drug": drug_name
    }
    
    try:
        response = requests.post(API_URL, json=payload)
        response.raise_for_status()
        result = response.json()
        
        print(f"\n--- Results for {trial['nctId']} ({drug_name}) ---")
        print(f"Holistic Score: {result['holistic_score']}")
        print(f"Interpretation: {result['interpretation']}")
        print(f"Components:")
        print(f"  - Mechanism:  {result['mechanism_fit_score']}")
        print(f"  - Eligibility:{result['eligibility_score']}")
        print(f"  - PGx Safety: {result['pgx_safety_score']}")
        print(f"  - Resistance: {result['resistance_risk_score']}  <-- NEW")
        print(f"Formula Weights: {result['weights']}")
        
        return result
    except Exception as e:
        print(f"Error testing {trial['nctId']}: {e}")
        if hasattr(e, 'response') and e.response:
            print(e.response.text)
        return None

if __name__ == "__main__":
    print("Testing Ayesha's Holistic Scoring...")
    
    # Test PARP
    res_parp = test_trial(trial_parp, "Olaparib")
    
    # Test VEGF
    res_vegf = test_trial(trial_vegf, "Bevacizumab")
    
    if res_parp and res_vegf:
        if res_parp['holistic_score'] > res_vegf['holistic_score']:
            print("\n✅ SUCCESS: PARP trial ranked higher than VEGF trial.")
        else:
            print("\n❌ FAILED: Ranking logic incorrect.")
