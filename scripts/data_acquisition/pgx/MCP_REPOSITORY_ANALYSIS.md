# 🎯 ClinicalTrials.gov MCP Repository Analysis & Recommendation

**Date:** January 28, 2025  
**Purpose:** Evaluate 4 MCP repositories for PGx validation and claims validation capabilities  
**Status:** ✅ **RECOMMENDATION READY**

---

## 📊 **REPOSITORY COMPARISON**

### **1. HuaiyuZhang/clinical-trial-mcp**
**Focus:** ClinicalTrials.gov Natural Language API  
**Key Features:**
- Natural language queries to ClinicalTrials.gov
- MCP server implementation
- Direct API integration

**Pros:**
- ✅ Simple, focused on ClinicalTrials.gov only
- ✅ Natural language interface (good for AI agents)
- ✅ Lightweight implementation

**Cons:**
- ❌ PubMed not included (we need both)
- ❌ No semantic intelligence layer
- ❌ Limited to basic query translation

**Fit Score:** 6/10 (Good for ClinicalTrials.gov only, but we need PubMed too)

---

### **2. sidbydefault/clinical-trials-mcp**
**Focus:** Clinical trial data extraction and analysis  
**Key Features:**
- Data extraction tools
- Analysis functionalities
- Database creation

**Pros:**
- ✅ Focus on data extraction (useful for bulk operations)
- ✅ Analysis capabilities

**Cons:**
- ❌ Limited documentation from search results
- ❌ PubMed not included
- ❌ Unclear MCP implementation details

**Fit Score:** 5/10 (Unclear capabilities, limited information)

---

### **3. SuyashEkhande/Clinical-Trial-Gov-MCP**
**Focus:** Semantic intelligence layer for ClinicalTrials.gov  
**Key Features:**
- Semantic intelligence layer
- AI agent interaction transformation
- 400,000+ clinical trials coverage

**Pros:**
- ✅ **Semantic intelligence** (advanced query understanding)
- ✅ **AI agent optimized** (designed for our use case)
- ✅ **Large coverage** (400K+ trials)
- ✅ **Semantic search** (better than keyword matching)

**Cons:**
- ❌ PubMed not included (we need both)
- ❌ May be more complex than needed for basic queries

**Fit Score:** 7/10 (Excellent for ClinicalTrials.gov, but missing PubMed)

---

### **4. celestialdust/BioMed-MCP** ⭐ **RECOMMENDED**
**Focus:** Unified biomedical research MCP server  
**Key Features:**
- **Combines PubMed + ClinicalTrials.gov** (dual functionality)
- **LangGraph ReAct agents** (intelligent query routing)
- **Unified interface** (single API for both sources)
- **Biomedical research optimized**

**Pros:**
- ✅ **Dual source integration** (PubMed + ClinicalTrials.gov in one)
- ✅ **LangGraph ReAct agents** (intelligent, context-aware queries)
- ✅ **Unified interface** (simplifies our codebase)
- ✅ **Research-focused** (perfect for PGx validation)
- ✅ **Agent-friendly** (designed for AI-driven workflows)

**Cons:**
- ⚠️ May be more complex than needed for simple queries
- ⚠️ Requires understanding of LangGraph (learning curve)

**Fit Score:** 9/10 (Best fit for our needs - dual source, intelligent, research-focused)

---

## 🎯 **RECOMMENDATION: BioMed-MCP**

### **Why BioMed-MCP is the Best Fit**

#### **1. Dual Source Integration (Critical for PGx Validation)**
- **Our Need:** We need BOTH PubMed (literature) and ClinicalTrials.gov (trial data) for claims validation
- **BioMed-MCP:** Provides both in a unified interface
- **Benefit:** Single integration point instead of maintaining two separate systems

#### **2. LangGraph ReAct Agents (Intelligent Query Routing)**
- **Our Need:** Complex queries like "Find PGx studies for DPYD with toxicity outcomes"
- **BioMed-MCP:** Uses ReAct agents to intelligently route queries to the right source
- **Benefit:** Natural language queries that automatically choose PubMed vs ClinicalTrials.gov

