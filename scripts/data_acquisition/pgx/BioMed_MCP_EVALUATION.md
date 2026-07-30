# BioMed-MCP Evaluation & Integration Plan

**Date**: January 2025  
**Purpose**: Evaluate BioMed-MCP for PGx validation data acquisition  
**Status**: 🔄 **EVALUATION IN PROGRESS**

---

## 📊 **COMPARISON: BioMed-MCP vs Our Current Scripts**

### **Current Scripts (What We Have)**

| Script | Purpose | Capabilities | Limitations |
|--------|---------|--------------|-------------|
| `search_clinicaltrials_pgx.py` | ClinicalTrials.gov search | Basic API queries, JSON output | No semantic intelligence, manual query construction |
| `search_pubmed_pgx.py` | PubMed search | Basic E-utils API, XML parsing | No full-text retrieval, no intelligent synthesis |
| `extract_prevention_rates_from_pubmed.py` | Extract prevention rates | Regex-based extraction from abstracts | Limited to abstracts, no full-text analysis |
| `extract_cost_data_from_trials.py` | Extract cost outcomes | Keyword matching in trial summaries | No pattern analysis, no cross-referencing |

**Total Lines**: ~800 lines  
**Dependencies**: `requests`, `xml.etree.ElementTree`, `pytrials`  
**Intelligence**: None (rule-based only)

---

### **BioMed-MCP (What It Offers)**

| Feature | Capability | Our Need | Fit Score |
|---------|------------|----------|-----------|
| **PubMed Search** | LangChain tool wrapper, async support | ✅ High | 9/10 |
| **Full-Text Retrieval** | PMC full-text access via `FullTextClient` | ✅ High | 10/10 |
| **ClinicalTrials.gov** | `pytrials` wrapper with pattern analysis | ✅ High | 8/10 |
| **Semantic Intelligence** | LangGraph ReAct agents for query routing | ✅ High | 9/10 |
| **Literature Synthesis** | Multi-paper synthesis with structured summaries | ✅ Medium | 7/10 |
| **Pattern Analysis** | Statistical insights on trial trends | ✅ Medium | 7/10 |
| **Cross-Referencing** | Link related papers and trials | ✅ Low | 5/10 |
| **Thread Memory** | Persistent conversation context | ✅ Low | 4/10 |

**Total Lines**: ~2,000+ lines (includes LangGraph infrastructure)  
**Dependencies**: `langchain`, `langgraph`, `azure-openai`, `biopython`, `pytrials`  
**Intelligence**: High (LLM-powered agents)

---

## 🎯 **KEY ADVANTAGES OF BioMed-MCP**

### **1. Full-Text Retrieval** ⭐ **CRITICAL FOR PGX VALIDATION**

**Our Current Limitation**:
- `search_pubmed_pgx.py` only extracts abstracts
- Prevention rates, cost data often in full-text only
- Manual full-text access required

**BioMed-MCP Solution**:
```python
# From biomed_agents/tools/pubmed_tools.py
@tool("get_pubmed_fulltext", args_schema=PubMedFullTextInput)
async def get_pubmed_fulltext(pmid: str) -> str:
    """Retrieve full text of a PubMed article if available through PubMed Central."""
    # Automatically checks PMC availability and retrieves full text
    # Returns up to 10,000 characters (truncated if longer)
```

**Impact**: Can extract prevention rates, cost data from full-text papers (not just abstracts)

---

### **2. Semantic Intelligence** ⭐ **QUERY OPTIMIZATION**

**Our Current Limitation**:
- Manual query construction (e.g., `"pharmacogenomics AND (toxicity OR adverse)"`)
- No query optimization or refinement
- May miss relevant papers due to poor query terms

**BioMed-MCP Solution**:
- LangGraph ReAct agents automatically refine queries
- Multi-step research with iteration limits (max 4 tool calls)
- Intelligent stopping criteria with `ResearchComplete` tool

**Impact**: Better query coverage, fewer missed papers

---

### **3. Pattern Analysis** ⭐ **TRIAL TREND INSIGHTS**

**Our Current Limitation**:
- `extract_cost_data_from_trials.py` only does keyword matching
- No statistical analysis of trial trends
- No phase/status distribution insights

**BioMed-MCP Solution**:
```python
# From biomed_agents/tools/clinical_tools.py
@tool("analyze_clinical_trials_patterns")
def analyze_clinical_trials_patterns(search_expr: str, max_studies: int = 20) -> str:
    """Analyze patterns and trends in clinical trials for a given condition or intervention.
    
    Provides statistical insights including study phases, statuses, and intervention types.
    """
    # Returns phase distribution, status distribution, study type distribution
    # Key insights: most common phase, status, study type
```

**Impact**: Can identify trends in PGx trials (e.g., "Most PGx trials are Phase 2, 60% are recruiting")

---

