"""Therapy-fit drug list adjustment from resistance gate (REAL TWIN)."""
import copy
from typing import Any, Dict, List


def apply_therapy_fit_adjustment(
    drugs: List[Dict[str, Any]],
    resistance_gate: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Compute final_score for each drug using resistance gate output.

    Contract:
    - efficacy_score and confidence are NEVER overwritten
    - New field: drug["final_score"] = efficacy_score * therapy_fit_modifier (PARP only when modifier < 1)
    - Returns a NEW list (original list is not mutated)
    """
    out = [copy.deepcopy(d) for d in drugs]

    if resistance_gate.get("status") != "EVALUATED":
        for d in out:
            raw = d.get("efficacy_score", 0.0)
            d["final_score"] = raw
        return out

    modifier = resistance_gate.get("therapy_fit_modifier", 1.0)
    risk_level = resistance_gate.get("risk_level", "LOW")
    if hasattr(risk_level, "value"):
        risk_level = risk_level.value
    risk_level = str(risk_level)

    for drug in out:
        raw = drug.get("efficacy_score", 0.0)
        drug_name = (drug.get("name") or drug.get("drug") or "").upper()
        moa = (drug.get("moa") or "").upper()

        is_parp = any(
            tag in moa or tag in drug_name
            for tag in ["PARP", "OLAPARIB", "NIRAPARIB", "RUCAPARIB"]
        )

        if is_parp and modifier < 1.0:
            drug["final_score"] = round(raw * modifier, 4)
            drug["therapy_fit_adjustment"] = {
                "modifier": modifier,
                "risk_level": risk_level,
                "reason": f"Resistance gate: {risk_level} risk ({modifier:.2f}x)",
            }
        else:
            drug["final_score"] = raw

    out.sort(key=lambda d: d.get("final_score", 0), reverse=True)
    return out
