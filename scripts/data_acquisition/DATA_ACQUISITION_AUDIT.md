# 🔍 Data Acquisition Infrastructure Audit

**Date:** January 2025  
**Auditor:** Zo  
**Scope:** Complete audit of data acquisition scripts, frameworks, and patterns  
**Status:** ✅ COMPLETE

---

## 📊 EXECUTIVE SUMMARY

### What Exists

**Three-Layer Architecture:**
1. **Direct API Scripts** (`pgx/`) - Direct PubMed/ClinicalTrials.gov API calls
2. **Research Framework** (`research_framework/`) - Unified orchestration layer
3. **Planned Extraction Framework** - Agentic data extraction (documented, not implemented)

### Key Findings

✅ **Strengths:**
- Working direct API scripts for PubMed and ClinicalTrials.gov
- Research Framework provides unified interface
- Comprehensive planning for agentic extraction framework
- Domain agents pattern (PGxValidationAgent) demonstrates extensibility

⚠️ **Gaps:**
- Extraction framework planned but not implemented
- Manual regex patterns in extraction scripts (hard to maintain)
- No validation layer for extracted data
- No LLM-assisted extraction for complex cases
- Structured extraction in Research Framework is placeholder (TODO)

---

## 🏗️ ARCHITECTURE OVERVIEW

### Layer 1: Direct API Scripts (`pgx/`)

**Purpose:** Direct interaction with data sources via APIs

**Scripts:**
- `search_pubmed_pgx.py` - PubMed E-utilities API
- `search_clinicaltrials_pgx.py` - ClinicalTrials.gov API v2
- `extract_prevention_rates_from_pubmed.py` - Regex-based extraction
- `extract_cost_data_from_trials.py` - Keyword-based extraction

**Pattern:**
```python
# 1. Search API → Get raw results
# 2. Parse XML/JSON → Extract structured data
# 3. Apply regex/keyword matching → Extract specific fields
# 4. Save to JSON
```

**Characteristics:**
- ✅ Direct API control (no dependencies)
- ✅ Fast execution
- ❌ Hard-coded regex patterns
- ❌ No validation
- ❌ No LLM assistance for edge cases

### Layer 2: Research Framework (`research_framework/`)

**Purpose:** Unified orchestration for multi-source research

**Components:**
- `orchestrator.py` - Main ResearchOrchestrator class
- `models.py` - Pydantic data models
- `agents/` - Domain-specific agents (PGxValidationAgent example)

**Key Features:**
- Multi-source search (PubMed + ClinicalTrials.gov)
- Parallel execution
- Result synthesis (basic implementation)
- Structured extraction (placeholder - TODO)

**Current State:**
```python
# ✅ Working: Search and synthesis
result = await orchestrator.search(
    query="DPYD toxicity prevention",
    sources=['pubmed', 'clinical_trials'],
    synthesize=True
)

# ⚠️ Placeholder: Structured extraction
result = await orchestrator.search(
    query="...",
    extract_structured={
        'prevention_rate': 'extract percentage...'
    }
    # Returns placeholder data, not actual extraction
)
```

**Dependencies:**
- BioMed-MCP agents (PubMedAgent, ClinicalTrialsAgent)
- Uses MCP servers from `mcp_servers/BioMed-MCP/`

### Layer 3: Planned Extraction Framework

**Status:** ✅ Fully planned, ❌ Not implemented

**Documentation:**
- `DATA_EXTRACTION_FRAMEWORK_PLAN.md` - Architecture and vision
- `DATA_EXTRACTION_IMPLEMENTATION.md` - Detailed code implementation
- `DATA_EXTRACTION_SUMMARY.md` - Executive summary

**Proposed Components:**
1. **ExtractionEngine** - Unified extraction interface
2. **ExtractionTemplates** - Reusable extraction patterns
3. **Multi-Modal Extractors** - Regex + LLM + Structured APIs
4. **Validation Layer** - Automatic data validation
5. **Agentic Refinement** - Automatic retry and refinement

**Key Innovation:**
- Declarative extraction (define what, not how)
- Automatic method selection (regex → LLM → refinement)
- Template library for common patterns

---

## 📋 DETAILED PATTERN ANALYSIS

### Pattern 1: Direct API Search → Parse → Extract

**Example:** `search_pubmed_pgx.py`

