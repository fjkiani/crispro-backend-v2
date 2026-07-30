# Ayesha SL Frontend Integration Plan

**Date:** January 26, 2025  
**Status:** 🔄 **AUDIT COMPLETE - IMPLEMENTATION PLAN READY**

---

## 🎯 **OBJECTIVES**

1. **Bring SL live for Ayesha on frontend** with full evidence/insights
2. **Remove hard-coded values** from SyntheticLethality components
3. **Fix empty insights** (all 0.0) - ensure insights bundle is called
4. **Show S/P/E benefits of L1 treatment** vs not having it
5. **Wire SL results from WIWFM** into frontend components dynamically

---

## 🔍 **AUDIT FINDINGS**

### **Issue 1: Empty Insights (0.0)**

**Root Cause:**
- `orchestrator.py` line 198: Insights bundle only called if `primary_gene`, `primary_variant`, and `hgvs_p` are all present
- Ayesha's mutations: MBD4 has `hgvs_p` but may lack full genomic coordinates
- TP53: IHC-only evidence, no `hgvs_p` → insights bundle skipped

**Fix Required:**
- Call insights bundle for ALL mutations (not just primary)
- Fallback to gene-level insights if `hgvs_p` missing
- Ensure insights are populated even with partial mutation data

### **Issue 2: Hard-Coded SL Components**

**Found in:**
- `useSyntheticLethality.js` lines 280-369: Hard-coded therapy recommendations
- `SyntheticLethalityCard.jsx` line 69: Hard-coded MBD4+TP53 check
- `useSyntheticLethality.js` lines 190-225: Hard-coded pathway impact logic

**Fix Required:**
- Replace hard-coded recommendations with actual SL API results
- Use SL results from WIWFM response (`provenance.synthetic_lethality`)
- Remove hard-coded pathway mappings

### **Issue 3: Ayesha Orchestrator Line 78-79**

**Status:** ✅ **NOT STUCK** - Just a comment in capabilities list
- Line 78: `"wiwfm_evo2_powered",`
- Line 79: Empty line (comment continuation)
- **Action:** No fix needed, but ensure SL is enabled in WIWFM call

### **Issue 4: SOC L1 Treatment S/P/E**

**Current State:**
- SOC recommendation shows NCCN-aligned regimen
- **Missing:** S/P/E analysis of L1 treatment benefits
- **Missing:** Comparison of "with L1" vs "without L1" outcomes

**Fix Required:**
- Run S/P/E analysis on SOC drugs (Carboplatin + Paclitaxel + Bevacizumab)
- Show confidence scores, evidence tiers, pathway alignment
- Display "Treatment Benefit" card showing why L1 works

---

## 📋 **IMPLEMENTATION PLAN**

### **Phase 1: Fix Insights Bundle (Backend)**

**File:** `orchestrator.py`

**Changes:**
1. **Call insights for ALL mutations** (not just primary)
2. **Aggregate insights** across all mutations
3. **Fallback logic** for mutations without full coordinates

```python
# Current (line 198):
if (not fast_mode) and primary_gene and primary_variant and hgvs_p:
    insights = await bundle_insights(request.api_base, primary_gene, primary_variant, hgvs_p)

# New:
if not fast_mode:
    # Call insights for all mutations with hgvs_p
    insights_tasks = []
    for mut in request.mutations:
        if mut.get("hgvs_p") and mut.get("gene"):
            insights_tasks.append(
                bundle_insights(request.api_base, mut["gene"], mut, mut["hgvs_p"])
            )
    
    if insights_tasks:
        insights_results = await asyncio.gather(*insights_tasks, return_exceptions=True)
        # Aggregate insights (max of each component)
        insights = aggregate_insights(insights_results)
    else:
        # Fallback: Gene-level insights if no hgvs_p
        insights = await bundle_gene_level_insights(request.api_base, primary_gene)
```

**Expected Result:**
- Insights populated even with partial mutation data
- Functionality, chromatin, essentiality, regulatory scores > 0.0

---

### **Phase 2: Enable SL in Ayesha Orchestrator (Backend)**

