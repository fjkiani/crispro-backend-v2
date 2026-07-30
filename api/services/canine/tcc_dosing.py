"""
Canine TCC Weight-Based Dosing Service

Extends dosing_guidance_service.py pattern for canine oncology.
All doses are weight-based (mg/kg) or BSA-based (mg/m²) per published
canine TCC literature.

BSA formula: BSA_m² = 0.101 × weight_kg^0.667  (Veterinary standard)

Input:  drug_name, weight_kg, breed, braf_status, renal_function, hepatic_function
Output: DosageResult with dose_mg, dose_per_kg, route, frequency, monitoring, safety_flags

RUO: Research Use Only.
"""

from __future__ import annotations

import math
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canine dosing reference table
# Source: published vet oncology literature (see evidence_refs per drug)
# ---------------------------------------------------------------------------
CANINE_DOSING_TABLE: Dict[str, Dict[str, Any]] = {
    "piroxicam": {
        "dose_per_kg": 0.3,
        "dose_unit": "mg/kg",
        "route": "PO",
        "frequency": "q24h",
        "with_food": True,
        "bsa_based": False,
        "max_dose_mg": 20.0,       # Cap: avoid GI toxicity in large dogs
        "min_dose_mg": 1.0,
        "monitoring": ["BUN", "creatinine", "urinalysis", "GI_signs"],
        "contraindications": ["renal_failure", "GI_ulcer", "concurrent_NSAID"],
        "renal_adjustment": {
            "mild": 1.0,           # No adjustment
            "moderate": 0.75,      # 25% reduction
            "severe": "CONTRAINDICATED",
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "Available as 10mg/20mg capsules. For small dogs (<10kg), compound as 1mg/mL oral suspension in Ora-Plus.",
        "evidence_refs": ["Knapp 1994 JVIM", "Henry 2003 JVIM", "Fulkerson 2017 JVIM"],
        "tier": "A",
    },
    "toceranib": {
        "dose_per_kg": 2.75,
        "dose_unit": "mg/kg",
        "route": "PO",
        "frequency": "q48h (MWF schedule)",
        "with_food": True,
        "bsa_based": False,
        "max_dose_mg": 150.0,
        "min_dose_mg": 10.0,
        "monitoring": ["CBC", "chemistry_panel", "urinalysis", "BP", "GI_signs"],
        "contraindications": ["severe_hepatic_impairment", "uncontrolled_hypertension"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 0.9,
            "severe": 0.75,
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "Available as 15mg/50mg tablets (Palladia). Do not crush — cytotoxic. Tablet splitting acceptable for dose adjustment.",
        "evidence_refs": ["London 2009 Clin Cancer Res", "Robat 2012 JVIM"],
        "tier": "A",
    },
    "trametinib": {
        "dose_per_kg": 0.02,       # Phase I midpoint (0.01-0.03 mg/kg range)
        "dose_unit": "mg/kg",
        "route": "PO",
        "frequency": "q24h",
        "with_food": False,        # Fasted preferred (human data)
        "bsa_based": False,
        "max_dose_mg": 2.0,        # Human dose cap as safety ceiling
        "min_dose_mg": 0.25,
        "monitoring": ["CBC", "chemistry_panel", "ophthalmologic_exam", "cardiac_echo"],
        "contraindications": ["severe_cardiac_disease", "retinal_vein_occlusion"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 1.0,
            "severe": 0.75,
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "Available as 0.5mg/2mg tablets (Mekinist). Compound as 0.05mg/mL oral suspension for small dogs. Store at 2-8°C.",
        "evidence_refs": ["Robat 2017 Vet Comp Oncol", "Thomas 2023 Clin Cancer Res"],
        "tier": "B",
    },
    "sorafenib": {
        "dose_per_kg": 2.5,
        "dose_unit": "mg/kg",
        "route": "PO",
        "frequency": "q24h",
        "with_food": False,        # High-fat meal reduces absorption
        "bsa_based": False,
        "max_dose_mg": 200.0,
        "min_dose_mg": 25.0,
        "monitoring": ["CBC", "chemistry_panel", "BP", "hand_foot_syndrome_equivalent"],
        "contraindications": ["BRAF_WT", "severe_hepatic_impairment"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 1.0,
            "severe": 0.75,
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "Available as 200mg tablets (Nexavar). Compound as 10mg/mL oral suspension for weight-based dosing. Store at room temperature.",
        "evidence_refs": ["Jung 2021 Vet Comp Oncol"],
        "tier": "B",
        "braf_required": True,
    },
    "metformin": {
        "dose_per_kg": 37.5,       # Midpoint of 25-50 mg/kg range
        "dose_unit": "mg/kg",
        "route": "PO",
        "frequency": "q12h",
        "with_food": True,
        "bsa_based": False,
        "max_dose_mg": 2000.0,
        "min_dose_mg": 100.0,
        "monitoring": ["BUN", "creatinine", "lactate_if_symptomatic"],
        "contraindications": ["renal_failure", "hepatic_failure", "contrast_dye_within_48h"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 0.5,
            "severe": "CONTRAINDICATED",
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "Available as 500mg/850mg/1000mg tablets. Compound as 50mg/mL oral solution for accurate weight-based dosing. Stable 30 days refrigerated.",
        "evidence_refs": ["Balkman 2013 JVIM", "Mochel 2019 Front Vet Sci"],
        "tier": "B",
    },
    "doxorubicin": {
        "dose_per_kg": None,       # BSA-based
        "dose_bsa": 30.0,          # mg/m²
        "dose_unit": "mg/m²",
        "route": "IV",
        "frequency": "q21d",
        "with_food": False,
        "bsa_based": True,
        "max_cumulative_dose_mg_m2": 180.0,  # Cardiotoxicity limit
        "monitoring": ["CBC", "cardiac_echo_before_each_cycle", "chemistry_panel"],
        "contraindications": ["cardiac_disease", "prior_anthracycline_cumulative_limit"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": 0.5,
        },
        "hepatic_adjustment": {
            "mild": 0.75,
            "moderate": 0.5,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "IV administration only. Dilute in 0.9% NaCl. Administer over 20-30 min via slow IV push or CRI. Vesicant — use IV catheter, not butterfly.",
        "evidence_refs": ["Chun 1997 JVIM"],
        "tier": "B",
    },
    "pembrolizumab": {
        "dose_per_kg": 2.0,
        "dose_unit": "mg/kg",
        "route": "IV",
        "frequency": "q21d",
        "with_food": False,
        "bsa_based": False,
        "max_dose_mg": 200.0,
        "min_dose_mg": 5.0,
        "monitoring": ["CBC", "chemistry_panel", "thyroid_function", "immune_AE_monitoring"],
        "contraindications": ["MSH2_intact", "active_autoimmune_disease", "systemic_corticosteroids"],
        "renal_adjustment": {
            "mild": 1.0,
            "moderate": 1.0,
            "severe": 1.0,   # Renally cleared minimally
        },
        "hepatic_adjustment": {
            "mild": 1.0,
            "moderate": 0.75,
            "severe": "CONTRAINDICATED",
        },
        "compounding_note": "IV infusion over 30 min. Dilute in 0.9% NaCl to 1-10 mg/mL. Off-label canine use — confirm MSH2 biallelic loss before administration.",
        "evidence_refs": ["Wong 2023 Genome Biol"],
        "tier": "B",
        "msh2_required": True,
    },
}


# ---------------------------------------------------------------------------
# Canine reference ranges for renal/hepatic function assessment
# ---------------------------------------------------------------------------
CANINE_RENAL_GRADES = {
    "normal":   {"creatinine_mg_dl": (0.0, 1.4), "bun_mg_dl": (7, 27)},
    "mild":     {"creatinine_mg_dl": (1.4, 2.0), "bun_mg_dl": (27, 40)},
    "moderate": {"creatinine_mg_dl": (2.0, 5.0), "bun_mg_dl": (40, 100)},
    "severe":   {"creatinine_mg_dl": (5.0, 999), "bun_mg_dl": (100, 9999)},
}

CANINE_HEPATIC_GRADES = {
    "normal":   {"alt_u_l": (0, 80),   "ast_u_l": (0, 50)},
    "mild":     {"alt_u_l": (80, 200),  "ast_u_l": (50, 150)},
    "moderate": {"alt_u_l": (200, 500), "ast_u_l": (150, 400)},
    "severe":   {"alt_u_l": (500, 9999),"ast_u_l": (400, 9999)},
}


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------
@dataclass
class DosageResult:
    drug: str
    weight_kg: float
    bsa_m2: float
    dose_mg: float
    dose_per_kg: Optional[float]
    dose_per_m2: Optional[float]
    dose_unit: str
    route: str
    frequency: str
    with_food: bool
    renal_adjustment_factor: float
    hepatic_adjustment_factor: float
    adjusted_dose_mg: float
    monitoring: List[str]
    safety_flags: List[str]
    contraindications_triggered: List[str]
    compounding_note: str
    evidence_refs: List[str]
    tier: str
    gate_status: str   # DOSED | CONTRAINDICATED | PARTIAL
    provenance: Dict[str, str] = field(default_factory=lambda: {
        "bsa_formula": "0.101 × weight_kg^0.667",
        "status": "RUO",
        "version": "1.0.0",
    })


# ---------------------------------------------------------------------------
# Main dosing function
# ---------------------------------------------------------------------------
def compute_canine_dose(
    drug_name: str,
    weight_kg: float,
    braf_status: Optional[str] = None,
    msh2_loss: Optional[bool] = None,
    creatinine_mg_dl: Optional[float] = None,
    bun_mg_dl: Optional[float] = None,
    alt_u_l: Optional[float] = None,
    ast_u_l: Optional[float] = None,
) -> DosageResult:
    """
    Compute weight-based canine dose for a TCC drug.

    Parameters
    ----------
    drug_name : str
        Drug name (must be in CANINE_DOSING_TABLE)
    weight_kg : float
        Dog weight in kg
    braf_status : str, optional
        "BRAF_V595E_positive" | "BRAF_WT" | None
    msh2_loss : bool, optional
        True if MSH2 biallelic loss confirmed
    creatinine_mg_dl : float, optional
        Serum creatinine for renal adjustment
    bun_mg_dl : float, optional
        BUN for renal assessment
    alt_u_l : float, optional
        ALT for hepatic adjustment
    ast_u_l : float, optional
        AST for hepatic assessment

    Returns
    -------
    DosageResult
    """
    key = drug_name.lower().strip()
    if key not in CANINE_DOSING_TABLE:
        raise ValueError(f"Drug '{drug_name}' not in canine dosing table. Available: {list(CANINE_DOSING_TABLE.keys())}")

    drug = CANINE_DOSING_TABLE[key]
    safety_flags: List[str] = []
    contraindications_triggered: List[str] = []

    # BSA calculation (veterinary standard)
    bsa_m2 = round(0.101 * (weight_kg ** 0.667), 3)

    # Base dose
    if drug["bsa_based"]:
        base_dose_mg = drug["dose_bsa"] * bsa_m2
        dose_per_kg = round(base_dose_mg / weight_kg, 3)
        dose_per_m2 = drug["dose_bsa"]
    else:
        base_dose_mg = drug["dose_per_kg"] * weight_kg
        dose_per_kg = drug["dose_per_kg"]
        dose_per_m2 = None

    # Apply min/max caps
    if "max_dose_mg" in drug:
        if base_dose_mg > drug["max_dose_mg"]:
            safety_flags.append(f"Dose capped at {drug['max_dose_mg']}mg (weight-based would be {base_dose_mg:.1f}mg)")
            base_dose_mg = drug["max_dose_mg"]
    if "min_dose_mg" in drug:
        if base_dose_mg < drug["min_dose_mg"]:
            safety_flags.append(f"Dose floored at {drug['min_dose_mg']}mg (weight-based would be {base_dose_mg:.1f}mg)")
            base_dose_mg = drug["min_dose_mg"]

    # Renal adjustment
    renal_grade = _assess_renal(creatinine_mg_dl, bun_mg_dl)
    renal_adj = drug["renal_adjustment"].get(renal_grade, 1.0)
    if renal_adj == "CONTRAINDICATED":
        contraindications_triggered.append(f"Renal failure ({renal_grade}) — {key} contraindicated")
        renal_adj = 0.0
    elif renal_adj < 1.0:
        safety_flags.append(f"Renal adjustment applied ({renal_grade}): dose × {renal_adj}")

    # Hepatic adjustment
    hepatic_grade = _assess_hepatic(alt_u_l, ast_u_l)
    hepatic_adj = drug["hepatic_adjustment"].get(hepatic_grade, 1.0)
    if hepatic_adj == "CONTRAINDICATED":
        contraindications_triggered.append(f"Hepatic failure ({hepatic_grade}) — {key} contraindicated")
        hepatic_adj = 0.0
    elif hepatic_adj < 1.0:
        safety_flags.append(f"Hepatic adjustment applied ({hepatic_grade}): dose × {hepatic_adj}")

    # BRAF gate for sorafenib
    if drug.get("braf_required") and braf_status == "BRAF_WT":
        contraindications_triggered.append("BRAF-WT: sorafenib benefit unlikely — consider trametinib instead")
        safety_flags.append("BRAF-WT case: sorafenib not recommended")

    # MSH2 gate for pembrolizumab
    if drug.get("msh2_required"):
        if msh2_loss is False:
            contraindications_triggered.append("MSH2 intact: pembrolizumab not indicated without MMR-D")
        elif msh2_loss is None:
            safety_flags.append("MSH2 status unknown: confirm biallelic loss before pembrolizumab")

    # Combined adjustment factor
    combined_adj = min(renal_adj, hepatic_adj) if (renal_adj > 0 and hepatic_adj > 0) else 0.0
    adjusted_dose_mg = round(base_dose_mg * combined_adj, 2)

    gate_status = "CONTRAINDICATED" if contraindications_triggered else "DOSED"

    return DosageResult(
        drug=key,
        weight_kg=weight_kg,
        bsa_m2=bsa_m2,
        dose_mg=round(base_dose_mg, 2),
        dose_per_kg=dose_per_kg,
        dose_per_m2=dose_per_m2,
        dose_unit=drug["dose_unit"],
        route=drug["route"],
        frequency=drug["frequency"],
        with_food=drug["with_food"],
        renal_adjustment_factor=renal_adj if isinstance(renal_adj, float) else 0.0,
        hepatic_adjustment_factor=hepatic_adj if isinstance(hepatic_adj, float) else 0.0,
        adjusted_dose_mg=adjusted_dose_mg,
        monitoring=drug["monitoring"],
        safety_flags=safety_flags,
        contraindications_triggered=contraindications_triggered,
        compounding_note=drug["compounding_note"],
        evidence_refs=drug["evidence_refs"],
        tier=drug["tier"],
        gate_status=gate_status,
    )


def compute_full_panel_dosage(
    weight_kg: float,
    braf_status: Optional[str] = None,
    msh2_loss: Optional[bool] = None,
    creatinine_mg_dl: Optional[float] = None,
    bun_mg_dl: Optional[float] = None,
    alt_u_l: Optional[float] = None,
    ast_u_l: Optional[float] = None,
    drugs: Optional[List[str]] = None,
) -> Dict[str, DosageResult]:
    """Compute dosage for all (or specified) TCC panel drugs."""
    target_drugs = drugs or list(CANINE_DOSING_TABLE.keys())
    results = {}
    for drug in target_drugs:
        try:
            results[drug] = compute_canine_dose(
                drug_name=drug,
                weight_kg=weight_kg,
                braf_status=braf_status,
                msh2_loss=msh2_loss,
                creatinine_mg_dl=creatinine_mg_dl,
                bun_mg_dl=bun_mg_dl,
                alt_u_l=alt_u_l,
                ast_u_l=ast_u_l,
            )
        except Exception as e:
            logger.warning(f"Dosing failed for {drug}: {e}")
    return results


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _assess_renal(creatinine: Optional[float], bun: Optional[float]) -> str:
    if creatinine is None and bun is None:
        return "normal"
    cr = creatinine or 0.0
    if cr >= 5.0:
        return "severe"
    elif cr >= 2.0:
        return "moderate"
    elif cr >= 1.4:
        return "mild"
    return "normal"


def _assess_hepatic(alt: Optional[float], ast: Optional[float]) -> str:
    if alt is None and ast is None:
        return "normal"
    a = alt or 0.0
    if a >= 500:
        return "severe"
    elif a >= 200:
        return "moderate"
    elif a >= 80:
        return "mild"
    return "normal"
