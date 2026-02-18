# 🚀 BioMed Agentic Framework - Product Vision & Architecture

**Date**: January 2025  
**Status**: 📋 **PRODUCT DESIGN COMPLETE**  
**Purpose**: Transform BioMed-MCP into a reusable, agentic framework product

---

## 🎯 **PRODUCT VISION**

### **What We're Building**

A **domain-agnostic, agentic research framework** that enables any agent to:
1. **Intelligently search** biomedical literature and clinical trials
2. **Synthesize findings** across multiple sources
3. **Extract structured insights** from unstructured data
4. **Maintain context** across research sessions
5. **Compose capabilities** through a unified interface

### **Core Value Proposition**

**Before**: Agents need to manually construct queries, parse APIs, handle rate limits, synthesize results  
**After**: Agents call `research_framework.search()` and get intelligent, synthesized results

---

## 🏗️ **ARCHITECTURE: 3-LAYER FRAMEWORK**

```
┌─────────────────────────────────────────────────────────────┐
│  LAYER 1: Agent Interface (Domain-Specific Agents)          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │ PGx Agent    │  │ Trial Agent  │  │ Safety Agent │     │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘     │
└─────────┼──────────────────┼──────────────────┼─────────────┘
          │                  │                  │
┌─────────┼──────────────────┼──────────────────┼─────────────┐
│  LAYER 2: Research Orchestrator (Unified Interface)        │
│         │                  │                  │             │
│  ┌──────▼──────────────────▼──────────────────▼──────┐    │
│  │  ResearchOrchestrator                              │    │
│  │  - query_router()      → Route to best agent       │    │
│  │  - multi_source_search() → Search all sources     │    │
│  │  - synthesize_results() → Combine findings        │    │
│  │  - extract_insights()   → Structured extraction   │    │
│  └──────┬──────────────────┬──────────────────┬──────┘    │
└─────────┼──────────────────┼──────────────────┼─────────────┘
          │                  │                  │
┌─────────┼──────────────────┼──────────────────┼─────────────┐
│  LAYER 3: Core Agents (BioMed-MCP Foundation)              │
│         │                  │                  │             │
│  ┌──────▼──────┐    ┌──────▼──────┐    ┌──────▼──────┐    │
│  │PubMed Agent │    │Clinical Agent│    │Future Agents│    │
│  │- LangGraph  │    │- LangGraph   │    │- FDA Agent  │    │
│  │- ReAct      │    │- ReAct       │    │- Patent Agent│   │
│  └─────────────┘    └──────────────┘    └─────────────┘    │
└─────────────────────────────────────────────────────────────┘
```

---

## 📦 **COMPONENT DESIGN**

### **Layer 1: Domain-Specific Agents**

**Purpose**: Specialized agents that know their domain and use the framework

**Example: PGx Validation Agent**
```python
class PGxValidationAgent:
    """Agent specialized in pharmacogenomics validation"""
    
    def __init__(self, research_framework: ResearchOrchestrator):
        self.framework = research_framework
    
    async def validate_claim(self, claim: str) -> Dict[str, Any]:
        """Validate a PGx claim using intelligent research"""
        # Agent knows PGx-specific queries
        queries = self._build_pgx_queries(claim)
        
        # Use framework for intelligent search
        results = await self.framework.multi_source_search(
            queries=queries,
            sources=['pubmed', 'clinical_trials'],
            synthesis=True,
            extract_structured=True
        )
        
        # Agent interprets results in PGx context
        return self._interpret_pgx_results(results)
```

**Benefits**:
- ✅ Domain knowledge encapsulated
- ✅ Reuses framework capabilities
- ✅ Easy to create new domain agents

---

### **Layer 2: Research Orchestrator (Core Product)**

**Purpose**: Unified interface that orchestrates multiple research agents

**Key Features**:
1. **Query Routing**: Intelligently routes queries to best agent(s)
2. **Multi-Source Search**: Searches PubMed + ClinicalTrials.gov + future sources
3. **Result Synthesis**: Combines findings across sources
4. **Structured Extraction**: Extracts specific data points
5. **Context Management**: Maintains conversation context

