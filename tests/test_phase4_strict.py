import unittest
import asyncio
from api.services.holistic_score_service import (
    HolisticScoreService, 
    RankingTrace, 
    HolisticScoreResult,
    MECHANISM_FIT_WEIGHT,
    ELIGIBILITY_WEIGHT,
    PGX_SAFETY_WEIGHT,
    RESISTANCE_RISK_WEIGHT
)

class TestPhase4StrictContract(unittest.TestCase):
    """
    Phase 4c: Strict Scoring Contract Regression Tests.
    
    Verifies:
    1. Hard Gate Failures -> 0.0 Post-Gate Score
    2. RankingTrace captures Pre/Post scores accurately
    3. Eligibility Breakdown derived solely from Gate Results
    4. Deterministic Platinum Status flipping
    """
    
    def setUp(self):
        self.service = HolisticScoreService()
        
        # Base Patient (Good Candidate)
        self.patient_base = {
            "patient_id": "PT_STRICT_001",
            "disease": "Ovarian Cancer",
            "age": 55,
            "biomarkers": {
                "folr1": "POSITIVE",
                "platinum": "RESISTANT",
                "hrd": "POSITIVE"
            },
            "mechanism_vector": [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1], # Strong DDR match
            "sae_features": {"feature1": 0.5} # Mock features for resistance
        }
        
        # Base Trial (Recruiting, Matches Disease)
        self.trial_base = {
            "nct_id": "NCT_STRICT_001",
            "title": "Strict Contract Trial",
            "overall_status": "Recruiting",
            "conditions": ["Ovarian Cancer"],
            "minimum_age": "18 Years",
            "maximum_age": "100 Years",
            "moa_vector": {"ddr": 1.0}, # Perfect match
            "eligibility_requirements": {
                "requires_folr1": True,
                "requires_platinum_resistant": True
            }
        }

    def test_hard_fail_enforcement_recruiting(self):
        """Test 1: Hard Fail on Recruitment Status -> 0.0 Score."""
        # Modify trial to be NOT recruiting
        trial = self.trial_base.copy()
        trial["overall_status"] = "COMPLETED"
        
        result = asyncio.run(self.service.compute_holistic_score(self.patient_base, trial))
        
        # Assertions
        self.assertEqual(result.holistic_score, 0.0, "Post-gate score must be 0.0 for stopped trial")
        self.assertEqual(result.ranking_trace.post_gate_score, 0.0)
        self.assertTrue(result.ranking_trace.hard_fail)
        self.assertIn("Recruiting gate failed", result.ranking_trace.hard_fail_reasons)
        
        # Verify Pre-Gate score was actually high (logic check)
        # Mechanism (0.4 * ~0.9) + Eligibility (0.3 * ~0.0?? No, eligibility score itself drops too)
        # Wait, if recruiting fails, eligibility score component is low, but other parts are high.
        self.assertGreater(result.pre_gate_score, 0.0, "Pre-gate score should be > 0.0 despite hard fail")

    def test_hard_fail_biomarker_folr1(self):
        """Test 2: Hard Fail on FOLR1 -> 0.0 Score."""
        # Patient is FOLR1 Negative
        patient = self.patient_base.copy()
        patient["biomarkers"] = {"folr1": "NEGATIVE", "platinum": "RESISTANT"} # Ensure other gates pass
        
        trial = self.trial_base.copy() # Requires FOLR1
        
        result = asyncio.run(self.service.compute_holistic_score(patient, trial))
        
        self.assertEqual(result.holistic_score, 0.0)
        self.assertTrue(result.ranking_trace.hard_fail)
        self.assertIn("FOLR1 gate failed", result.ranking_trace.hard_fail_reasons)
        
        # Check source of truth for breakdown
        breakdown_str = str(result.eligibility_breakdown)
        self.assertIn("⛔ FOLR1+ Required but Patient is Negative", breakdown_str)

    def test_platinum_status_flip_determinism(self):
        """Test 3: Platinum Status Flip (Sensitive -> Resistant)."""
        trial = self.trial_base.copy() # Requires Resistant
        
        # Case A: Sensitive Patient (Should Fail)
        patient_sens = self.patient_base.copy()
        patient_sens["biomarkers"] = {
            "folr1": "POSITIVE", 
            "platinum": "SENSITIVE",  # Mismatch
            "hrd": "POSITIVE"
        }
        
        res_A = asyncio.run(self.service.compute_holistic_score(patient_sens, trial))
        self.assertEqual(res_A.holistic_score, 0.0, "Sensitive patient should fail Resistant trial")
        self.assertTrue(res_A.ranking_trace.hard_fail)
        
        # Case B: Resistant Patient (Should Pass)
        patient_res = self.patient_base.copy()
        patient_res["biomarkers"] = {
            "folr1": "POSITIVE",
            "platinum": "RESISTANT", # Match
            "hrd": "POSITIVE"
        }
        
        res_B = asyncio.run(self.service.compute_holistic_score(patient_res, trial))
        self.assertGreater(res_B.holistic_score, 0.6, "Resistant patient should match high score")
        self.assertFalse(res_B.ranking_trace.hard_fail)
        self.assertEqual(res_B.ranking_trace.post_gate_score, res_B.ranking_trace.pre_gate_score)

    def test_pre_gate_vs_post_gate_visibility(self):
        """Test 4: Verify visibility of Pre-Gate score when Hard Fail occurs."""
        # Setup: Perfect match EXCEPT Age
        patient = self.patient_base.copy()
        patient["age"] = 12 # Child
        
        trial = self.trial_base.copy()
        trial["minimum_age"] = "18 Years"
        
        result = asyncio.run(self.service.compute_holistic_score(patient, trial))
        
        # Hard fail confirmed
        self.assertEqual(result.holistic_score, 0.0)
        
        # Pre-gate score should be substantial
        # Mechnism (0.4 * 0.9 = 0.36) + PGx (~0.15) + Resistance (~0.15) + Eligibility (~0.5 * 0.3 = 0.15)
        # Even with Age fail, other eligibility components pass (Recruiting, Disease, Location, Biomarkers)
        # Eligibility score: 
        # Recruiting (1.0), Disease (1.0), Age (0.0), Location (N/A?), Biomarkers (FOLR1=1.0, Plat=1.0)
        # Avg Elig = (1+1+0+1+1)/5 = 0.8 * 0.3 = 0.24
        # Total approx > 0.6
        
        self.assertGreater(result.pre_gate_score, 0.5, "Pre-gate score should reflect other matching factors")
        # holistic_score IS the post-gate score in the result object
        self.assertNotEqual(result.pre_gate_score, result.holistic_score)
        self.assertEqual(result.holistic_score, result.ranking_trace.post_gate_score)
        
        print(f"\n[Trace Validity] Pre: {result.pre_gate_score}, Post: {result.holistic_score}")
        print(f"Hard Fail Reasons: {result.ranking_trace.hard_fail_reasons}")

if __name__ == "__main__":
    unittest.main()
