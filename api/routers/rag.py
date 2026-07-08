"""
Brenus RAG endpoints.

- GET  /api/rag/health   — pipeline readiness + config
- GET  /api/rag/config   — public config (collections, models)
- POST /api/rag/chat     — one-shot Q&A (returns full answer)
- WS   /ws/rag/stream    — streaming Q&A (token-by-token JSON events)

Auth: `get_current_user` is required for POST /chat and the WebSocket.
The Pharma API-key bypass (X-Pharma-API-Key) also works for the POST route.
For WebSocket the token can be passed as `?token=<jwt>` query param.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query, Request
from pydantic import BaseModel, Field

from ..middleware.auth_middleware import get_current_user
from ..middleware.clerk_auth import verify_clerk_token, PHARMA_API_KEY
from ..services.rag_pipeline import get_pipeline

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
        "top_k": h["top_k"],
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
                async for event in pipeline.stream(question=question, persona=persona, collections=collections):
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
