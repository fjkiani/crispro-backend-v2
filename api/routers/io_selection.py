"""
IO Selection Router (RUO)
-------------------------
Exposes safest IO regimen selection as an API endpoint.

Notes:
- This endpoint is safety-focused: selects the safest IO option among candidates.
- Eligibility signals (MSI/TMB/PD-L1/hypermutator) are surfaced with a quality label
  (measured vs inferred) to avoid over-claiming.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.services.io_safest_selection_service import recommend_io_regimens


router = APIRouter(prefix="/api/io", tags=["io"])


class IOSelectRequest(BaseModel):
    patient_context: Optional[Dict[str, Any]] = Field(default=None)
    tumor_context: Optional[Dict[str, Any]] = Field(default=None)
    germline_mutations: Optional[List[Dict[str, Any]]] = Field(default_factory=list)
    eligible_drugs_override: Optional[List[str]] = Field(default=None)


class IOProfileRequest(BaseModel):
    expression_data: Dict[str, float] = Field(..., description="Gene expression values (TPM or normalized counts)")
    cancer_type: str = Field(..., description="Cancer type for domain profiling")


class ThreeCompartmentRequest(BaseModel):
    expression_by_patient: Dict[str, Dict[str, float]] = Field(
        ...,
        description="Map patient_id -> gene expression (TPM or normalized counts); cohort z within request",
    )
    response_labels: Optional[Dict[str, int]] = Field(
        default=None,
        description="Optional responder labels (1/0) for exploratory AUROC within this cohort (RUO)",
    )


@router.post("/select")
async def select_io(req: IOSelectRequest) -> Dict[str, Any]:
    return recommend_io_regimens(
        patient_context=req.patient_context,
        tumor_context=req.tumor_context,
        germline_mutations=req.germline_mutations or [],
        eligible_drugs_override=req.eligible_drugs_override,
    )


@router.post("/profile-card")
async def get_io_profile_card(req: IOProfileRequest) -> Dict[str, Any]:
    """Generates an honest IO profile card with Zeta bands and RUO logic."""
    from api.services.io_engine.profile_card import generate_io_profile_card
    return generate_io_profile_card(
        expr_data=req.expression_data,
        cancer_type=req.cancer_type
    )


@router.post("/three-compartment-cart-ici")
async def three_compartment_cart_ici(req: ThreeCompartmentRequest) -> Dict[str, Any]:
    """
    Three-compartment composite scores (E_effector, S_triad, naive TCF7−TOX, myeloid-gated, SLC2A3).
    Research Use Only — does not replace locked GSE168204 receipt benchmarks.
    """
    from api.services.io_engine.three_compartment_cart_ici_arbiter import run_three_compartment_arbiter

    return run_three_compartment_arbiter(
        expression_by_patient=req.expression_by_patient,
        response_labels=req.response_labels,
    )
