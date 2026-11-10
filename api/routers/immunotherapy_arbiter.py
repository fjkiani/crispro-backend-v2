"""Immunotherapy / CAR-T arbiter endpoints (contract v3, RUO)."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.services.immunotherapy.cart_ici_v3 import ImmunoInputError, RUO, score_immunotherapy

router = APIRouter(tags=["Immunotherapy Arbiter"])


class ImmunotherapyScoreRequest(BaseModel):
    specimen: str = Field(
        ...,
        description="cart_infusion_bag | cart_in_vivo_blood | ici_tumor_biopsy",
    )
    bag_gate: Optional[str] = None
    mode: Optional[str] = None
    context: Optional[str] = None
    expression: Optional[Dict[str, Any]] = None
    n_CD8: Optional[float] = None
    M_ratio: Optional[float] = None
    M_expr: Optional[float] = None
    f_cyto_marker: Optional[float] = None
    n_memory: Optional[float] = None
    n_cyto: Optional[float] = None
    n_exhausted: Optional[float] = None
    log_baseline_spd: Optional[float] = None
    log1p_spd: Optional[float] = None
    prior_regimens: Optional[float] = None
    cyto_absent: Optional[float] = None
    prior_autologous_transplant: Optional[float] = None
    prior_auto_sct: Optional[float] = None
    load_ZNF683: Optional[float] = None
    load_GNLY: Optional[float] = None
    n_TCF7_positive: Optional[float] = None
    n_TOX_positive: Optional[float] = None

    model_config = {"extra": "allow"}


def _score_body(body: ImmunotherapyScoreRequest) -> Dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    try:
        result = score_immunotherapy(payload)
    except ImmunoInputError as exc:
        raise HTTPException(
            status_code=422,
            detail={"missing": exc.missing, "message": str(exc)},
        ) from exc
    return result


immunotherapy_router = APIRouter(prefix="/api/immunotherapy")
cart_router = APIRouter(prefix="/api/cart")


@immunotherapy_router.post("/arbiter/score")
def post_immunotherapy_arbiter_score(body: ImmunotherapyScoreRequest) -> Dict[str, Any]:
    """Score one immunotherapy compartment from frozen contract v3."""
    return _score_body(body)


@cart_router.post("/arbiter/score")
def post_cart_arbiter_score(body: ImmunotherapyScoreRequest) -> Dict[str, Any]:
    """Alias for CAR-T compartment scoring (same contract engine)."""
    return _score_body(body)