**Interface Design**:
```python
class ResearchOrchestrator:
    """Unified research framework orchestrator"""
    
    def __init__(self):
        self.pubmed_agent = PubMedAgent()
        self.clinical_agent = ClinicalTrialsAgent()
        self.context_manager = ContextManager()
    
    async def search(
        self,
        query: str,
        sources: List[str] = ['pubmed', 'clinical_trials'],
        max_results: int = 20,
        include_fulltext: bool = True,
        synthesize: bool = True,
        extract_structured: Optional[Dict] = None
    ) -> ResearchResult:
        """
        Unified search interface
        
        Args:
            query: Natural language or structured query
            sources: Which data sources to search
            max_results: Maximum results per source
            include_fulltext: Retrieve full-text when available
            synthesize: Combine results across sources
            extract_structured: Schema for structured extraction
        
        Returns:
            ResearchResult with findings, synthesis, structured data
        """
        # Route query to appropriate agents
        agents = self._select_agents(sources)
        
        # Execute searches in parallel
        results = await asyncio.gather(*[
            agent.search(query, max_results, include_fulltext)
            for agent in agents
        ])
        
        # Synthesize if requested
        if synthesize:
            synthesis = await self._synthesize_results(results)
        else:
            synthesis = None
        
        # Extract structured data if schema provided
        structured_data = None
        if extract_structured:
            structured_data = await self._extract_structured(
                results, extract_structured
            )
        
        return ResearchResult(
            query=query,
            sources=results,
            synthesis=synthesis,
            structured_data=structured_data,
            timestamp=datetime.now()
        )
    
    async def multi_source_search(
        self,
        queries: List[str],
        sources: List[str],
        synthesis: bool = True
    ) -> MultiSourceResult:
        """Search multiple queries across multiple sources"""
        # Implementation
        pass
    
    async def extract_insights(
        self,
        results: ResearchResult,
        insight_schema: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Extract structured insights using LLM"""
        # Implementation
        pass
```

---

### **Layer 3: Core Agents (BioMed-MCP Foundation)**

**Purpose**: Specialized agents for specific data sources

**Current Agents**:
- `PubMedAgent`: Literature search, full-text retrieval
- `ClinicalTrialsAgent`: Trial discovery, pattern analysis

**Future Agents** (Extensible):
- `FDAAgent`: FDA approval data, adverse events
- `PatentAgent`: Patent search and analysis
- `GenomicsAgent`: Genomic databases (dbSNP, ClinVar)
- `DrugBankAgent`: Drug interaction databases

**Agent Interface**:
```python
class BaseResearchAgent(ABC):
    """Base interface for all research agents"""
    
    @abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 20,
        include_fulltext: bool = True
    ) -> AgentResult:
        """Search this agent's data source"""
        pass
    
    @abstractmethod
    async def get_details(self, id: str) -> Dict[str, Any]:
        """Get detailed information about a specific item"""
        pass
    
    @property
    @abstractmethod
    def agent_type(self) -> str:
        """Agent type identifier"""
        pass
```

---

## 🎨 **USAGE PATTERNS**

### **Pattern 1: Simple Search (Domain Agent)**

```python
# Domain agent uses framework
pgx_agent = PGxValidationAgent(research_framework)

# Agent handles domain logic, framework handles research
result = await pgx_agent.validate_claim(
    "DPYD testing prevents 95% of fluoropyrimidine toxicity"
)
```

### **Pattern 2: Direct Framework Usage**

```python
# Use framework directly for general research
framework = ResearchOrchestrator()

result = await framework.search(
    query="pharmacogenomics toxicity prevention",
    sources=['pubmed', 'clinical_trials'],
    synthesize=True,
    extract_structured={
        "prevention_rates": "extract prevention rate percentages",
        "sample_sizes": "extract study sample sizes",
        "confidence_intervals": "extract 95% CI if available"
    }
)
```

### **Pattern 3: Multi-Agent Orchestration**

```python
# Orchestrate multiple domain agents
pgx_agent = PGxValidationAgent(framework)
safety_agent = SafetyAgent(framework)
trial_agent = TrialMatchingAgent(framework)

# Agents can collaborate through framework
results = await asyncio.gather(
    pgx_agent.validate_claim(claim),
    safety_agent.assess_risk(drug),
    trial_agent.find_matching_trials(patient)
)
```

