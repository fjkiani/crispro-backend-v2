# Modularization Plan: SyntheticLethalityCard + Orchestrator

**Date:** January 26, 2025  
**Status:** 📋 **PLAN CREATED** - Ready for implementation

---

## 🎯 **OBJECTIVES**

1. **Frontend:** Break `SyntheticLethalityCard.jsx` (384 lines) into 8-10 focused components
2. **Backend:** Extract helper methods from `orchestrator.py` (735 lines) while preserving all functionality

---

## 📋 **FRONTEND MODULARIZATION PLAN**

### **Current Structure:**
- `SyntheticLethalityCard.jsx` (384 lines) - Monolithic component

### **Target Structure:**
```
components/orchestrator/Analysis/SyntheticLethality/
├── SyntheticLethalityCard.jsx (main orchestrator, ~50 lines)
├── components/
│   ├── SLLoadingState.jsx (~20 lines)
│   ├── SLEmptyState.jsx (~15 lines)
│   ├── SLDetectionAlert.jsx (~40 lines)
│   ├── SLPARPInhibitors.jsx (~60 lines)
│   ├── SLSuggestedTherapy.jsx (~25 lines)
│   ├── SLEssentialityScores.jsx (~80 lines)
│   ├── SLBrokenPathways.jsx (~70 lines)
│   ├── SLEssentialPathways.jsx (~50 lines)
│   ├── SLRecommendedDrugs.jsx (~90 lines)
│   └── SLExplanation.jsx (~40 lines)
└── index.js (exports)
```

### **Component Breakdown:**

#### **1. SLLoadingState.jsx** (~20 lines)
- Loading spinner + message
- Props: `loading` (boolean)

#### **2. SLEmptyState.jsx** (~15 lines)
- Empty state message
- Props: None (always shows same message)

#### **3. SLDetectionAlert.jsx** (~40 lines)
- Success alert for SL detection
- Info alert for SL opportunity
- Props: `slDetected`, `doubleHitDescription`

#### **4. SLPARPInhibitors.jsx** (~60 lines)
- Top 3 PARP inhibitors with ranking
- Confidence chips, evidence tiers, FDA badges
- Props: `recommendedDrugs` (array), `slDetected` (boolean)

#### **5. SLSuggestedTherapy.jsx** (~25 lines)
- Suggested therapy chip
- Props: `suggestedTherapy` (string)

#### **6. SLEssentialityScores.jsx** (~80 lines)
- Accordion with essentiality scores list
- Progress bars, level chips, pathway impact
- Props: `essentialityScores` (array), `expandedSection`, `onToggle`

#### **7. SLBrokenPathways.jsx** (~70 lines)
- Accordion with broken pathways alerts
- Gene chips, descriptions
- Props: `brokenPathways` (array), `expandedSection`, `onToggle`

#### **8. SLEssentialPathways.jsx** (~50 lines)
- Accordion with essential backup pathways
- Props: `essentialPathways` (array), `expandedSection`, `onToggle`

#### **9. SLRecommendedDrugs.jsx** (~90 lines)
- Full recommended drugs list
- Drug cards with chips, mechanisms, rationale
- Props: `recommendedDrugs` (array)

#### **10. SLExplanation.jsx** (~40 lines)
- Explanation section with summary + key points
- Props: `explanation` (object with `summary`, `key_points`)

#### **11. SyntheticLethalityCard.jsx** (~50 lines - Main)
- Orchestrates all sub-components
- Manages expanded section state
- Props: `slResult`, `loading`

---

## 📋 **BACKEND MODULARIZATION PLAN**

### **Current Structure:**
- `orchestrator.py` (735 lines) - `predict()` method is 500+ lines

### **Target Structure:**
```
efficacy_orchestrator/
├── orchestrator.py (main class, ~200 lines - thin orchestrator)
├── helpers/
│   ├── panel_loader.py (~50 lines) - Panel loading logic
│   ├── sequence_scorer.py (~80 lines) - Sequence scoring orchestration
│   ├── evidence_gatherer.py (~100 lines) - Evidence gathering with timeouts
│   ├── insights_bundler.py (~60 lines) - Insights bundle logic
│   ├── drug_scoring_loop.py (~150 lines) - Drug scoring loop with gates
│   └── response_assembler.py (~80 lines) - Response assembly logic
└── synthetic_lethality/
    └── sl_integration.py (~80 lines) - SL analysis integration (already exists as method)
```

