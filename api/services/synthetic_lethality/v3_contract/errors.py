"""Error short-circuit → SyntheticLethalityResult."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..models import SyntheticLethalityResult


def error_result(
    error_msg: str,
    *,
    primary_sl_gene: Optional[str] = None,
    request_genes: Optional[List[str]] = None,
) -> SyntheticLethalityResult:
    gating: Dict[str, Any] = {"error": error_msg}
    if primary_sl_gene:
        gating["primary_sl_gene"] = primary_sl_gene
    if request_genes is not None:
        gating["request_genes"] = list(request_genes)
    prov = {
        "status": "error",
        "error": error_msg,
        "ruo": True,
        "disclaimer": "Research use only. Not validated for clinical decision-making.",
        "evo2": {
            "evo2_used": False,
            "reason": "error_short_circuit",
            "patient_variant_scoring_attempts": [],
            "note": "v3 short-circuit before merge; no patient-variant Evo attempts",
        },
    }
    if primary_sl_gene:
        prov["primary_sl_gene"] = primary_sl_gene
    return SyntheticLethalityResult(
        synthetic_lethality_detected=False,
        essentiality_scores=[],
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=[],
        suggested_therapy=None,
        explanation=None,
        calculation_time_ms=0,
        evo2_used=False,
        provenance=prov,
        gating=gating,
    )