**File:** `drug_efficacy_service.py`

**Changes:**
1. **Ensure SL is enabled** in WIWFM call
2. **Pass SL results** to frontend response

```python
# Line 68-84: Add SL option
payload = {
    "mutations": somatic_mutations,
    "disease": "ovarian_cancer_hgs",
    "patient_context": {
        "germline_status": request.germline_status,
        "tumor_context": tumor_context
    },
    "options": {
        "include_synthetic_lethality": True,  # NEW: Enable SL
        "include_evidence": True,  # NEW: Enable full evidence
        "include_insights": True  # NEW: Ensure insights are called
    }
}
```

**Expected Result:**
- SL analysis runs automatically for Ayesha
- SL results included in WIWFM response

---

### **Phase 3: Remove Hard-Coded SL Logic (Frontend)**

**Files:**
- `useSyntheticLethality.js` (lines 280-369)
- `SyntheticLethalityCard.jsx` (line 69)

**Changes:**

#### **3.1: Update useSyntheticLethality.js**

**Remove:**
- `generateTherapyRecommendations()` function (hard-coded)
- `analyzePathways()` hard-coded logic
- `getPathwayImpact()` hard-coded mappings

**Replace with:**
- Extract SL results from WIWFM response
- Use actual `recommended_drugs` from SL API
- Use actual `broken_pathways` and `essential_pathways` from SL API

#### **3.2: Update SyntheticLethalityCard.jsx**

**Remove:**
- Line 69: Hard-coded `isMbd4Tp53` check
- Hard-coded PARP filtering logic

**Replace with:**
- Dynamic SL detection from API results
- Use actual drug recommendations from SL API

---

### **Phase 4: Wire SL Results to Frontend (Frontend)**

**File:** `AyeshaCompleteCare.jsx`

**Changes:**
1. **Extract SL results** from WIWFM response
2. **Pass to SyntheticLethalityCard** component
3. **Display SL analysis** prominently

```javascript
// Extract SL from WIWFM provenance
const slResult = result?.wiwfm?.provenance?.synthetic_lethality;

// Display SL card
{slResult && (
  <Box sx={{ mb: 3 }}>
    <SyntheticLethalityCard 
      slResult={slResult}
      wiwfmDrugs={result?.wiwfm?.drugs} // Pass WIWFM drugs for comparison
    />
  </Box>
)}
```

---

### **Phase 5: SOC L1 Treatment S/P/E Analysis (Backend + Frontend)**

**Goal:** Show S/P/E benefits of current L1 treatment

**Backend Changes:**
1. **New endpoint:** `/api/ayesha/soc_spe_analysis`
2. **Input:** SOC regimen (Carboplatin + Paclitaxel + Bevacizumab)
3. **Output:** S/P/E scores, confidence, evidence tiers, pathway alignment

**Frontend Changes:**
1. **New component:** `SOCSPEAnalysisCard.jsx`
2. **Display:**
   - S/P/E breakdown for each SOC drug
   - Confidence scores and evidence tiers
   - Pathway alignment visualization
   - "Treatment Benefit" explanation

**Expected Output:**
```
SOC Treatment S/P/E Analysis:
- Carboplatin: Confidence 0.85 (Supported tier)
  - Sequence: 0.90 (TP53 disruption)
  - Pathway: 1.0 (DDR pathway alignment)
  - Evidence: 0.75 (NCCN Cat 1, multiple RCTs)
  - Rationale: "DNA crosslinks require HR for repair → high efficacy in HR-deficient tumors"

- Paclitaxel: Confidence 0.78 (Consider tier)
  - Sequence: 0.85
  - Pathway: 0.9 (Cell cycle pathway)
  - Evidence: 0.70
  - Rationale: "Microtubule stabilization → mitotic arrest → cell death"

- Bevacizumab: Confidence 0.82 (Supported tier)
  - Sequence: 0.80
  - Pathway: 1.0 (VEGF pathway alignment)
  - Evidence: 0.85 (GOG-218, ICON7)
  - Rationale: "Anti-angiogenic → reduces ascites/peritoneal disease"
```

