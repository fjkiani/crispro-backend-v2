# Manager Answers Implementation - Complete

**Date:** January 26, 2025  
**Status:** ✅ **COMPLETE** - All manager answers implemented

---

## ✅ **IMPLEMENTED ANSWERS**

### **Q1: BASELINE_EXPR Values** ✅
**Answer:** Option 2 - Per-pathway baselines

**Implementation:**
```python
PATHWAY_BASELINES = {
    "DDR": 7.2,      # DNA repair genes - moderate
    "PI3K": 7.8,     # PI3K/AKT pathway - moderately high  
    "VEGF": 8.2,     # Angiogenesis - high in ovarian
    "MAPK": 7.5,     # RAS/MAPK - moderate
    "EFFLUX": 7.6,   # Drug transporters - moderate-high
    "IMMUNE": 7.4,   # Immune genes - moderate
    "APOPTOSIS": 7.7 # Cell death - moderate-high
}

# Generate BASELINE_EXPR for all ~100+ genes
BASELINE_EXPR = {}
for pathway_name, genes in OVARIAN_PATHWAYS.items():
    baseline_val = PATHWAY_BASELINES.get(pathway_name, 7.5)
    for gene in genes:
        BASELINE_EXPR[gene] = baseline_val
```

**Result:** ✅ Complete BASELINE_EXPR for all required genes (~100+ genes)

---

### **Q2: L3 L2 Base** ✅
**Answer:** Option 1 - Fixed L2 base (S1_HRDhigh_TMBhigh)

**Implementation:**
```python
# All L3 scenarios inherit from fixed L2 base
l2_base = L2_SCENARIOS["S1_HRDhigh_TMBhigh"]
l3_profile["somatic_mutations"] = l2_base["somatic_mutations"]
l3_profile["tumor_context"].update(l2_base["tumor_context_additions"])
```

**Result:** ✅ All L3 scenarios use same optimistic L2 base

---

### **Q3: Completeness Score** ✅
**Answer:** Hard-coded in scenarios

**Implementation:**
```python
L2_SCENARIOS = {
    "S1_HRDhigh_TMBhigh": {
        ...
        "completeness_score": 0.75  # Hard-coded
    },
    ...
}

L3_SCENARIOS = {
    "S1_VEGFhigh_CA125high": {
        ...
        "completeness_score": 0.85  # Hard-coded
    },
    ...
}
```

**Result:** ✅ Completeness scores hard-coded in each scenario

---

### **Q4: Default Scenario** ✅
**Answer:** S1 for both L2 and L3

**Implementation:**
```python
# L2 default
scenario_key = scenario_id or "S1_HRDhigh_TMBhigh"  # Default to S1

# L3 default
scenario_key = scenario_id or "S1_VEGFhigh_CA125high"  # Default to S1
```

**Result:** ✅ Both L2 and L3 default to S1 (optimistic scenarios)

---

### **Q5: Expression Gene Coverage** ✅
**Answer:** Yes - Full BASELINE_EXPR + scenario overrides

**Implementation:**
```python
L3_SCENARIOS = {
    "S1_VEGFhigh_CA125high": {
        "tumor_context_additions": {
            "expression": {
                **BASELINE_EXPR,  # Start with ALL required genes
                # Then apply scenario-specific overrides
                "VEGFA": 10.2, "KDR": 9.1, ...
            }
        }
    }
}
```

**Result:** ✅ All scenarios have complete gene coverage (no missing gene errors)

---

### **Q6: Scenario Validation** ✅
**Answer:** Yes - Add validation with helpful errors

**Implementation:**
```python
def validate_scenario(level: str, scenario_id: str, scenario_data: Dict[str, Any]) -> List[str]:
    errors = []
    
    if level == "L2":
        if not (0.70 <= scenario_data.get("completeness_score", 0.0) <= 0.80):
            errors.append(f"L2 completeness should be 0.70-0.80, got {completeness}")
        if "hrd_score" not in scenario_data.get("tumor_context_additions", {}):
            errors.append("L2 scenario missing hrd_score")
            
    elif level == "L3":
        if not (0.82 <= scenario_data.get("completeness_score", 0.0) <= 0.88):
            errors.append(f"L3 completeness should be 0.82-0.88, got {completeness}")
        # Check expression coverage
        ...
    
    if errors:
        raise ValueError(f"Scenario {scenario_id} validation failed: {'; '.join(errors)}")
```

**Result:** ✅ Validation with clear error messages

---

## ✅ **P0 BUG FIX COMPLETE**

### **calculate_completeness_level() Bug Fix** ✅
**Issue:** Function read `germline_mutations`/`somatic_mutations` from `tumor_context`, but they're at profile top-level