### **4. Literature Synthesis** ⭐ **MULTI-PAPER INSIGHTS**

**Our Current Limitation**:
- `extract_prevention_rates_from_pubmed.py` extracts individual rates
- No synthesis across multiple papers
- No structured summaries

**BioMed-MCP Solution**:
- Combines findings across multiple papers
- Structured summaries with key insights
- Cross-referencing between related papers

**Impact**: Can generate comprehensive PGx validation reports from multiple sources

---

## ⚠️ **KEY LIMITATIONS & REQUIREMENTS**

### **1. Azure OpenAI Dependency** ⚠️ **CRITICAL BLOCKER**

**Requirement**:
- `AZURE_OPENAI_ENDPOINT`
- `AZURE_OPENAI_API_KEY`
- `OPENAI_API_VERSION=2025-01-01-preview`

**Our Current State**:
- ❌ No Azure OpenAI account configured
- ❌ Would require subscription and API key setup

**Workaround Options**:
1. **Use tools directly** (bypass agents): Extract `pubmed_client.py` and `clinical_tools.py` without LangGraph
2. **Replace with OpenAI API**: Modify agents to use OpenAI API instead of Azure
3. **Use rule-based fallback**: Keep our current scripts as fallback

---

### **2. LangGraph/LangChain Overhead** ⚠️ **COMPLEXITY**

**Requirement**:
- `langchain`, `langchain-core`, `langchain-openai`, `langgraph`
- Additional dependencies: `pydantic>=2.0.0`, `python-dotenv`

**Our Current State**:
- ✅ Can install dependencies
- ⚠️ Adds ~50MB+ of dependencies
- ⚠️ More complex error handling

**Impact**: Heavier footprint, but manageable

---

### **3. PubMed Email Requirement** ✅ **EASY**

**Requirement**:
- `PUBMED_EMAIL=your-email@example.com`
- `PUBMED_API_KEY=optional-api-key` (for higher rate limits)

**Our Current State**:
- ✅ Already using PubMed E-utils API
- ✅ Can reuse existing email/API key

**Impact**: No blocker

---

## 🎯 **INTEGRATION STRATEGY**

### **Option A: Full Integration (Recommended for Long-Term)**

**Approach**: Use BioMed-MCP as primary data acquisition layer

**Steps**:
1. **Set up Azure OpenAI** (or replace with OpenAI API)
2. **Install dependencies**: `uv pip install -r requirements.txt`
3. **Configure environment**: `.env` file with API keys
4. **Create wrapper script**: `pgx_data_acquisition_mcp.py` that uses BioMed-MCP tools
5. **Migrate existing scripts**: Replace `search_pubmed_pgx.py` and `search_clinicaltrials_pgx.py` with MCP calls

**Pros**:
- ✅ Full-text retrieval (critical for PGx validation)
- ✅ Semantic intelligence (better query coverage)
- ✅ Pattern analysis (trial trend insights)
- ✅ Literature synthesis (multi-paper reports)

**Cons**:
- ❌ Requires Azure OpenAI setup
- ❌ More complex dependencies
- ❌ Longer integration time

**Timeline**: 2-3 days (including Azure OpenAI setup)

---

### **Option B: Hybrid Approach (Recommended for Immediate Use)**

**Approach**: Extract core tools without LangGraph agents

**Steps**:
1. **Extract `pubmed_client.py`**: Use directly for full-text retrieval
2. **Extract `clinical_tools.py`**: Use `pytrials` wrapper directly
3. **Keep our current scripts**: Use as fallback
4. **Create lightweight wrapper**: `pgx_data_acquisition_hybrid.py` that uses extracted tools

**Pros**:
- ✅ Full-text retrieval (no Azure OpenAI needed)
- ✅ Minimal dependencies (only `biopython`, `pytrials`)
- ✅ Fast integration (1-2 hours)
- ✅ Backward compatible with existing scripts

**Cons**:
- ❌ No semantic intelligence (manual queries still)
- ❌ No pattern analysis (statistical insights)
- ❌ No literature synthesis (single-paper extraction)

**Timeline**: 1-2 hours

---

### **Option C: Keep Current Scripts + Add Full-Text** (Quick Win)

**Approach**: Only extract full-text retrieval capability

**Steps**:
1. **Extract `fulltext_client.py`**: Add to our existing `search_pubmed_pgx.py`
2. **Enhance extraction scripts**: Use full-text for `extract_prevention_rates_from_pubmed.py`
3. **Keep everything else**: No other changes

**Pros**:
- ✅ Full-text retrieval (critical gap filled)
- ✅ Minimal changes (30 minutes)
- ✅ No new dependencies (uses existing `biopython`)

**Cons**:
- ❌ No other BioMed-MCP benefits
- ❌ Still manual query construction

**Timeline**: 30 minutes

---

## 📋 **RECOMMENDATION**

