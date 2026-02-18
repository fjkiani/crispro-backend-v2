# BioMed-MCP Full Integration Guide

**Date**: January 2025  
**Status**: ✅ **FULL INTEGRATION COMPLETE**  
**Purpose**: Complete setup and usage guide for BioMed-MCP with OpenAI API support

---

## 🎯 **WHAT WE BUILT**

### **1. Flexible LLM Configuration**
- ✅ Supports **standard OpenAI API** (what you're getting)
- ✅ Supports **Azure OpenAI** (alternative)
- ✅ Automatic detection and fallback
- ✅ No code changes needed to switch between providers

### **2. PGx-Specific Integration Layer**
- ✅ `biomed_mcp_integration.py` - Unified interface for PGx validation
- ✅ `run_pgx_validation_queries.py` - Automated query execution
- ✅ Pre-configured queries for prevention rates, cost-effectiveness, trials

### **3. Setup Automation**
- ✅ `setup_biomed_mcp.sh` - One-command setup script
- ✅ Environment file template (`.env.biomed_mcp`)
- ✅ Dependency installation

---

## 🚀 **QUICK START**

### **Step 1: Run Setup Script**

```bash
cd scripts/data_acquisition/pgx
./setup_biomed_mcp.sh
```

This will:
- ✅ Verify BioMed-MCP is cloned
- ✅ Install dependencies
- ✅ Create `.env.biomed_mcp` template
- ✅ Create output directory

### **Step 2: Configure API Keys**

Edit `.env.biomed_mcp`:

```bash
# Standard OpenAI API (recommended)
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o
OPENAI_TEMPERATURE=0.7

# PubMed Configuration (required)
PUBMED_EMAIL=your-email@example.com
```

### **Step 3: Load Environment and Test**

```bash
# Load environment
source .env.biomed_mcp

# Test with a simple query
python3 biomed_mcp_integration.py \
  --query "pharmacogenomics DPYD toxicity prevention" \
  --output test_results.json
```

### **Step 4: Run Full Validation Queries**

```bash
# Run all PGx validation queries
python3 run_pgx_validation_queries.py \
  --output-dir biomed_mcp_output

# Or test with limited queries
python3 run_pgx_validation_queries.py \
  --max-queries 3 \
  --output-dir biomed_mcp_output
```

---

## 📋 **USAGE EXAMPLES**

### **Example 1: Search PubMed for Prevention Rates**

```python
from biomed_mcp_integration import PGxDataAcquisition
import asyncio

async def main():
    acquisition = PGxDataAcquisition()
    
    result = await acquisition.search_pgx_literature(
        query="pharmacogenomics DPYD toxicity prevention sensitivity specificity",
        max_papers=20,
        include_fulltext=True
    )
    
    print(result["result"])

asyncio.run(main())
```

### **Example 2: Search ClinicalTrials.gov**

```python
result = await acquisition.search_pgx_trials(
    condition="cancer",
    intervention="pharmacogenomic testing",
    max_studies=20,
    analyze_patterns=True
)
```

### **Example 3: Analyze Specific Paper**

```python
result = await acquisition.get_paper_insights(pmid="12345678")
```

### **Example 4: Analyze Specific Trial**

```python
result = await acquisition.analyze_trial_details(nct_id="NCT01234567")
```

---

## 🔧 **CONFIGURATION OPTIONS**

### **Environment Variables**

#### **Standard OpenAI API (Recommended)**
```bash
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o          # or gpt-4-turbo, gpt-3.5-turbo
OPENAI_TEMPERATURE=0.7        # 0.0-1.0
```

#### **Azure OpenAI (Alternative)**
```bash
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-azure-key
OPENAI_API_VERSION=2025-01-01-preview
AZURE_OPENAI_MODEL=o3
AZURE_OPENAI_DEPLOYMENT=gsds-o3
```

#### **PubMed Configuration (Required)**
```bash
PUBMED_EMAIL=your-email@example.com
PUBMED_API_KEY=optional-pubmed-api-key
```

#### **Optional Configuration**
```bash
BIOMED_MAX_RESULTS=20
```

---

## 📊 **PRE-CONFIGURED QUERIES**

The `run_pgx_validation_queries.py` script includes 8 pre-configured queries:

### **Literature Queries (5)**
1. **DPYD toxicity prevention** - Sensitivity/specificity metrics
2. **TPMT toxicity prevention** - Thiopurine toxicity prevention
3. **CYP2D6 prevention** - Drug metabolism adverse events
4. **Cost-effectiveness** - Healthcare savings studies
5. **Real-world evidence** - Clinical implementation studies

### **Clinical Trial Queries (3)**
1. **Cancer PGx trials** - Pharmacogenomic testing in cancer
2. **Cardiovascular PGx trials** - PGx in cardiovascular disease
3. **Psychiatry PGx trials** - PGx in psychiatric disorders

---

## 📁 **OUTPUT STRUCTURE**

### **Results File Format**

```json
[
  {
    "query": "pharmacogenomics DPYD toxicity prevention",
    "timestamp": "2025-01-14T10:30:00",
    "result": "Comprehensive literature analysis...",
    "status": "success",
    "query_config": {
      "type": "literature",
      "query": "...",
      "description": "DPYD toxicity prevention rates"
    }
  }
]
```

### **Output Directory**

```
biomed_mcp_output/
├── pgx_validation_results_20250114_103000.json
├── pgx_validation_results_20250114_110000.json
└── ...
```

---

## 🔍 **ADVANTAGES OVER CURRENT SCRIPTS**

### **What BioMed-MCP Adds**

| Feature | Current Scripts | BioMed-MCP |
|---------|----------------|------------|
| **Full-text retrieval** | ❌ Abstracts only | ✅ Full-text when available |
| **Semantic intelligence** | ❌ Basic keyword search | ✅ LangGraph ReAct agents |
| **Pattern analysis** | ❌ Manual analysis | ✅ Automated trend detection |
| **Literature synthesis** | ❌ Individual papers | ✅ Multi-paper synthesis |
| **Query optimization** | ❌ Manual query construction | ✅ Intelligent query routing |
| **Structured summaries** | ❌ Raw JSON | ✅ Comprehensive analysis |

### **Key Benefits for PGx Validation**

1. **Full-text access** - Prevention rates often in full-text only
2. **Intelligent search** - Better query optimization for complex topics
3. **Synthesis** - Combines findings across multiple papers
4. **Pattern detection** - Identifies trends in trial data
5. **Structured output** - Ready-to-use summaries

---

## ⚠️ **REQUIREMENTS & LIMITATIONS**

### **Requirements**
- ✅ Python 3.10+
- ✅ OpenAI API key (or Azure OpenAI)
- ✅ PubMed email (for NCBI API)
- ✅ BioMed-MCP cloned (done ✅)
- ✅ Dependencies installed (via setup script)

### **Limitations**
- ⚠️ **API Costs** - Each query uses OpenAI API (costs apply)
- ⚠️ **Rate Limits** - PubMed and OpenAI have rate limits
- ⚠️ **Full-text Availability** - Not all papers have open full-text
- ⚠️ **Processing Time** - LangGraph agents take 30-60 seconds per query

### **Cost Estimates**
- **OpenAI GPT-4o**: ~$0.01-0.05 per query (depends on response length)
- **8 queries**: ~$0.08-0.40 total
- **Full validation run**: ~$0.50-2.00 (depending on query complexity)

---

## 🧪 **TESTING**

### **Quick Test (1 query)**

```bash
python3 biomed_mcp_integration.py \
  --query "pharmacogenomics DPYD" \
  --output test_single.json
```

### **Limited Test (3 queries)**

```bash
python3 run_pgx_validation_queries.py \
  --max-queries 3 \
  --output-dir test_output
```

### **Full Run (8 queries)**

```bash
python3 run_pgx_validation_queries.py \
  --output-dir biomed_mcp_output
```

---

## 🔄 **INTEGRATION WITH EXISTING SCRIPTS**

### **Hybrid Approach**

You can use BioMed-MCP alongside existing scripts:

1. **Quick searches** → Use existing scripts (faster, no API costs)
2. **Deep analysis** → Use BioMed-MCP (full-text, synthesis, patterns)
3. **Validation** → Compare results from both approaches

### **Migration Path**

1. **Phase 1**: Run both in parallel, compare results
2. **Phase 2**: Use BioMed-MCP for complex queries, existing scripts for simple ones
3. **Phase 3**: Migrate fully to BioMed-MCP if results are superior

---

## 📚 **NEXT STEPS**

1. **Get OpenAI API key** - Sign up at https://platform.openai.com
2. **Configure environment** - Edit `.env.biomed_mcp` with your keys
3. **Run test query** - Verify setup works
4. **Run full validation** - Execute all 8 queries
5. **Compare results** - Evaluate vs. existing scripts
6. **Integrate findings** - Update `CLAIMS_VALIDATION_ANALYSIS.md`

---

## 🆘 **TROUBLESHOOTING**

### **Error: "OPENAI_API_KEY environment variable is required"**
- **Solution**: Make sure `.env.biomed_mcp` exists and has `OPENAI_API_KEY` set
- **Fix**: Run `source .env.biomed_mcp` or export the variable

### **Error: "Error importing BioMed-MCP agents"**
- **Solution**: Run `./setup_biomed_mcp.sh` to install dependencies
- **Fix**: `cd mcp_servers/BioMed-MCP && pip install -r requirements.txt`

### **Error: "langchain-openai is required"**
- **Solution**: Install with `pip install langchain-openai`
- **Fix**: Run `pip install langchain-openai`

### **Rate Limit Errors**
- **Solution**: Add delays between queries (already included)
- **Fix**: Increase delay in `run_pgx_validation_queries.py` (currently 2 seconds)

---

## ✅ **STATUS**

- ✅ BioMed-MCP cloned
- ✅ Integration layer created (`biomed_mcp_integration.py`)
- ✅ Automated query runner created (`run_pgx_validation_queries.py`)
- ✅ Setup script created (`setup_biomed_mcp.sh`)
- ✅ OpenAI API support added
- ✅ Environment template created
- ⏳ **Waiting for OpenAI API key** to test

---

**Ready to proceed once you have the OpenAI API key!** 🚀















