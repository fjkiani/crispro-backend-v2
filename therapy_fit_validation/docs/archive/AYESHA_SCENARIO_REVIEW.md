# Ayesha Therapy Fit - Scenario Review & Fixes

**Date**: January 26, 2025  
**Status**: 🔍 **REVIEW COMPLETE** - Issues identified, fixes in progress

---

## 🎯 Executive Summary

**User Concern**: Are the preview values (L2, L3) hard-coded or scenario-based?

**Answer**: 
- ✅ **Efficacy/Confidence values are CALCULATED** (not hard-coded) - Code calls `EfficacyOrchestrator.predict()` with scenario data
- ⚠️ **Scenario data (L2_SCENARIO, L3_SCENARIO) has SOME hard-coded values** - Needs to be more realistic
- ⚠️ **Documentation shows EXAMPLE values** (~0.72, ~0.68) - These are placeholders, not actual outputs

---

## 📊 What's Actually Happening

### Code Flow (Real Calculations)

```
User calls /api/ayesha/therapy-fit/analyze?level=all
 ↓
For each level (L1, L2, L3):
  ↓
  Build profile from AYESHA_BASE_PROFILE + scenario data
  ↓
  Call EfficacyOrchestrator.predict(profile)
  ↓
  Returns REAL calculated values:
    - efficacy_score (0-1)
    - confidence (0-1, with capping)
    - evidence_tier
    - rationale
```

**Key Point**: The code DOES calculate real values. It's NOT hard-coding efficacy/confidence.

---

## ⚠️ Issues Found

### Issue 1: L3_SCENARIO Expression Values Are Incomplete

**Current State** (`ayesha_therapy_fit.py` lines 100-112):
- Only ~20 genes included
- Missing ~80+ genes required by `OVARIAN_PATHWAYS`

**Required Genes** (from `ovarian_pathway_model.py`):
- DDR: 25 genes (currently has 8)
- PI3K: 23 genes (currently has 4)
- VEGF: 18 genes (currently has 3)
- MAPK: 14 genes (currently has 3)
- EFFLUX: 11 genes (currently has 3)

**Impact**: 
- Ovarian pathway gates may not engage properly
- Pathway scores may be inaccurate
- Resistance predictions may be incomplete

---

### Issue 2: Expression Values Are Estimates, Not Data-Driven

**Current Values**:
```python
"BRCA1": 8.5, "BRCA2": 7.2, "PALB2": 6.8, ...
```

**Problem**: These are educated guesses, not based on real TCGA-OV data for similar patients.

**What We Need**:
- Extract expression from TCGA-OV patients with TP53+HRD-high (similar to Ayesha)
- Calculate median expression for all required genes
- Use those real values in L3_SCENARIO

---

### Issue 3: Documentation Shows Example Values

**Current Documentation** (`AYESHA_CONSOLIDATED_PLAN.md` lines 101-146):
```
L2 (Preview):
- Efficacy: ~0.72 (higher due to HRD=52)
- Confidence: ~0.68 (no cap)
```

**Problem**: These are placeholder examples, not actual calculated values.

**Fix**: Update documentation to clarify:
- "Example outputs (actual values calculated at runtime)"
- Or remove specific numbers and show structure only

---

## ✅ What's Actually Good

### 1. L2_SCENARIO is Reasonable

**HRD Score**: 52.0
- ✅ Realistic for MBD4+TP53 profile
- ✅ Based on literature (HRD-high threshold = 42)
- ✅ Expected from MBD4 BER loss + TP53 checkpoint loss

**TMB**: 25.0
- ✅ Realistic for MBD4 hypermutation phenotype
- ✅ TMB-high threshold = 20
- ✅ Expected from MBD4-associated neoplasia

**TP53 Variant**: p.R273H
- ✅ Common HGSOC hotspot
- ✅ Reasonable inference from IHC "mutant type"
- ✅ Has genomic coordinates (enables Evo2 scoring)

---

### 2. Code Architecture is Correct

**The calculation flow is sound**:
1. Builds realistic scenario profiles
2. Calls real orchestrator with scenario data
3. Returns calculated efficacy/confidence
4. Includes preview_context explaining scenario

**No hard-coding of efficacy/confidence values** ✅

---

## 🔧 Fixes Needed

### Fix 1: Extract Real Expression Values

