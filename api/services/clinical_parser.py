import logging
import json
import io
from typing import Dict, Any, Optional, Union, List

# Try to import pypdfium2 for PDF -> Image conversion
try:
    import pypdfium2 as pdfium
    HAS_PYPDFIUM2 = True
except ImportError:
    HAS_PYPDFIUM2 = False

# Try to import PyPDF2 for text extraction fallback
try:
    import PyPDF2
    HAS_PYPDF2 = True
except ImportError:
    HAS_PYPDF2 = False

from .llm_provider.llm_abstract import get_llm_provider, LLMProvider, OpenAIProvider

logger = logging.getLogger(__name__)

class ClinicalParserService:
    """
    Parses unstructured clinical text/PDFs into structured PatientProfileUpdate objects.
    Enforces strict extraction rules: only what is explicitly present.
    Supports Multimodal (Vision) via LLMProvider.
    """
    
    def __init__(self):
        # We get the provider dynamically to support env var changes
        pass
    
    def _get_provider(self):
        return get_llm_provider()
        
    async def parse_text(self, text: str) -> Dict[str, Any]:
        """Backward compatibility wrapper for text input."""
        return await self.parse_report(text, filename="text_input.txt")

    async def parse_report(
        self, 
        content: Union[str, bytes], 
        filename: str
    ) -> Dict[str, Any]:
        """
        Parse clinical report (text/pdf/image) into a PatientProfileUpdate dict.
        
        Strategy:
        1. If PDF/Image -> Try Vision (Mars First, then fallback to OpenAI, then Text).
        2. If Vision fails or pure text -> Text Extraction + Chat.
        """
        provider = self._get_provider()
        
        input_type = "text"
        if filename:
            ext = filename.lower().split('.')[-1]
            if ext in ['pdf']:
                input_type = "pdf"
            elif ext in ['jpg', 'jpeg', 'png', 'webp']:
                input_type = "image"
        
        # --- Logic Flow ---
        
        # Case 1: Image File
        if input_type == "image" and isinstance(content, bytes):
            return await self._parse_with_vision(provider, [content], filename)
            
        # Case 2: PDF File -> Try Convert to Images -> Vision
        elif input_type == "pdf" and isinstance(content, bytes) and HAS_PYPDFIUM2:
            try:
                logger.info(f"Converting PDF '{filename}' to images for Vision analysis...")
                images = self._pdf_to_images(content)
                if images:
                    return await self._parse_with_vision(provider, images, filename)
            except Exception as e:
                logger.warning(f"Vision analysis failed for PDF '{filename}': {e}. Falling back to text extraction.")
        
        # Case 3: Fallback / Text Mode
        # Extract text from content if it's bytes (PDF)
        text_content = ""
        if isinstance(content, str):
            text_content = content
        elif isinstance(content, bytes) and input_type == "pdf" and HAS_PYPDF2:
            try:
                pdf_reader = PyPDF2.PdfReader(io.BytesIO(content))
                text_content = ""
                for page in pdf_reader.pages:
                    text_content += page.extract_text() + "\n"
            except Exception as e:
                logger.error(f"Text extraction failed for '{filename}': {e}")
                raise ValueError("Could not extract text from document.")
        else:
            # Unknown binary format or extraction unavailable
            if isinstance(content, bytes):
                raise ValueError("Unsupported file format or missing extraction libraries.")
        
        if not text_content.strip():
            raise ValueError("Document appears empty or unreadable.")
            
        return await self._parse_with_text(provider, text_content)

    def _pdf_to_images(self, pdf_bytes: bytes, max_pages: int = 5) -> List[bytes]:
        """Convert PDF bytes to list of JPEG bytes (max N pages)."""
        pdf = pdfium.PdfDocument(pdf_bytes)
        images = []
        # Limit pages to avoid huge payload
        num_pages = min(len(pdf), max_pages)
        
        for i in range(num_pages):
            page = pdf[i]
            # Render at 2x scale (144dpi) for better OCR
            bitmap = page.render(scale=2)
            pil_image = bitmap.to_pil()
            
            img_byte_arr = io.BytesIO()
            pil_image.save(img_byte_arr, format='JPEG', quality=85)
            images.append(img_byte_arr.getvalue())
            
        return images

    async def _parse_with_vision(self, provider, images: List[bytes], filename: str) -> Dict[str, Any]:
        """Use LLM Vision to parse images."""
        
        system_prompt = self._get_system_prompt()
        user_prompt = "Analyze these clincical report images. Extract the structured patient data strictly according to schema."
        
        # Helper to run vision chat
        async def run_vision(prov, log_prefix):
            logger.info(f"{log_prefix} Sending {len(images)} images from '{filename}' to {prov.__class__.__name__}...")
            response = await prov.vision_chat(
                message=user_prompt,
                images=images,
                system_message=system_prompt,
                temperature=0.0
            )
            return self._process_llm_response(response.text)

        # 1. Try Primary Provider (e.g. Cohere)
        try:
            return await run_vision(provider, "[Primary]")
        except Exception as e:
            logger.warning(f"Primary Vision ({provider.__class__.__name__}) failed: {e}")
            
            # 2. Fallback to OpenAI (GPT-4o) if primary was different
            # We explicitly check against OpenAIProvider class name or type
            if not isinstance(provider, OpenAIProvider):
                try:
                    logger.info("Attempting Vision fallback with OpenAIProvider (GPT-4o)...")
                    openai_prov = OpenAIProvider()
                    if openai_prov.is_available():
                        return await run_vision(openai_prov, "[Fallback]")
                    else:
                        logger.warning("OpenAI fallback unavailable.")
                except Exception as fb_e:
                     logger.error(f"Fallback Vision failed: {fb_e}")
            
            # Re-raise original error if fallback didn't return
            raise e

    async def _parse_with_text(self, provider, text: str) -> Dict[str, Any]:
        """Use LLM Chat to parse text."""
        logger.info(f"Sending text ({len(text)} chars) to {provider.__class__.__name__}...")
        
        system_prompt = self._get_system_prompt()
        user_prompt = f"Analyze the following clinical text and extract the profile data:\n\n---\n{text}\n---\n\nReturn ONLY the JSON object."
        
        try:
            response = await provider.chat(
                message=user_prompt,
                system_message=system_prompt,
                temperature=0.0,
                response_format={ "type": "json_object" } # Best effort
            )
            return self._process_llm_response(response.text)
        except Exception as e:
            logger.error(f"Text parsing error: {e}")
            raise

    def _process_llm_response(self, response_text: str) -> Dict[str, Any]:
        """Common JSON extraction and validation logic."""
        try:
            # Clean up potential markdown code blocks
            clean_text = response_text.replace("```json", "").replace("```", "").strip()
            
            data = json.loads(clean_text)
            
            reasoning = data.pop("reasoning", "No reasoning provided.")
            
            return {
                "profile_update": data,
                "reasoning": reasoning
            }
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM JSON response: {e}. Response: {response_text}")
            raise ValueError("Failed to extract structured data from the report.")

    def _get_system_prompt(self) -> str:
        return """You are a precise clinical data extractor. 
Your job is to read clinical notes/reports (text or images) and extract specific structured data for the Patient Profile.

RULES:
1. ONLY extract values that are EXPLICITLY stated. Do not infer.
2. If a field is not mentioned, omit it or return null.
3. For 'biomarkers', nest them correctly.
4. For 'platinum_response', look for "Platinum Sensitive", "Platinum Resistant", "Refractory".
5. For 'stage', use Roman numerals (e.g., "IVB", "III").
6. Output MUST be valid JSON matching the schema below.

SCHEMA target:
{
  "disease": "str (e.g., ovarian_cancer_hgs)",
  "stage": "str",
  "treatment_line": "int",
  "germline_status": "str (POSITIVE/NEGATIVE)",
  "biomarkers": {
    "mmr_status": "str (DEFICIENT/PRESERVED)",
    "msi_status": "str (MSI-H/MSS)",
    "folr1_status": "str (POSITIVE/NEGATIVE)",
    "pd_l1_status": "str (POSITIVE/NEGATIVE)",
    "pd_l1_cps": "float"
  },
  "tmb": "float",
  "hrd_score": "float",
  "platinum_response": "str",
  "reasoning": "Brief explanation of what was found and where"
}
"""

_parser_service = None

def get_clinical_parser() -> ClinicalParserService:
    global _parser_service
    if not _parser_service:
        _parser_service = ClinicalParserService()
    return _parser_service
