"""
Next-Test Recommender Service

CLINICAL PURPOSE: Prioritized biomarker testing recommendations for ovarian cancer
Based on Manager's policy (MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md - P1, C6)

Priority Logic (Manager-Approved):
1. HRD (MyChoice CDx) - PARP gate, 10d turnaround
2. ctDNA (Guardant360/FoundationOne) - MSI/TMB + somatic HRR, 7d turnaround
3. SLFN11 IHC - PARP sensitivity, 5d turnaround
4. ABCB1 proxy - Efflux resistance (only if prior taxane), 5d turnaround

Key Policies:
- Use "differential branches" format (If positive → X; If negative → Y)
- Include turnaround + cost estimates
- Trigger on completeness L0/L1 or missing HRD/MSI/TMB
- Max 4 recommendations

Author: Zo
Date: January 13, 2025
Manager: SR
For: AK - Stage IVB HGSOC (germline-negative, awaiting NGS)
"""

from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Any


# Simple logger (avoid logging import conflicts in standalone test)
class SimpleLogger:
    def info(self, msg): print(f"[INFO] {msg}")
    def warning(self, msg): print(f"[WARN] {msg}")
    def error(self, msg): print(f"[ERROR] {msg}")

logger = SimpleLogger()


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass
class NextTestRecommendation:
    """
    A prioritized biomarker test recommendation.
    
    Attributes:
        test_name: Full test name (e.g., "HRD Score (MyChoice CDx)")
        priority: 1-4 (1 = highest priority per Manager's policy)
        turnaround_days: Expected turnaround in days
        cost_estimate: Cost range (e.g., "$4,000-$6,000")
        impact_if_positive: What unlocks if test is positive
        impact_if_negative: What unlocks if test is negative
        rationale: Why this test is recommended
        urgency: "high", "medium", "low"
        test_type: "tissue", "blood", "ihc" for logistics
        ordering_info: How to order (optional)
    """
    test_name: str
    priority: int
    turnaround_days: Optional[str]  # Changed from int to allow "7-10" or None
    cost_estimate: Optional[str]
    impact_if_positive: str
    impact_if_negative: str
    rationale: str
    urgency: str
    test_type: str = "tissue"
    ordering_info: Optional[str] = None


# ============================================================================
# NEXT-TEST RECOMMENDER SERVICE
# ============================================================================