```python
# 1. Search API
search_url = f"{PUBMED_BASE_URL}/esearch.fcgi"
search_params = {"db": "pubmed", "term": query_text, ...}
search_response = await client.get(search_url, params=search_params)
pmids = search_data.get("esearchresult", {}).get("idlist", [])

# 2. Fetch details
fetch_url = f"{PUBMED_BASE_URL}/efetch.fcgi"
fetch_params = {"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"}
fetch_response = await client.get(fetch_url, params=fetch_params)

# 3. Parse XML
articles = parse_pubmed_xml(fetch_response.text)

# 4. Extract structured data
# Returns: List[Dict] with pmid, title, abstract, authors, etc.
```

**Characteristics:**
- ✅ Full control over API calls
- ✅ Can handle rate limiting
- ✅ Direct XML/JSON parsing
- ❌ Custom parsing logic per source
- ❌ No error recovery beyond retries

### Pattern 2: Regex-Based Extraction

**Example:** `extract_prevention_rates_from_pubmed.py`

```python
# Hard-coded regex patterns
prevention_patterns = [
    r'prevent[ed|ion|ing].*?(\d+(?:\.\d+)?)\s*%',
    r'(\d+(?:\.\d+)?)\s*%.*?prevent[ed|ion|ing]',
    r'reduction.*?(\d+(?:\.\d+)?)\s*%.*?toxicit',
    r'toxicit.*?(\d+(?:\.\d+)?)\s*%.*?reduction',
]

# Try each pattern until match
for pattern in prevention_patterns:
    value = extract_percentage(text, pattern)
    if value:
        extracted['prevention_rate'] = value / 100.0
        break
```

**Characteristics:**
- ✅ Fast execution
- ✅ Works for well-formatted text
- ❌ Fails on edge cases
- ❌ No validation of extracted values
- ❌ Hard to maintain (20+ patterns per script)

### Pattern 3: Keyword-Based Extraction

**Example:** `extract_cost_data_from_trials.py`

```python
# Keyword matching
cost_keywords = ["cost", "economic", "saving", "hospitalization", "qaly"]
if any(keyword in measure or keyword in description for keyword in cost_keywords):
    has_cost_outcome = True
    cost_outcomes.append(outcome)
```

**Characteristics:**
- ✅ Simple logic
- ✅ Works for structured data (trial outcomes)
- ❌ No actual value extraction (just identification)
- ❌ Limited to keyword matching

### Pattern 4: Domain Agent Pattern

**Example:** `agents/pgx_agent.py`

```python
class PGxValidationAgent(BaseDomainAgent):
    async def validate_claim(self, claim: str, genes: List[str], drugs: List[str]):
        # 1. Build domain-specific queries
        queries = self._build_pgx_queries(claim, genes, drugs)
        
        # 2. Use framework for search
        results = await self.framework.multi_source_search(
            queries=queries,
            sources=['pubmed', 'clinical_trials'],
            synthesis=True
        )
        
        # 3. Interpret in domain context
        validation = self._interpret_pgx_results(results, claim)
        return validation
```

**Characteristics:**
- ✅ Domain-specific logic
- ✅ Reuses Research Framework
- ✅ Extensible pattern
- ⚠️ Interpretation logic is simple (could use LLM)

---

## 🔍 DATA SOURCES AUDITED

### 1. PubMed (E-utilities API)

**Status:** ✅ Working  
**Script:** `pgx/search_pubmed_pgx.py`

**Capabilities:**
- Search by query
- Fetch full paper details (XML)
- Parse: PMID, title, abstract, authors, journal, date
- Rate limiting: 3 req/sec (handled)

**Extraction:**
- Direct XML parsing
- No structured extraction (raw data only)

### 2. ClinicalTrials.gov (API v2)

**Status:** ✅ Working  
**Script:** `pgx/search_clinicaltrials_pgx.py`

**Capabilities:**
- Search by query
- Filter by status (e.g., COMPLETED)
- Pagination support
- Extract: NCT ID, title, status, phase, PI, outcomes, conditions

**Extraction:**
- Direct JSON parsing
- Keyword-based outcome identification
- No value extraction (just identification)

### 3. BioMed-MCP Agents

**Status:** ✅ Available (via Research Framework)  
**Location:** `mcp_servers/BioMed-MCP/`

**Note:** User said "we aren't using MCP directly" - but Research Framework uses them internally

**Agents:**
- `PubMedAgent` - LangGraph ReAct agent for PubMed
- `ClinicalTrialsAgent` - LangGraph ReAct agent for ClinicalTrials.gov

**Capabilities:**
- Intelligent query planning
- Multi-step reasoning
- Result synthesis
- Full-text retrieval

---

