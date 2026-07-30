# 📖 HOW TO USE THERAPY FIT

**Date:** January 28, 2025  
**Status:** ✅ **CONSOLIDATED**  
**Source:** Consolidated from `THERAPY_FIT_PRODUCTION_PLAN.md` and related docs

---

## 🚀 QUICK START

### **1. API Endpoint**

**Endpoint:** `POST /api/efficacy/predict`

**Request:**
```bash
curl -X POST http://127.0.0.1:8000/api/efficacy/predict \
  -H 'Content-Type: application/json' \
  -d '{
    "model_id": "evo2_1b",
    "mutations": [
      {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"},
      {"gene": "TP53", "consequence": "missense_variant"}
    ],
    "disease": "ovarian_cancer",
    "options": {
      "include_synthetic_lethality": true,
      "include_evidence": true,
      "include_insights": true
    }
  }'
```

**Response:** Array of ranked drugs with S/P/E breakdown

---

## 📋 PRODUCTION PLAN

### **Phase 1A: Baseline Stratification (Current)**

**Scope:**
- Cancer: TCGA-OV (469 patients) ONLY
- Pathways: DDR, MAPK, PI3K (3 of 7)
- Timeline: 2-3 weeks

**Validation Script:**
```bash
python3 scripts/validation/validate_therapy_fit_tcga_ov_platinum.py
```

**Output:**
- `receipts/latest/tcga_ov_platinum_wiwfm_per_patient.jsonl` - Per-patient predictions
- `receipts/latest/tcga_ov_platinum_wiwfm_summary.json` - Summary with pathway RR

**Expected Results:**
- Pathway separation: RR 1.5-2.2x
- AUROC: 0.55-0.65 (baseline alone)
- Confidence lifts: +0.02-0.04 from insight chips

---

## ⚙️ CONFIGURATION

### **Critical Config Settings**

**For Validation:**
```python
EVIDENCE_ENABLED=1  # OR Fusion active
max_mutations=3     # Test pathway hypothesis
ENABLE_INSIGHTS_API=true  # For chip validation
DEFAULT_EVO_MODEL=evo2_1b  # Avoid 500s
```

**For Production:**
```python
CONFIDENCE_V2=1     # New tier logic
ENABLE_FUSION=true  # AlphaMissense integration
ENABLE_LITERATURE=true  # Evidence search
```

---

## 🧪 TESTING

### **1. Endpoint Testing**
```bash
python3 scripts/test_therapy_fit_endpoint.py
```

### **2. Demo Script**
```bash
python3 scripts/demo/demo_therapy_fit.py
```

### **3. Preflight Gates**
```bash
python3 scripts/validation/preflight_therapy_fit_outputs.py
```

---

## 📊 VALIDATION WORKFLOW

### **Step 1: Run Validation**
```bash
cd therapy_fit_validation
python3 scripts/validation/validate_therapy_fit_tcga_ov_platinum.py
```

### **Step 2: Check Preflight Gates**
```bash
python3 scripts/validation/preflight_therapy_fit_outputs.py \
  receipts/latest/tcga_ov_platinum_wiwfm_per_patient.jsonl
```

### **Step 3: View Results**
```bash
cat receipts/latest/tcga_ov_platinum_wiwfm_summary.json | jq
```

---

## 🔗 RELATED FILES

- **Production Plan:** `THERAPY_FIT_PRODUCTION_PLAN.md` (detailed plan)
- **Audit Report:** `THERAPY_FIT_AUDIT_DEEP.md` (comprehensive audit)
- **Validation Script:** `scripts/validation/validate_therapy_fit_tcga_ov_platinum.py`

---

**See Also:**
- [01_WHAT_IS_THERAPY_FIT.md](01_WHAT_IS_THERAPY_FIT.md) - Core concept
- [03_VALIDATION_RESULTS.md](03_VALIDATION_RESULTS.md) - Validation results
