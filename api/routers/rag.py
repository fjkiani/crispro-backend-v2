"""
Brenus RAG endpoints.

- GET  /api/rag/health   — pipeline readiness + config
- GET  /api/rag/config   — public config (collections, models, AACR allow-list)
- POST /api/rag/search   — retrieve-only (no Groq); optional payload filters
- POST /api/rag/chat     — one-shot Q&A (returns full answer)
- WS   /ws/rag/stream    — streaming Q&A (token-by-token JSON events)

Auth: `get_current_user` is required for POST /chat, POST /search, and the WebSocket.
The Pharma API-key bypass (X-Pharma-API-Key) also works for the POST routes.
For WebSocket the token can be passed as `?token=<jwt>` query param.

Default chat scope remains Brenus COLLECTIONS. AACR is opt-in via
`collections=["aacr_2026_units"]` (or AACR_COLLECTIONS env).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query, Request
from pydantic import BaseModel, Field

from ..middleware.auth_middleware import get_current_user
from ..middleware.clerk_auth import verify_clerk_token, PHARMA_API_KEY
from ..services.rag_pipeline import RETRIEVE_FILTER_KEYS, get_pipeline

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
    filters: Optional[Dict[str, Any]] = Field(
        None,
        description="Optional Qdrant payload filters (unit_type, join_status, indexable, …)",
    )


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
    top_k: Optional[int] = Field(None, ge=1, le=50)


class SearchResponse(BaseModel):
    query: str
    collections: List[str]
    filters: Dict[str, Any] = {}
    citations: List[Dict[str, Any]]
    latency_ms: Optional[int] = None


def _sanitize_filters(raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    cleaned = {k: v for k, v in raw.items() if k in RETRIEVE_FILTER_KEYS}
    return cleaned or None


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
        "aacr_collections": h.get("aacr_collections", []),
        "default_scope": h.get("default_scope", "brenus"),
        "retrieve_filter_keys": h.get("retrieve_filter_keys", []),
        "top_k": h["top_k"],
    }


@router.post("/search", response_model=SearchResponse)
async def rag_search(payload: SearchRequest, user=Depends(get_current_user)) -> SearchResponse:
    """Retrieve-only dense search (no Groq generation)."""
    pipeline = get_pipeline()
    if pipeline._ensure_qdrant() is None:
        raise HTTPException(
            status_code=503,
            detail=pipeline._ready_error or "Qdrant not configured",
        )

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None,
        lambda: pipeline.search(
            query=payload.query,
            collections=payload.collections,
            filters=_sanitize_filters(payload.filters),
            top_k=payload.top_k,
        ),
    )
    return SearchResponse(**result)


@router.post("/chat", response_model=ChatResponse)
async def rag_chat(payload: ChatRequest, user=Depends(get_current_user)) -> ChatResponse:
    pipeline = get_pipeline()
    result = await pipeline.answer(
        question=payload.question,
        persona=payload.persona,
        collections=payload.collections,
        filters=_sanitize_filters(payload.filters),
    )
    return ChatResponse(**result.to_dict())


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
            filters = _sanitize_filters(data.get("filters"))

            try:
                async for event in pipeline.stream(
                    question=question,
                    persona=persona,
                    collections=collections,
                    filters=filters,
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
