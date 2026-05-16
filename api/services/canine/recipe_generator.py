"""
Vet Pharmacist Recipe Card Generator — Canine TCC Module

Generates structured recipe cards for veterinary pharmacists from:
- TCCResult (drug recommendations + scores)
- DosageResult (weight-based doses)
- Pet profile (breed, weight, BRAF status)

Output: JSON recipe card + printable text format

RUO: Research Use Only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional, Any

from .tcc_dosing import DosageResult, CANINE_DOSING_TABLE


# ---------------------------------------------------------------------------
# Drug interaction matrix (piroxicam-centric)
# ---------------------------------------------------------------------------
DRUG_INTERACTIONS: Dict[str, Dict[str, str]] = {
    "piroxicam": {
        "meloxicam":    "CONTRAINDICATED — concurrent NSAIDs increase GI/renal toxicity",
        "aspirin":      "CONTRAINDICATED — concurrent NSAIDs",
        "corticosteroids": "AVOID — concurrent NSAID + steroid = high GI ulcer risk",
        "metformin":    "MONITOR — piroxicam may reduce renal clearance of metformin",
        "toceranib":    "CAUTION — monitor renal function; both can cause GI toxicity",
    },
    "toceranib": {
        "piroxicam":    "CAUTION — monitor renal function and GI signs",
        "doxorubicin":  "CAUTION — additive cardiotoxicity risk",
    },
    "doxorubicin": {
        "toceranib":    "CAUTION — additive cardiotoxicity",
        "trametinib":   "CAUTION — monitor cardiac function",
    },
    "pembrolizumab": {
        "corticosteroids": "AVOID — immunosuppression reduces pembrolizumab efficacy",
    },
}

# Storage requirements
STORAGE_REQUIREMENTS: Dict[str, str] = {
    "piroxicam":      "Room temperature (15-30°C). Oral suspension: refrigerate, use within 30 days.",
    "toceranib":      "Room temperature (15-30°C). Keep in original container. Cytotoxic — handle with gloves.",
    "trametinib":     "Refrigerate (2-8°C). Oral suspension: refrigerate, use within 14 days.",
    "sorafenib":      "Room temperature (15-30°C). Oral suspension: refrigerate, use within 30 days.",
    "metformin":      "Room temperature (15-30°C). Oral solution: refrigerate, use within 30 days.",
    "doxorubicin":    "Refrigerate (2-8°C). IV solution: use within 24h of preparation. Cytotoxic — biohazard handling.",
    "pembrolizumab":  "Refrigerate (2-8°C). IV solution: use within 6h of preparation. Do not freeze.",
}

# Monitoring schedule
MONITORING_SCHEDULE: Dict[str, List[str]] = {
    "piroxicam":      ["BUN/creatinine at baseline, 2 weeks, then monthly", "Urinalysis monthly", "GI signs daily (owner)"],
    "toceranib":      ["CBC + chemistry at baseline, 2 weeks, 4 weeks, then monthly", "BP monthly", "Urinalysis monthly"],
    "trametinib":     ["CBC + chemistry at baseline, 2 weeks, monthly", "Ophthalmologic exam at baseline + 3 months", "Cardiac echo at baseline"],
    "sorafenib":      ["CBC + chemistry at baseline, 2 weeks, monthly", "BP weekly for first month", "Skin/paw inspection weekly"],
    "metformin":      ["BUN/creatinine at baseline, 1 month, then q3 months", "Lactate if GI symptoms"],
    "doxorubicin":    ["CBC 7-10 days post-infusion (nadir)", "Cardiac echo before each cycle", "Chemistry panel monthly"],
    "pembrolizumab":  ["CBC + chemistry + thyroid at baseline, 3 weeks, then monthly", "Immune AE monitoring at each visit"],
}


@dataclass
class RecipeItem:
    """Single drug recipe entry."""
    rank: int
    drug: str
    evidence_tier: str
    score: float
    # Dosing
    dose_mg: float
    adjusted_dose_mg: float
    dose_unit: str
    dose_per_kg: Optional[float]
    route: str
    frequency: str
    with_food: bool
    # Compounding
    compounding_note: str
    storage: str
    # Safety
    monitoring: List[str]
    monitoring_schedule: List[str]
    safety_flags: List[str]
    contraindications_triggered: List[str]
    drug_interactions: Dict[str, str]
    # Evidence
    mechanism: str
    target_genes: List[str]
    evidence_refs: List[str]
    gate_status: str


@dataclass
class RecipeCard:
    """Complete vet pharmacist recipe card."""
    # Pet info
    pet_name: str
    species: str
    breed: str
    weight_kg: float
    bsa_m2: float
    braf_status: str
    msh2_loss_confirmed: bool
    subtype: str
    # Session info
    generated_at: str
    session_id: str
    # Drugs
    recipes: List[RecipeItem]
    quarantined_drugs: List[str]
    # Global warnings
    global_warnings: List[str]
    # Metadata
    provenance: Dict[str, str] = field(default_factory=lambda: {
        "scoring_source": "GSE110661 (Dhawan 2018 PLOS Genetics, n=33)",
        "dosing_source": "Published canine TCC literature",
        "status": "RUO — Research Use Only",
        "version": "1.0.0",
    })

    def to_printable(self) -> str:
        """Generate printable text format for vet pharmacist."""
        lines = [
            "=" * 70,
            "VETERINARY ONCOLOGY COMPOUND RECIPE CARD",
            "VetOnco Platform — Research Use Only",
            "=" * 70,
            f"Patient:    {self.pet_name} ({self.species}, {self.breed})",
            f"Weight:     {self.weight_kg} kg  |  BSA: {self.bsa_m2} m²",
            f"BRAF:       {self.braf_status}",
            f"Subtype:    {self.subtype}",
            f"Generated:  {self.generated_at}",
            f"Session ID: {self.session_id}",
            "",
        ]

        for item in self.recipes:
            if item.gate_status == "CONTRAINDICATED":
                continue
            lines += [
                f"{'─' * 70}",
                f"#{item.rank}  {item.drug.upper()}  [Tier {item.evidence_tier} | Score {item.score:.2f}]",
                f"    Mechanism:   {item.mechanism}",
                f"    Targets:     {', '.join(item.target_genes)}",
                f"",
                f"    DOSE:        {item.adjusted_dose_mg} mg  ({item.dose_per_kg or 'BSA-based'} {item.dose_unit})",
                f"    Route:       {item.route}",
                f"    Frequency:   {item.frequency}",
                f"    With food:   {'Yes' if item.with_food else 'No'}",
                f"",
                f"    COMPOUNDING: {item.compounding_note}",
                f"    Storage:     {item.storage}",
                f"",
                f"    MONITORING:",
            ]
            for m in item.monitoring_schedule:
                lines.append(f"      • {m}")
            if item.safety_flags:
                lines.append(f"")
                lines.append(f"    SAFETY FLAGS:")
                for f_ in item.safety_flags:
                    lines.append(f"      ⚠ {f_}")
            if item.drug_interactions:
                lines.append(f"")
                lines.append(f"    INTERACTIONS:")
                for drug2, note in item.drug_interactions.items():
                    lines.append(f"      • {drug2}: {note}")
            lines.append(f"    Evidence:    {'; '.join(item.evidence_refs)}")
            lines.append("")

        if self.quarantined_drugs:
            lines += [
                "─" * 70,
                "QUARANTINED DRUGS (DO NOT USE):",
            ]
            for d in self.quarantined_drugs:
                lines.append(f"  ✗ {d}")
            lines.append("")

        if self.global_warnings:
            lines += ["─" * 70, "GLOBAL WARNINGS:"]
            for w in self.global_warnings:
                lines.append(f"  ⚠ {w}")
            lines.append("")

        lines += [
            "─" * 70,
            "RUO: Research Use Only. Not for clinical use without veterinary",
            "oncologist review. Confirm all doses before dispensing.",
            "=" * 70,
        ]
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def generate_recipe_card(
    pet_name: str,
    breed: str,
    weight_kg: float,
    braf_status: str,
    msh2_loss_confirmed: bool,
    subtype: str,
    session_id: str,
    recommendations: List[Dict[str, Any]],   # From TCCResult.recommendations (serialized)
    dosage_results: Dict[str, DosageResult],  # From compute_full_panel_dosage
    quarantined_drugs: Optional[List[str]] = None,
    species: str = "dog",
) -> RecipeCard:
    """
    Generate a complete vet pharmacist recipe card.

    Parameters
    ----------
    recommendations : list of dicts
        Serialized DrugRecommendation objects from TCCResult
    dosage_results : dict
        drug_name → DosageResult from compute_full_panel_dosage
    """
    import uuid

    # BSA from first dosage result (all share same weight)
    bsa_m2 = next(iter(dosage_results.values())).bsa_m2 if dosage_results else round(0.101 * (weight_kg ** 0.667), 3)

    global_warnings = []
    if braf_status == "BRAF_V595E_positive":
        global_warnings.append("BRAF V595E positive: vemurafenib is CONTRAINDICATED (paradoxical resistance)")
    if not msh2_loss_confirmed:
        global_warnings.append("MSH2 status not confirmed: pembrolizumab should not be used without biallelic loss confirmation")

    recipes = []
    for rec in recommendations:
        drug = rec["drug"]
        dosage = dosage_results.get(drug)
        if not dosage:
            continue

        # Drug interactions with other recommended drugs
        interactions = {}
        rec_drugs = [r["drug"] for r in recommendations if r["drug"] != drug]
        drug_interaction_map = DRUG_INTERACTIONS.get(drug, {})
        for other_drug in rec_drugs:
            if other_drug in drug_interaction_map:
                interactions[other_drug] = drug_interaction_map[other_drug]

        recipe_item = RecipeItem(
            rank=rec["rank"],
            drug=drug,
            evidence_tier=rec["evidence_tier"],
            score=rec["score"],
            dose_mg=dosage.dose_mg,
            adjusted_dose_mg=dosage.adjusted_dose_mg,
            dose_unit=dosage.dose_unit,
            dose_per_kg=dosage.dose_per_kg,
            route=dosage.route,
            frequency=dosage.frequency,
            with_food=dosage.with_food,
            compounding_note=dosage.compounding_note,
            storage=STORAGE_REQUIREMENTS.get(drug, "Room temperature"),
            monitoring=dosage.monitoring,
            monitoring_schedule=MONITORING_SCHEDULE.get(drug, []),
            safety_flags=dosage.safety_flags,
            contraindications_triggered=dosage.contraindications_triggered,
            drug_interactions=interactions,
            mechanism=rec.get("mechanism", ""),
            target_genes=rec.get("target_genes", []),
            evidence_refs=dosage.evidence_refs,
            gate_status=dosage.gate_status,
        )
        recipes.append(recipe_item)

    return RecipeCard(
        pet_name=pet_name,
        species=species,
        breed=breed,
        weight_kg=weight_kg,
        bsa_m2=bsa_m2,
        braf_status=braf_status,
        msh2_loss_confirmed=msh2_loss_confirmed,
        subtype=subtype,
        generated_at=datetime.utcnow().isoformat() + "Z",
        session_id=session_id,
        recipes=recipes,
        quarantined_drugs=quarantined_drugs or ["vemurafenib", "itraconazole", "niclosamide"],
        global_warnings=global_warnings,
    )