### **Method Extraction Plan:**

#### **1. Panel Loader** (`helpers/panel_loader.py`)
```python
def load_drug_panel(request: EfficacyRequest) -> Tuple[str, List[Dict]]:
    """Load disease-specific drug panel with overrides."""
    # Lines 86-107 from orchestrator.py
```

#### **2. Sequence Scorer** (`helpers/sequence_scorer.py`)
```python
async def score_sequences(
    sequence_processor: SequenceProcessor,
    request: EfficacyRequest,
    feature_flags: Dict
) -> Tuple[List[SeqScore], Dict]:
    """Score sequences and aggregate pathways."""
    # Lines 108-143 from orchestrator.py
```

#### **3. Evidence Gatherer** (`helpers/evidence_gatherer.py`)
```python
async def gather_evidence(
    request: EfficacyRequest,
    panel: List[Dict],
    primary_gene: str,
    primary_variant: Dict,
    fast_mode: bool,
    evidence_enabled: bool
) -> Tuple[List, Optional]:
    """Gather evidence (literature + ClinVar) with timeout handling."""
    # Lines 150-194 from orchestrator.py
```

#### **4. Insights Bundler** (`helpers/insights_bundler.py`)
```python
async def bundle_insights_for_mutations(
    request: EfficacyRequest,
    mutations: List[Dict],
    fast_mode: bool
) -> InsightsBundle:
    """Bundle insights for all mutations with hgvs_p."""
    # Lines 196-233 from orchestrator.py
```

#### **5. Drug Scoring Loop** (`helpers/drug_scoring_loop.py`)
```python
async def score_drugs_in_panel(
    drug_scorer: DrugScorer,
    panel: List[Dict],
    seq_scores: List[SeqScore],
    pathway_scores: Dict,
    evidence_results: List,
    clinvar_result: Optional,
    insights: InsightsBundle,
    confidence_config: Dict,
    request: EfficacyRequest,
    sl_result: Optional[Dict],
    cohort_signals: Optional,
    feature_flags: Dict
) -> List[Dict]:
    """Score all drugs in panel with gates and lifts."""
    # Lines 269-419 from orchestrator.py
```

#### **6. Response Assembler** (`helpers/response_assembler.py`)
```python
def assemble_response(
    response: EfficacyResponse,
    drugs_out: List[Dict],
    seq_scores: List[SeqScore],
    pathway_scores: Dict,
    cohort_signals: Optional,
    calibration_snapshot: Optional,
    request: EfficacyRequest,
    sl_result: Optional[Dict]
) -> EfficacyResponse:
    """Assemble final response with provenance."""
    # Lines 420-548 from orchestrator.py
```

---

## ✅ **IMPLEMENTATION CHECKLIST**

### **Frontend:**
- [ ] Create `SyntheticLethality/` directory
- [ ] Extract 10 sub-components
- [ ] Update main `SyntheticLethalityCard.jsx` to orchestrate
- [ ] Update `index.js` exports
- [ ] Test all components render correctly
- [ ] Verify no breaking changes to existing usage

### **Backend:**
- [ ] Create `helpers/` directory
- [ ] Extract 6 helper modules
- [ ] Update `orchestrator.py` to use helpers
- [ ] Preserve all existing functionality
- [ ] Run test suite to verify no regressions
- [ ] Update imports in dependent files

---

## 🧪 **TESTING STRATEGY**

### **Frontend:**
1. Smoke test: Render `SyntheticLethalityCard` with sample data
2. Component test: Test each sub-component independently
3. Integration test: Verify all components work together
4. Regression test: Compare output with original component

### **Backend:**
1. Unit tests: Test each helper function independently
2. Integration test: Test full `predict()` flow
3. Regression test: Compare responses before/after refactor
4. Performance test: Verify no performance degradation

---

## ⚠️ **RISKS & MITIGATIONS**

### **Risk 1: Breaking Changes**
- **Mitigation:** Keep all public APIs identical, only refactor internals

### **Risk 2: Import Errors**
- **Mitigation:** Update all imports, test imports in isolation

### **Risk 3: State Management Issues (Frontend)**
- **Mitigation:** Keep state in main component, pass down as props

### **Risk 4: Performance Degradation (Backend)**
- **Mitigation:** Measure before/after, optimize if needed

---

**Status:** Ready for implementation
