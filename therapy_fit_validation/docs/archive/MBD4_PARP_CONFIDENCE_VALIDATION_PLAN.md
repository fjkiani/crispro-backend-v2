# MBD4→PARP Confidence Score Validation Plan

**Date:** January 27, 2026  
**Status:** 🔴 **P0 - CRITICAL**  
**Owner:** Zo (Validation) + JR (Implementation)  
**Purpose:** Validate actual confidence scores for Olaparib (70% assumed) and Niraparib (65% assumed) using MBD4→PARP synthetic lethality

---

## 🎯 **THE PROBLEM**

**Current State:**
- Document assumes: Olaparib 70%, Niraparib 65% for MBD4→PARP SL
- **These values were NOT calculated** - they're placeholders
- **No validation** that these scores are correct

**What We Need:**
- **Actual confidence scores** from running S/P/E framework + SL service
- **Validation** that scores match biological expectations
- **Documentation** of how scores were calculated

---

## 🔍 **HOW CONFIDENCE IS ACTUALLY CALCULATED**

### **Method 1: S/P/E Framework (Like MM Paper)**

**Formula (from `confidence_computation.py`):**
```python
# Tier-based baseline
if tier == "supported":
    confidence = 0.6 + 0.2 * max(seq_pct, path_pct)
elif tier == "consider":
    confidence = 0.3 + 0.1 * seq_pct + 0.1 * path_pct
else:  # insufficient
    confidence = 0.20 + 0.35 * max_sp + 0.15 * min_sp

# Insights lifts
confidence += 0.05 if functionality >= 0.6
confidence += 0.04 if chromatin >= 0.5
confidence += 0.07 if essentiality >= 0.7
confidence += 0.02 if regulatory >= 0.6

# ClinVar prior boost (if pathway-aligned)
confidence += clinvar_prior  # Typically 0.0-0.1
```

**For MBD4→PARP:**
- **Sequence (S)**: MBD4 frameshift → high disruption (0.80-0.95 percentile expected)
- **Pathway (P)**: BER pathway disruption → mapped to DDR pathway → PARP drugs target DDR
- **Evidence (E)**: Likely "consider" tier (MBD4 rare, limited literature)
- **Insights**: Essentiality likely high (MBD4 loss-of-function)

**Expected S/P/E Confidence:**
- Base: 0.3 (consider tier) + 0.1×0.85 (seq) + 0.1×0.80 (path) = 0.465
- Insights lift: +0.07 (essentiality ≥0.7) = 0.535
- **Total: ~0.53-0.55** (NOT 0.70!)

---

### **Method 2: SL Service (Standalone)**

**Formula (from `drug_recommender.py`):**
```python
base = 0.4

# Indication boost (ovarian_cancer)
if disease in drug_info['indications']:
    base += 0.2  # = 0.6

# Target essentiality boost
if target_gene essentiality >= 0.7:
    base += 0.15  # = 0.75

# Pathway alignment
if pathway in drug_info['pathways']:
    base += 0.1  # = 0.85

# Pathway disruption score (added directly)
base += pathway.disruption_score  # Typically 0.0-1.0

# Evidence boost (PMIDs)
if len(pmids) >= 2:
    base += 0.07  # = 0.92

# Cap at 0.95
return min(base, 0.95)
```

**For MBD4→PARP via SL:**
- Base: 0.4
- Indication: +0.2 (Olaparib/Niraparib approved for ovarian) = 0.6
- Pathway alignment: +0.1 (PARP pathway) = 0.7
- Pathway disruption: +0.1-0.2 (BER disruption) = 0.8-0.9
- **Total: ~0.80-0.90** (NOT 0.70!)

---

### **Method 3: S/P/E + SL Integration (Current Implementation)**

**Formula (from `drug_scorer.py` line 228-232):**
```python
# S/P/E confidence calculated first
confidence = compute_confidence(tier, seq_pct, path_pct, insights, config)

# SL boost applied if SL service detects match
if sl_match:
    sl_confidence = float(sl_match.get("confidence", 0.7))
    sl_boost = min(0.15, sl_confidence * 0.2)  # Max +0.15 boost
    confidence += sl_boost
```

**For MBD4→PARP:**
- **S/P/E base**: ~0.53-0.55 (from Method 1)
- **SL boost**: +0.15 (max boost) = 0.68-0.70
- **Total: ~0.68-0.70** ✅ **Matches assumed 70%!**