---

## 🧪 **TESTING PLAN**

### **Test 1: Insights Bundle Fix**
```bash
# Test with Ayesha's mutations (MBD4 + TP53)
curl -X POST http://127.0.0.1:8000/api/efficacy/predict \
  -H 'Content-Type: application/json' \
  -d '{
    "mutations": [
      {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"},
      {"gene": "TP53", "consequence": "missense_variant"}
    ],
    "disease": "ovarian_cancer",
    "options": {"include_insights": true}
  }'

# Expected: insights.functionality > 0.0, insights.essentiality > 0.0
```

### **Test 2: SL Integration**
```bash
# Test SL in WIWFM
curl -X POST http://127.0.0.1:8000/api/ayesha/complete_care_v2 \
  -H 'Content-Type: application/json' \
  -d '{
    "include_wiwfm": true,
    "germline_status": "positive",
    "tumor_context": {
      "somatic_mutations": [
        {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54"},
        {"gene": "TP53", "consequence": "missense_variant"}
      ]
    }
  }'

# Expected: wiwfm.provenance.synthetic_lethality.detected = true
# Expected: wiwfm.drugs with SL-Detected badges
```

### **Test 3: Frontend Display**
1. Navigate to `/ayesha-complete-care`
2. Verify SL card displays with real data (not hard-coded)
3. Verify insights chips show non-zero values
4. Verify SOC S/P/E analysis displays

---

## 📊 **EXPECTED OUTCOMES**

### **For Ayesha When She Logs In:**

1. **SL Analysis Card:**
   - ✅ "Synthetic Lethality Detected: MBD4 + TP53"
   - ✅ Top 3 PARP inhibitors with confidence scores
   - ✅ Essentiality scores for MBD4 and TP53
   - ✅ Broken pathways (BER) and essential pathways (HR)
   - ✅ Dynamic drug recommendations (not hard-coded)

2. **Insights Chips:**
   - ✅ Functionality: 0.6+ (MBD4 frameshift impact)
   - ✅ Essentiality: 0.5+ (TP53 dependency)
   - ✅ Regulatory: 0.3+ (if applicable)
   - ✅ Chromatin: 0.4+ (if applicable)

3. **SOC L1 Treatment Analysis:**
   - ✅ S/P/E breakdown for Carboplatin + Paclitaxel + Bevacizumab
   - ✅ Confidence scores (0.78-0.85)
   - ✅ Evidence tiers (Supported/Consider)
   - ✅ Pathway alignment visualization
   - ✅ "Why This Treatment Works" explanation

4. **WIWFM Drug Rankings:**
   - ✅ PARP inhibitors ranked #1-3 with SL-Detected badges
   - ✅ SL rationale in drug recommendations
   - ✅ SL boost applied (+0.14 confidence)

---

## ⚠️ **KNOWN LIMITATIONS**

1. **TP53 IHC-only:** No genomic coordinates → insights may be limited
2. **MBD4 coordinates:** May need to infer from `hgvs_p` if missing
3. **SOC S/P/E:** Requires running efficacy analysis on SOC drugs (new endpoint)

---

## 🚀 **IMPLEMENTATION ORDER**

1. **P0: Fix Insights Bundle** (Backend) - 1 hour
2. **P0: Enable SL in Ayesha Orchestrator** (Backend) - 30 min
3. **P1: Remove Hard-Coded SL Logic** (Frontend) - 2 hours
4. **P1: Wire SL to Frontend** (Frontend) - 1 hour
5. **P2: SOC L1 S/P/E Analysis** (Backend + Frontend) - 3 hours

**Total Estimated Time:** 7.5 hours

---

## ✅ **SUCCESS CRITERIA**

1. ✅ Insights populated (functionality, chromatin, essentiality, regulatory > 0.0)
2. ✅ SL results displayed dynamically (no hard-coded values)
3. ✅ SL-Detected badges on PARP inhibitors in WIWFM
4. ✅ SOC L1 treatment shows S/P/E breakdown
5. ✅ All components use real API data (no mocks)

---

**Status:** Ready for implementation