---

## 🔧 **IMPLEMENTATION PLAN**

### **Phase 1: Core Orchestrator (Week 1)**

**Deliverables**:
1. ✅ `ResearchOrchestrator` class
2. ✅ `ResearchResult` data model
3. ✅ Query routing logic
4. ✅ Multi-source search coordination
5. ✅ Basic synthesis

**Files to Create**:
```
scripts/data_acquisition/research_framework/
├── __init__.py
├── orchestrator.py          # ResearchOrchestrator class
├── models.py                 # ResearchResult, AgentResult, etc.
├── context_manager.py        # Context management
└── synthesis.py              # Result synthesis logic
```

---

### **Phase 2: Domain Agent Template (Week 1-2)**

**Deliverables**:
1. ✅ `BaseDomainAgent` abstract class
2. ✅ `PGxValidationAgent` implementation
3. ✅ Agent registration system
4. ✅ Agent discovery mechanism

**Files to Create**:
```
scripts/data_acquisition/research_framework/
├── agents/
│   ├── __init__.py
│   ├── base_agent.py         # BaseDomainAgent
│   ├── pgx_agent.py          # PGxValidationAgent
│   └── registry.py            # Agent registry
```

---

### **Phase 3: Structured Extraction (Week 2)**

**Deliverables**:
1. ✅ Schema-based extraction
2. ✅ LLM-powered extraction
3. ✅ Validation and error handling

**Files to Create**:
```
scripts/data_acquisition/research_framework/
├── extraction/
│   ├── __init__.py
│   ├── structured_extractor.py
│   └── schemas.py            # Common extraction schemas
```

---

### **Phase 4: Advanced Features (Week 3)**

**Deliverables**:
1. ✅ Context persistence
2. ✅ Result caching
3. ✅ Rate limit management
4. ✅ Error recovery

**Files to Create**:
```
scripts/data_acquisition/research_framework/
├── storage/
│   ├── context_store.py
│   └── cache_manager.py
├── utils/
│   ├── rate_limiter.py
│   └── error_handler.py
```

---

## 📊 **PRODUCT CAPABILITIES**

### **1. Intelligent Query Routing**

**What It Does**:
- Analyzes query intent
- Routes to best agent(s)
- Handles multi-source queries

**Example**:
```python
query = "Find Phase 3 trials for DPYD testing in colorectal cancer"
# Framework routes to:
# - ClinicalTrialsAgent (for trials)
# - PubMedAgent (for supporting literature)
```

---

### **2. Multi-Source Synthesis**

**What It Does**:
- Combines results from multiple sources
- Identifies contradictions
- Highlights consensus
- Provides unified summary

**Example**:
```python
result = await framework.search(
    query="DPYD toxicity prevention",
    sources=['pubmed', 'clinical_trials'],
    synthesize=True
)
# Returns:
# - Individual source results
# - Synthesized summary
# - Key findings across sources
# - Confidence scores
```

---

### **3. Structured Data Extraction**

**What It Does**:
- Extracts specific data points from unstructured text
- Validates against schema
- Returns structured JSON

**Example**:
```python
result = await framework.search(
    query="DPYD testing prevention rates",
    extract_structured={
        "prevention_rate": "percentage of toxicity prevented",
        "sample_size": "number of patients",
        "study_type": "randomized, observational, etc.",
        "publication_year": "year of publication"
    }
)
# Returns structured JSON with extracted fields
```

---

### **4. Context-Aware Research**

**What It Does**:
- Maintains conversation context
- Remembers previous queries
- Builds on prior findings
- Provides continuity

**Example**:
```python
# First query
result1 = await framework.search("DPYD testing", thread_id="session_123")

# Follow-up query (uses context)
result2 = await framework.search(
    "What about cost-effectiveness?",
    thread_id="session_123"  # Same thread = context aware
)
```

---

## 🎯 **USE CASES**

### **Use Case 1: PGx Validation**

**Agent**: `PGxValidationAgent`  
**Framework Usage**: Multi-source search + structured extraction

