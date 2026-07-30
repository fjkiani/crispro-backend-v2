"""
Ayesha Trials Router - SOC Recommendations

Functions for generating standard-of-care recommendations.
"""
from typing import Dict, Any
from datetime import datetime


def generate_soc_recommendation(request) -> Dict[str, Any]:
    """
    Generate standard-of-care recommendation for Ayesha.
    
    NCCN Guidelines for Stage IVB HGSOC:
    - Carboplatin + Paclitaxel (standard)
    - + Bevacizumab (if ascites/peritoneal disease present)
    
    Confidence: 95-100% (guideline-aligned, no predictions)
    
    Args:
        request: Ayesha's profile (AyeshaTrialSearchRequest)
    
    Returns:
        SOC recommendation dict
    """
    regimen = "Carboplatin AUC 5-6 + Paclitaxel 175 mg/m²"
    add_ons = []
    
    # Bevacizumab add-on if ascites/peritoneal
    if request.has_ascites or request.has_peritoneal_disease:
        add_ons.append({
            "drug": "Bevacizumab 15 mg/kg",
            "rationale": "Ascites/peritoneal disease present → bevacizumab reduces progression risk",
            "evidence": "GOG-218 (HR 0.72, p<0.001), ICON7 (HR 0.81 for high-risk, p=0.04)"
        })
    
    confidence = 0.95  # NCCN guideline-aligned
    confidence_gate_reasons = [
        "NCCN Category 1 recommendation for Stage IVB HGSOC",
        "Carboplatin + Paclitaxel is standard frontline therapy",
        "Bevacizumab add-on indicated for ascites/peritoneal disease (GOG-218, ICON7)"
    ]
    
    # Clinical details
    detailed_dosing = {
        "carboplatin": {
            "dose": "AUC 5-6 mg/mL/min",
            "calculation": "Calvert formula using CrCl (GFR)",
            "infusion_time": "30-60 minutes",
            "premedication": "Antiemetics (5-HT3 antagonist + dexamethasone)"
        },
        "paclitaxel": {
            "dose": "175 mg/m² IV",
            "infusion_time": "3 hours",
            "premedication": "Dexamethasone 20mg PO/IV, diphenhydramine 50mg IV, ranitidine 50mg IV (prevent hypersensitivity)"
        }
    }
    
    if add_ons:
        detailed_dosing["bevacizumab"] = {
            "dose": "15 mg/kg IV",
            "infusion_time": "90 minutes (first dose), 60 min (subsequent if tolerated)",
            "continuation": "Continue for up to 15 months total OR until progression",
            "contraindications": "⚠️ Monitor for bowel perforation, wound healing complications, hypertension, proteinuria"
        }
    
    monitoring_protocol = {
        "baseline": [
            "CBC with differential",
            "CMP (renal/hepatic function)",
            "CA-125",
            "CT chest/abdomen/pelvis with contrast",
            "Pregnancy test (if applicable)"
        ],
        "during_treatment": [
            "CBC before each cycle (watch for cytopenias)",
            "CMP every cycle (carboplatin nephrotoxicity)",
            "CA-125 every cycle (track response)",
            "Imaging every 3 cycles (RECIST 1.1)",
            "Blood pressure every visit (if on bevacizumab)",
            "Urinalysis for proteinuria (if on bevacizumab)"
        ],
        "toxicity_watch": [
            "Peripheral neuropathy (paclitaxel) - consider dose reduction if Grade ≥2",
            "Thrombocytopenia (carboplatin) - hold if platelets <100K, reduce if persistent",
            "GI perforation risk (bevacizumab) - educate patient on warning signs",
            "Hypertension (bevacizumab) - target BP <140/90, add antihypertensives if needed"
        ],
        "response_assessment": "RECIST 1.1 criteria + CA-125 GCIG criteria (confirmed by repeat measurement)"
    }
    
    schedule_detailed = {
        "induction": "6 cycles every 21 days (carboplatin + paclitaxel ± bevacizumab)",
        "maintenance": "Bevacizumab continuation (if started) up to 15 months total OR progression",
        "typical_duration": "~18 weeks induction (6 cycles × 3 weeks) + up to 12 months maintenance",
        "adjustments": {
            "dose_reduction": "Consider for Grade 3-4 toxicity (neuropathy, cytopenias)",
            "delay": "Up to 2 weeks for recovery from toxicity",
            "discontinuation": "Disease progression, unacceptable toxicity, patient preference"
        }
    }
    
    return {
        "regimen": regimen,
        "add_ons": add_ons,
        "detailed_dosing": detailed_dosing,
        "schedule": "Every 3 weeks for 6 cycles (carboplatin + paclitaxel) + bevacizumab continuation",
        "schedule_detailed": schedule_detailed,
        "monitoring_protocol": monitoring_protocol,
        "confidence": confidence,
        "confidence_gate_reasons": confidence_gate_reasons,
        "rationale": "NCCN first-line for Stage IVB high-grade serous ovarian cancer",
        "evidence": {
            "carboplatin_paclitaxel": "Standard of care (multiple Phase III trials)",
            "bevacizumab": "GOG-218 (HR 0.72, p<0.001), ICON7 (HR 0.81, p=0.04)"
        },
        "monitoring": "CA-125 every cycle, imaging every 3 cycles",
        "nccn_guidelines": {
            "version": "NCCN Ovarian Cancer Guidelines v2024",
            "category": "Category 1 (uniform NCCN consensus)",
            "url": "https://www.nccn.org/professionals/physician_gls/pdf/ovarian.pdf"
        },
        "clinical_notes": "This is a guideline-based recommendation (NOT prediction). " +
                        "Actual regimen selection should be made by treating oncologist " +
                        "considering patient-specific factors (performance status, organ function, comorbidities).",
        "provenance": {
            "source": "NCCN Ovarian Cancer Guidelines v2024",
            "category": "Category 1 (uniform NCCN consensus)",
            "generated_at": datetime.utcnow().isoformat()
        }
    }
