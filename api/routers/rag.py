"""
Brenus RAG endpoints.

- GET  /api/rag/health   — pipeline readiness + config
- GET  /api/rag/config   — public config (collections, models)
- POST /api/rag/chat     — one-shot Q&A (returns full answer)
- POST /api/rag/search   — retrieve-only (no Groq)
- POST /api/rag/trials/vector-search — multivec trial search
- WS   /ws/rag/stream    — streaming Q&A (token-by-token JSON events)

Auth: `get_current_user` is required for POST /chat and the WebSocket.
The Pharma API-key bypass (X-Pharma-API-Key) also works for the POST route.
For WebSocket the token can be passed as `?token=<jwt>` query param.
Search + trial vector-search are retrieve-only and do not require Groq.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query, Request
from pydantic import BaseModel, Field

from ..middleware.auth_middleware import get_current_user
from ..middleware.clerk_auth import verify_clerk_token, PHARMA_API_KEY
from ..services.rag_pipeline import (
    AACR_COLLECTIONS,
    COLLECTIONS,
    RETRIEVE_FILTER_KEYS,
    SL_VECTOR_COLLECTION,
    TRIAL_VECTOR_COLLECTION,
    get_pipeline,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/rag", tags=["rag"])
ws_router = APIRouter()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    persona: str = Field("pharma", description="pharma | oncologist | patient")
    collections: Optional[List[str]] = None


class ChatResponse(BaseModel):
    question: str
    answer: str
    citations: List[Dict[str, Any]]
    guardrail_notes: List[str]
    latency_ms: Optional[int] = None
    warnings: List[str] = []


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    collections: Optional[List[str]] = None
    filters: Optional[Dict[str, Any]] = None
    top_k: int = Field(5, ge=1, le=50)
    using: Optional[str] = None


class TrialVectorSearchRequest(BaseModel):
    query: Optional[str] = Field(None, max_length=4000)
    patient_8d: Optional[Dict[str, float]] = None
    subgate_24d: Optional[List[float]] = None
    candidate_drugs: Optional[List[str]] = None
    patient_narrative: Optional[str] = Field(None, max_length=8000)
    top_k: int = Field(25, ge=1, le=609)
    exclude_non_therapeutic: bool = True
    exclude_hard_blocked: bool = True
    disease: Optional[str] = None
    recruiting_only: bool = False
    require_nonzero_8d: bool = False
    memory: bool = Field(
        False,
        description="If true (or QdrANT unset), build/search an in-process :memory: collection",
    )


class SLVectorSearchRequest(BaseModel):
    genes: List[str] = Field(default_factory=list)
    query: Optional[str] = Field(None, max_length=4000)
    disease: Optional[str] = None
    limit_sl: int = Field(10, ge=1, le=50)
    limit_trials: int = Field(10, ge=1, le=100)
    chain_trials: bool = True


class BundleVectorEvidenceRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    genes: List[str] = Field(default_factory=list)
    patient_8d: Optional[Dict[str, float]] = None
    candidate_drugs: Optional[List[str]] = None
    disease: Optional[str] = None
    top_k_aacr: int = Field(5, ge=1, le=25)
    top_k_sl: int = Field(10, ge=1, le=50)
    top_k_trials: int = Field(10, ge=1, le=100)


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------


@router.get("/health")
async def rag_health() -> Dict[str, Any]:
    return get_pipeline().health()


@router.get("/config")
async def rag_config() -> Dict[str, Any]:
    h = get_pipeline().health()
    return {
        "gen_model": h["gen_model"],
        "judge_model": h["judge_model"],
        "embed_model": h["embed_model"],
        "collections": h["collections"],
        "aacr_collections": h.get("aacr_collections", list(AACR_COLLECTIONS)),
        "trial_vector_collection": h.get("trial_vector_collection", TRIAL_VECTOR_COLLECTION),
        "sl_vector_collection": h.get("sl_vector_collection", SL_VECTOR_COLLECTION),
        "retrieve_filter_keys": h.get("retrieve_filter_keys", sorted(RETRIEVE_FILTER_KEYS)),
        "top_k": h["top_k"],
        "qdrant_host": h.get("qdrant_host"),
        "qdrant_configured": h.get("qdrant_configured"),
        "qdrant_api_key_present": h.get("qdrant_api_key_present"),
        "qdrant_api_key_length": h.get("qdrant_api_key_length"),
    }


@router.post("/chat", response_model=ChatResponse)
async def rag_chat(payload: ChatRequest, user=Depends(get_current_user)) -> ChatResponse:
    pipeline = get_pipeline()
    result = await pipeline.answer(
        question=payload.question,
        persona=payload.persona,
        collections=payload.collections,
    )
    return ChatResponse(**result.to_dict())


@router.post("/search")
async def rag_search(payload: SearchRequest) -> Dict[str, Any]:
    """Retrieve-only RAG search (no Groq / generation)."""
    pipeline = get_pipeline()
    # Allow AACR / SL / trial collections when explicitly requested.
    collections = payload.collections
    if collections:
        unknown = [
            c
            for c in collections
            if c not in COLLECTIONS
            and c not in AACR_COLLECTIONS
            and c not in {TRIAL_VECTOR_COLLECTION, SL_VECTOR_COLLECTION}
        ]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown collections: {unknown}")
    if payload.filters:
        bad = [k for k in payload.filters if k not in RETRIEVE_FILTER_KEYS]
        if bad:
            raise HTTPException(status_code=400, detail=f"Unsupported filter keys: {bad}")

    hits = pipeline.retrieve_only(
        query=payload.query,
        collections=collections,
        filters=payload.filters,
        top_k=payload.top_k,
        using=payload.using,
    )
    return {
        "query": payload.query,
        "collections": collections or COLLECTIONS,
        "filters": payload.filters or {},
        "hit_count": len(hits),
        "hits": [h.to_dict() for h in hits],
        "groq_required": False,
    }


@router.post("/trials/vector-search")
async def rag_trials_vector_search(payload: TrialVectorSearchRequest) -> Dict[str, Any]:
    """Named multi-vector trial search (semantic + mechanism_8d + moa_24d)."""
    from qdrant_client import QdrantClient

    from api.services.trials.vector_trial_search import (
        deterministic_embedder_768,
        upsert_compiled_trials,
        vector_search_trials,
    )

    use_memory = payload.memory or not (os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY"))
    if use_memory:
        client = QdrantClient(":memory:", check_compatibility=False)
        upsert_compiled_trials(client, embedder=deterministic_embedder_768)
        embedder = deterministic_embedder_768
    else:
        pipeline = get_pipeline()
        client = pipeline._ensure_qdrant()
        if client is None:
            raise HTTPException(status_code=503, detail="Qdrant not configured")
        # Cloud vectors were built with all-mpnet-base-v2 — never hash-embed against them.
        embedder = pipeline._embed

    if (
        payload.patient_8d is None
        and not payload.query
        and payload.subgate_24d is None
        and not payload.candidate_drugs
        and not payload.patient_narrative
    ):
        raise HTTPException(
            status_code=400,
            detail="Provide at least one of query, patient_8d, subgate_24d, candidate_drugs, patient_narrative",
        )

    result = vector_search_trials(
        client,
        query=payload.query,
        patient_8d=payload.patient_8d,
        subgate_24d=payload.subgate_24d,
        candidate_drugs=payload.candidate_drugs,
        patient_narrative=payload.patient_narrative,
        embedder=embedder,
        top_k=payload.top_k,
        exclude_non_therapeutic=payload.exclude_non_therapeutic,
        exclude_hard_blocked=payload.exclude_hard_blocked,
        disease=payload.disease,
        recruiting_only=payload.recruiting_only,
        require_nonzero_8d=payload.require_nonzero_8d,
    )
    result["mode"] = "memory" if use_memory else "cloud"
    result["embedder"] = "deterministic_sha256_768" if use_memory else "pipeline._embed"
    return result


@router.post("/sl/vector-search")
async def rag_sl_vector_search(payload: SLVectorSearchRequest) -> Dict[str, Any]:
    """SL pathway units → derived MoA/8D → optional chained trial multivec search."""
    from api.services.trials.sl_vector_bridge import sl_vector_search

    if not payload.genes and not payload.query:
        raise HTTPException(status_code=400, detail="Provide genes and/or query")
    return sl_vector_search(
        genes=payload.genes,
        query=payload.query,
        disease=payload.disease,
        limit_sl=payload.limit_sl,
        limit_trials=payload.limit_trials,
        chain_trials=payload.chain_trials,
    )


@router.post("/bundle/vector-evidence")
async def rag_bundle_vector_evidence(payload: BundleVectorEvidenceRequest) -> Dict[str, Any]:
    """Unified 3-corpus vector evidence: AACR + SL pathway + trials multivec."""
    from api.services.trials.sl_vector_bridge import sl_vector_search
    from api.services.trials.vector_trial_search import (
        deterministic_embedder_768,
        upsert_compiled_trials,
        vector_search_trials,
    )
    from qdrant_client import QdrantClient

    pipeline = get_pipeline()
    aacr_evidence: Dict[str, Any]
    try:
        if not (os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY")):
            # Offline / unit-test path: AACR cloud collection unavailable without embedder+creds.
            aacr_evidence = {
                "status": "unavailable",
                "reason": "QDRANT_URL/QDRANT_API_KEY unset; aacr_2026_units not queried offline",
                "hits": [],
            }
        else:
            hits = pipeline.retrieve_only(
                query=payload.query,
                collections=list(AACR_COLLECTIONS),
                filters={"indexable": True},
                top_k=payload.top_k_aacr,
            )
            aacr_evidence = {
                "status": "ok",
                "collection": AACR_COLLECTIONS[0],
                "hit_count": len(hits),
                "hits": [h.to_dict() for h in hits],
            }
    except Exception as exc:
        aacr_evidence = {"status": "unavailable", "reason": str(exc), "hits": []}

    sl = sl_vector_search(
        genes=payload.genes,
        query=payload.query,
        disease=payload.disease,
        limit_sl=payload.top_k_sl,
        limit_trials=payload.top_k_trials,
        chain_trials=True,
    )

    use_memory = not (os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY"))
    if use_memory:
        client = QdrantClient(":memory:", check_compatibility=False)
        upsert_compiled_trials(client, embedder=deterministic_embedder_768)
        embedder = deterministic_embedder_768
    else:
        client = pipeline._ensure_qdrant()
        if client is None:
            raise HTTPException(status_code=503, detail="Qdrant not configured")
        embedder = pipeline._embed

    trials = vector_search_trials(
        client,
        query=payload.query,
        patient_8d=payload.patient_8d or sl.get("derived_patient_8d"),
        candidate_drugs=payload.candidate_drugs,
        disease=payload.disease,
        top_k=payload.top_k_trials,
        embedder=embedder,
    )

    return {
        "aacr_evidence": aacr_evidence,
        "sl_mechanisms": sl,
        "vector_trials": trials,
        "provenance": {
            "collections": {
                "aacr": list(AACR_COLLECTIONS),
                "sl": SL_VECTOR_COLLECTION,
                "trials": TRIAL_VECTOR_COLLECTION,
            },
            "query": payload.query,
            "genes": payload.genes,
            "mode": "memory" if use_memory else "cloud",
        },
    }


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------


async def _authenticate_ws(ws: WebSocket) -> Dict[str, Any]:
    """Authenticate a WebSocket. Supports:
        - ?token=<clerk-jwt>
        - ?api_key=<PHARMA_API_KEY>
    """
    api_key = ws.query_params.get("api_key")
    if PHARMA_API_KEY and api_key == PHARMA_API_KEY:
        return {"user_id": "pharma-service", "role": "pharma"}

    token = ws.query_params.get("token")
    if not token:
        raise HTTPException(status_code=401, detail="Missing token or api_key")

    try:
        payload = verify_clerk_token(token)
    except HTTPException:
        raise
    return payload


@ws_router.websocket("/ws/rag/stream")
async def rag_stream_ws(websocket: WebSocket):
    try:
        user = await _authenticate_ws(websocket)
    except HTTPException as exc:
        await websocket.close(code=4401, reason=str(exc.detail))
        return

    await websocket.accept()
    pipeline = get_pipeline()

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Invalid JSON"})
                continue

            question = (data.get("question") or "").strip()
            if not question:
                await websocket.send_json({"type": "error", "message": "Empty question"})
                continue

            persona = data.get("persona", "pharma")
            collections = data.get("collections")

            try:
                async for event in pipeline.stream(
                    question=question, persona=persona, collections=collections
                ):
                    await websocket.send_json(event)
            except Exception as exc:
                logger.exception("Stream failure")
                await websocket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        logger.info("RAG WS disconnected user=%s", user.get("user_id"))
    except Exception as exc:
        logger.exception("Unexpected RAG WS error")
        try:
            await websocket.send_json({"type": "error", "message": f"Server error: {exc}"})
        except Exception:
            pass
