# 🎯 WHAT IS THERAPY FIT?

**Date:** January 28, 2025  
**Status:** ✅ **CONSOLIDATED**  
**Source:** Consolidated from multiple concept docs

---

## 🎯 CORE CONCEPT

**Therapy Fit** = **WIWFM (Will It Work For Me)** = Drug efficacy ranking using S/P/E framework

**Purpose:** Transform patient mutations into ranked drug recommendations with transparent S/P/E scoring

---

## 🧬 S/P/E FRAMEWORK

### **Sequence (S) - 30% Weight**
- **Evo2 multi-window variant scoring** (4096, 8192, 16384, 25000 bp)
- **Gene-specific calibration** (percentile conversion for cross-gene comparison)
- **Hotspot detection** (KRAS/BRAF/NRAS COSMIC hotspots)
- **Truncation/frameshift gates** (Triumvirate Protocol)

### **Pathway (P) - 40% Weight**
- **Variant-to-pathway mapping** (gene → pathway disruption)
- **Weighted aggregation** (disease-specific pathway weights)
- **Pathway alignment** (drug mechanism of action matching)
- **7 pathways:** DDR, MAPK, PI3K, VEGF, IO, Efflux, HER2

### **Evidence (E) - 30% Weight**
- **Literature strength** (PubMed/OpenAlex/S2 search)
- **ClinVar priors** (expert-reviewed classifications)
- **Evidence tiers** (Supported/Consider/Insufficient)
- **Badges** (RCT, Guideline, ClinVar-Strong, PathwayAligned)

---

## 📊 OUTPUT SCHEMA

### **Per-Drug Response**
```json
{
  "name": "olaparib",
  "moa": "PARP inhibitor",
  "efficacy_score": 0.67,
  "confidence": 0.63,
  "evidence_tier": "consider",
  "badges": ["PathwayAligned", "SL-Detected"],
  "insights": {
    "functionality": 0.6,
    "chromatin": 0.5,
    "essentiality": 0.35,
    "regulatory": 0.12
  },
  "rationale": [
    {"type": "sequence", "value": 0.9, "percentile": 0.9},
    {"type": "pathway", "percentile": 1.0, "breakdown": {"tp53": 0.3}},
    {"type": "evidence", "strength": 0.0},
    {"type": "synthetic_lethality", "confidence_impact": "+0.14"}
  ],
  "provenance": {
    "run_id": "...",
    "profile": "baseline"
  }
}
```

---

## 🔌 API ENDPOINT

**Endpoint:** `POST /api/efficacy/predict`

**Request:**
```json
{
  "model_id": "evo2_1b",
  "mutations": [
    {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"},
    {"gene": "TP53", "consequence": "missense_variant"}
  ],
  "disease": "ovarian_cancer",
  "options": {
    "include_synthetic_lethality": true,
    "include_evidence": true,
    "include_insights": true,
    "fast": false
  }
}
```

**Response:** Array of ranked drugs with S/P/E breakdown

---

## 🎯 KEY CAPABILITIES

1. **Drug Ranking** - Per-drug efficacy scores with confidence
2. **S/P/E Breakdown** - Transparent rationale for each component
3. **Evidence Tiers** - Supported/Consider/Insufficient classification
4. **Badges** - RCT, Guideline, ClinVar-Strong, PathwayAligned, SL-Detected
5. **Insights Integration** - Functionality, chromatin, essentiality, regulatory chips
6. **Provenance Tracking** - Complete audit trail (run_id, profile, methods)

---

## 📊 VALIDATION RESULTS

### **TCGA-OV Platinum Response (321 patients)**
- **MAPK Pathway:** RR=1.96 (p<0.05) - **SIGNIFICANT**
- **PI3K Pathway:** RR=1.11 (p=0.02) - **SIGNIFICANT**
- **Latest Run:** `receipts/runs/EVO2_BAL_FULL_40P_10M_HRDCTX_20260125T220834Z/`

### **SL Integration**
- **MBD4+TP53 → PARP:** SL-Detected badges working
- **Test Output:** `results/sl_integration_test_output.json`

---

## 🔗 RELATED FILES

- **API Endpoint:** `api/routers/ayesha_therapy_fit.py`
- **Orchestrator:** `api/services/efficacy_orchestrator/orchestrator.py`
- **Concept Doc:** `.cursor/rules/concepts/therapy_fit_concept.mdc`

---

**See Also:**
- [02_HOW_TO_USE.md](02_HOW_TO_USE.md) - How to use Therapy Fit
- [03_VALIDATION_RESULTS.md](03_VALIDATION_RESULTS.md) - Validation results
- [04_SL_INTEGRATION.md](04_SL_INTEGRATION.md) - SL integration