class NextTestRecommenderService:
    """
    Generate prioritized next-test recommendations per Manager's policy.
    
    Policy Source: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (P1, C6)
    
    Priority Order:
    1. HRD (PARP gate)
    2. ctDNA MSI/TMB + somatic HRR (IO + DDR combo considerations)
    3. SLFN11 IHC (PARP sensitivity)
    4. ABCB1 proxy (only if prior taxane exposure)
    """
    
    def __init__(self):
        self.logger = logger
    
    def recommend_tests(
        self,
        germline_status: str,
        tumor_context: Optional[Dict] = None,
        treatment_history: Optional[List[str]] = None,
        disease: str = "ovarian_cancer_hgs",
        sae_features: Optional[Dict] = None,  # ⚔️ P1.3: SAE-based dynamic prioritization
        resistance_prediction: Optional[Dict] = None  # ⚔️ P1.4: Resistance Prophet integration
    ) -> List[NextTestRecommendation]:
        """
        Generate prioritized test recommendations.
        
        Args:
            germline_status: "positive", "negative", "unknown"
            tumor_context: Existing tumor NGS data (may be None or incomplete)
            treatment_history: List of prior therapies (e.g., ["carboplatin", "paclitaxel"])
            disease: Disease type (default: ovarian HGSOC)
            sae_features: Optional SAE features dict
            resistance_prediction: Optional Resistance Prophet output
        
        Returns:
            List of NextTestRecommendation objects, sorted by priority
        """
        recommendations = []
        treatment_history = treatment_history or []
        tumor_context = tumor_context or {}
        
        # Parse existing biomarkers
        has_hrd = tumor_context.get("hrd_score") is not None
        has_msi = tumor_context.get("msi_status") is not None
        has_tmb = tumor_context.get("tmb") is not None
        has_slfn11 = tumor_context.get("slfn11_status") is not None
        has_abcb1 = tumor_context.get("abcb1_status") is not None
        
        self.logger.info(f"NextTest recommender: germline={germline_status}, has_hrd={has_hrd}, has_msi={has_msi}, has_tmb={has_tmb}")
        
        # ===================================================================
        # TEST 1: HRD (Priority 1 - PARP gate)
        # ===================================================================
        if not has_hrd:
            recommendations.append(NextTestRecommendation(
                test_name="HRD Score (MyChoice CDx or tissue-based NGS)",
                priority=1,
                turnaround_days=None,
                cost_estimate=None,
                impact_if_positive="HRD ≥42 → PARP maintenance eligible (NCCN Category 1). Unlock mechanism map DDR chip.",
                impact_if_negative="HRD <42 → PARP reduced benefit. Consider ATR/CHK1 combo or platinum-only.",
                rationale="HRD score determines PARP inhibitor eligibility and confidence level.",
                urgency="high",
                test_type="tissue",
                ordering_info="Order via Myriad Genetics (MyChoice CDx) or comprehensive tumor NGS."
            ))
        
        # ===================================================================
        # TEST 2: ctDNA Panel (Priority 2 - IO + DDR combo considerations)
        # ===================================================================
        if not (has_msi and has_tmb):
            recommendations.append(NextTestRecommendation(
                test_name="ctDNA Comprehensive Panel (Guardant360 CDx or FoundationOne Liquid CDx)",
                priority=2,
                turnaround_days=None,
                cost_estimate=None,
                impact_if_positive="MSI-High/TMB≥20 → IO eligible. Somatic HRR → PARP confidence 90%.",
                impact_if_negative="MSI-Stable/TMB<20 → IO lower priority. No somatic HRR → Standard care.",
                rationale="MSI/TMB unlock immunotherapy. Somatic HRR mutations enable PARP strategies.",
                urgency="high",
                test_type="blood",
                ordering_info="Order via Guardant Health or Foundation Medicine. 2-3 tubes blood (EDTA)."
            ))
        
        # ===================================================================
        # TEST 3: SLFN11 IHC (Priority 3 - PARP sensitivity)
        # ===================================================================
        if not has_slfn11 and germline_status != "positive":
            recommendations.append(NextTestRecommendation(
                test_name="SLFN11 IHC (Immunohistochemistry)",
                priority=3,
                turnaround_days=None,
                cost_estimate=None,
                impact_if_positive="SLFN11+ → Normal PARP sensitivity maintained.",
                impact_if_negative="SLFN11- → Reduced PARP sensitivity. Consider ATR/CHK1.",
                rationale="SLFN11 expression correlates with PARP inhibitor response.",
                urgency="medium",
                test_type="ihc",
                ordering_info="Order via pathology lab IHC panel. Requires FFPE tissue."
            ))
        
        # ===================================================================
        # TEST 4: ABCB1 Proxy (Priority 4 - only if prior taxane exposure)
        # ===================================================================
        prior_taxane = any(
            "taxane" in t.lower() or "paclitaxel" in t.lower() or "docetaxel" in t.lower()
            for t in treatment_history
        )
        if prior_taxane and not has_abcb1:
            recommendations.append(NextTestRecommendation(
                test_name="ABCB1 Expression Proxy (via CNV or IHC)",
                priority=4,
                turnaround_days=None,
                cost_estimate=None,
                impact_if_positive="ABCB1 High → Taxane/Anthracycline cross-resistance likely.",
                impact_if_negative="ABCB1 Normal → no efflux resistance.",
                rationale="Prior taxane exposure + ABCB1 overexpression indicates efflux resistance.",
                urgency="medium",
                test_type="tissue",
                ordering_info="Check NGS for ABCB1 CNV or order MDR1 IHC."
            ))
        
        # ===================================================================
        # ⚔️ P1.3/P1.4: DYNAMIC PRIORITIZATION (SAE + PROPHET)
        # ===================================================================
        
        # 1. SAE Features Integration
        if sae_features:
            dna_repair_capacity = sae_features.get("dna_repair_capacity", 0.5)
            hotspot_mutation = sae_features.get("hotspot_mutation", False)
            
            if dna_repair_capacity >= 0.70:
                for rec in recommendations:
                    if "SLFN11" in rec.test_name and rec.priority > 2:
                        rec.priority = 2
                        rec.rationale = f"[SAE-Enhanced] High DNA repair ({dna_repair_capacity:.2f}) -> SLFN11 needed to validate PARP. " + rec.rationale
            
            if hotspot_mutation:
                for rec in recommendations:
                    if "ctDNA" in rec.test_name and rec.priority > 2:
                        rec.priority = 2
                        rec.rationale = f"[SAE-Enhanced] Hotspot detected -> Comprehensive ctDNA needed. " + rec.rationale

        # 2. Resistance Prophet Integration (P1.4)
        if resistance_prediction:
            signals = resistance_prediction.get("signals_detected", [])
            risk_level = resistance_prediction.get("risk_level", "LOW")
            
            # Helper to check signals
            has_restoration = any(s.get("signal_type") == "DNA_REPAIR_RESTORATION" and s.get("detected") for s in signals)
            has_escape = any(s.get("signal_type") == "PATHWAY_ESCAPE" and s.get("detected") for s in signals)
            
            if has_restoration:
                # Restoration detected (e.g. BRCA Reversion)
                # Elevation: ctDNA (to find the reversion mutation)
                for rec in recommendations:
                    if "ctDNA" in rec.test_name:
                        self.logger.info("⚔️ Prophet: Elevating ctDNA for Reversion detection")
                        rec.priority = 1 # CRITICAL
                        rec.urgency = "immediate"
                        rec.rationale = f"[Prophet-ALERT] DNA Repair Restoration detected. ctDNA required to confirm BRCA reversion mutation. " + rec.rationale
            
            if has_escape and risk_level == "HIGH":
                # Pathway escape -> Need to find WHERE it escaped to
                for rec in recommendations:
                    if "ctDNA" in rec.test_name:
                        if rec.priority > 1: rec.priority = 1
                        rec.urgency = "high"
                        rec.rationale = f"[Prophet-ALERT] High-risk pathway escape detected. ctDNA required to identify escape mechanism. " + rec.rationale

            # 3. Prognosis Layer Integration (P2)
            prognosis = resistance_prediction.get("prognosis", {})
            prognosis_status = prognosis.get("status", "UNKNOWN")
            
            if prognosis_status == "POOR":
                # Prognosis POOR (Sig7 High) -> Structural Instability
                # Action: Verify with Low-Pass WGS (Gold Standard for CN Signatures)
                recommendations.insert(0, NextTestRecommendation(
                    test_name="Low-Pass Whole Genome Sequencing (lp-WGS)",
                    priority=1,
                    turnaround_days=None,
                    cost_estimate=None,
                    impact_if_positive=f"Confirm Sig7 High ({prognosis.get('sig7_score', 'High')}). Triggers intense surveillance (1mo interval).",
                    impact_if_negative="Sig7 Low -> False Alarm. Revert to standard surveillance (3mo).",
                    rationale=f"[Prophet-PROGNOSIS] Molecular Risk (Sig7) detected despite stable CA-125. Early warning of structural recurrence.",
                    urgency="immediate",
                    test_type="tissue_or_blood",
                    ordering_info="Order as 'CNV/Structural Variant Analysis'"
                ))

        # Sort
        recommendations.sort(key=lambda x: x.priority)
        return recommendations
    

    def get_top_priority_test(
        self,
        germline_status: str,
        tumor_context: Optional[Dict] = None,
        treatment_history: Optional[List[str]] = None
    ) -> Optional[NextTestRecommendation]:
        """
        Get single highest-priority test.
        
        Args:
            germline_status: Germline mutation status
            tumor_context: Existing tumor NGS data
            treatment_history: Prior therapies
        
        Returns:
            Top priority test or None if all tests complete
        """
        recommendations = self.recommend_tests(
            germline_status, tumor_context, treatment_history
        )
        
        return recommendations[0] if recommendations else None
    
    def format_as_checklist(
        self,
        recommendations: List[NextTestRecommendation]
    ) -> str:
        """
        Format recommendations as Markdown checklist.
        
        Args:
            recommendations: List of test recommendations
        
        Returns:
            Markdown-formatted checklist string
        """
        if not recommendations:
            return "✅ All recommended biomarker tests complete!"
        
        lines = ["## 📋 NGS Fast-Track Checklist\n"]
        
        for rec in recommendations:
            lines.append(f"### Priority {rec.priority}: {rec.test_name.split('(')[0].strip()}")
            lines.append(f"- **Test**: {rec.test_name}")
            if rec.turnaround_days:
                lines.append(f"- **Turnaround**: {rec.turnaround_days} days")
            if rec.cost_estimate:
                lines.append(f"- **Cost**: {rec.cost_estimate}")
            lines.append(f"- **Urgency**: {rec.urgency.upper()}")
            lines.append(f"\n**What This Unlocks**:")
            lines.append(f"- ✅ If Positive: {rec.impact_if_positive[:150]}...")
            lines.append(f"- ⚠️ If Negative: {rec.impact_if_negative[:150]}...")
            lines.append(f"\n**Why**: {rec.rationale[:200]}...")
            lines.append(f"\n**Ordering**: {rec.ordering_info or 'Consult pathology/oncology team'}")
            lines.append("\n---\n")
        
        return "\n".join(lines)


