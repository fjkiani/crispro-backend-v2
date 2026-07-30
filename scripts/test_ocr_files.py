
import asyncio
import os
import sys
import json
import PyPDF2
from dotenv import load_dotenv

# Load environment variables from current and parent directories
load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env.local'))

# Add parent directory to path to import api
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.services.clinical_parser import ClinicalParserService

async def extract_text_from_pdf(file_path):
    try:
        with open(file_path, 'rb') as file:
            reader = PyPDF2.PdfReader(file)
            text = ""
            for page in reader.pages:
                text += page.extract_text() + "\n"
            return text
    except Exception as e:
        print(f"Error reading PDF {file_path}: {e}")
        return None

async def process_files():
    # Define file paths
    base_path = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/.cursor/ayesha/tests"
    files = [
        "VUS.pdf",
        "PET-Scan.pdf",
        "Scan - CYTOLOGY, NON-GYN (INCLUDING URINE)-Nov-17-2025-PDF" 
    ]

    # Check for API Key
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ Warning: OPENAI_API_KEY not found in environment or .env files.")
        print("   LLM parsing will be skipped. Only text extraction will be tested.\n")
        parser = None
    else:
        try:
            parser = ClinicalParserService()
            print("✅ ClinicalParserService initialized with API Key.")
        except Exception as e:
            print(f"❌ Failed to init Parser: {e}")
            parser = None
    
    for filename in files:
        file_path = os.path.join(base_path, filename)
        if not os.path.exists(file_path):
            print(f"\n❌ File not found: {filename}")
            if "Scan" in filename and not filename.endswith(".pdf"):
                 # Try adding .pdf or checking dir again if needed
                 pass
            continue
            
        print(f"\n📄 Processing: {filename}")
        
        # 1. Extract Text
        content = ""
        try:
            content = await extract_text_from_pdf(file_path)
        except Exception as e:
            print(f"   ❌ Extraction Error: {e}")

        if not content or not content.strip():
            print("   ⚠️  Warning: No text extracted. This likely requires OCR (Vision/Tesseract).")
        else:
            print(f"   ✅ Text Extracted: {len(content)} chars")
            print(f"   📝 Preview: {content[:200].replace(chr(10), ' ')}...")  # Preview first 200 chars

        # 2. Parse with LLM (if available)
        if parser and content and content.strip():
            print("   🧠 Analyzing with ClinicalParserService...")
            try:
                result = await parser.parse_text(content)
                
                # 3. Output Validated JSON
                print("\n   ✅ Extraction Result:")
                print(json.dumps(result['profile_update'], indent=2))
                print(f"\n   📝 Reasoning: {result.get('reasoning', 'N/A')}")
                
            except Exception as e:
                print(f"   ❌ Parsing Failed: {e}")
        elif parser is None:
             print("   ⏭️  Skipping LLM analysis (No API Key)")

if __name__ == "__main__":
    asyncio.run(process_files())
