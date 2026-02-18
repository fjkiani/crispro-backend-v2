# 🔬 SYNTHETIC LETHALITY (SL) INTEGRATION

**Date:** January 28, 2025  
**Status:** ✅ **CONSOLIDATED**  
**Source:** Consolidated from SL integration docs

---

## 🎯 WHAT IS SL INTEGRATION?

**Synthetic Lethality (SL)** = When loss of one gene creates dependency on a second gene

**Example:** MBD4 loss (BER pathway) → HR dependency → PARP inhibitors effective

**Integration:** SL analysis runs before drug scoring, adds "SL-Detected" badges and confidence boosts

---

## ✅ IMPLEMENTATION STATUS (Corrected Contract)

### **1. Dynamic SL Analysis (Evo2-Based)**
- ✅ SL service called in `EfficacyOrchestrator.predict()` before drug scoring
- ✅ Extracts mutations from `request.mutations` (germline + somatic)
- ✅ Maps mutations to pathways (e.g., MBD4 → BER, TP53 → CHECKPOINT) via `GENE_PATHWAY_MAP`
- ✅ **Pathway functional status is determined by deterministic LoF/hotspot rules** (frameshift/truncation/hotspot flags + aggregate disruption)
- ✅ Dependencies are determined via `SYNTHETIC_LETHALITY_MAP` (e.g., BER loss → PARP/HR dependency)
- ✅ Recommended drugs come from dependency mapping + drug catalog (e.g., PARP inhibitors)

**Important interpretation note (RUO):**
- **Evo2 deltas are diagnostic signals** (min_delta / exon_delta) and **are not the primary SL trigger** when a LoF gate is present.

### **2. Dynamic Drug Scoring (S/P/E + SL)**
- ✅ SL results passed to `DrugScorer.score_drug()`
- ✅ Dynamic boost applied if drug is in SL's `recommended_drugs`
- ✅ Boost calculated from SL confidence (not hard-coded)
- ✅ SL rationale added to drug recommendations
- ✅ "SL-Detected" badge added when applicable

### **3. Removed Hard-Coded Logic**
- ✅ Removed hardcoded MBD4 → PARP boost
- ✅ Replaced with dynamic SL analysis
- ✅ All mutations extracted from patient profile (no hard-coding)

---

## 📊 TEST RESULTS

### **MBD4+TP53 → PARP (Ovarian Cancer)**

**Test Output:** `results/sl_integration_test_output.json`

**Results:**
```json
{
  "drugs": [
    {
      "name": "olaparib",
      "efficacy_score": 0.67,
      "confidence": 0.70,
      "evidence_tier": "consider",
      "badges": ["PathwayAligned", "SL-Detected"],
      "rationale": [
        "Synthetic lethality: Base Excision Repair pathway loss → Homologous Recombination dependency → olaparib targetable..."
      ]
    }
  ]
}
```

**Status:** ✅ **WORKING** - SL-Detected badges and rationale present

---

## 🔌 API USAGE

### **Enable SL Analysis**
```json
{
  "options": {
    "include_synthetic_lethality": true
  }
}
```

### **SL Endpoint (Direct)**
```bash
POST /api/guidance/synthetic_lethality
```

---

## 📁 SL INTEGRATION FILES

### **Documentation**
- `SL_INTEGRATION_COMPLETE.md` - Complete integration report
- `SL_INTEGRATION_SUMMARY.md` - Summary
- `SL_THERAPY_FIT_INTEGRATION_ASSESSMENT.md` - Integration assessment

### **Test Results**
- `results/sl_integration_test_output.json` - SL test output
- `scripts/test_sl_therapy_fit_integration.py` - Integration test

---

## 🔗 RELATED FILES

- **SL Service:** `api/services/sl_agent.py`
- **Orchestrator:** `api/services/efficacy_orchestrator/orchestrator.py`
- **Drug Scorer:** `api/services/efficacy_orchestrator/drug_scorer.py`

---

**See Also:**
- [01_WHAT_IS_THERAPY_FIT.md](01_WHAT_IS_THERAPY_FIT.md) - Core concept
- [02_HOW_TO_USE.md](02_HOW_TO_USE.md) - How to use