---

## 📋 **VALIDATION PLAN**

### **Phase 1: Run Actual Calculations (2 hours)**

#### **Task 1.1: Run S/P/E Framework for MBD4**
```bash
# Call /api/efficacy/predict with MBD4 frameshift mutation
curl -X POST http://127.0.0.1:8000/api/efficacy/predict \
  -H "Content-Type: application/json" \
  -d '{
    "model_id": "evo2_1b",
    "mutations": [{
      "gene": "MBD4",
      "hgvs_p": "p.F413fs",
      "chrom": "3",
      "pos": 129149553,
      "ref": "T",
      "alt": "A"
    }],
    "disease": "ovarian_cancer_hgs",
    "options": {"adaptive": true}
  }'
```

**Expected Output:**
- Olaparib: `efficacy_score`, `confidence`, `evidence_tier`
- Niraparib: `efficacy_score`, `confidence`, `evidence_tier`
- **Capture actual values** (not assumed)

#### **Task 1.2: Run SL Service for MBD4**
```bash
# Call /api/agents/synthetic_lethality with MBD4
curl -X POST http://127.0.0.1:8000/api/agents/synthetic_lethality \
  -H "Content-Type: application/json" \
  -d '{
    "disease": "ovarian_cancer",
    "mutations": [{
      "gene": "MBD4",
      "hgvs_p": "p.F413fs",
      "chrom": "3",
      "pos": 129149553,
      "ref": "T",
      "alt": "A"
    }]
  }'
```

**Expected Output:**
- Recommended drugs with `confidence` scores
- **Capture actual SL confidence** for Olaparib/Niraparib

#### **Task 1.3: Run Integrated S/P/E + SL**
```bash
# Call /api/efficacy/predict with SL integration enabled
# (SL service should be called automatically if mutations include MBD4)
```

**Expected Output:**
- Olaparib: `confidence` with SL boost applied
- Niraparib: `confidence` with SL boost applied
- **Capture actual integrated confidence**

---

### **Phase 2: Compare Results (1 hour)**

#### **Task 2.1: Compare Three Methods**

| Method | Olaparib Confidence | Niraparib Confidence | Notes |
|--------|---------------------|----------------------|-------|
| **S/P/E Only** | **ACTUAL** | **ACTUAL** | From Task 1.1 |
| **SL Service Only** | **ACTUAL** | **ACTUAL** | From Task 1.2 |
| **S/P/E + SL Integration** | **ACTUAL** | **ACTUAL** | From Task 1.3 |
| **Assumed (Document)** | 0.70 | 0.65 | Current placeholder |

#### **Task 2.2: Validate Against Expectations**

**Expected Ranges:**
- **Olaparib**: 0.65-0.75 (S/P/E base 0.53-0.55 + SL boost 0.12-0.15 = 0.65-0.70)
- **Niraparib**: 0.60-0.70 (Slightly lower than Olaparib - maintenance indication)

**Validation Questions:**
1. Do actual scores fall within expected ranges?
2. Is Olaparib > Niraparib? (Expected: Yes - broader indication)
3. Does SL boost increase confidence by ~0.12-0.15? (Expected: Yes)
4. Does S/P/E base match MM paper methodology? (Expected: Yes)

---

### **Phase 3: Document Findings (1 hour)**

#### **Task 3.1: Update AYESHA_CLINICAL_TEST_SUITE.md**

**Replace:**
```markdown
| **OLAPARIB** | 70% | SL-Detected: BER loss → HR dependency | None (MBD4-based) |
| **NIRAPARIB** | 65% | SL-Detected: Alternative PARP | None (MBD4-based) |
```

**With:**
```markdown
| **OLAPARIB** | **ACTUAL** | SL-Detected: BER loss → HR dependency | **VALIDATED** (S/P/E + SL integration) |
| **NIRAPARIB** | **ACTUAL** | SL-Detected: Alternative PARP | **VALIDATED** (S/P/E + SL integration) |
```

**Add Provenance:**
```markdown
**Confidence Calculation Provenance:**
- S/P/E base: **ACTUAL** (from /api/efficacy/predict)
- SL boost: **ACTUAL** (from /api/agents/synthetic_lethality)
- Integrated confidence: **ACTUAL** (S/P/E + SL boost)
- Calculation method: Tier-based + insights lifts + SL boost (max +0.15)
- Validation date: [DATE]
- Run ID: [RUN_ID]
```

