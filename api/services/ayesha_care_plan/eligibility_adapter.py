"""
Eligibility Assessment Adapter
------------------------------
Manager Directive: 2026-01-30
Strategy: Deterministic Bridge (Non-LLM)

Composes:
1. Strict Eligibility (HolisticScoreService) - Hard constraints
2. Soft Fit Signals (IntelligenceExtractor) - Contextual boosts

Contract: produces `trial.llm_assessment` schema explicitly.
"""

from typing import Dict, List, Any, Optional
from datetime import datetime
import json

class EligibilityAssessmentAdapter:
    """
    Deterministic adapter to map backend scoring signals to 
    Frontend 'llm_assessment' contract.
    """
    
    @staticmethod
    def assess(
        trial: Dict[str, Any],
        strict_score: float,
        strict_breakdown: List[str],
        biomarker_intelligence: Dict[str, Any],
        patient_context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Produce a deterministic UI-ready eligibility assessment.
        
        Args:
            trial: Raw trial data
            strict_score: 0.0-1.0 score from HolisticScoreService
            strict_breakdown: List of string reasons from HolisticScoreService
            biomarker_intelligence: Dict from IntelligenceExtractor (kelim_fit_score, etc.)
            patient_context: Optional patient profile data
            
        Returns:
            Dict matching the `llm_assessment` schema expected by PatientRecordViewer
        """
        
        # 1. Normalize Scores
        # strict_score is already 0.0-1.0
        # kelim_fit_score is 0.0-5.0 -> normalize to 0.0-1.0 (cap at 5.0)
        kelim_raw = biomarker_intelligence.get("kelim_fit_score", 0.0)
        fit_score = min(kelim_raw / 5.0, 1.0)
        
        # Combined Ranking Score (0.7 strict + 0.3 fit) - Logic Mirror
        combined_score = (0.7 * strict_score) + (0.3 * fit_score)
        
        # 2. Parse Criteria (Map to Schema)
        met_criteria = []
        unmet_criteria = []
        notes = []
        
        # A. Process Strict Breakdown (Strings -> Objects)
        # HolisticScoreService returns strings like "✅ Age eligible..." or "❌ Biomarker mismatch..."
        for item in strict_breakdown:
            is_met = "✅" in item
            is_warn = "⚠️" in item
            is_fail = "❌" in item or "⛔" in item
            
            # Clean text
            clean_text = item.replace("✅", "").replace("❌", "").replace("⚠️", "").replace("⛔", "").strip()
            
            criterion_obj = {
                "criterion": clean_text.split("(")[0].strip(), # "Age eligible"
                "trial_snippet": clean_text,
                "reasoning": "Standard eligibility check",
                "weight": 1.0,
                "source": "HolisticScoreService"
            }
            
            if is_fail:
                # IMPORTANT: Hard failures explicitly go to UNMET
                unmet_criteria.append(criterion_obj)
            elif is_met:
                met_criteria.append(criterion_obj)
            else:
                # Warnings (Unclear) -> Unmet or separate list? 
                # UI has 'unclear_criteria' support too, but adapter spec emphasizes deterministic met/unmet.
                # Let's map warnings to notes or Unmet with low weight if critical.
                # Manager directive: "Missing-data cases become unmet with reasoning='Insufficient data'"
                criterion_obj["reasoning"] = "Insufficient data / Warning"
                criterion_obj["weight"] = 0.5
                # We put them in unmet to force review, or notes. 
                # Let's put in 'unclear_criteria' if we want to match UI fully, 
                # or 'unmet' to be safe. Let's use specific UI field "unclear_criteria" if available.
                # The UI DOES support `unclear_criteria`.
                pass # Handled below
        
        # Map specific strict warnings to lists
        unclear_criteria = []
        for item in strict_breakdown:
            if "⚠️" in item:
                 clean_text = item.replace("⚠️", "").strip()
                 unclear_criteria.append({
                    "criterion": clean_text.split("(")[0].strip(),
                    "trial_snippet": clean_text,
                    "reasoning": "Data missing or ambiguous",
                    "weight": 0.5,
                    "source": "HolisticScoreService"
                 })

        # B. Process Soft Fit Signals (Intelligence -> Met Criteria)
        # Only add if relevant (score > 0)
        fit_reasons = biomarker_intelligence.get("fit_reasons", [])
        for reason in fit_reasons:
            met_criteria.append({
                "criterion": "Biomarker/Mechanism Fit",
                "trial_snippet": reason, # e.g. "Trial uses platinum-based therapy"
                "reasoning": "Aligned with patient's mechanism/profile (legacy intelligence)",
                "weight": 0.3, # Soft signal
                "source": "IntelligenceExtractor"
            })
            
        # 3. Determine Status (Deterministic Decision Table)
        # Rule 1: Any HARD exclusions (unmet strict criteria) -> Likely Ineligible
        # Note: HolisticScoreService puts "❌" for hard fails.
        hard_fail = any("❌" in item or "⛔" in item for item in strict_breakdown)
        
        if hard_fail:
            status = "Likely Ineligible"
        elif strict_score < 1.0 or unclear_criteria:
            # Rule 2: Hard constraints pass but strict score incomplete OR Warnings exist -> Review Required
            # Even if fit is high, if we have warnings (location distant, age unclear), we want review.
            status = "Eligibility Unclear due to missing info" # Matches UI enum
            # "Review Required" is cleaner, but UI checks specific string:
            # UI: 'Likely Eligible', 'Likely Ineligible', 'Eligibility Unclear due to missing info'
            # Let's map "Review Required" conceptual to the UI string.
        elif combined_score >= 0.7:
            # Rule 3: Hard pass + Strong Signal -> Likely Eligible
            status = "Likely Eligible"
        else:
            # Catch-all
            status = "Eligibility Unclear due to missing info"
            
        # SPECIAL OVERRIDE: If high Biomarker Fit (KELIM > 3) but technically "Unclear", boost to "Likely Eligible" ?
        # Manager directive: "Don't let 'kelim_fit_score > 0 boosts eligibility' override hard exclusions"
        # "Else if hard constraints pass but strict score is incomplete... -> Review Required"
        # So we stick to Review Required / Unclear for mixed signals.
        
        # 4. Construct Payload
        return {
            "eligibility_status": status,
            "met_criteria": met_criteria,
            "unmet_criteria": unmet_criteria,
            "unclear_criteria": unclear_criteria,
            "summary": f"Deterministic Assessment: Strict Score {strict_score:.2f} | Fit Score {fit_score:.2f}. " + 
                       ("Hard constraints failed." if hard_fail else "Hard constraints passed."),
            "scores": {
                "strict_eligibility_score": round(strict_score, 2),
                "biomarker_fit_score": round(fit_score, 2),
                "combined_score": round(combined_score, 2)
            },
            "provenance": {
                "version": "eligibility-assessment.v1",
                "method": "deterministic_adapter",
                "llm_used": False,
                "generated_at": datetime.now().isoformat()
            }
        }