```python
agent = PGxValidationAgent(framework)
result = await agent.validate_claim(
    "DPYD testing prevents 95% of fluoropyrimidine toxicity"
)
# Returns: validation_result with evidence, confidence, sources
```

---

### **Use Case 2: Trial Matching**

**Agent**: `TrialMatchingAgent`  
**Framework Usage**: Clinical trials search + pattern analysis

```python
agent = TrialMatchingAgent(framework)
trials = await agent.find_matching_trials(
    patient_profile=patient,
    biomarkers=['BRCA1', 'TP53']
)
# Returns: ranked trials with match scores
```

---

### **Use Case 3: Safety Assessment**

**Agent**: `SafetyAgent`  
**Framework Usage**: Multi-source search + synthesis

```python
agent = SafetyAgent(framework)
assessment = await agent.assess_drug_safety(
    drug="fluorouracil",
    patient_genotype="DPYD*2A/*2A"
)
# Returns: safety assessment with evidence
```

---

## 🔌 **EXTENSIBILITY**

### **Adding New Data Sources**

1. **Create Agent**:
```python
class FDAAgent(BaseResearchAgent):
    async def search(self, query, max_results, include_fulltext):
        # Implement FDA API search
        pass
    
    @property
    def agent_type(self):
        return "fda"
```

2. **Register Agent**:
```python
framework.register_agent(FDAAgent())
```

3. **Use in Framework**:
```python
result = await framework.search(
    query="...",
    sources=['pubmed', 'clinical_trials', 'fda']  # New source!
)
```

---

### **Adding New Domain Agents**

1. **Extend Base Agent**:
```python
class OncologyAgent(BaseDomainAgent):
    def __init__(self, research_framework):
        super().__init__(research_framework)
        self.domain = "oncology"
    
    async def find_treatment_options(self, cancer_type, stage):
        # Domain-specific logic
        queries = self._build_oncology_queries(cancer_type, stage)
        return await self.framework.multi_source_search(queries)
```

2. **Use Agent**:
```python
oncology_agent = OncologyAgent(framework)
options = await oncology_agent.find_treatment_options(
    cancer_type="ovarian",
    stage="IVB"
)
```

---

## 📈 **ROADMAP**

### **Q1 2025: Core Framework**
- ✅ ResearchOrchestrator
- ✅ Base domain agent template
- ✅ PGx validation agent
- ✅ Basic synthesis

### **Q2 2025: Advanced Features**
- ⏳ Structured extraction
- ⏳ Context persistence
- ⏳ Result caching
- ⏳ FDA agent integration

### **Q3 2025: Production Ready**
- ⏳ Performance optimization
- ⏳ Monitoring & observability
- ⏳ Documentation & examples
- ⏳ Testing suite

---

## 🎓 **AGENT EDUCATION: How Agents Use the Framework**

### **For Domain Agents**

**Step 1**: Import and initialize
```python
from research_framework import ResearchOrchestrator
from research_framework.agents import BaseDomainAgent

class MyDomainAgent(BaseDomainAgent):
    def __init__(self):
        framework = ResearchOrchestrator()
        super().__init__(framework)
```

**Step 2**: Use framework capabilities
```python
async def my_domain_method(self, query):
    # Framework handles all research complexity
    result = await self.framework.search(
        query=query,
        sources=['pubmed', 'clinical_trials'],
        synthesize=True
    )
    
    # Agent interprets in domain context
    return self._interpret_for_my_domain(result)
```

**Step 3**: Leverage structured extraction
```python
async def extract_domain_data(self, query):
    result = await self.framework.search(
        query=query,
        extract_structured={
            "field1": "extraction instruction",
            "field2": "another instruction"
        }
    )
    return result.structured_data
```

---

## ✅ **NEXT STEPS**

1. **Create ResearchOrchestrator** (`research_framework/orchestrator.py`)
2. **Create BaseDomainAgent** (`research_framework/agents/base_agent.py`)
3. **Refactor PGxValidationAgent** to use framework
4. **Create example domain agents** (OncologyAgent, SafetyAgent)
5. **Write documentation** and usage examples

---

**Status**: 📋 **READY FOR IMPLEMENTATION**