**Script Created**: `extract_realistic_expression_for_ayesha.py`

**What It Does**:
1. Finds TCGA-OV patients with TP53+HRD-high (similar to Ayesha)
2. Extracts their RNA expression data from cBioPortal
3. Calculates median expression for ALL required genes
4. Outputs realistic values for L3_SCENARIO

**Usage**:
```bash
cd therapy_fit_validation/scripts
python extract_realistic_expression_for_ayesha.py \
    --output ../data/ayesha_l3_expression_values.json
```

**Expected Output**:
- ~100+ genes with median expression values
- Organized by pathway
- Format: log2(TPM+1) (as required by ovarian pathway model)

---

### Fix 2: Update L3_SCENARIO with Real Values

**After running extraction script**:

1. Load extracted values:
```python
with open("data/ayesha_l3_expression_values.json") as f:
    expr_data = json.load(f)

L3_SCENARIO = {
    "tumor_context_additions": {
        "expression": expr_data["expression_values"],  # All ~100 genes
        "ca125_value": 2842.0,
        "ca125_units": "U/mL",
        "ca125_date": "2025-11-17"
    }
}
```

2. Update router (`ayesha_therapy_fit.py` lines 98-117)

---

### Fix 3: Update Documentation

**Update `AYESHA_CONSOLIDATED_PLAN.md`**:

**Before**:
```
L2 (Preview):
- Efficacy: ~0.72 (higher due to HRD=52)
- Confidence: ~0.68 (no cap)
```

**After**:
```
L2 (Preview):
- Efficacy: Calculated at runtime (expected higher due to HRD=52)
- Confidence: Calculated at runtime (no cap at L2)
- Scenario: Adds NGS somatic mutations (TP53 p.R273H) + HRD score (52, high)
- Status: ⚠️ PREVIEW - Data needed: NGS + HRD
```

**Or remove specific numbers entirely** and show structure:
```
L2 (Preview):
- Adds: NGS mutations (TP53 p.R273H) + HRD score (52, high) + TMB (25, high)
- Expected impact: Higher PARP/platinum efficacy (HRD-high unlocks better predictions)
- Confidence: No cap (L2 completeness removes 0.6 cap)
- Status: ⚠️ PREVIEW - Data needed: NGS + HRD
```

---

## 📋 Action Items

### Immediate (P0)

1. ✅ **Created extraction script** - `extract_realistic_expression_for_ayesha.py`
2. ⏳ **Run extraction script** - Get real expression values from TCGA-OV
3. ⏳ **Update L3_SCENARIO** - Replace hard-coded values with real medians
4. ⏳ **Update documentation** - Clarify that values are calculated, not hard-coded

### Short-term (P1)

5. ⏳ **Validate scenario realism** - Check that extracted values make biological sense
6. ⏳ **Test L3 predictions** - Verify pathway gates engage with real expression data
7. ⏳ **Update preview_context** - Add note about data source (TCGA-OV median)

---

## 🧪 Validation Plan

### After Fixes Applied

1. **Run L3 analysis**:
```bash
curl -X POST http://127.0.0.1:8000/api/ayesha/therapy-fit/analyze?level=l3
```

2. **Verify**:
   - ✅ Expression data includes all required genes
   - ✅ Ovarian pathway gates engage (check `rationale` for "OVARIAN_PATHWAY_GATES")
   - ✅ Pathway scores are calculated (not zero)
   - ✅ Resistance composite score is computed

3. **Compare L1 vs L2 vs L3**:
   - L1: Should show confidence cap (0.6)
   - L2: Should show higher efficacy (HRD-high helps)
   - L3: Should show pathway-based resistance prediction

---

## 📝 Summary

**What's Hard-Coded**:
- ❌ L3_SCENARIO expression values (~20 genes, estimates)
- ❌ Documentation example values (~0.72, ~0.68)

**What's Calculated**:
- ✅ Efficacy scores (from `EfficacyOrchestrator.predict()`)
- ✅ Confidence scores (with capping based on completeness)
- ✅ Evidence tiers (from literature/ClinVar)
- ✅ Pathway scores (from expression data when available)

**What Needs Fixing**:
1. Extract real expression values from TCGA-OV
2. Update L3_SCENARIO with all required genes
3. Update documentation to clarify calculated vs example values

---

**Status**: 🔍 **REVIEW COMPLETE** - Ready for fixes
