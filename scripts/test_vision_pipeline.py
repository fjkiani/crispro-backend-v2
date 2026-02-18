
import asyncio
import os
import sys
import json
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env.local'))

# Add parent directory to path

from api.services.clinical_parser import ClinicalParserService
from api.services.llm_provider.llm_abstract import get_llm_provider

async def test_vision_pipeline():
    print("🚀 Starting Vision Pipeline Verification (Phase 8)...")
    
    # Debug Keys
    import os
    print(f"   COHERE_API_KEY Present: {bool(os.getenv('COHERE_API_KEY'))}")
    print(f"   OPENAI_API_KEY Present: {bool(os.getenv('OPENAI_API_KEY'))}")

    
    # 1. Verify Provider Config
    try:
        provider = get_llm_provider()
        print(f"✅ LLM Provider Detected: {provider.__class__.__name__}")
        if hasattr(provider, 'vision_model'):
             print(f"   Vision Model: {provider.vision_model}")
        else:
             print(f"   Vision Model: Default (Likely GPT-4o or Gemini)")
    except Exception as e:
        print(f"❌ Failed to detect LLM Provider: {e}")
        return

    # 2. Files to Test
    base_path = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/.cursor/ayesha/tests"
    target_file = "VUS.pdf" # This failed text extraction before (it's a scan)
    
    file_path = os.path.join(base_path, target_file)
    if not os.path.exists(file_path):
        print(f"❌ Test file not found: {file_path}")
        return
        
    print(f"\n📄 Processing: {target_file}")
    print("   Strategy: PDF -> Images -> Vision API")

    # 3. Read File Bytes
    with open(file_path, 'rb') as f:
        content = f.read()
    
    # 4. Initialize Parser
    parser = ClinicalParserService()
    
    # 5. Execute Parsing
    try:
        # We explicitly pass filename to trigger PDF logic
        result = await parser.parse_report(content, filename=target_file)
        
        print("\n✅ Parsing Successful!")
        print("   Structured Data:")
        print(json.dumps(result['profile_update'], indent=2))
        print(f"\n   Reasoning: {result.get('reasoning', 'N/A')}")
        
    except Exception as e:
        print(f"\n❌ Pipeline Failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test_vision_pipeline())