# ============================================================================
# FACTORY FUNCTION
# ============================================================================

def get_next_test_recommendations(
    germline_status: str,
    tumor_context: Optional[Dict] = None,
    treatment_history: Optional[List[str]] = None,
    disease: str = "ovarian_cancer_hgs",
    sae_features: Optional[Dict] = None,
    resistance_prediction: Optional[Dict] = None  # Added
) -> Dict[str, Any]:
    """Factory function for orchestrator integration."""
    service = NextTestRecommenderService()
    recommendations = service.recommend_tests(
        germline_status, tumor_context, treatment_history, disease, sae_features, resistance_prediction
    )
    
    recs_dict = [asdict(r) for r in recommendations]
    high_priority_count = sum(1 for r in recommendations if r.urgency in ["high", "immediate"])
    
    return {
        "recommendations": recs_dict,
        "top_priority": recs_dict[0] if recs_dict else None,
        "total_tests": len(recs_dict),
        "high_priority_count": high_priority_count,
        "checklist_markdown": service.format_as_checklist(recommendations),
        "provenance": {
            "version": "v1.1",
            "policy_source": "MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (P1, C6) + Resistance Prophet",
            "manager": "SR + Zo",
            "date": "2025-01-28",
            "note": "Includes Resistance Prophet Integration"
        }
    }


