#!/usr/bin/env python3
"""
Quick test script to verify BioMed-MCP setup and configuration.

This script checks:
1. Environment variables are loaded
2. BioMed-MCP agents can be imported
3. Agents can be initialized (without making API calls)
"""

import os
import sys
from pathlib import Path

# Load environment variables first
from dotenv import load_dotenv

def main() -> int:
    """
    NOTE:
    This is a utility script (not a pytest test). It intentionally performs
    environment checks and can exit non-zero when credentials are missing.

    It must not execute at import time (pytest collection imports `test_*.py`).
    """
    # Load .env from BioMed-MCP directory
    biomed_mcp_path = Path(__file__).parent.parent / "mcp_servers" / "BioMed-MCP"
    env_file = biomed_mcp_path / ".env"
    if env_file.exists():
        load_dotenv(env_file)
        print(f"✅ Loaded .env from: {env_file}")
    else:
        print(f"⚠️  .env file not found at: {env_file}")
        print("   Please create it with your Azure OpenAI credentials.")

    # Add BioMed-MCP to path
    sys.path.insert(0, str(biomed_mcp_path))

    print("\n--- Testing BioMed-MCP Setup ---\n")

    # Test 1: Check environment variables
    print("1. Checking environment variables...")
    required_vars = [
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_API_KEY",
        "PUBMED_EMAIL"
    ]
    optional_vars = [
        "OPENAI_API_VERSION",
        "AZURE_OPENAI_MODEL",
        "AZURE_OPENAI_DEPLOYMENT",
        "PUBMED_API_KEY"
    ]

    all_required_present = True
    for var in required_vars:
        value = os.getenv(var)
        if value:
            # Mask the API key for security
            if "API_KEY" in var:
                masked = value[:8] + "..." + value[-4:] if len(value) > 12 else "***"
                print(f"   ✅ {var}: {masked}")
            else:
                print(f"   ✅ {var}: {value}")
        else:
            print(f"   ❌ {var}: NOT SET")
            all_required_present = False

    for var in optional_vars:
        value = os.getenv(var)
        if value:
            if "API_KEY" in var:
                masked = value[:8] + "..." + value[-4:] if len(value) > 12 else "***"
                print(f"   ⚠️  {var}: {masked} (optional)")
            else:
                print(f"   ⚠️  {var}: {value} (optional)")
        else:
            print(f"   ⚪ {var}: not set (optional)")

    if not all_required_present:
        print("\n❌ Missing required environment variables!")
        print("   Please edit the .env file and add your Azure OpenAI credentials.")
        return 1

    # Test 2: Check BioMed-MCP imports
    print("\n2. Testing BioMed-MCP imports...")
    try:
        from biomed_agents.pubmed_agent import PubMedAgent
        from biomed_agents.clinical_agent import ClinicalTrialsAgent
        print("   ✅ Successfully imported PubMedAgent")
        print("   ✅ Successfully imported ClinicalTrialsAgent")
    except ImportError as e:
        print(f"   ❌ Import error: {e}")
        print("   Please ensure BioMed-MCP is correctly installed:")
        print(f"   cd {biomed_mcp_path}")
        print("   source .venv/bin/activate")
        print("   uv pip install -r requirements.txt")
        return 1

    # Test 3: Check agent initialization (without making API calls)
    print("\n3. Testing agent initialization...")
    try:
        print("   Attempting to initialize PubMedAgent...")
        _ = PubMedAgent()
        print("   ✅ PubMedAgent initialized successfully")

        print("   Attempting to initialize ClinicalTrialsAgent...")
        _ = ClinicalTrialsAgent()
        print("   ✅ ClinicalTrialsAgent initialized successfully")
    except Exception as e:
        print(f"   ❌ Initialization error: {e}")
        print("   This might indicate:")
        print("   - Invalid Azure OpenAI credentials")
        print("   - Missing dependencies")
        print("   - Network connectivity issues")
        return 1

    print("\n--- Setup Verification Complete ---\n")
    print("✅ All checks passed! BioMed-MCP is ready to use.")
    print("\nNext steps:")
    print("1. Run a test query:")
    print("   python3 biomed_mcp_integration.py --query 'pharmacogenomics DPYD'")
    print("\n2. Or run predefined PGx validation queries:")
    print("   python3 run_pgx_validation_queries.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())















