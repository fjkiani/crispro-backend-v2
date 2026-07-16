# Ayesha Therapy Fit - Review Summary

**Date**: January 26, 2025  
**Question**: Are the preview values hard-coded or scenario-based?

---

## ✅ **ANSWER: Values Are CALCULATED, But Scenario Data Needs Improvement**

---

## 📊 What's Actually Happening

### **Efficacy/Confidence Values: CALCULATED** ✅

**The code does NOT hard-code efficacy or confidence scores.**

**Flow**:
```
User → API → Build scenario profile → Call EfficacyOrchestrator.predict() → Return REAL calculated values
```

**Evidence** (`ayesha_therapy_fit.py` lines 265-310):
- Calls `EfficacyOrchestrator.predict(request)` with scenario data
- Returns `response.drugs` with calculated `efficacy_score`, `confidence`, `evidence_tier`
- All values come from the S/P/E framework, not hard-coded

---

## ⚠️ **Issues Found**

### **Issue 1: L3 Expression Values Are Incomplete**

**Current**: Only ~20 genes in L3_SCENARIO  
**Required**: ~100+ genes from `OVARIAN_PATHWAYS`

**Missing Genes**:
- DDR: 17 more genes (currently has 8/25)
- PI3K: 19 more genes (currently has 4/23)
- VEGF: 15 more genes (currently has 3/18)
- MAPK: 11 more genes (currently has 3/14)
- EFFLUX: 8 more genes (currently has 3/11)

**Impact**: Ovarian pathway gates may not engage properly.

---

### **Issue 2: Expression Values Are Estimates**

**Current**: Hard-coded estimates (e.g., "BRCA1": 8.5)  
**Needed**: Real median values from TCGA-OV patients with TP53+HRD-high

**Why**: These should be based on actual data from similar patients, not guesses.

---

### **Issue 3: Documentation Shows Examples**

**Current**: Documentation shows "~0.72, ~0.68" as if they're fixed values  
**Reality**: These are example outputs - actual values calculated at runtime

**Fix**: Updated documentation to say "Calculated at runtime"

---

## 🔧 **Fixes Applied**

### **1. Created Extraction Script** ✅

**File**: `extract_realistic_expression_for_ayesha.py`

**What It Does**:
1. Finds TCGA-OV patients with TP53+HRD-high (similar to Ayesha)
2. Extracts their RNA expression from cBioPortal
3. Calculates median for ALL required genes (~100+)
4. Outputs realistic values for L3_SCENARIO

**Usage**:
```bash
cd therapy_fit_validation/scripts
python extract_realistic_expression_for_ayesha.py \
    --output ../data/ayesha_l3_expression_values.json
```

---

### **2. Updated Router Comments** ✅

**Added clear comments**:
- ✅ L2_SCENARIO: Notes that values are realistic estimates
- ✅ L3_SCENARIO: Notes that expression values are placeholders, need extraction
- ✅ Explains that efficacy/confidence are calculated, not hard-coded

---

### **3. Updated Documentation** ✅

**Changed**:
- ❌ "Efficacy: ~0.72" → ✅ "Efficacy: **Calculated at runtime**"
- ❌ "Confidence: ~0.68" → ✅ "Confidence: **Calculated at runtime**"
- ✅ Added scenario notes explaining what data is added
- ✅ Added note about expression values being placeholders

---

## 📋 **Next Steps**

### **Immediate (To Complete Fixes)**

1. **Run extraction script**:
   ```bash
   python therapy_fit_validation/scripts/extract_realistic_expression_for_ayesha.py
   ```

2. **Update L3_SCENARIO** with extracted values:
   ```python
   # In ayesha_therapy_fit.py
   with open("data/ayesha_l3_expression_values.json") as f:
       expr_data = json.load(f)
   
   L3_SCENARIO["tumor_context_additions"]["expression"] = expr_data["expression_values"]
   ```

3. **Test L3 predictions** to verify pathway gates engage

---

## 🎯 **Summary**

| Component | Status | Notes |
|-----------|--------|-------|
| **Efficacy/Confidence** | ✅ Calculated | Real values from `EfficacyOrchestrator.predict()` |
| **L2 Scenario Data** | ✅ Realistic | HRD=52, TMB=25 are reasonable estimates |
| **L3 Expression Values** | ⚠️ Placeholders | Need extraction from TCGA-OV |
| **Documentation** | ✅ Fixed | Now says "Calculated at runtime" |

**Bottom Line**: 
- ✅ **Values are NOT hard-coded** - they're calculated from scenario data
- ⚠️ **Scenario data needs improvement** - L3 expression values should be real medians
- ✅ **Fixes in place** - Extraction script ready, documentation updated

---

**Status**: ✅ **REVIEW COMPLETE** - Ready to run extraction and update L3_SCENARIO
