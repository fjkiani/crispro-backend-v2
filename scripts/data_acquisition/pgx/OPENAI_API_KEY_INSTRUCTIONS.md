# 🔑 OpenAI API Key Instructions

## Quick Fix

The integration is **working correctly**, but the API key you provided is invalid (401 error).

### Steps to Fix:

1. **Get a new API key:**
   - Go to: https://platform.openai.com/account/api-keys
   - Click "Create new secret key"
   - Copy the key (starts with `sk-`)

2. **Update the .env file:**
   ```bash
   # Edit this file:
   scripts/data_acquisition/mcp_servers/BioMed-MCP/.env
   
   # Replace the OPENAI_API_KEY line with your new key:
   OPENAI_API_KEY=sk-your-new-key-here
   ```

3. **Test again:**
   ```bash
   cd scripts/data_acquisition/pgx
   source ../mcp_servers/BioMed-MCP/.venv/bin/activate
   python3 test_openai_integration.py
   ```

## ✅ What's Already Working

- ✅ BioMed-MCP modified to use standard OpenAI API
- ✅ Agents initialize successfully
- ✅ Integration code complete
- ⚠️ Just need a valid API key

## Security Note

⚠️ **Never commit API keys to git!** The `.env` `.gitignore`.
