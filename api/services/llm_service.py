"""
LLM Service for Direct AI Interaction
Supports Gemini, OpenAI, and Llama via Groq only (provider "llama").
Local Ollama is not used for production SL explanations; set GROQ_API_KEY.
"""
import asyncio
import os
from pathlib import Path

import google.generativeai as genai
import httpx
from dotenv import load_dotenv

# Load .env files safely — path depth varies between local monorepo and Railway deployment.
# In Railway: /app/api/services/llm_service.py (parents[1] = /app)
# In local monorepo: deeper nesting (parents[3] = repo root)
_svc_dir = Path(__file__).resolve().parent
_parents = _svc_dir.parents

def _safe_parent(idx: int) -> Path:
    """Return parents[idx] if it exists, else the deepest available parent."""
    return _parents[min(idx, len(_parents) - 1)]

_backend_root = _safe_parent(1)
_copilot_root = _safe_parent(2)
_repo_root = _safe_parent(min(3, len(_parents) - 1))

# Build env chain: load all .env files that exist (non-fatal if missing)
_env_chain = (
    _backend_root / ".env",
    _copilot_root / ".env",
    _repo_root / ".env",
)
for _i, _p in enumerate(_env_chain):
    if _p.exists():
        load_dotenv(dotenv_path=str(_p), override=(_i > 0))

# Gemini Config
GEMINI_API_KEY = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
# FIX-1: gemini-1.5-flash is deprecated/404. Default updated to gemini-2.0-flash.
# Override at runtime with GOOGLE_MODEL env var — no code change needed for future model updates.
GEMINI_MODEL_NAME = os.getenv("GOOGLE_MODEL", 'gemini-2.0-flash')
GEMINI_MODEL = None

# OpenAI Config
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL_NAME = os.getenv("OPENAI_MODEL", 'gpt-4o')
OPENAI_CLIENT = None

# Groq — Llama-class models (provider "llama" uses this when GROQ_API_KEY is set)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_TEMPERATURE = float(os.getenv("GROQ_TEMPERATURE", "0.7"))
GROQ_MAX_COMPLETION_TOKENS = int(os.getenv("GROQ_MAX_COMPLETION_TOKENS", "4096"))