#### **3. Research-Focused Design**
- **Our Need:** PGx validation, claims validation, literature synthesis
- **BioMed-MCP:** Designed specifically for biomedical research workflows
- **Benefit:** Built for our exact use case

#### **4. Unified Interface (Code Simplification)**
- **Current State:** We have separate scripts (`search_clinicaltrials_pgx.py`, `search_pubmed_pgx.py`)
- **With BioMed-MCP:** Single MCP server handles both
- **Benefit:** Less code to maintain, consistent API

---

## 🔧 **INTEGRATION STRATEGY**

### **Phase 1: Evaluate BioMed-MCP (1-2 days)**
1. **Clone Repository:**
   ```bash
   git clone https://github.com/celestialdust/BioMed-MCP.git
   cd BioMed-MCP
   ```

2. **Review Documentation:**
   - README.md
   - Setup instructions
   - API documentation
   - Example queries

3. **Test Basic Functionality:**
   - Test PubMed search: "DPYD pharmacogenomics fluoropyrimidine"
   - Test ClinicalTrials.gov search: "DPYD AND fluoropyrimidine"
   - Verify response format matches our needs

### **Phase 2: Integration with Existing Scripts (3-5 days)**
1. **Replace Direct API Calls:**
   - Instead of `httpx.get(CLINICAL_TRIALS_BASE_URL, ...)`, use BioMed-MCP MCP server
   - Instead of `httpx.get(PUBMED_BASE_URL, ...)`, use BioMed-MCP MCP server

2. **Update Scripts:**
   - `search_clinicaltrials_pgx.py` → Use BioMed-MCP for ClinicalTrials.gov
   - `search_pubmed_pgx.py` → Use BioMed-MCP for PubMed
   - Or create unified `search_pgx_data.py` that uses BioMed-MCP for both

3. **Maintain Backward Compatibility:**
   - Keep existing scripts as fallback
   - Add feature flag: `USE_MCP_SERVER=true/false`

### **Phase 3: Enhanced Capabilities (1-2 weeks)**
1. **Natural Language Queries:**
   - Replace structured queries with natural language
   - Example: "Find studies about DPYD preventing toxicity in cancer patients"

2. **Intelligent Query Routing:**
   - Let BioMed-MCP decide: PubMed vs ClinicalTrials.gov vs both
   - Benefit: Automatic source selection based on query intent

3. **Advanced Features:**
   - Multi-step queries (e.g., "Find trials, then find related literature")
   - Cross-source correlation (e.g., "Find trials and their published results")

---

## 📋 **ALTERNATIVE: Hybrid Approach**

### **If BioMed-MCP is Too Complex**

**Option A: Use SuyashEkhande/Clinical-Trial-Gov-MCP for ClinicalTrials.gov**
- **Pros:** Semantic intelligence, AI-optimized
- **Cons:** Still need separate PubMed solution

**Option B: Keep Our Current Scripts + Add MCP Layer**
- **Pros:** Full control, no external dependencies
- **Cons:** More code to maintain, no semantic intelligence

**Option C: Use BioMed-MCP as Enhancement Layer**
- **Pros:** Keep existing scripts, add MCP for advanced queries
- **Cons:** Two systems to maintain

---

## 🚀 **IMMEDIATE NEXT STEPS**

### **Step 1: Clone and Evaluate BioMed-MCP (TODAY)**
```bash
cd oncology-coPilot/oncology-backend-minimal/scripts/data_acquisition/pgx
git clone https://github.com/celestialdust/BioMed-MCP.git ../mcp_servers/BioMed-MCP
cd ../mcp_servers/BioMed-MCP
cat README.md  # Review setup instructions
```

