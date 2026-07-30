#!/bin/bash
# Setup script for BioMed-MCP integration

set -e

echo "🔧 Setting up BioMed-MCP for PGx validation..."

# Get script directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
MCP_DIR="$SCRIPT_DIR/../mcp_servers/BioMed-MCP"

# Check if BioMed-MCP is cloned
if [ ! -d "$MCP_DIR" ]; then
    echo "❌ BioMed-MCP not found at $MCP_DIR"
    echo "Please clone it first:"
    echo "  cd $SCRIPT_DIR/.."
    echo "  git clone https://github.com/celestialdust/BioMed-MCP.git mcp_servers/BioMed-MCP"
    exit 1
fi

echo "✅ BioMed-MCP found at $MCP_DIR"

# Check for uv (preferred) or Python
USE_UV=false
if command -v uv &> /dev/null; then
    USE_UV=true
    echo "✅ uv found (preferred package manager)"
elif command -v python3 &> /dev/null; then
    PYTHON_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
    echo "✅ Python $PYTHON_VERSION found (uv not found, will use pip)"
else
    echo "❌ Neither uv nor Python 3 found"
    exit 1
fi

# Install BioMed-MCP dependencies
echo "📦 Installing BioMed-MCP dependencies..."
cd "$MCP_DIR"

# Create virtual environment
if [ "$USE_UV" = true ]; then
    echo "📦 Creating virtual environment with uv..."
    uv venv
    source .venv/bin/activate
    echo "📦 Installing dependencies with uv pip..."
    uv pip install -r requirements.txt
    echo "✅ BioMed-MCP dependencies installed with uv"
else
    echo "📦 Creating virtual environment with venv..."
    python3 -m venv .venv
    source .venv/bin/activate
    echo "📦 Upgrading pip..."
    pip install --upgrade pip
    echo "📦 Installing dependencies with pip..."
    pip install -r requirements.txt
    echo "✅ BioMed-MCP dependencies installed with pip"
fi

# Create .env file in BioMed-MCP directory if it doesn't exist
ENV_FILE="$MCP_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
    echo "📝 Creating environment file template in BioMed-MCP directory..."
    cat > "$ENV_FILE" << 'EOF'
# BioMed-MCP Configuration
# Required for Azure OpenAI (BioMed-MCP uses Azure OpenAI by default)
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-azure-openai-key
OPENAI_API_VERSION=2025-01-01-preview
AZURE_OPENAI_MODEL_PROVIDER=azure_openai
AZURE_OPENAI_MODEL=o3
AZURE_OPENAI_DEPLOYMENT=gsds-o3

# PubMed Configuration (required)
PUBMED_EMAIL=your-email@example.com
PUBMED_API_KEY=optional-pubmed-api-key

# Optional Configuration
BIOMED_MAX_RESULTS=20
BIOMED_CACHE_TTL=3600
EOF
    echo "✅ Environment file created at $ENV_FILE"
    echo "⚠️  Please edit $ENV_FILE and add your Azure OpenAI API keys"
else
    echo "✅ Environment file already exists at $ENV_FILE"
fi

# Create output directory
OUTPUT_DIR="$SCRIPT_DIR/biomed_mcp_output"
mkdir -p "$OUTPUT_DIR"
echo "✅ Output directory created at $OUTPUT_DIR"

echo ""
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "1. Edit $ENV_FILE and add your API keys"
echo "2. Source the environment file: source $ENV_FILE"
echo "3. Run a test query:"
echo "   python3 $SCRIPT_DIR/biomed_mcp_integration.py --query 'pharmacogenomics DPYD toxicity prevention'"
echo ""

