"""
LLM Service for Direct AI Interaction
Supports Gemini and OpenAI via Async Clients.
"""
import os
import google.generativeai as genai
from dotenv import load_dotenv

# Load env from project root
# Assuming this file is in api/services/llm_service.py -> ../../.env
dotenv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), '.env')
load_dotenv(dotenv_path=dotenv_path)

# Gemini Config
GEMINI_API_KEY = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
GEMINI_MODEL_NAME = os.getenv("GOOGLE_MODEL", 'gemini-1.5-flash') 
GEMINI_MODEL = None

# OpenAI Config
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL_NAME = os.getenv("OPENAI_MODEL", 'gpt-4o')
OPENAI_CLIENT = None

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
    """
    if provider.lower() == 'openai':
        return await generate_openai_explanation(prompt)
    else:
        return await generate_gemini_explanation(prompt)

async def generate_gemini_explanation(prompt: str) -> str:
    init_gemini()
    
    if not GEMINI_MODEL:
        return "AI Service Unavailable (Missing Gemini API Key configuration)."

    try:
        response = await GEMINI_MODEL.generate_content_async(prompt)
        
        if not response.candidates:
             block_reason = response.prompt_feedback.block_reason if response.prompt_feedback else 'Unknown'
             return f"(Response blocked: {block_reason})"
        
        return response.text
    except Exception as e:
        print(f"LLM Service Error (Gemini): {e}")
        return f"(Error generating explanation: {str(e)})"

async def generate_openai_explanation(prompt: str) -> str:
    init_openai()

    if not OPENAI_CLIENT:
        return "AI Service Unavailable (Missing OpenAI API Key or Package)."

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
        return f"(Error generating explanation: {str(e)})"