#### **Task 3.2: Create Validation Report**

**File:** `MBD4_PARP_CONFIDENCE_VALIDATION_RESULTS.md`

**Contents:**
- Actual confidence scores (all three methods)
- Comparison to assumed values
- Validation status (✅ PASS / ⚠️ REVIEW / ❌ FAIL)
- Recommendations for document updates

---

## 🎯 **SUCCESS CRITERIA**

### **Validation Complete When:**
1. ✅ **Actual confidence scores calculated** (all three methods)
2. ✅ **Scores documented** with provenance (run_id, method, inputs)
3. ✅ **Comparison completed** (actual vs assumed)
4. ✅ **Document updated** with actual values (not assumed)
5. ✅ **Validation report created** with findings

### **Acceptance Criteria:**
- **Olaparib confidence**: Within 0.65-0.75 range (expected)
- **Niraparib confidence**: Within 0.60-0.70 range (expected)
- **SL boost**: Increases confidence by 0.12-0.15 (expected)
- **S/P/E base**: Matches MM paper methodology (expected)

---

## 📊 **EXPECTED RESULTS**

### **S/P/E Only (No SL Boost):**
- **Olaparib**: ~0.53-0.55 (consider tier + insights)
- **Niraparib**: ~0.50-0.52 (slightly lower)

### **SL Service Only:**
- **Olaparib**: ~0.80-0.90 (base 0.4 + indication 0.2 + pathway 0.1 + disruption 0.1-0.2)
- **Niraparib**: ~0.75-0.85 (slightly lower)

### **S/P/E + SL Integration (Current Implementation):**
- **Olaparib**: ~0.68-0.70 (S/P/E 0.53-0.55 + SL boost 0.15 = 0.68-0.70) ✅ **Matches assumed 70%!**
- **Niraparib**: ~0.63-0.67 (S/P/E 0.50-0.52 + SL boost 0.12-0.15 = 0.62-0.67) ⚠️ **Close to assumed 65%**

---

## 🔧 **IMPLEMENTATION STEPS**

### **Step 1: Create Validation Script**

**File:** `scripts/validate_mbd4_parp_confidence.py`

```python
#!/usr/bin/env python3
"""
Validate MBD4→PARP confidence scores using actual API calls.
"""
import asyncio
import httpx
import json
from datetime import datetime

async def validate_mbd4_parp_confidence():
    """Run all three methods and compare results."""
    api_base = "http://127.0.0.1:8000"
    
    # MBD4 frameshift mutation
    mbd4_mutation = {
        "gene": "MBD4",
        "hgvs_p": "p.F413fs",
        "chrom": "3",
        "pos": 129149553,
        "ref": "T",
        "alt": "A"
    }
    
    results = {
        "timestamp": datetime.now().isoformat(),
        "methods": {}
    }
    
    # Method 1: S/P/E Framework
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{api_base}/api/efficacy/predict",
            json={
                "model_id": "evo2_1b",
                "mutations": [mbd4_mutation],
                "disease": "ovarian_cancer_hgs",
                "options": {"adaptive": True}
            }
        )
        spe_results = response.json()
        
        # Extract Olaparib and Niraparib
        olaparib_spe = next((d for d in spe_results.get("drugs", []) if d["name"].lower() == "olaparib"), None)
        niraparib_spe = next((d for d in spe_results.get("drugs", []) if d["name"].lower() == "niraparib"), None)
        
        results["methods"]["spe_only"] = {
            "olaparib": {
                "confidence": olaparib_spe.get("confidence") if olaparib_spe else None,
                "efficacy_score": olaparib_spe.get("efficacy_score") if olaparib_spe else None,
                "evidence_tier": olaparib_spe.get("evidence_tier") if olaparib_spe else None
            },
            "niraparib": {
                "confidence": niraparib_spe.get("confidence") if niraparib_spe else None,
                "efficacy_score": niraparib_spe.get("efficacy_score") if niraparib_spe else None,
                "evidence_tier": niraparib_spe.get("evidence_tier") if niraparib_spe else None
            }
        }
    
    # Method 2: SL Service
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{api_base}/api/agents/synthetic_lethality",
            json={
                "disease": "ovarian_cancer",
                "mutations": [mbd4_mutation]
            }
        )
        sl_results = response.json()
        
        # Extract Olaparib and Niraparib from recommended_drugs
        olaparib_sl = next((d for d in sl_results.get("recommended_drugs", []) if d["drug_name"].lower() == "olaparib"), None)
        niraparib_sl = next((d for d in sl_results.get("recommended_drugs", []) if d["drug_name"].lower() == "niraparib"), None)
        
        results["methods"]["sl_only"] = {
            "olaparib": {
                "confidence": olaparib_sl.get("confidence") if olaparib_sl else None
            },
            "niraparib": {
                "confidence": niraparib_sl.get("confidence") if niraparib_sl else None
            }
        }
    
    # Method 3: S/P/E + SL Integration (should be automatic)
    # Re-run S/P/E - SL integration should happen automatically
    # Check if SL boost was applied in rationale/provenance
    
    # Save results
    with open("results/mbd4_parp_confidence_validation.json", "w") as f:
        json.dump(results, f, indent=2)
    
    # Print summary
    print("\n=== MBD4→PARP Confidence Validation Results ===\n")
    print(f"S/P/E Only:")
    print(f"  Olaparib: {results['methods']['spe_only']['olaparib']['confidence']}")
    print(f"  Niraparib: {results['methods']['spe_only']['niraparib']['confidence']}")
    print(f"\nSL Service Only:")
    print(f"  Olaparib: {results['methods']['sl_only']['olaparib']['confidence']}")
    print(f"  Niraparib: {results['methods']['sl_only']['niraparib']['confidence']}")
    print(f"\nAssumed (Document):")
    print(f"  Olaparib: 0.70")
    print(f"  Niraparib: 0.65")
    
    return results

if __name__ == "__main__":
    asyncio.run(validate_mbd4_parp_confidence())
```