# Optional: explicit Ollama fallback for local dev only (off by default).
SL_OLLAMA_FALLBACK = os.getenv("SL_OLLAMA_FALLBACK", "").strip().lower() in ("1", "true", "yes")
OLLAMA_BASE_URL = (os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")

def init_gemini():
    """Initialize the Gemini client if not already done."""
    global GEMINI_MODEL
    if GEMINI_MODEL:
        return

    if GEMINI_API_KEY:
        try:
            genai.configure(api_key=GEMINI_API_KEY)
            GEMINI_MODEL = genai.GenerativeModel(GEMINI_MODEL_NAME)
            print(f"LLM Service: Gemini Client Initialized (Model: {GEMINI_MODEL_NAME})")
        except Exception as e:
            print(f"LLM Service: Error configuring Gemini client: {e}")
            GEMINI_MODEL = None
    else:
        print("LLM Service: GOOGLE_API_KEY not found. Gemini client not initialized.")

def init_openai():
    """Initialize the OpenAI client if not already done."""
    global OPENAI_CLIENT
    if OPENAI_CLIENT:
        return

    if OPENAI_API_KEY:
        try:
            from openai import AsyncOpenAI
            OPENAI_CLIENT = AsyncOpenAI(api_key=OPENAI_API_KEY)
            print(f"LLM Service: OpenAI Client Initialized (Model: {OPENAI_MODEL_NAME})")
        except ImportError:
             print("LLM Service: 'openai' package not found. OpenAI client not initialized.")
        except Exception as e:
            print(f"LLM Service: Error configuring OpenAI client: {e}")
            OPENAI_CLIENT = None
    else:
        print("LLM Service: OPENAI_API_KEY not found. OpenAI client not initialized.")

async def generate_explanation(prompt: str, provider: str = 'gemini') -> str:
    """
    Generate text response from specified provider (Async).
    Supported: gemini, openai, llama (Groq only; requires GROQ_API_KEY unless SL_OLLAMA_FALLBACK=1).

    FIX-1: Provider fallback chain — if the requested provider returns None or an
    unavailability sentinel, we cascade through available providers before giving up.
    This means explanations survive any single provider outage with zero code changes —
    only env vars (OPENAI_API_KEY, GROQ_API_KEY) control which fallbacks are active.
    """
    p = (provider or "gemini").strip().lower()

    if p in ("openai", "gpt", "gpt4"):
        result = await generate_openai_explanation(prompt)
        if _is_real_explanation(result):
            return result
        # OpenAI failed — fall through to Groq
        return await _fallback_to_groq_or_none(prompt)

    if p in ("llama", "ollama"):
        return await generate_llama_explanation(prompt)

    # Default: Gemini first, then OpenAI, then Groq, then None
    result = await generate_gemini_explanation(prompt)
    if _is_real_explanation(result):
        return result
    # Gemini failed — try OpenAI
    if OPENAI_API_KEY:
        result = await generate_openai_explanation(prompt)
        if _is_real_explanation(result):
            return result
    # OpenAI failed or not configured — try Groq
    return await _fallback_to_groq_or_none(prompt)


def _is_real_explanation(text: str) -> bool:
    """Return True if text is a real explanation, not an error/unavailability sentinel."""
    if not text or not isinstance(text, str):
        return False
    sentinels = (
        "AI Service Unavailable",
        "Error generating explanation",
        "Response blocked",
        "not found",
        "404",
    )
    t = text.strip()
    return bool(t) and not any(s.lower() in t.lower() for s in sentinels)


async def _fallback_to_groq_or_none(prompt: str) -> str:
    """Try Groq as last-resort fallback; return empty string if unavailable."""
    if GROQ_API_KEY and str(GROQ_API_KEY).strip():
        result = await generate_groq_llama_explanation(prompt)
        if _is_real_explanation(result):
            return result
    # All providers exhausted — return empty string so callers treat explanation as absent
    return ""

async def generate_gemini_explanation(prompt: str) -> str:
    init_gemini()

    if not GEMINI_MODEL:
        # FIX-1: Return empty string (not error text) so fallback chain activates
        print("LLM Service: Gemini unavailable (no API key or init failed) — fallback will activate.")
        return ""

    try:
        response = await GEMINI_MODEL.generate_content_async(prompt)

        if not response.candidates:
            block_reason = response.prompt_feedback.block_reason if response.prompt_feedback else 'Unknown'
            return f"(Response blocked: {block_reason})"

        return response.text

    except Exception as e:
        err_str = str(e)
        print(f"LLM Service Error (Gemini): {err_str}")
        # FIX-1: 404 / model-not-found errors must NOT surface as explanation text.
        # Return empty string so the fallback chain (OpenAI → Groq) activates.
        # Any other exception also returns empty string — callers treat absent explanation
        # as "explanation unavailable", which is correct UX.
        if any(marker in err_str.lower() for marker in ("404", "not found", "model", "deprecated")):
            print(f"LLM Service: Gemini model error (likely stale model name) — activating fallback.")
        return ""

async def generate_openai_explanation(prompt: str) -> str:
    init_openai()

    if not OPENAI_CLIENT:
        # FIX-1: Return empty string so fallback chain continues
        return ""

    try:
        response = await OPENAI_CLIENT.chat.completions.create(
            model=OPENAI_MODEL_NAME,
            messages=[
                {"role": "system", "content": "You are a helpful oncology assistant explaining complex treatment rationales briefly."},
                {"role": "user", "content": prompt}
            ],
            max_tokens=300
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"LLM Service Error (OpenAI): {e}")
        # FIX-1: Return empty string so fallback chain continues
        return ""


def _groq_llama_sync(prompt: str) -> str:
    """Sync Groq chat.completions call (run in thread pool from async)."""
    from groq import Groq

    if not GROQ_API_KEY:
        return "AI Service Unavailable (Missing GROQ_API_KEY)."

    client = Groq(api_key=GROQ_API_KEY)
    completion = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a helpful oncology assistant explaining synthetic lethality "
                    "analysis (RUO). Write a thorough, structured answer: use sections or "
                    "bullet points where helpful; include mechanism, drug rationale, and "
                    "monitoring caveats when the user prompt asks for them. Do not invent "
                    "patient-specific facts not in the prompt."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=GROQ_TEMPERATURE,
        max_completion_tokens=GROQ_MAX_COMPLETION_TOKENS,
        top_p=1,
        stream=False,
    )
    choice = completion.choices[0].message
    text = (choice.content or "").strip()
    return text if text else str(completion)


async def generate_groq_llama_explanation(prompt: str) -> str:
    try:
        return await asyncio.to_thread(_groq_llama_sync, prompt)
    except ImportError:
        # FIX-1: Return empty string so callers treat explanation as absent
        return ""
    except Exception as e:
        print(f"LLM Service Error (Groq Llama): {e}")
        # FIX-1: Return empty string so callers treat explanation as absent
        return ""


async def generate_ollama_explanation(prompt: str) -> str:
    """Local Ollama /api/chat fallback when Groq is not configured."""
    url = f"{OLLAMA_BASE_URL}/api/chat"
    payload = {
        "model": OLLAMA_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "You are a helpful oncology assistant explaining synthetic lethality results (RUO). Be clear and concise.",
            },
            {"role": "user", "content": prompt},
        ],
        "stream": False,
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(url, json=payload)
            if r.status_code != 200:
                return f"AI Service Unavailable (Ollama HTTP {r.status_code}: {r.text[:500]})."
            data = r.json()
            msg = data.get("message") or {}
            content = msg.get("content")
            if content:
                return content
            return str(data)
    except Exception as e:
        print(f"LLM Service Error (Ollama): {e}")
        return f"AI Service Unavailable (Ollama: {e})."


async def generate_llama_explanation(prompt: str) -> str:
    """
    Llama-class explanations via Groq only by default.
    Model default: llama-3.3-70b-versatile (override with GROQ_MODEL).
    Set SL_OLLAMA_FALLBACK=1 to allow local Ollama when GROQ_API_KEY is unset (dev only).
    """
    if GROQ_API_KEY and str(GROQ_API_KEY).strip():
        return await generate_groq_llama_explanation(prompt)
    if SL_OLLAMA_FALLBACK:
        return await generate_ollama_explanation(prompt)
    return (
        "AI Service Unavailable (Groq Llama: set GROQ_API_KEY in the API environment; "
        "provider=llama does not use Ollama unless SL_OLLAMA_FALLBACK=1)."
    )