## 📊 EXTRACTION PATTERNS IDENTIFIED

### Current Extraction Methods

1. **Regex Extraction** (Most Common)
   - `extract_prevention_rates_from_pubmed.py`
   - Patterns: percentages, sample sizes, sensitivity/specificity
   - **Limitation:** Fails on edge cases, no validation

2. **Keyword Matching** (Simple)
   - `extract_cost_data_from_trials.py`
   - Identifies relevant fields, doesn't extract values
   - **Limitation:** No actual extraction

3. **Direct Parsing** (Structured Sources)
   - XML/JSON parsing from APIs
   - Extracts metadata, not values from text
   - **Limitation:** Only works for structured data

### Missing Extraction Methods

1. **LLM-Assisted Extraction** ❌
   - Not implemented
   - Would handle complex/ambiguous cases
   - Planned in Extraction Framework

2. **Structured Extraction** ⚠️
   - Placeholder in Research Framework
   - Not actually extracting values
   - Planned in Extraction Framework

3. **Validation Layer** ❌
   - No validation of extracted values
   - No type checking
   - No range validation
   - Planned in Extraction Framework

---

## 🎯 GAP ANALYSIS

### Gap 1: No Unified Extraction Interface

**Current State:**
- Each script has custom extraction logic
- No reusable patterns
- Inconsistent APIs

**Impact:**
- High maintenance cost
- Duplicate code
- Hard to extend

**Solution:**
- Extraction Framework (planned)
- ExtractionEngine class
- Template library

### Gap 2: Manual Regex Patterns

**Current State:**
- Hard-coded regex in each script
- 20+ patterns per script
- No validation

**Impact:**
- Hard to maintain
- Fails on edge cases
- No confidence scoring

**Solution:**
- Template-based extraction
- LLM fallback
- Validation layer

### Gap 3: No LLM Assistance

**Current State:**
- Regex-only extraction
- Fails on ambiguous text
- No fallback mechanism

**Impact:**
- Misses edge cases
- Low extraction accuracy
- Manual intervention needed

**Solution:**
- LLMExtractor class
- Automatic fallback (regex → LLM)
- Context-aware extraction

### Gap 4: No Validation

**Current State:**
- Extracted values not validated
- No type checking
- No range validation

**Impact:**
- Data quality issues
- Silent failures
- Hard to debug

**Solution:**
- ExtractionValidator class
- Schema-based validation
- Error reporting

### Gap 5: No Agentic Refinement

**Current State:**
- Manual retry when extraction fails
- No automatic refinement
- No confidence scoring

**Impact:**
- Manual intervention needed
- No learning from failures
- Inconsistent results

**Solution:**
- ExtractionAgent class
- Automatic refinement loop
- Confidence scoring

### Gap 6: Structured Extraction Placeholder

**Current State:**
- Research Framework has `extract_structured` parameter
- Returns placeholder data
- TODO comment in code

**Impact:**
- Feature not usable
- Misleading API

**Solution:**
- Implement using Extraction Framework
- Integrate with Research Framework

---

## 💡 KEY INSIGHTS

### What Works Well

1. **Direct API Scripts** - Fast, reliable, full control
2. **Research Framework** - Good orchestration pattern
3. **Domain Agents** - Extensible pattern for specialized use cases
4. **Planning** - Comprehensive extraction framework design

### What Needs Improvement

1. **Extraction Logic** - Move from manual regex to template-based
2. **Validation** - Add validation layer for data quality
3. **LLM Integration** - Add LLM assistance for complex cases
4. **Unified Interface** - Implement Extraction Framework

### Opportunities

1. **Template Library** - Reusable extraction patterns
2. **Agentic Refinement** - Automatic improvement
3. **Multi-Modal Extraction** - Regex + LLM + Structured APIs
4. **Integration** - Connect Extraction Framework with Research Framework

---

## 🚀 RECOMMENDATIONS

### Immediate Actions (High Priority)

1. **Implement Extraction Framework Core**
   - ExtractionEngine class
   - Basic extractors (regex, LLM, structured)
   - Basic validation

2. **Create First Template**
   - PREVENTION_RATE_TEMPLATE
   - Test on existing data
   - Validate against current scripts

3. **Integrate with Research Framework**
   - Replace placeholder `_extract_structured` method
   - Use ExtractionEngine
   - Enable structured extraction feature

### Medium Priority

4. **Migrate Existing Scripts**
   - `extract_prevention_rates_from_pubmed.py` → Use template
   - `extract_cost_data_from_trials.py` → Use template
   - Validate results match

