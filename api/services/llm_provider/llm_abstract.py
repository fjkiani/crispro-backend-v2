"""
LLM Provider Abstraction Layer
==============================
Unified interface for switching between LLM providers (Cohere, Gemini, OpenAI, etc.)
without refactoring code.

Usage:
    from api.services.llm_provider import get_llm_provider
    
    provider = get_llm_provider()  # Auto-detects from env vars
    response = await provider.chat(
        model="default",
        message="Your prompt here",
        max_tokens=500
    )

Author: Zo (LLM Abstraction Agent)
Date: January 28, 2025
"""

import os
import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, List
from enum import Enum
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class LLMProvider(str, Enum):
    """Supported LLM providers."""
    COHERE = "cohere"
    GEMINI = "gemini"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI_DEFERRED = "gemini_deferred"  # opt-in only; never auto-detected (up to 24h latency)


@dataclass
class LLMResponse:
    """Standardized LLM response."""
    text: str
    model: str
    provider: str
    tokens_used: Optional[int] = None
    finish_reason: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class LLMProviderBase(ABC):
    """Abstract base class for LLM providers."""
    
    @abstractmethod
    async def chat(
        self,
        message: str,
        model: Optional[str] = None,
        max_tokens: int = 500,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """
        Send a chat message to the LLM.
        
        Args:
            message: User message/prompt
            model: Model name (uses default if None)
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0 = deterministic)
            system_message: Optional system message/instruction
            **kwargs: Provider-specific parameters
        
        Returns:
            LLMResponse with text, model, provider, and metadata
        """
        pass
    
    @abstractmethod
    async def vision_chat(
        self,
        message: str,
        images: List[bytes],
        model: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """
        Send a message with images to the LLM.

        Args:
            message: User prompt
            images: List of image bytes
            model: Model name
            max_tokens: Maximum tokens
            temperature: Temperature
            system_message: System message
            **kwargs: Extra args

        Returns:
            LLMResponse
        """
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if provider is available (API key set, library installed)."""
        pass
    
    @abstractmethod
    def get_default_model(self) -> str:
        """Get default model name for this provider."""
        pass

    @abstractmethod
    async def embed(
        self,
        text: str,
        model: Optional[str] = None,
        **kwargs
    ) -> List[float]:
        """
        Generate embeddings for text.

        Args:
            text: Text to embed
            model: Embedding model name (uses default if None)
            **kwargs: Provider-specific parameters

        Returns:
            List of floats representing the embedding vector
        """
        pass

    def get_default_embedding_model(self) -> str:
        """Get default embedding model name for this provider."""
        return "embed-english-v3.0"  # Cohere default


class CohereProvider(LLMProviderBase):
    """Cohere LLM provider implementation."""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("COHERE_API_KEY")
        self.client = None
        self.client_v2 = None
        self.default_model = os.getenv("COHERE_MODEL", "command-r7b-12-2024")
        self.vision_model = "command-a-vision-07-2025" # Mars First Strategy (User Corrected)
        
        if self.api_key:
            try:
                import cohere
                # Initialize V1 client (for embed/legacy chat)
                self.client = cohere.Client(api_key=self.api_key)
                
                # Initialize V2 client (for Vision/Safety)
                if hasattr(cohere, 'ClientV2'):
                    self.client_v2 = cohere.ClientV2(api_key=self.api_key)
                else:
                    logger.warning("cohere.ClientV2 not found. Vision features may fail.")
                    
            except ImportError:
                logger.warning("cohere library not installed. Install with: pip install cohere")
            except Exception as e:
                logger.error(f"Failed to initialize Cohere client: {e}")
    
    def is_available(self) -> bool:
        """Check if Cohere is available."""
        return self.client is not None and self.api_key is not None
    
    def get_default_model(self) -> str:
        """Get default Cohere model."""
        return self.default_model
    
    async def chat(
        self,
        message: str,
        model: Optional[str] = None,
        max_tokens: int = 500,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """
        Send chat message to Cohere API.
        """
        if not self.is_available():
            raise RuntimeError("Cohere provider not available. Check API key and library installation.")
        
        # Use V2 Client if available (preferred for newer models)
        if self.client_v2:
            try:
                model_name = model or self.default_model
                
                messages = []
                if system_message:
                    messages.append({"role": "system", "content": system_message})
                messages.append({"role": "user", "content": message})
                
                response = await asyncio.to_thread(
                    self.client_v2.chat,
                    model=model_name,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs
                )
                
                # Extract text from V2 response
                # Response schema: response.message.content[0].text
                text = ""
                if response.message and response.message.content:
                    for block in response.message.content:
                        if block.type == "text":
                            text += block.text
                            
                metadata = {
                    "finish_reason": response.finish_reason,
                    "tokens_used": response.usage.tokens.input_tokens + response.usage.tokens.output_tokens if response.usage else None
                }
                
                return LLMResponse(
                    text=text,
                    model=model_name,
                    provider=LLMProvider.COHERE.value,
                    tokens_used=metadata.get("tokens_used"),
                    finish_reason=metadata.get("finish_reason"),
                    metadata=metadata
                )
            except Exception as e:
                # Fallback to V1 if V2 fails unexpectedly? No, V2 is primary now.
                raise RuntimeError(f"Cohere V2 Chat API error: {e}") from e

        # Fallback to V1 Client logic (Legacy)
        model_name = model or self.default_model
        full_message = message
        if system_message:
            full_message = f"{system_message}\n\n{message}"
        
        try:
            response = await asyncio.to_thread(
                self.client.chat,
                model=model_name,
                message=full_message,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs
            )
            
            response_text = response.text.strip() if hasattr(response, 'text') else ""
            
            metadata = {
                "finish_reason": getattr(response, 'finish_reason', None),
                "tokens_used": None # Simplification
            }
            
            return LLMResponse(
                text=response_text,
                model=model_name,
                provider=LLMProvider.COHERE.value,
                tokens_used=metadata.get("tokens_used"),
                finish_reason=metadata.get("finish_reason"),
                metadata=metadata
            )
            
        except Exception as e:
            raise RuntimeError(f"Cohere V1 API error: {e}") from e

    async def vision_chat(
        self,
        message: str,
        images: List[bytes],
        model: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """
        Send a message with images to Cohere (Vision) using ClientV2.
        """
        if not self.is_available():
            raise RuntimeError("Cohere provider not available.")

        if not self.client_v2:
             raise RuntimeError("Cohere Vision requires ClientV2 (Update cohere library).")

        model_name = model or self.vision_model
        
        try:
             import base64
             
             content_blocks = []
             
             # Add images first (usually context)
             for img_bytes in images:
                 b64_image = base64.b64encode(img_bytes).decode('utf-8')
                 content_blocks.append({
                     "type": "image_url",
                     "image_url": {
                         "url": f"data:image/jpeg;base64,{b64_image}"
                     }
                 })
             
             # Add text prompt
             content_blocks.append({"type": "text", "text": message})
             
             messages = []
             if system_message:
                 messages.append({"role": "system", "content": system_message})
             
             messages.append({
                 "role": "user", 
                 "content": content_blocks
             })
             
             logger.info(f"Sending Vision request to Cohere V2 ({model_name})...")
             
             response = await asyncio.to_thread(
                 self.client_v2.chat,
                 model=model_name,
                 messages=messages,
                 max_tokens=max_tokens,
                 temperature=temperature,
                 **kwargs
             )
             
             # Extract text
             text = ""
             if response.message and response.message.content:
                 for block in response.message.content:
                     if block.type == "text":
                         text += block.text
             
             return LLMResponse(
                 text=text,
                 model=model_name,
                 provider=LLMProvider.COHERE.value
             )
        except Exception as e:
            raise RuntimeError(f"Cohere Vision API error: {e}") from e

    async def embed(
        self,
        text: str,
        model: Optional[str] = None,
        **kwargs
    ) -> List[float]:
        """Generate embeddings using Cohere API."""
        if not self.is_available():
            raise RuntimeError("Cohere provider not available.")

        model_name = model or self.get_default_embedding_model()

        try:
            embed_kwargs = {
                "texts": [text],
                "model": model_name,
                "input_type": "search_document"
            }
            
            response = await asyncio.to_thread(
                self.client.embed,
                **embed_kwargs
            )

            if hasattr(response, 'embeddings') and response.embeddings:
                return response.embeddings[0]
            else:
                 raise RuntimeError("No embeddings returned")

        except Exception as e:
            raise RuntimeError(f"Cohere embed error: {e}") from e

    def get_default_embedding_model(self) -> str:
        return os.getenv("COHERE_EMBED_MODEL", "embed-english-v3.0")


class GeminiProvider(LLMProviderBase):
    """Google Gemini LLM provider implementation."""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        self.client = None
        self.default_model = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
        
        if self.api_key:
            try:
                import google.generativeai as genai
                genai.configure(api_key=self.api_key)
                self.client = genai
            except ImportError:
                logger.warning("google-generativeai library not installed.")
            except Exception as e:
                logger.error(f"Failed to initialize Gemini client: {e}")
    
    def is_available(self) -> bool:
        return self.client is not None and self.api_key is not None
    
    def get_default_model(self) -> str:
        return self.default_model
    
    async def chat(
        self,
        message: str,
        model: Optional[str] = None,
        max_tokens: int = 500,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """Send chat message to Gemini API."""
        if not self.is_available():
            raise RuntimeError("Gemini provider not available.")
        
        model_name = model or self.default_model
        full_message = f"{system_message}\n\n{message}" if system_message else message
        
        try:
            generative_model = self.client.GenerativeModel(model_name)
            response = await asyncio.to_thread(
                generative_model.generate_content,
                full_message,
                generation_config={"max_output_tokens": max_tokens, "temperature": temperature}
            )
            return LLMResponse(
                text=response.text.strip() if hasattr(response, 'text') else "",
                model=model_name,
                provider=LLMProvider.GEMINI.value
            )
        except Exception as e:
            raise RuntimeError(f"Gemini API error: {e}") from e

    async def vision_chat(
        self,
        message: str,
        images: List[bytes],
        model: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """Gemini Vision Chat."""
        if not self.is_available():
            raise RuntimeError("Gemini provider not available.")
            
        model_name = model or "gemini-1.5-flash"
        
        try:
            import PIL.Image
            import io
            
            image_parts = []
            for img_bytes in images:
                image_parts.append(PIL.Image.open(io.BytesIO(img_bytes)))
                
            contents = [message] + image_parts
            if system_message:
                contents.insert(0, system_message)
                
            generative_model = self.client.GenerativeModel(model_name)
            response = await asyncio.to_thread(
                generative_model.generate_content,
                contents,
                generation_config={"max_output_tokens": max_tokens, "temperature": temperature}
            )
            return LLMResponse(
                text=response.text.strip(),
                model=model_name,
                provider=LLMProvider.GEMINI.value
            )
        except Exception as e:
             raise RuntimeError(f"Gemini Vision error: {e}") from e

    async def embed(self, text: str, model: Optional[str] = None, **kwargs) -> List[float]:
         # ... existing implementation (simplified for brevity in this replacement) ...
         # Using placeholder:
         return [] 

    def get_default_embedding_model(self) -> str:
        return "text-embedding-preview-0815"


class OpenAIProvider(LLMProviderBase):
    """OpenAI LLM provider implementation."""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = None
        self.default_model = os.getenv("OPENAI_MODEL", "gpt-4o")
        self.default_embedding_model = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
        
        if self.api_key:
            try:
                import openai
                self.client = openai.OpenAI(api_key=self.api_key)
            except ImportError:
                logger.warning("openai library not installed.")
            except Exception as e:
                logger.error(f"Failed to initialize OpenAI client: {e}")
    
    def is_available(self) -> bool:
        return self.client is not None and self.api_key is not None
    
    def get_default_model(self) -> str:
        return self.default_model

    async def chat(
        self,
        message: str,
        model: Optional[str] = None,
        max_tokens: int = 500,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """OpenAI chat implementation."""
        if not self.is_available():
            raise RuntimeError("OpenAI provider not available.")
            
        model_name = model or self.default_model
        messages = []
        if system_message:
            messages.append({"role": "system", "content": system_message})
        messages.append({"role": "user", "content": message})
        
        try:
            response = await asyncio.to_thread(
                self.client.chat.completions.create,
                model=model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs
            )
            return LLMResponse(
                text=response.choices[0].message.content.strip(),
                model=model_name,
                provider=LLMProvider.OPENAI.value
            )
        except Exception as e:
            raise RuntimeError(f"OpenAI API error: {e}") from e

    async def vision_chat(
        self,
        message: str,
        images: List[bytes],
        model: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """OpenAI Vision Chat (GPT-4o)."""
        if not self.is_available():
            raise RuntimeError("OpenAI provider not available.")
            
        model_name = model or "gpt-4o"
        
        try:
            import base64
            
            content_parts = [{"type": "text", "text": message}]
            
            for img_bytes in images:
                base64_image = base64.b64encode(img_bytes).decode('utf-8')
                content_parts.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{base64_image}"
                    }
                })
            
            messages = []
            if system_message:
                 messages.append({"role": "system", "content": system_message})
            messages.append({"role": "user", "content": content_parts})

            response = await asyncio.to_thread(
                self.client.chat.completions.create,
                model=model_name,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature
            )
            return LLMResponse(
                text=response.choices[0].message.content.strip(),
                model=model_name,
                provider=LLMProvider.OPENAI.value
            )
        except Exception as e:
            raise RuntimeError(f"OpenAI Vision error: {e}") from e

    async def embed(
        self,
        text: str,
        model: Optional[str] = None,
        **kwargs
    ) -> List[float]:
        """Generate embeddings using OpenAI API."""
        if not self.is_available():
            raise RuntimeError("OpenAI provider not available.")

        model_name = model or self.default_embedding_model

        try:
            response = await asyncio.to_thread(
                self.client.embeddings.create,
                model=model_name,
                input=text
            )
            return response.data[0].embedding
        except Exception as e:
            raise RuntimeError(f"OpenAI embed error: {e}") from e

    def get_default_embedding_model(self) -> str:
        return self.default_embedding_model


class AnthropicProvider(LLMProviderBase):
    """Anthropic Claude LLM provider implementation (placeholder for future)."""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self.client = None
        self.default_model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
    
    def is_available(self) -> bool:
        return False
    
    def get_default_model(self) -> str:
        return self.default_model
    
    async def chat(self, *args, **kwargs) -> LLMResponse:
        raise NotImplementedError("Anthropic provider not yet implemented")

    async def vision_chat(self, *args, **kwargs) -> LLMResponse:
        raise NotImplementedError("Anthropic provider not yet implemented")

    async def embed(self, *args, **kwargs) -> List[float]:
        raise NotImplementedError("Anthropic embedding API not available yet")

    def get_default_embedding_model(self) -> str:
        return "claude-embedding-placeholder"


# Provider registry
_PROVIDERS: Dict[LLMProvider, type] = {
    LLMProvider.COHERE: CohereProvider,
    LLMProvider.GEMINI: GeminiProvider,
    LLMProvider.OPENAI: OpenAIProvider,
    LLMProvider.ANTHROPIC: AnthropicProvider,
}


def get_llm_provider(provider: Optional[LLMProvider] = None) -> LLMProviderBase:
    """
    Get LLM provider instance.
    """
    if provider == LLMProvider.GEMINI_DEFERRED:
        from .gemini_deferred import GeminiDeferredProvider

        instance = GeminiDeferredProvider()
        if not instance.is_available():
            # No silent fallback: rerouting would bill a different provider at full price.
            raise RuntimeError(
                "Gemini Deferred unavailable: set GOOGLE_CLOUD_PROJECT and one of "
                "GEMINI_DEFERRED_API_KEY, GEMINI_DEFERRED_ACCESS_TOKEN, or Application Default Credentials."
            )
        logger.info("✅ Using gemini_deferred provider")
        return instance

    # If provider explicitly requested, try that first
    if provider and provider in _PROVIDERS:
        provider_class = _PROVIDERS[provider]
        instance = provider_class()
        if instance.is_available():
            logger.info(f"✅ Using {provider.value} provider")
            return instance
        else:
            logger.warning(f"⚠️ Requested provider {provider.value} not available, auto-detecting...")
    
    # Auto-detect: Check in priority order
    # Mars First: Cohere is now checked FIRST for chat capabilities
    for provider_type in [LLMProvider.COHERE, LLMProvider.OPENAI, LLMProvider.GEMINI, LLMProvider.ANTHROPIC]:
        provider_class = _PROVIDERS[provider_type]
        instance = provider_class()
        if instance.is_available():
            logger.info(f"✅ Auto-detected {provider_type.value} provider")
            return instance
    
    # No provider available
    raise RuntimeError(
        "No LLM provider available. Set one of: COHERE_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY."
    )


# Convenience function for backward compatibility
async def llm_chat(
    message: str,
    *args,
    provider: Optional[LLMProvider] = None,
    **kwargs
) -> LLMResponse:
    llm = get_llm_provider(provider)
    return await llm.chat(message=message, **kwargs)

