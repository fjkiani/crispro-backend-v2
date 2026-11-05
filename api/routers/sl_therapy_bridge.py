"""Isolated authenticated endpoint for synthetic-lethality therapy bridging.

This route intentionally avoids construction of the full Ayesha therapy bundle. Outputs
are research actionability/policy hypotheses, never claims of treatment benefit.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from api.orchestrator_runtime import get_self_service_api_base
from api.services.sl_therapy_bridge.bridge import BRIDGE_VERSION, SLTherapyBridge

router = APIRouter(prefix="/api/ayesha/therapy-fit", tags=["Ayesha Therapy Fit"])

MAX_MUTATIONS = 64
MAX_RANKED_DRUGS = 100
MAX_RS_FEATURES_BYTES = 64_000
DEFAULT_TIMEOUT_SECONDS = 45.0


class BridgeMutation(BaseModel):
    gene: str = Field(..., min_length=1, max_length=32)
    hgvs_p: Optional[str] = Field(default=None, max_length=128)
    hgvs_c: Optional[str] = Field(default=None, max_length=128)
    chrom: Optional[str] = Field(default=None, max_length=16)
    pos: Optional[int] = Field(default=None, ge=1)
    ref: Optional[str] = Field(default=None, max_length=512)
    alt: Optional[str] = Field(default=None, max_length=512)


class RankedDrugInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    moa: Optional[str] = Field(default=None, max_length=256)
    therapy_class: Optional[str] = Field(default=None, max_length=128)
    efficacy_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class SLTherapyBridgeRequest(BaseModel):
    disease: str = Field(..., min_length=1, max_length=128)
    cancer_type: str = Field(..., min_length=1, max_length=64)
    mutations: List[BridgeMutation] = Field(default_factory=list)
    germline_mutations: List[BridgeMutation] = Field(default_factory=list)
    ranked_drugs: List[RankedDrugInput] = Field(default_factory=list)
    rs_features: Optional[Dict[str, Any]] = None
    include_explanations: bool = False


def _dump(model: BaseModel) -> Dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_none=True)
    return model.dict(exclude_none=True)


def _authorize_bridge(x_oncology_bridge_key: Optional[str]) -> None:
    expected = os.getenv("ONCOLOGY_ARBITER_BRIDGE_KEY", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="bridge_auth_not_configured")
    if not x_oncology_bridge_key or not secrets.compare_digest(x_oncology_bridge_key, expected):
        raise HTTPException(status_code=401, detail="invalid_bridge_key")


def _build_profile(request: SLTherapyBridgeRequest) -> dict[str, Any]:
    return {
        "disease": request.disease,
        "tumor_context": {"cancer_type": request.cancer_type},
        "somatic_mutations": [_dump(mutation) for mutation in request.mutations],
        "germline": {"mutations": [_dump(mutation) for mutation in request.germline_mutations]},
    }


def _validate_bounds(request: SLTherapyBridgeRequest) -> None:
    if len(request.mutations) + len(request.germline_mutations) > MAX_MUTATIONS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_MUTATIONS} total mutations are accepted")
    if len(request.ranked_drugs) > MAX_RANKED_DRUGS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_RANKED_DRUGS} ranked drugs are accepted")
    if request.rs_features is not None:
        encoded = json.dumps(request.rs_features, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_RS_FEATURES_BYTES:
            raise HTTPException(status_code=422, detail="rs_features exceeds the 64 KB limit")


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    raise TypeError("synthetic lethality engine returned an unsupported response type")


async def _run_sl_bundle(
    profile: Dict[str, Any], include_explanations: bool, rs_features: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Invoke the strict SL engine without importing the all-in-one Ayesha service."""
    from api.services.synthetic_lethality import (
        MutationInput,
        SLOptions,
        SyntheticLethalityAgent,
        SyntheticLethalityRequest,
    )

    raw_mutations = list(profile.get("somatic_mutations") or [])
    raw_mutations.extend(((profile.get("germline") or {}).get("mutations") or []))
    mutations = [MutationInput(**mutation) for mutation in raw_mutations]
    sl_request = SyntheticLethalityRequest(
        disease=profile.get("disease") or "unknown",
        mutations=mutations,
        options=SLOptions(
            include_explanations=include_explanations,
            true_scoring_required=True,
            resolve_hgvs_to_grch38=True,
        ),
        rs_features=rs_features,
    )
    response = await SyntheticLethalityAgent(api_base=get_self_service_api_base()).analyze(sl_request)
    return _as_dict(response)


@router.post("/sl-bridge")
async def isolated_sl_therapy_bridge(
    request: SLTherapyBridgeRequest,
    x_oncology_bridge_key: Optional[str] = Header(default=None, alias="X-Oncology-Bridge-Key"),
):
    """Run the SL engine and v3.1 bridge without constructing the Ayesha bundle."""
    _authorize_bridge(x_oncology_bridge_key)
    _validate_bounds(request)
    request_id = str(uuid.uuid4())
    started = time.perf_counter()
    profile = _build_profile(request)
    input_sha256 = hashlib.sha256(
        json.dumps(_dump(request), sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
    timeout_seconds = min(float(os.getenv("SL_BRIDGE_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)), 60.0)

    try:
        sl_bundle = await asyncio.wait_for(
            _run_sl_bundle(
                profile,
                include_explanations=request.include_explanations,
                rs_features=request.rs_features,
            ),
            timeout=timeout_seconds,
        )
        if not isinstance(sl_bundle, dict):
            raise TypeError("synthetic lethality engine returned a non-object response")
        sl_provenance = sl_bundle.get("provenance") or {}
        if sl_bundle.get("error") or (isinstance(sl_provenance, dict) and str(sl_provenance.get("status", "")).startswith("failed")):
            raise RuntimeError(str(sl_bundle.get("code") or sl_bundle.get("error") or sl_provenance.get("status")))
        result = SLTherapyBridge().compute(
            sl_bundle=sl_bundle,
            ranked_drugs=[_dump(drug) for drug in request.ranked_drugs],
            profile=profile,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail={"code": "sl_bridge_timeout", "request_id": request_id}) from exc
    except HTTPException:
        raise
    except Exception as exc:
        # Keep details out of the wire response; request_id permits server-log correlation.
        raise HTTPException(
            status_code=502,
            detail={"code": "sl_bridge_failed", "request_id": request_id, "error_type": type(exc).__name__},
        ) from exc

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return {
        "status": "succeeded",
        "request_id": request_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sl_indicated_drugs": result.get("sl_indicated_drugs", []),
        "policy_overlays": result.get("policy_overlays", []),
        "gap_summary": result.get("gap_summary", {}),
        "bridge_version": result.get("bridge_version", BRIDGE_VERSION),
        "provenance": {
            **(result.get("provenance") or {}),
            "sl_engine": sl_bundle.get("provenance") or {},
            "input_sha256": input_sha256,
            "elapsed_ms": elapsed_ms,
            "authenticated": True,
            "interpretation": "research_actionability_and_policy_hypotheses_not_treatment_benefit",
        },
    }
