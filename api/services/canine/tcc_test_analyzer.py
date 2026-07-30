"""
Canine TCC Test Result Analyzer

Extends next_test_recommender.py pattern for canine oncology.
Interprets CBC, urinalysis, chemistry panel, BRAF urine assay, and imaging
using canine reference ranges and VCOG-CTCAE v1.1 toxicity grading.

Input:  test_type, values dict, pet_profile, current_drugs
Output: TestAnalysisResult with interpretation, grade, alerts, next_test_recommendations,
        drug_adjustment_flags

RUO: Research Use Only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Any, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canine reference ranges
# Source: Merck Veterinary Manual, VCOG-CTCAE v1.1
# ---------------------------------------------------------------------------
CANINE_CBC_RANGES = {
    "wbc_k_ul":         {"normal": (6.0, 17.0),  "unit": "K/µL",  "name": "WBC"},
    "neutrophils_k_ul": {"normal": (3.0, 11.5),  "unit": "K/µL",  "name": "Neutrophils"},
    "lymphocytes_k_ul": {"normal": (1.0, 4.8),   "unit": "K/µL",  "name": "Lymphocytes"},
    "rbc_m_ul":         {"normal": (5.5, 8.5),   "unit": "M/µL",  "name": "RBC"},
    "hgb_g_dl":         {"normal": (12.0, 18.0), "unit": "g/dL",  "name": "Hemoglobin"},
    "hct_pct":          {"normal": (37.0, 55.0), "unit": "%",     "name": "Hematocrit"},
    "plt_k_ul":         {"normal": (200.0, 500.0),"unit": "K/µL", "name": "Platelets"},
}

CANINE_CHEMISTRY_RANGES = {
    "bun_mg_dl":        {"normal": (7.0, 27.0),  "unit": "mg/dL", "name": "BUN"},
    "creatinine_mg_dl": {"normal": (0.5, 1.4),   "unit": "mg/dL", "name": "Creatinine"},
    "alt_u_l":          {"normal": (10.0, 80.0), "unit": "U/L",   "name": "ALT"},
    "ast_u_l":          {"normal": (10.0, 50.0), "unit": "U/L",   "name": "AST"},
    "alp_u_l":          {"normal": (20.0, 150.0),"unit": "U/L",   "name": "ALP"},
    "albumin_g_dl":     {"normal": (2.5, 4.0),   "unit": "g/dL",  "name": "Albumin"},
    "glucose_mg_dl":    {"normal": (70.0, 120.0),"unit": "mg/dL", "name": "Glucose"},
    "calcium_mg_dl":    {"normal": (9.0, 11.5),  "unit": "mg/dL", "name": "Calcium"},
    "phosphorus_mg_dl": {"normal": (2.5, 6.0),   "unit": "mg/dL", "name": "Phosphorus"},
    "total_protein_g_dl":{"normal":(5.5, 7.5),   "unit": "g/dL",  "name": "Total Protein"},
}

CANINE_URINALYSIS_RANGES = {
    "usg":              {"normal": (1.015, 1.045), "unit": "",     "name": "Urine Specific Gravity"},
    "ph":               {"normal": (5.5, 7.5),     "unit": "",     "name": "Urine pH"},
    "protein_mg_dl":    {"normal": (0.0, 30.0),    "unit": "mg/dL","name": "Urine Protein"},
    "glucose_mg_dl":    {"normal": (0.0, 0.0),     "unit": "mg/dL","name": "Urine Glucose"},
    "rbc_hpf":          {"normal": (0.0, 5.0),     "unit": "/HPF", "name": "Urine RBC"},
    "wbc_hpf":          {"normal": (0.0, 5.0),     "unit": "/HPF", "name": "Urine WBC"},
}

# VCOG-CTCAE v1.1 Neutropenia grading (canine)
NEUTROPENIA_GRADES = {
    1: {"range": (1.5, 3.0),  "label": "Grade 1 — Mild neutropenia", "action": "Monitor; continue therapy"},
    2: {"range": (1.0, 1.5),  "label": "Grade 2 — Moderate neutropenia", "action": "Reduce dose 25%; recheck CBC in 1 week"},
    3: {"range": (0.5, 1.0),  "label": "Grade 3 — Severe neutropenia", "action": "Hold therapy; prophylactic antibiotics; recheck in 3-5 days"},
    4: {"range": (0.0, 0.5),  "label": "Grade 4 — Life-threatening neutropenia", "action": "EMERGENCY: hospitalize, IV antibiotics, G-CSF consideration"},
}

# VCOG-CTCAE v1.1 Thrombocytopenia grading (canine)
THROMBOCYTOPENIA_GRADES = {
    1: {"range": (100.0, 200.0), "label": "Grade 1 — Mild thrombocytopenia", "action": "Monitor; continue therapy"},
    2: {"range": (50.0, 100.0),  "label": "Grade 2 — Moderate thrombocytopenia", "action": "Reduce dose 25%; avoid NSAIDs"},
    3: {"range": (25.0, 50.0),   "label": "Grade 3 — Severe thrombocytopenia", "action": "Hold therapy; recheck in 3-5 days"},
    4: {"range": (0.0, 25.0),    "label": "Grade 4 — Life-threatening thrombocytopenia", "action": "EMERGENCY: transfusion consideration"},
}

# Hepatotoxicity grading (ALT-based, canine)
HEPATOTOXICITY_GRADES = {
    1: {"range": (80.0, 200.0),   "label": "Grade 1 — Mild hepatotoxicity (1-2.5× ULN)", "action": "Monitor; continue therapy"},
    2: {"range": (200.0, 400.0),  "label": "Grade 2 — Moderate hepatotoxicity (2.5-5× ULN)", "action": "Reduce dose 25%; recheck in 2 weeks"},
    3: {"range": (400.0, 800.0),  "label": "Grade 3 — Severe hepatotoxicity (5-10× ULN)", "action": "Hold therapy; recheck in 1 week"},
    4: {"range": (800.0, 99999),  "label": "Grade 4 — Life-threatening hepatotoxicity (>10× ULN)", "action": "EMERGENCY: discontinue; hepatoprotectants"},
}

# Nephrotoxicity grading (creatinine-based, canine)
NEPHROTOXICITY_GRADES = {
    1: {"range": (1.4, 2.0),  "label": "Grade 1 — Mild nephrotoxicity", "action": "Monitor; increase hydration; continue therapy"},
    2: {"range": (2.0, 3.0),  "label": "Grade 2 — Moderate nephrotoxicity", "action": "Reduce NSAID dose; recheck in 2 weeks"},
    3: {"range": (3.0, 5.0),  "label": "Grade 3 — Severe nephrotoxicity", "action": "Hold nephrotoxic drugs; IV fluids; recheck in 1 week"},
    4: {"range": (5.0, 99999),"label": "Grade 4 — Life-threatening nephrotoxicity", "action": "EMERGENCY: discontinue all nephrotoxic drugs; nephrology consult"},
}

# Tumor response criteria (RECIST-equivalent for canine TCC)
TUMOR_RESPONSE_CRITERIA = {
    "CR":  {"label": "Complete Response", "definition": "No measurable disease on imaging", "action": "Continue current therapy; reimage in 3 months"},
    "PR":  {"label": "Partial Response",  "definition": ">30% reduction in tumor diameter", "action": "Continue current therapy; reimage in 6-8 weeks"},
    "SD":  {"label": "Stable Disease",    "definition": "<30% reduction or <20% increase", "action": "Continue current therapy; consider adding second agent"},
    "PD":  {"label": "Progressive Disease","definition": ">20% increase in tumor diameter or new lesions", "action": "Switch therapy; consider clinical trial enrollment"},
}

# BRAF urine assay interpretation
BRAF_URINE_INTERPRETATION = {
    "positive":  {"label": "BRAF V595E Positive", "action": "Confirms BRAF mutation; toceranib/sorafenib preferred; vemurafenib CONTRAINDICATED"},
    "negative":  {"label": "BRAF Wild-Type",       "action": "BRAF-WT confirmed; avoid sorafenib; trametinib still applicable (MEK downstream)"},
    "equivocal": {"label": "Equivocal Result",      "action": "Repeat assay; consider tissue biopsy for confirmation"},
    "invalid":   {"label": "Invalid Result",         "action": "Repeat assay; check sample quality and handling"},
}


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------
@dataclass
class TestAlert:
    severity: str          # CRITICAL | HIGH | MODERATE | LOW
    category: str          # TOXICITY | RESPONSE | BIOMARKER | MONITORING
    message: str
    action: str
    drug_implicated: Optional[str] = None


@dataclass
class DrugAdjustmentFlag:
    drug: str
    action: str            # HOLD | REDUCE_25 | REDUCE_50 | DISCONTINUE | CONTINUE
    reason: str
    urgency: str           # IMMEDIATE | NEXT_VISIT | ROUTINE


@dataclass
class NextTestRecommendation:
    test_type: str
    priority: str          # URGENT | HIGH | ROUTINE
    timing: str            # e.g., "3-5 days", "2 weeks", "1 month"
    reason: str


@dataclass
class TestAnalysisResult:
    test_type: str
    test_date: str
    pet_id: str
    # Findings
    findings: List[Dict[str, Any]]
    alerts: List[TestAlert]
    drug_adjustment_flags: List[DrugAdjustmentFlag]
    next_test_recommendations: List[NextTestRecommendation]
    # Summary
    overall_status: str    # STABLE | CONCERNING | CRITICAL | RESPONDING | PROGRESSING
    summary: str
    # Metadata
    analyzed_at: str = field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")
    provenance: Dict[str, str] = field(default_factory=lambda: {
        "grading_system": "VCOG-CTCAE v1.1",
        "reference_ranges": "Merck Veterinary Manual",
        "status": "RUO",
        "version": "1.0.0",
    })


# ---------------------------------------------------------------------------
# Main analyzer
# ---------------------------------------------------------------------------
def analyze_test_results(
    test_type: str,
    values: Dict[str, Any],
    pet_id: str,
    test_date: str,
    current_drugs: Optional[List[str]] = None,
    weight_kg: Optional[float] = None,
    braf_status: Optional[str] = None,
) -> TestAnalysisResult:
    """
    Analyze canine test results and generate clinical interpretation.

    Parameters
    ----------
    test_type : str
        "CBC" | "chemistry" | "urinalysis" | "BRAF_urine" | "imaging" | "full_panel"
    values : dict
        Test values (keys match reference range dicts above)
    pet_id : str
        Pet UUID
    test_date : str
        ISO date string
    current_drugs : list of str, optional
        Currently prescribed drugs (for drug adjustment flags)
    weight_kg : float, optional
        Dog weight (for context)
    braf_status : str, optional
        Known BRAF status (for cross-referencing BRAF urine result)
    """
    current_drugs = current_drugs or []
    findings = []
    alerts = []
    drug_flags = []
    next_tests = []

    test_type_lower = test_type.lower().replace(" ", "_").replace("-", "_")

    if test_type_lower in ("cbc", "full_panel"):
        f, a, d, n = _analyze_cbc(values, current_drugs)
        findings.extend(f); alerts.extend(a); drug_flags.extend(d); next_tests.extend(n)

    if test_type_lower in ("chemistry", "chem", "full_panel"):
        f, a, d, n = _analyze_chemistry(values, current_drugs)
        findings.extend(f); alerts.extend(a); drug_flags.extend(d); next_tests.extend(n)

    if test_type_lower in ("urinalysis", "ua", "full_panel"):
        f, a, d, n = _analyze_urinalysis(values, current_drugs)
        findings.extend(f); alerts.extend(a); drug_flags.extend(d); next_tests.extend(n)

    if test_type_lower in ("braf_urine", "braf", "braf_assay"):
        f, a, d, n = _analyze_braf_urine(values, braf_status, current_drugs)
        findings.extend(f); alerts.extend(a); drug_flags.extend(d); next_tests.extend(n)

    if test_type_lower in ("imaging", "ultrasound", "ct", "xray", "x_ray"):
        f, a, d, n = _analyze_imaging(values, current_drugs)
        findings.extend(f); alerts.extend(a); drug_flags.extend(d); next_tests.extend(n)

    # Determine overall status
    overall_status = _determine_overall_status(alerts)

    # Generate summary
    summary = _generate_summary(test_type, findings, alerts, overall_status)

    return TestAnalysisResult(
        test_type=test_type,
        test_date=test_date,
        pet_id=pet_id,
        findings=findings,
        alerts=alerts,
        drug_adjustment_flags=drug_flags,
        next_test_recommendations=next_tests,
        overall_status=overall_status,
        summary=summary,
    )


# ---------------------------------------------------------------------------
# CBC analysis
# ---------------------------------------------------------------------------
def _analyze_cbc(
    values: Dict[str, Any],
    current_drugs: List[str],
) -> Tuple[List, List, List, List]:
    findings, alerts, drug_flags, next_tests = [], [], [], []

    # Neutrophils
    neut = values.get("neutrophils_k_ul")
    if neut is not None:
        grade = _grade_neutropenia(neut)
        ref = CANINE_CBC_RANGES["neutrophils_k_ul"]
        status = "normal" if ref["normal"][0] <= neut <= ref["normal"][1] else ("low" if neut < ref["normal"][0] else "high")
        findings.append({
            "parameter": "Neutrophils",
            "value": neut,
            "unit": "K/µL",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": grade,
        })
        if grade and grade >= 2:
            severity = "CRITICAL" if grade >= 4 else ("HIGH" if grade == 3 else "MODERATE")
            grading_info = NEUTROPENIA_GRADES[grade]
            alerts.append(TestAlert(
                severity=severity,
                category="TOXICITY",
                message=f"Neutropenia {grading_info['label']} (ANC {neut:.1f} K/µL)",
                action=grading_info["action"],
                drug_implicated="toceranib" if "toceranib" in current_drugs else None,
            ))
            # Drug adjustment flags
            for drug in ["toceranib", "doxorubicin", "trametinib"]:
                if drug in current_drugs:
                    action = "HOLD" if grade >= 3 else "REDUCE_25"
                    drug_flags.append(DrugAdjustmentFlag(
                        drug=drug,
                        action=action,
                        reason=f"Grade {grade} neutropenia (ANC {neut:.1f} K/µL)",
                        urgency="IMMEDIATE" if grade >= 3 else "NEXT_VISIT",
                    ))
            # Next test
            timing = "3-5 days" if grade >= 3 else "1 week"
            next_tests.append(NextTestRecommendation(
                test_type="CBC",
                priority="URGENT" if grade >= 3 else "HIGH",
                timing=timing,
                reason=f"Monitor neutrophil recovery after Grade {grade} neutropenia",
            ))

    # Platelets
    plt = values.get("plt_k_ul")
    if plt is not None:
        grade = _grade_thrombocytopenia(plt)
        ref = CANINE_CBC_RANGES["plt_k_ul"]
        status = "normal" if ref["normal"][0] <= plt <= ref["normal"][1] else ("low" if plt < ref["normal"][0] else "high")
        findings.append({
            "parameter": "Platelets",
            "value": plt,
            "unit": "K/µL",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": grade,
        })
        if grade and grade >= 2:
            severity = "CRITICAL" if grade >= 4 else ("HIGH" if grade == 3 else "MODERATE")
            grading_info = THROMBOCYTOPENIA_GRADES[grade]
            alerts.append(TestAlert(
                severity=severity,
                category="TOXICITY",
                message=f"Thrombocytopenia {grading_info['label']} (PLT {plt:.0f} K/µL)",
                action=grading_info["action"],
            ))
            if "piroxicam" in current_drugs and grade >= 2:
                drug_flags.append(DrugAdjustmentFlag(
                    drug="piroxicam",
                    action="HOLD",
                    reason=f"Grade {grade} thrombocytopenia — NSAID increases bleeding risk",
                    urgency="IMMEDIATE",
                ))

    # Hematocrit (anemia)
    hct = values.get("hct_pct")
    if hct is not None:
        ref = CANINE_CBC_RANGES["hct_pct"]
        status = "normal" if ref["normal"][0] <= hct <= ref["normal"][1] else ("low" if hct < ref["normal"][0] else "high")
        findings.append({
            "parameter": "Hematocrit",
            "value": hct,
            "unit": "%",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": None,
        })
        if hct < 25:
            alerts.append(TestAlert(
                severity="HIGH",
                category="TOXICITY",
                message=f"Severe anemia (HCT {hct:.1f}%) — transfusion threshold approaching",
                action="Consider blood transfusion if HCT <20%; evaluate for GI bleeding (piroxicam)",
                drug_implicated="piroxicam" if "piroxicam" in current_drugs else None,
            ))
        elif hct < 30:
            alerts.append(TestAlert(
                severity="MODERATE",
                category="TOXICITY",
                message=f"Moderate anemia (HCT {hct:.1f}%)",
                action="Monitor; evaluate for GI blood loss; consider iron supplementation",
            ))

    return findings, alerts, drug_flags, next_tests


# ---------------------------------------------------------------------------
# Chemistry analysis
# ---------------------------------------------------------------------------
def _analyze_chemistry(
    values: Dict[str, Any],
    current_drugs: List[str],
) -> Tuple[List, List, List, List]:
    findings, alerts, drug_flags, next_tests = [], [], [], []

    # Creatinine (nephrotoxicity)
    cr = values.get("creatinine_mg_dl")
    if cr is not None:
        grade = _grade_nephrotoxicity(cr)
        ref = CANINE_CHEMISTRY_RANGES["creatinine_mg_dl"]
        status = "normal" if ref["normal"][0] <= cr <= ref["normal"][1] else ("high" if cr > ref["normal"][1] else "low")
        findings.append({
            "parameter": "Creatinine",
            "value": cr,
            "unit": "mg/dL",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": grade,
        })
        if grade and grade >= 1:
            severity = "CRITICAL" if grade >= 4 else ("HIGH" if grade >= 3 else "MODERATE")
            grading_info = NEPHROTOXICITY_GRADES[grade]
            alerts.append(TestAlert(
                severity=severity,
                category="TOXICITY",
                message=f"Nephrotoxicity {grading_info['label']} (Cr {cr:.2f} mg/dL)",
                action=grading_info["action"],
                drug_implicated="piroxicam" if "piroxicam" in current_drugs else None,
            ))
            if "piroxicam" in current_drugs:
                action = "DISCONTINUE" if grade >= 3 else "REDUCE_25"
                drug_flags.append(DrugAdjustmentFlag(
                    drug="piroxicam",
                    action=action,
                    reason=f"Grade {grade} nephrotoxicity (Cr {cr:.2f} mg/dL) — NSAID nephrotoxicity",
                    urgency="IMMEDIATE" if grade >= 3 else "NEXT_VISIT",
                ))
            next_tests.append(NextTestRecommendation(
                test_type="chemistry",
                priority="URGENT" if grade >= 3 else "HIGH",
                timing="1 week" if grade >= 3 else "2 weeks",
                reason=f"Monitor renal function — Grade {grade} nephrotoxicity",
            ))

    # ALT (hepatotoxicity)
    alt = values.get("alt_u_l")
    if alt is not None:
        grade = _grade_hepatotoxicity(alt)
        ref = CANINE_CHEMISTRY_RANGES["alt_u_l"]
        status = "normal" if ref["normal"][0] <= alt <= ref["normal"][1] else ("high" if alt > ref["normal"][1] else "low")
        findings.append({
            "parameter": "ALT",
            "value": alt,
            "unit": "U/L",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": grade,
        })
        if grade and grade >= 2:
            severity = "CRITICAL" if grade >= 4 else ("HIGH" if grade >= 3 else "MODERATE")
            grading_info = HEPATOTOXICITY_GRADES[grade]
            alerts.append(TestAlert(
                severity=severity,
                category="TOXICITY",
                message=f"Hepatotoxicity {grading_info['label']} (ALT {alt:.0f} U/L)",
                action=grading_info["action"],
            ))
            for drug in ["toceranib", "trametinib", "sorafenib"]:
                if drug in current_drugs:
                    action = "HOLD" if grade >= 3 else "REDUCE_25"
                    drug_flags.append(DrugAdjustmentFlag(
                        drug=drug,
                        action=action,
                        reason=f"Grade {grade} hepatotoxicity (ALT {alt:.0f} U/L)",
                        urgency="IMMEDIATE" if grade >= 3 else "NEXT_VISIT",
                    ))

    # BUN
    bun = values.get("bun_mg_dl")
    if bun is not None:
        ref = CANINE_CHEMISTRY_RANGES["bun_mg_dl"]
        status = "normal" if ref["normal"][0] <= bun <= ref["normal"][1] else ("high" if bun > ref["normal"][1] else "low")
        findings.append({
            "parameter": "BUN",
            "value": bun,
            "unit": "mg/dL",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": None,
        })
        if bun > 60 and "piroxicam" in current_drugs:
            alerts.append(TestAlert(
                severity="MODERATE",
                category="TOXICITY",
                message=f"Elevated BUN ({bun:.0f} mg/dL) with piroxicam — monitor renal function",
                action="Recheck BUN/creatinine in 2 weeks; ensure adequate hydration",
                drug_implicated="piroxicam",
            ))

    return findings, alerts, drug_flags, next_tests


# ---------------------------------------------------------------------------
# Urinalysis analysis
# ---------------------------------------------------------------------------
def _analyze_urinalysis(
    values: Dict[str, Any],
    current_drugs: List[str],
) -> Tuple[List, List, List, List]:
    findings, alerts, drug_flags, next_tests = [], [], [], []

    # Urine protein
    protein = values.get("protein_mg_dl")
    if protein is not None:
        ref = CANINE_URINALYSIS_RANGES["protein_mg_dl"]
        status = "normal" if protein <= ref["normal"][1] else "high"
        findings.append({
            "parameter": "Urine Protein",
            "value": protein,
            "unit": "mg/dL",
            "reference": f"<{ref['normal'][1]}",
            "status": status,
            "grade": None,
        })
        if protein > 100:
            alerts.append(TestAlert(
                severity="MODERATE",
                category="TOXICITY",
                message=f"Significant proteinuria ({protein:.0f} mg/dL) — possible NSAID nephropathy",
                action="Calculate UPC ratio; consider renal biopsy if persistent; reduce piroxicam dose",
                drug_implicated="piroxicam" if "piroxicam" in current_drugs else None,
            ))
            next_tests.append(NextTestRecommendation(
                test_type="urinalysis",
                priority="HIGH",
                timing="2 weeks",
                reason="Monitor proteinuria trend",
            ))

    # Urine RBC (hematuria — TCC hallmark)
    rbc = values.get("rbc_hpf")
    if rbc is not None:
        ref = CANINE_URINALYSIS_RANGES["rbc_hpf"]
        status = "normal" if rbc <= ref["normal"][1] else "high"
        findings.append({
            "parameter": "Urine RBC",
            "value": rbc,
            "unit": "/HPF",
            "reference": f"<{ref['normal'][1]}",
            "status": status,
            "grade": None,
        })
        if rbc > 50:
            alerts.append(TestAlert(
                severity="HIGH",
                category="RESPONSE",
                message=f"Gross hematuria (RBC {rbc:.0f}/HPF) — TCC progression or hemorrhagic cystitis",
                action="Ultrasound to assess tumor size; consider cystoscopy; evaluate for hemorrhagic cystitis from cyclophosphamide if applicable",
            ))
        elif rbc > 5:
            alerts.append(TestAlert(
                severity="LOW",
                category="MONITORING",
                message=f"Microscopic hematuria (RBC {rbc:.0f}/HPF) — expected with TCC",
                action="Monitor trend; correlate with imaging",
            ))

    # USG (hydration/renal concentrating ability)
    usg = values.get("usg")
    if usg is not None:
        ref = CANINE_URINALYSIS_RANGES["usg"]
        status = "normal" if ref["normal"][0] <= usg <= ref["normal"][1] else ("low" if usg < ref["normal"][0] else "high")
        findings.append({
            "parameter": "Urine Specific Gravity",
            "value": usg,
            "unit": "",
            "reference": f"{ref['normal'][0]}-{ref['normal'][1]}",
            "status": status,
            "grade": None,
        })
        if usg < 1.008:
            alerts.append(TestAlert(
                severity="MODERATE",
                category="MONITORING",
                message=f"Isosthenuria (USG {usg:.3f}) — possible renal concentrating defect",
                action="Evaluate renal function; check creatinine; ensure adequate hydration",
            ))

    return findings, alerts, drug_flags, next_tests


# ---------------------------------------------------------------------------
# BRAF urine assay analysis
# ---------------------------------------------------------------------------
def _analyze_braf_urine(
    values: Dict[str, Any],
    known_braf_status: Optional[str],
    current_drugs: List[str],
) -> Tuple[List, List, List, List]:
    findings, alerts, drug_flags, next_tests = [], [], [], []

    result = values.get("result", "").lower()
    allele_fraction = values.get("allele_fraction")

    interp = BRAF_URINE_INTERPRETATION.get(result, BRAF_URINE_INTERPRETATION["invalid"])
    findings.append({
        "parameter": "BRAF V595E Urine Assay",
        "value": result,
        "unit": "",
        "reference": "negative",
        "status": result,
        "allele_fraction": allele_fraction,
        "interpretation": interp["label"],
    })

    if result == "positive":
        alerts.append(TestAlert(
            severity="HIGH",
            category="BIOMARKER",
            message=f"BRAF V595E mutation confirmed in urine ctDNA{f' (VAF {allele_fraction:.1%})' if allele_fraction else ''}",
            action=interp["action"],
        ))
        # Confirm vemurafenib is not being used
        if "vemurafenib" in current_drugs:
            drug_flags.append(DrugAdjustmentFlag(
                drug="vemurafenib",
                action="DISCONTINUE",
                reason="BRAF V595E confirmed — vemurafenib causes paradoxical resistance in canine TCC",
                urgency="IMMEDIATE",
            ))
        # Recommend toceranib if not already on it
        if "toceranib" not in current_drugs:
            alerts.append(TestAlert(
                severity="MODERATE",
                category="BIOMARKER",
                message="BRAF+ confirmed: toceranib (Palladia) is first-line recommendation",
                action="Discuss toceranib initiation with veterinary oncologist",
            ))

    elif result == "negative":
        alerts.append(TestAlert(
            severity="LOW",
            category="BIOMARKER",
            message="BRAF V595E not detected in urine ctDNA",
            action=interp["action"],
        ))
        # Conflict check
        if known_braf_status == "BRAF_V595E_positive":
            alerts.append(TestAlert(
                severity="MODERATE",
                category="BIOMARKER",
                message="Discordant result: prior BRAF+ status vs current negative urine assay",
                action="Repeat assay; consider tissue biopsy; possible tumor heterogeneity or ctDNA shedding variability",
            ))

    elif result == "equivocal":
        alerts.append(TestAlert(
            severity="MODERATE",
            category="BIOMARKER",
            message="Equivocal BRAF urine assay result",
            action=interp["action"],
        ))
        next_tests.append(NextTestRecommendation(
            test_type="BRAF_urine",
            priority="HIGH",
            timing="2-4 weeks",
            reason="Repeat BRAF urine assay to resolve equivocal result",
        ))

    return findings, alerts, drug_flags, next_tests


# ---------------------------------------------------------------------------
# Imaging analysis
# ---------------------------------------------------------------------------
def _analyze_imaging(
    values: Dict[str, Any],
    current_drugs: List[str],
) -> Tuple[List, List, List, List]:
    findings, alerts, drug_flags, next_tests = [], [], [], []

    response_category = values.get("response_category", "").upper()
    tumor_diameter_cm = values.get("tumor_diameter_cm")
    prior_diameter_cm = values.get("prior_diameter_cm")
    new_lesions = values.get("new_lesions", False)
    lymph_node_involvement = values.get("lymph_node_involvement", False)
    hydronephrosis = values.get("hydronephrosis", False)

    # Calculate percent change if both diameters provided
    pct_change = None
    if tumor_diameter_cm and prior_diameter_cm and prior_diameter_cm > 0:
        pct_change = ((tumor_diameter_cm - prior_diameter_cm) / prior_diameter_cm) * 100
        if pct_change <= -30:
            response_category = "PR"
        elif pct_change >= 20 or new_lesions:
            response_category = "PD"
        elif not response_category:
            response_category = "SD"

    if response_category in TUMOR_RESPONSE_CRITERIA:
        criteria = TUMOR_RESPONSE_CRITERIA[response_category]
        findings.append({
            "parameter": "Tumor Response",
            "value": response_category,
            "unit": "",
            "reference": "SD or better",
            "status": response_category,
            "tumor_diameter_cm": tumor_diameter_cm,
            "prior_diameter_cm": prior_diameter_cm,
            "pct_change": round(pct_change, 1) if pct_change else None,
            "interpretation": criteria["label"],
        })

        severity = "CRITICAL" if response_category == "PD" else ("LOW" if response_category in ("CR", "PR") else "MODERATE")
        alerts.append(TestAlert(
            severity=severity,
            category="RESPONSE",
            message=f"{criteria['label']}: {criteria['definition']}{f' ({pct_change:+.1f}%)' if pct_change else ''}",
            action=criteria["action"],
        ))

        if response_category == "PD":
            next_tests.append(NextTestRecommendation(
                test_type="imaging",
                priority="HIGH",
                timing="4-6 weeks after therapy change",
                reason="Confirm response to new therapy after progression",
            ))
        else:
            next_tests.append(NextTestRecommendation(
                test_type="imaging",
                priority="ROUTINE",
                timing="6-8 weeks",
                reason="Routine response monitoring",
            ))

    # Hydronephrosis (TCC obstruction)
    if hydronephrosis:
        alerts.append(TestAlert(
            severity="HIGH",
            category="RESPONSE",
            message="Hydronephrosis detected — TCC causing ureteral obstruction",
            action="Urgent urology consult; consider ureteral stenting; assess renal function",
        ))

    # Lymph node involvement
    if lymph_node_involvement:
        alerts.append(TestAlert(
            severity="HIGH",
            category="RESPONSE",
            message="Regional lymph node involvement detected — possible metastatic spread",
            action="Stage as T2N1; consider systemic therapy escalation; chest radiographs for distant metastasis",
        ))

    return findings, alerts, drug_flags, next_tests


# ---------------------------------------------------------------------------
# Grading helpers
# ---------------------------------------------------------------------------
def _grade_neutropenia(anc: float) -> Optional[int]:
    for grade, info in sorted(NEUTROPENIA_GRADES.items(), reverse=True):
        if info["range"][0] <= anc < info["range"][1]:
            return grade
    if anc < 0.5:
        return 4
    return None


def _grade_thrombocytopenia(plt: float) -> Optional[int]:
    for grade, info in sorted(THROMBOCYTOPENIA_GRADES.items(), reverse=True):
        if info["range"][0] <= plt < info["range"][1]:
            return grade
    if plt < 25:
        return 4
    return None


def _grade_hepatotoxicity(alt: float) -> Optional[int]:
    for grade, info in sorted(HEPATOTOXICITY_GRADES.items(), reverse=True):
        if info["range"][0] <= alt < info["range"][1]:
            return grade
    if alt >= 800:
        return 4
    return None


def _grade_nephrotoxicity(cr: float) -> Optional[int]:
    for grade, info in sorted(NEPHROTOXICITY_GRADES.items(), reverse=True):
        if info["range"][0] <= cr < info["range"][1]:
            return grade
    if cr >= 5.0:
        return 4
    return None


def _determine_overall_status(alerts: List[TestAlert]) -> str:
    if any(a.severity == "CRITICAL" for a in alerts):
        return "CRITICAL"
    if any(a.severity == "HIGH" and a.category == "RESPONSE" and "Progressive" in a.message for a in alerts):
        return "PROGRESSING"
    if any(a.severity == "LOW" and a.category == "RESPONSE" and "Response" in a.message for a in alerts):
        return "RESPONDING"
    if any(a.severity in ("HIGH", "CRITICAL") for a in alerts):
        return "CONCERNING"
    return "STABLE"


def _generate_summary(
    test_type: str,
    findings: List[Dict],
    alerts: List[TestAlert],
    overall_status: str,
) -> str:
    n_abnormal = sum(1 for f in findings if f.get("status") not in ("normal", "negative"))
    n_critical = sum(1 for a in alerts if a.severity == "CRITICAL")
    n_high = sum(1 for a in alerts if a.severity == "HIGH")

    parts = [f"{test_type} analysis: {overall_status}."]
    if n_abnormal:
        parts.append(f"{n_abnormal} abnormal parameter(s) detected.")
    if n_critical:
        parts.append(f"{n_critical} CRITICAL alert(s) require immediate action.")
    elif n_high:
        parts.append(f"{n_high} HIGH-priority alert(s) require attention at next visit.")
    if not alerts:
        parts.append("No significant abnormalities detected.")
    return " ".join(parts)
