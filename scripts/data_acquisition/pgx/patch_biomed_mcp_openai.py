"""
Patch BioMed-MCP to use standard OpenAI API instead of Azure OpenAI

This module patches the BioMed-MCP config to support standard OpenAI API keys.
Run this before importing BioMed-MCP agents.
"""
import sys
from pathlib import Path

# Add BioMed-MCP to path
biomed_mcp_path = Path(__file__).parent.parent / "mcp_servers" / "BioMed-MCP"
sys.path.insert(0, str(biomed_mcp_path))

# Import the config module
import biomed_agents.config as config_module

# Import our modified function
from biomed_agents.config_openai import get_openai_llm

# Monkey patch: Replace get_azure_openai_llm with our version
config_module.get_azure_openai_llm = get_openai_llm

print("✅ Patched BioMed-MCP config to use standard OpenAI API")