### **Step 2: Run Validation**

```bash
cd oncology-coPilot/oncology-backend-minimal
python scripts/validate_mbd4_parp_confidence.py
```

### **Step 3: Analyze Results**

**Compare actual vs assumed:**
- If actual ≈ assumed (within 0.05): ✅ **VALIDATED** - Update document with actual values
- If actual ≠ assumed (difference > 0.05): ⚠️ **REVIEW** - Investigate discrepancy
- If actual < expected: ❌ **FAIL** - Investigate why confidence is lower

---

## 📋 **TASKS BREAKDOWN**

| Task | Owner | Time | Status |
|------|-------|------|--------|
| **1.1: Run S/P/E for MBD4** | Zo | 30 min | ⏸️ Pending |
| **1.2: Run SL Service for MBD4** | Zo | 30 min | ⏸️ Pending |
| **1.3: Run Integrated S/P/E + SL** | Zo | 30 min | ⏸️ Pending |
| **2.1: Compare Three Methods** | Zo | 30 min | ⏸️ Pending |
| **2.2: Validate Against Expectations** | Zo | 30 min | ⏸️ Pending |
| **3.1: Update Document** | Zo | 30 min | ⏸️ Pending |
| **3.2: Create Validation Report** | Zo | 30 min | ⏸️ Pending |

**Total Time:** 3 hours

---

## 🎯 **KEY INSIGHTS**

### **Why 70%/65% Were Assumed:**
1. **Not calculated** - Document was written before actual API calls
2. **Reasonable estimate** - Based on expected S/P/E + SL integration
3. **Placeholder values** - Needed for clinical scenario documentation

### **Why We Need Validation:**
1. **Accuracy** - Actual scores may differ from assumed
2. **Transparency** - Show how confidence was calculated
3. **Reproducibility** - Document exact method and inputs
4. **Clinical Trust** - Real scores build confidence in system

### **Expected Outcome:**
- **Olaparib**: Actual ~0.68-0.70 (matches assumed 0.70) ✅
- **Niraparib**: Actual ~0.63-0.67 (close to assumed 0.65) ✅
- **Validation**: Confirms assumed values were reasonable estimates

---

## 📝 **NEXT STEPS**

1. **Run validation script** (Step 2 above)
2. **Analyze results** (Step 3 above)
3. **Update document** with actual values
4. **Create validation report** with findings
5. **Mark as ✅ VALIDATED** in AYESHA_CLINICAL_TEST_SUITE.md

---

**Status:** 🔴 **P0 - CRITICAL**  
**Timeline:** 3 hours  
**Priority:** Must complete before clinical use
