"""
LLM Router for AI-Powered Explanations
Wraps api/services/llm_service.py to provide LLM endpoints.
"""
from fastapi import APIRouter, HTTPException
from typing import Dict, Any

router = APIRouter(prefix="/api/llm", tags=["llm"])

from api.services.llm_service import generate_explanation


@router.post("/explain")
async def explain_results(request: Dict[str, Any]):
    """
    Generate LLM explanation for synthetic lethality analysis results.
    Providers: gemini (default), openai, llama / ollama (Groq only; GROQ_API_KEY required unless SL_OLLAMA_FALLBACK=1).
    """
    try:
        prompt = request.get("prompt", "")
        raw = str(request.get("provider", "gemini") or "gemini").strip().lower()
        context = request.get("context", "synthetic_lethality")

        if not prompt:
            raise HTTPException(status_code=400, detail="prompt required")

        internal = "llama" if raw in ("llama", "ollama") else raw
        response_text = await generate_explanation(prompt, provider=internal)

        display = "llama" if raw in ("llama", "ollama") else ("openai" if raw in ("openai", "gpt", "gpt4") else "gemini")

        return {
            "explanation": response_text,
            "provider": display,
            "context": context,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"LLM error: {str(e)}"
        )


@router.post("/chat")
async def chat_with_llm(request: Dict[str, Any]):
    """
    Chat endpoint for follow-up questions about analysis.

    Request body:
    {
        "prompt": "User question with context",
        "provider": "gemini" | "openai" | "llama"  (default: "gemini")
    }

    Returns:
    {
        "response": "LLM response text"
    }
    """
    try:
        prompt = request.get("prompt", "") or request.get("message", "")
        raw = str(request.get("provider", "gemini") or "gemini").strip().lower()

        if not prompt:
            raise HTTPException(status_code=400, detail="prompt (or message) required")

        internal = "llama" if raw in ("llama", "ollama") else raw
        response_text = await generate_explanation(prompt, provider=internal)

        return {"response": response_text}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"LLM chat error: {str(e)}"
        )


@router.get("/health")
async def llm_health():
    """
    Check if LLM API is available and configured.
    """
    try:
        test_response = await generate_explanation("Test", provider="gemini")
        return {
            "available": True,
            "provider": "gemini",
            "message": "LLM API is operational"
        }
    except Exception as e:
        return {
            "available": False,
            "provider": None,
            "error": str(e),
            "message": "LLM API not available. Check API keys in .env file."
        }
