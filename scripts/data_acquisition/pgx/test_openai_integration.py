#!/usr/bin/env python3
"""
Test BioMed-MCP with standard OpenAI API

This script tests if BioMed-MCP works with a standard OpenAI API key.
"""
import os
import sys
import asyncio
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
biomed_mcp_path = Path(__file__).parent.parent / "mcp_servers" / "BioMed-MCP"
env_file = biomed_mcp_path / ".env"
if env_file.exists():
    load_dotenv(env_file)
    print(f"✅ Loaded .env from: {env_file}")
else:
    print(f"❌ .env file not found at: {env_file}")
    sys.exit(1)

# Check for OpenAI API key
if not os.getenv("OPENAI_API_KEY"):
    print("❌ OPENAI_API_KEY not found in environment")
    sys.exit(1)

print(f"✅ OpenAI API key found: {os.getenv('OPENAI_API_KEY')[:20]}...")

# Apply patch BEFORE importing agents
print("\n--- Applying OpenAI API patch ---")
sys.path.insert(0, str(Path(__file__).parent))
import patch_biomed_mcp_openai

# Now import agents (they will use the patched config)
print("\n--- Importing BioMed-MCP agents ---")
sys.path.insert(0, str(biomed_mcp_path))
try:
    from biomed_agents import PubMedAgent, ClinicalTrialsAgent
    print("✅ Successfully imported BioMed-MCP agents")
except Exception as e:
    print(f"❌ Error importing agents: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test agent initialization
print("\n--- Testing agent initialization ---")
try:
    pubmed_agent = PubMedAgent()
    print("✅ PubMedAgent initialized successfully")
    
    clinical_agent = ClinicalTrialsAgent()
    print("✅ ClinicalTrialsAgent initialized successfully")
except Exception as e:
    print(f"❌ Error initializing agents: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test a simple query
print("\n--- Testing PubMed search (simple query) ---")
async def test_pubmed_search():
    try:
        result = await pubmed_agent.search_literature(
            query="pharmacogenomics DPYD",
            max_papers=3,
            include_fulltext=False,
            thread_id="test_openai"
        )
        print("✅ PubMed search successful!")
        print(f"   Result type: {type(result)}")
        if isinstance(result, dict):
            print(f"   Keys: {list(result.keys())}")
        return True
    except Exception as e:
        print(f"❌ PubMed search failed: {e}")
        import traceback
        traceback.print_exc()
        return False

# Run the test
if __name__ == "__main__":
    print("\n" + "="*60)
    print("TESTING BIOMED-MCP WITH STANDARD OPENAI API")
    print("="*60 + "\n")
    
    success = asyncio.run(test_pubmed_search())
    
    print("\n" + "="*60)
    if success:
        print("✅ ALL TESTS PASSED - BioMed-MCP works with OpenAI API!")
    else:
        print("❌ TESTS FAILED - Check errors above")
    print("="*60)