### **Step 2: Test Basic Queries (TODAY)**
```bash
# Test PubMed search
python -m biomed_mcp.search "DPYD pharmacogenomics fluoropyrimidine toxicity"

# Test ClinicalTrials.gov search
python -m biomed_mcp.search "DPYD AND fluoropyrimidine AND pharmacogenomics"
```

### **Step 3: Compare with Our Current Scripts (TOMORROW)**
- Run our existing `search_pubmed_pgx.py` and `search_clinicaltrials_pgx.py`
- Run equivalent queries through BioMed-MCP
- Compare:
  - Response quality
  - Response format
  - Performance (latency)
  - Ease of integration

### **Step 4: Integration Decision (THIS WEEK)**
- **If BioMed-MCP works well:** Proceed with Phase 2 integration
- **If BioMed-MCP is too complex:** Consider Option A (SuyashEkhande for ClinicalTrials.gov only)
- **If BioMed-MCP doesn't meet needs:** Keep current scripts, document limitations

---

## 📊 **COMPARISON MATRIX**

| Feature | HuaiyuZhang | sidbydefault | SuyashEkhande | **BioMed-MCP** |
|---------|-------------|-------------|---------------|----------------|
| **ClinicalTrials.gov** | ✅ | ✅ | ✅ | ✅ |
| **PubMed** | ❌ | ❌ | ❌ | ✅ |
| **Semantic Intelligence** | ❌ | ❓ | ✅ | ✅ |
| **Natural Language** | ✅ | ❓ | ✅ | ✅ |
| **LangGraph ReAct** | ❌ | ❌ | ❌ | ✅ |
| **Unified Interface** | ❌ | ❌ | ❌ | ✅ |
| **Research-Focused** | ⚠️ | ⚠️ | ⚠️ | ✅ |
| **AI Agent Optimized** | ⚠️ | ❓ | ✅ | ✅ |
| **Documentation** | ⚠️ | ❌ | ⚠️ | ⚠️ |

**Legend:**
- ✅ = Yes/Strong
- ⚠️ = Partial/Moderate
- ❌ = No/Weak
- ❓ = Unknown/Unclear

---

## 🎯 **FINAL RECOMMENDATION**

### **Primary Choice: BioMed-MCP (celestialdust/BioMed-MCP)**

**Rationale:**
1. **Dual Source:** PubMed + ClinicalTrials.gov in one (matches our exact need)
2. **Intelligent:** LangGraph ReAct agents for complex queries
3. **Research-Focused:** Built for biomedical research workflows
4. **Unified Interface:** Simplifies our codebase

**Implementation Priority:** **HIGH** (directly addresses PGx validation needs)

---

### **Secondary Choice: SuyashEkhande/Clinical-Trial-Gov-MCP**

**Use Case:** If BioMed-MCP is too complex or doesn't work well

**Rationale:**
1. **Semantic Intelligence:** Advanced query understanding
2. **AI-Optimized:** Designed for AI agent interactions
3. **Large Coverage:** 400K+ trials

**Implementation Priority:** **MEDIUM** (good for ClinicalTrials.gov, but still need PubMed separately)

---

## 📝 **DECISION LOG**

**Date:** January 28, 2025  
**Decision:** Proceed with BioMed-MCP evaluation  
**Next Review:** After Step 3 (comparison with current scripts)  
**Fallback:** SuyashEkhande/Clinical-Trial-Gov-MCP if BioMed-MCP doesn't meet needs

---

## 🔗 **REPOSITORY LINKS**

1. **BioMed-MCP (Recommended):** https://github.com/celestialdust/BioMed-MCP
2. **Clinical-Trial-Gov-MCP (Fallback):** https://github.com/SuyashEkhande/Clinical-Trial-Gov-MCP
3. **clinical-trial-mcp (Alternative):** https://github.com/HuaiyuZhang/clinical-trial-mcp
4. **clinical-trials-mcp (Alternative):** https://github.com/sidbydefault/clinical-trials-mcp

---

**Status:** ✅ **ANALYSIS COMPLETE - READY FOR EVALUATION**















