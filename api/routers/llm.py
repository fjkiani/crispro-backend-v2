"""
LLM Router for AI-Powered Explanations
Wraps src/tools/llm_api.py to provide LLM endpoints for synthetic lethality analysis
"""
from fastapi import APIRouter, HTTPException
from typing import Dict, Any, Optional
import sys
import os
from pathlib import Path

# Add project root to path to import llm_api
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent.parent
LLM_API_PATH = PROJECT_ROOT / "src" / "tools" / "llm_api.py"

# Add to path if not already there
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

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
        "provider": "gemini" | "openai" | "anthropic" (default: "gemini")
    }
    
    Returns:
    {
        "response": "LLM response text"
    }
    """
    try:
        query_llm = _get_llm_function()
        
        prompt = request.get("prompt", "")
        provider = request.get("provider", "gemini")
        
        if not prompt:
            raise HTTPException(status_code=400, detail="prompt required")
        
        response = query_llm(prompt, provider=provider)
        
        return {"response": response}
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
    
    Returns:
    {
        "available": true/false,
        "provider": "gemini" | null,
        "error": "error message if not available"
    }
    """
    try:
        query_llm = _get_llm_function()
        
        # Try a simple test query
        test_response = query_llm("Test", provider="gemini")
        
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