### **Immediate (Today)**: **Option C - Quick Win**

**Why**:
- Fills critical gap (full-text retrieval) with minimal effort
- No Azure OpenAI setup required
- Can validate PGx claims from full-text papers immediately

**Action Items**:
1. Extract `fulltext_client.py` from BioMed-MCP
2. Add full-text retrieval to `search_pubmed_pgx.py`
3. Enhance `extract_prevention_rates_from_pubmed.py` to use full-text
4. Test with 5-10 PGx papers

**Timeline**: 30 minutes

---

### **Short-Term (This Week)**: **Option B - Hybrid Approach**

**Why**:
- Gets full-text + pattern analysis without Azure OpenAI
- Maintains backward compatibility
- Can upgrade to Option A later if needed

**Action Items**:
1. Extract `pubmed_client.py` and `clinical_tools.py`
2. Create `pgx_data_acquisition_hybrid.py` wrapper
3. Test with PGx validation queries
4. Compare results with current scripts

**Timeline**: 1-2 hours

---

### **Long-Term (Next Sprint)**: **Option A - Full Integration**

**Why**:
- Semantic intelligence will improve query coverage
- Literature synthesis will generate comprehensive reports
- Pattern analysis will identify trial trends

**Action Items**:
1. Set up Azure OpenAI account (or replace with OpenAI API)
2. Install full BioMed-MCP dependencies
3. Create `pgx_data_acquisition_mcp.py` using LangGraph agents
4. Migrate existing scripts to MCP layer
5. Test end-to-end PGx validation workflow

**Timeline**: 2-3 days

---

## 🧪 **TESTING PLAN**

### **Phase 1: Quick Win (Option C)**

**Test Query**: "pharmacogenomics AND (toxicity OR adverse) AND (prevention OR reduction)"

**Expected Results**:
- ✅ Full-text retrieved for 5-10 papers
- ✅ Prevention rates extracted from full-text (not just abstracts)
- ✅ Comparison with abstract-only extraction (should find more rates)

**Success Criteria**:
- Full-text retrieval works for ≥80% of PMC-available papers
- Prevention rate extraction finds ≥20% more rates than abstract-only

---

### **Phase 2: Hybrid (Option B)**

**Test Query**: "pharmacogenomics AND cost AND (savings OR reduction)"

**Expected Results**:
- ✅ Full-text + pattern analysis
- ✅ Trial trend insights (phase distribution, status distribution)
- ✅ Comparison with current scripts (should find more relevant trials)

**Success Criteria**:
- Pattern analysis provides actionable insights (e.g., "60% of PGx cost trials are Phase 2")
- Trial discovery finds ≥10% more relevant trials than current scripts

---

### **Phase 3: Full Integration (Option A)**

**Test Query**: "Validate PGx claims: toxicity prevention rates, cost savings, regulatory acceleration"

**Expected Results**:
- ✅ Semantic query refinement (agent optimizes query automatically)
- ✅ Multi-paper synthesis (comprehensive report from 10+ papers)
- ✅ Cross-referencing (links related papers and trials)

**Success Criteria**:
- Semantic intelligence finds ≥15% more relevant papers than manual queries
- Literature synthesis generates structured report with key insights
- Cross-referencing identifies related papers we missed

---

## 📊 **NEXT STEPS**

1. **✅ COMPLETE**: Clone and review BioMed-MCP repository
2. **🔄 IN PROGRESS**: Evaluate integration options
3. **⏳ PENDING**: Extract `fulltext_client.py` for Option C (Quick Win)
4. **⏳ PENDING**: Test full-text retrieval with PGx papers
5. **⏳ PENDING**: Decide on Option B (Hybrid) vs Option A (Full Integration)

---

## 🔗 **RELATED FILES**

- **Current Scripts**:
  - `scripts/data_acquisition/pgx/search_pubmed_pgx.py`
  - `scripts/data_acquisition/pgx/search_clinicaltrials_pgx.py`
  - `scripts/data_acquisition/pgx/extract_prevention_rates_from_pubmed.py`
  - `scripts/data_acquisition/pgx/extract_cost_data_from_trials.py`

- **BioMed-MCP Repository**:
  - `scripts/data_acquisition/mcp_servers/BioMed-MCP/biomed_agents/tools/pubmed_client.py`
  - `scripts/data_acquisition/mcp_servers/BioMed-MCP/biomed_agents/tools/fulltext_client.py`
  - `scripts/data_acquisition/mcp_servers/BioMed-MCP/biomed_agents/tools/clinical_tools.py`

- **Analysis Documents**:
  - `scripts/data_acquisition/pgx/MCP_REPOSITORY_ANALYSIS.md`
  - `scripts/data_acquisition/pgx/CLAIMS_VALIDATION_ANALYSIS.md`

---

**Status**: ✅ **EVALUATION COMPLETE** - Ready for integration decision