5. **Add More Templates**
   - COST_DATA_TEMPLATE
   - TRIAL_DATA_TEMPLATE
   - COHORT_DATA_TEMPLATE

### Long-Term

6. **Agentic Refinement**
   - ExtractionAgent class
   - Automatic refinement loop
   - Confidence scoring

7. **Template Registry**
   - Centralized template library
   - Template discovery
   - Template sharing

---

## 📈 METRICS & BENCHMARKS

### Current State Metrics

**Extraction Scripts:**
- 2 extraction scripts (prevention rates, cost data)
- ~20 regex patterns per script
- 0 validation rules
- 0 LLM-assisted extractions

**Research Framework:**
- 2 data sources (PubMed, ClinicalTrials.gov)
- 1 domain agent (PGxValidationAgent)
- 0% structured extraction (placeholder)

**Planned Framework:**
- 0% implemented
- 100% documented
- 10+ templates planned

### Target State Metrics

**Extraction Framework:**
- 10+ extraction templates
- 3 extraction methods (regex, LLM, structured)
- Full validation layer
- 90%+ extraction accuracy

**Research Framework:**
- 100% structured extraction (implemented)
- Integration with Extraction Framework
- Multi-modal extraction support

---

## 🔗 RELATIONSHIP TO TIL MISSION

### How This Applies to TIL Detection Pipeline

**Phase 1: Data Availability Audit**

**Current Capabilities:**
- ✅ Can search PubMed for TIL-related studies
- ✅ Can search ClinicalTrials.gov for TIL trials
- ⚠️ No structured extraction for TIL scores
- ❌ No cBioPortal integration (separate MCP server exists)

**What's Needed:**
1. **TIL Score Extraction Template**
   - Extract TIL density from abstracts
   - Extract TIL counts (CD3+, CD8+, etc.)
   - Extract TIL location (intratumoral, stromal)

2. **cBioPortal Integration**
   - Use existing `cbioportal-mcp` (in `tools/`)
   - Or direct API calls (like PubMed/ClinicalTrials.gov scripts)
   - Extract TCGA-OV clinical data + TIL scores if available

3. **Validation Layer**
   - Validate TIL density ranges (0-100%)
   - Validate TIL count ranges
   - Cross-validate with clinical outcomes

**Recommendation:**
- Use Research Framework for literature search
- Create TIL extraction template
- Add cBioPortal integration (direct API or MCP)
- Use Extraction Framework for structured data extraction

---

## 📚 FILES AUDITED

### Python Scripts (35 files)
- `pgx/search_pubmed_pgx.py` - PubMed search
- `pgx/search_clinicaltrials_pgx.py` - ClinicalTrials.gov search
- `pgx/extract_prevention_rates_from_pubmed.py` - Regex extraction
- `pgx/extract_cost_data_from_trials.py` - Keyword extraction
- `research_framework/orchestrator.py` - Research orchestrator
- `research_framework/models.py` - Data models
- `research_framework/agents/pgx_agent.py` - Domain agent example
- `research_framework/agents/base_agent.py` - Base agent class
- Plus 27 more files (MCP servers, tests, utilities)

### Documentation (17 files)
- `DATA_EXTRACTION_FRAMEWORK_PLAN.md` - Framework plan
- `DATA_EXTRACTION_IMPLEMENTATION.md` - Implementation guide
- `DATA_EXTRACTION_SUMMARY.md` - Executive summary
- `USAGE_GUIDE.md` - Research Framework usage
- Plus 13 more documentation files

### Data Files (9 JSON files)
- `pgx/pubmed_pgx_results.json` - PubMed search results
- `pgx/clinicaltrials_pgx_results.json` - ClinicalTrials.gov results
- `pgx/pgx_prevention_rates.json` - Extracted prevention rates
- `pgx/pgx_cost_data.json` - Extracted cost data
- Plus 5 more result files

---

## ✅ AUDIT COMPLETE

**Summary:**
- ✅ Complete directory structure mapped
- ✅ All patterns identified and documented
- ✅ Gaps analyzed and prioritized
- ✅ Recommendations provided
- ✅ Relationship to TIL mission clarified

**Next Steps:**
1. Review this audit with Alpha
2. Decide on implementation priority
3. Start with Extraction Framework core
4. Create first template (PREVENTION_RATE_TEMPLATE)
5. Integrate with Research Framework

---

**Status:** ✅ AUDIT COMPLETE  
**Date:** January 2025  
**Auditor:** Zo