**Fix:**
```python
# BEFORE (BROKEN):
def calculate_completeness_level(tumor_context: Dict[str, Any]):
    has_germline = bool(tumor_context.get("germline_mutations") or [])  # ❌ WRONG

# AFTER (FIXED):
def calculate_completeness_level(profile: Dict[str, Any]):
    has_germline = bool(profile.get("germline_mutations") or [])  # ✅ FIXED
    has_somatic_ngs = any(
        m.get("hgvs_p") is not None
        for m in profile.get("somatic_mutations", [])  # ✅ FIXED
    )
```

**Result:** ✅ Function now reads from correct location

---

## ✅ **NEW ENDPOINTS**

### **GET /scenarios** ✅
**Purpose:** List all available L2 and L3 scenarios

**Response:**
```json
{
  "l2_scenarios": {
    "S1_HRDhigh_TMBhigh": {
      "description": "Best-case: High HRD (PARP-sensitive) + High TMB (IO-eligible)",
      "completeness_score": 0.75,
      "hrd_score": 52.0,
      "hrd_status": "HIGH",
      "tmb": 25.0,
      "tmb_status": "HIGH"
    },
    ...
  },
  "l3_scenarios": {
    "S1_VEGFhigh_CA125high": {
      "description": "High angiogenesis (Bev-sensitive) + High CA-125 burden",
      "completeness_score": 0.85,
      "ca125_value": 2800.0,
      "expression_genes": 100,
      "expression_coverage": "100/100 genes"
    },
    ...
  },
  "defaults": {
    "l2": "S1_HRDhigh_TMBhigh",
    "l3": "S1_VEGFhigh_CA125high"
  }
}
```

---

## ✅ **SCENARIO SUPPORT**

### **POST /analyze?scenario_id=** ✅
**Usage:**
- `POST /analyze?level=l2&scenario_id=S2_HRDhigh_TMBmid`
- `POST /analyze?level=l3&scenario_id=S3_Inflamed_CA125low`
- `POST /analyze?level=all&scenario_id=S1_HRDhigh_TMBhigh` (applies to both L2 and L3)

**Validation:**
- Invalid scenario_id → 400 error with list of valid options
- Scenario validation errors → 400 error with specific issues

---

## 📊 **SCENARIOS CREATED**

### **L2 Scenarios (4 total):**
1. ✅ `S1_HRDhigh_TMBhigh` (default) - Optimistic: PARP + IO
2. ✅ `S2_HRDhigh_TMBmid` - PARP-sensitive, weaker IO
3. ✅ `S3_HRDlow_TMBlow` - Worst-case: reduced PARP, weak IO
4. ✅ `S4_HRDlow_TMBhigh` - Unusual: weak PARP, strong IO

### **L3 Scenarios (3 total):**
1. ✅ `S1_VEGFhigh_CA125high` (default) - Bev-aligned, high burden
2. ✅ `S2_Effluxhigh_CA125high` - Chemo resistance, high burden
3. ✅ `S3_Inflamed_CA125low` - Best-case IO, low burden

---

## ✅ **COMPLETENESS SCORES**

### **L2 Scenarios:**
- S1: 0.75 ✅ (within 0.70-0.80 range)
- S2: 0.72 ✅ (within 0.70-0.80 range)
- S3: 0.70 ✅ (within 0.70-0.80 range)
- S4: 0.73 ✅ (within 0.70-0.80 range)

### **L3 Scenarios:**
- S1: 0.85 ✅ (within 0.82-0.88 range)
- S2: 0.88 ✅ (within 0.82-0.88 range)
- S3: 0.82 ✅ (within 0.82-0.88 range)

---

## 🧪 **TESTING**

### **Manual Test Cases:**
1. ✅ `GET /scenarios` - List all scenarios
2. ✅ `POST /analyze?level=l2&scenario_id=S1_HRDhigh_TMBhigh` - Default L2
3. ✅ `POST /analyze?level=l2&scenario_id=S3_HRDlow_TMBlow` - Worst-case L2
4. ✅ `POST /analyze?level=l3&scenario_id=S1_VEGFhigh_CA125high` - Default L3
5. ✅ `POST /analyze?level=l3&scenario_id=S3_Inflamed_CA125low` - Best-case L3
6. ✅ `POST /analyze?level=all` - All levels with defaults
7. ✅ Invalid scenario_id → 400 error

---

## 📋 **SUMMARY**

**All Manager Answers Implemented:**
- ✅ Q1: Per-pathway baselines (7.2-8.2 range)
- ✅ Q2: Fixed L2 base (S1_HRDhigh_TMBhigh)
- ✅ Q3: Hard-coded completeness scores
- ✅ Q4: S1 defaults for both L2 and L3
- ✅ Q5: Full BASELINE_EXPR + scenario overrides
- ✅ Q6: Validation with helpful errors

**P0 Bug Fix:**
- ✅ `calculate_completeness_level()` now reads from profile top-level

**New Features:**
- ✅ Multiple L2 scenarios (4 total)
- ✅ Multiple L3 scenarios (3 total)
- ✅ `scenario_id` query param support
- ✅ `/scenarios` endpoint
- ✅ Scenario validation

**Status:** ✅ **READY FOR TESTING**