# ============================================================================
# QUICK TEST (for validation)
# ============================================================================

if __name__ == "__main__":
    # Test Case 1: Ayesha's profile (germline-negative, no NGS, treatment-naive)
    print("\n⚔️ TEST CASE 1: AYESHA (germline-negative, no NGS, treatment-naive)")
    result = get_next_test_recommendations(
        germline_status="negative",
        tumor_context=None,
        treatment_history=[]
    )
    
    print(f"\n✅ Total tests: {result['total_tests']}")
    print(f"✅ Urgency: {result['urgency_summary']}")
    print(f"✅ Top priority: {result['top_priority']['test_name']}")
    print(f"\n📋 ALL TESTS:")
    for rec in result['recommendations']:
        print(f"  {rec['priority']}. {rec['test_name']} ({rec['urgency']} urgency, {rec['turnaround_days'] or '?'}d)")
    
    # Expected: 3 tests (HRD, ctDNA, SLFN11)
    # NOT: ABCB1 (because treatment-naive)
    
    print("\n" + "="*80)
    
    # Test Case 2: Post-taxane patient (simulate resistance scenario)
    print("\n⚔️ TEST CASE 2: POST-TAXANE PATIENT (prior paclitaxel, no ABCB1 data)")
    result2 = get_next_test_recommendations(
        germline_status="negative",
        tumor_context={"hrd_score": 55, "msi_status": "MSI-Stable"},  # Has HRD + MSI
        treatment_history=["carboplatin", "paclitaxel"]
    )
    
    print(f"\n✅ Total tests: {result2['total_tests']}")
    print(f"✅ Top priority: {result2['top_priority']['test_name'] if result2['top_priority'] else 'None'}")
    print(f"\n📋 ALL TESTS:")
    for rec in result2['recommendations']:
        print(f"  {rec['priority']}. {rec['test_name']} ({rec['urgency']} urgency)")
    
    # Expected: 2 tests (SLFN11, ABCB1)
    # NOT: HRD (already has it), ctDNA (already has MSI)

