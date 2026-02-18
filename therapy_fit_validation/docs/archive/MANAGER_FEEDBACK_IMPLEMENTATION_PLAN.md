# Manager Feedback - Implementation Plan

**Date**: January 26, 2025  
**Status**: 📋 **PLAN READY** - Ready to implement

---

## 🎯 Manager's Key Points

### **1. Critical Bug Fix (P0)**
- **Issue**: `calculate_completeness_level()` reads `germline_mutations`/`somatic_mutations` from `tumor_context`, but they're at profile top-level
- **Impact**: Breaks completeness scoring and confidence capping
- **Fix**: Pass full `profile` to function, read from `profile[...]` not `tumor_context[...]`

### **2. Multiple L2 Scenarios (P1)**
- **Current**: Single hard-coded L2_SCENARIO
- **Manager's Approach**: 3-5 scenarios (HRD-high/TMB-high, HRD-high/TMB-low, HRD-low/TMB-low)
- **Selection**: Via `scenario_id` query param

### **3. Multiple L3 Scenarios (P1)**
- **Current**: Single placeholder L3_SCENARIO with incomplete genes
- **Manager's Approach**: 3 scenarios that actually change outcomes (VEGF-high, Efflux-high, Inflamed)
- **Selection**: Via `scenario_id` query param

### **4. Fast Gene Fill (P1)**
- **Current**: Missing ~80+ genes
- **Manager's Approach**: BASELINE_EXPR for all required genes + scenario-specific overrides
- **Result**: Never crashes on missing genes, scenarios reliably shift pathway scores

---

## 🔧 Implementation Plan

### **Phase 1: Critical Bug Fix (P0 - 30 min)**

#### **Fix `calculate_completeness_level()`**

**Current (BROKEN)**:
```python
def calculate_completeness_level(tumor_context: Dict[str, Any]) -> Dict[str, Any]:
    has_germline = bool(tumor_context.get("germline_mutations") or [])  # ❌ WRONG
    has_somatic_ngs = any(
        m.get("hgvs_p") is not None
        for m in tumor_context.get("somatic_mutations", [])  # ❌ WRONG
    )
```

**Fixed**:
```python
def calculate_completeness_level(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Calculate completeness level from full profile (not just tumor_context)."""
    tumor_context = profile.get("tumor_context", {})
    
    # Read mutations from profile top-level (not tumor_context)
    has_germline = bool(profile.get("germline_mutations") or [])  # ✅ FIXED
    has_somatic_ngs = any(
        m.get("hgvs_p") is not None and m.get("hgvs_p") != ""
        for m in profile.get("somatic_mutations", [])  # ✅ FIXED
    )
    
    # Rest of function uses tumor_context for other fields
    has_ihc = bool(tumor_context.get("pd_l1_status") or tumor_context.get("er_status"))
    has_hrd = tumor_context.get("hrd_score") is not None
    has_tmb = tumor_context.get("tmb") is not None
    has_expression = bool(tumor_context.get("expression"))
    has_ca125 = tumor_context.get("ca125_value") is not None
    
    # ... rest of function
```

**Update all call sites**:
- Line 316: `calculate_completeness_level(profile)` (not `profile["tumor_context"]`)
- Line 337: `calculate_completeness_level(AYESHA_BASE_PROFILE)` (not `AYESHA_BASE_PROFILE["tumor_context"]`)

---

### **Phase 2: Multiple L2 Scenarios (P1 - 1 hour)**

#### **Create L2_SCENARIOS Dict**

```python
L2_SCENARIOS = {
    # S1: "Hypermutated + HRD-high" (current optimistic scenario)
    "S1_HRDhigh_TMBhigh": {
        "somatic_mutations": [{
            "gene": "TP53", "hgvs_p": "p.R273H", "hgvs_c": "c.818G>A",
            "chrom": "17", "pos": 7673802, "ref": "G", "alt": "A",
            "consequence": "missense_variant", "source": "IHC_inferred",
            "note": "IHC mutant type → assumed R273H hotspot"
        }],
        "tumor_context_additions": {
            "hrd_score": 52.0, "hrd_status": "HIGH",
            "tmb": 25.0, "tmb_status": "HIGH"
        },
        "description": "Best-case: High HRD (PARP-sensitive) + High TMB (IO-eligible)",
        "completeness_score": 0.75
    },

    # S2: "HRD-high but not hypermutated" (PARP-ish signal, weaker IO)
    "S2_HRDhigh_TMBmid": {
        "somatic_mutations": [{
            "gene": "TP53", "hgvs_p": "p.R273H", "hgvs_c": "c.818G>A",
            "chrom": "17", "pos": 7673802, "ref": "G", "alt": "A",
            "consequence": "missense_variant", "source": "IHC_inferred"
        }],
        "tumor_context_additions": {
            "hrd_score": 48.0, "hrd_status": "HIGH",
            "tmb": 6.0, "tmb_status": "LOW"
        },
        "description": "HRD-high (PARP-sensitive) but TMB-low (weaker IO signal)",
        "completeness_score": 0.72
    },

    # S3: "HRD-low + TMB-low" (worst-case: less PARP sensitivity, weak IO)
    "S3_HRDlow_TMBlow": {
        "somatic_mutations": [{
            "gene": "TP53", "hgvs_p": "p.R273H", "hgvs_c": "c.818G>A",
            "chrom": "17", "pos": 7673802, "ref": "G", "alt": "A",
            "consequence": "missense_variant", "source": "IHC_inferred"
        }],
        "tumor_context_additions": {
            "hrd_score": 18.0, "hrd_status": "LOW",
            "tmb": 3.0, "tmb_status": "LOW"
        },
        "description": "Worst-case: Low HRD (reduced PARP sensitivity) + Low TMB (weak IO)",
        "completeness_score": 0.70
    },

    # S4: "HRD-low + TMB-high" (unusual but possible: weak PARP, strong IO)
    "S4_HRDlow_TMBhigh": {
        "somatic_mutations": [{
            "gene": "TP53", "hgvs_p": "p.R273H", "hgvs_c": "c.818G>A",
            "chrom": "17", "pos": 7673802, "ref": "G", "alt": "A",
            "consequence": "missense_variant", "source": "IHC_inferred"
        }],
        "tumor_context_additions": {
            "hrd_score": 22.0, "hrd_status": "LOW",
            "tmb": 28.0, "tmb_status": "HIGH"
        },
        "description": "Unusual: Low HRD (reduced PARP) but High TMB (strong IO signal)",
        "completeness_score": 0.73
    }
}

# Default scenario (backward compatibility)
L2_SCENARIO = L2_SCENARIOS["S1_HRDhigh_TMBhigh"]
```

#### **Update `/analyze` Endpoint**

```python
@router.post("/analyze")
async def analyze_ayesha_therapy_fit(
    level: Optional[str] = Query("all", ...),
    drug_filter: Optional[str] = Query(None, ...),
    scenario_id: Optional[str] = Query(None, description="L2/L3 scenario ID (e.g., 'S1_HRDhigh_TMBhigh')")
):
    # ... L1 code ...
    
    # L2 Preview (multiple scenarios)
    if level.lower() in ["l2", "all"]:
        # Select scenario
        scenario_key = scenario_id or "S1_HRDhigh_TMBhigh"  # Default to optimistic
        if scenario_key not in L2_SCENARIOS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid L2 scenario_id: {scenario_key}. Valid: {list(L2_SCENARIOS.keys())}"
            )
        
        scenario = L2_SCENARIOS[scenario_key]
        l2_profile = copy.deepcopy(AYESHA_BASE_PROFILE)
        l2_profile["somatic_mutations"] = scenario["somatic_mutations"]
        l2_profile["tumor_context"].update(scenario["tumor_context_additions"])
        l2_profile["tumor_context"]["completeness_score"] = scenario["completeness_score"]
        
        l2_result = await run_therapy_fit_analysis(l2_profile, "L2", is_preview=True)
        l2_result["preview_context"] = {
            "status": "PREVIEW",
            "scenario_id": scenario_key,
            "scenario_description": scenario["description"],
            "message": f"Research preview: {scenario['description']}",
            "data_needed": ["NGS somatic mutations (genomic coordinates)", "HRD score", "TMB score"],
            "scenario_notes": {
                "hrd_score": f"HRD={scenario['tumor_context_additions']['hrd_score']} ({scenario['tumor_context_additions']['hrd_status']})",
                "tmb": f"TMB={scenario['tumor_context_additions']['tmb']} ({scenario['tumor_context_additions']['tmb_status']})",
                "tp53_variant": "TP53 p.R273H inferred from IHC mutant type"
            }
        }
        
        results["l2"] = l2_result
```

---

### **Phase 3: Multiple L3 Scenarios (P1 - 1.5 hours)**

#### **Create BASELINE_EXPR for All Required Genes**

```python
from api.services.efficacy_orchestrator.ovarian_pathway_model import OVARIAN_PATHWAYS

# Baseline expression (log2(TPM+1)) for all required genes
# Use median from TCGA-OV or reasonable defaults
BASELINE_EXPR = {}

# Flatten all pathway genes
all_required_genes = []
for pathway_genes in OVARIAN_PATHWAYS.values():
    all_required_genes.extend(pathway_genes)
all_required_genes = sorted(set(all_required_genes))

# Set baseline (can be replaced with real medians later)
# Typical log2(TPM+1) range: 6-10 for most genes
for gene in all_required_genes:
    # Pathway-specific baselines (can be refined)
    if gene in OVARIAN_PATHWAYS['DDR']:
        BASELINE_EXPR[gene] = 7.5  # DDR genes baseline
    elif gene in OVARIAN_PATHWAYS['PI3K']:
        BASELINE_EXPR[gene] = 8.0  # PI3K genes baseline
    elif gene in OVARIAN_PATHWAYS['VEGF']:
        BASELINE_EXPR[gene] = 8.5  # VEGF genes baseline
    elif gene in OVARIAN_PATHWAYS['MAPK']:
        BASELINE_EXPR[gene] = 7.8  # MAPK genes baseline
    elif gene in OVARIAN_PATHWAYS['EFFLUX']:
        BASELINE_EXPR[gene] = 8.0  # Efflux genes baseline
    else:
        BASELINE_EXPR[gene] = 7.5  # Default
```

#### **Create L3_SCENARIOS with Pathway Tilts**

```python
L3_SCENARIOS = {
    # S1: "High angiogenesis + high burden" (Bev-aligned, worse baseline disease)
    "S1_VEGFhigh_CA125high": {
        "tumor_context_additions": {
            "ca125_value": 2800.0, "ca125_units": "U/mL", "ca125_date": "2025-11-17",
            "expression": {
                **BASELINE_EXPR,  # Start with all required genes
                # Override: Push VEGF pathway up
                "VEGFA": 10.2, "KDR": 9.1, "FLT1": 8.6, "VEGFB": 9.0,
                "ANGPT1": 8.8, "ANGPT2": 9.2, "TEK": 8.5,
                # Moderate efflux
                "ABCB1": 8.7, "ABCC1": 8.1, "ABCG2": 8.3,
                # Modest DDR disruption
                "BRCA1": 7.8, "BRCA2": 7.0, "RAD51C": 6.8, "PALB2": 7.2,
                # Moderately inflamed
                "CD274": 7.8, "CXCL9": 7.2, "GZMB": 7.5
            }
        },
        "description": "High angiogenesis (Bev-sensitive) + High CA-125 burden",
        "completeness_score": 0.85
    },

    # S2: "Efflux-high + high burden" (chemo resistance flavor)
    "S2_Effluxhigh_CA125high": {
        "tumor_context_additions": {
            "ca125_value": 3200.0, "ca125_units": "U/mL", "ca125_date": "2025-11-17",
            "expression": {
                **BASELINE_EXPR,  # Start with all required genes
                # Moderate VEGF
                "VEGFA": 9.2, "KDR": 8.2, "FLT1": 7.8,
                # Push efflux up hard (resistance signal)
                "ABCB1": 10.1, "ABCC1": 9.4, "ABCG2": 9.6,
                "ABCC2": 9.2, "ABCC3": 9.0, "ABCC4": 8.8,
                # DDR more intact (less HRD-like)
                "BRCA1": 8.4, "BRCA2": 7.6, "RAD51C": 7.4, "PALB2": 7.8,
                # Less inflamed
                "CD274": 7.2, "CXCL9": 6.5, "GZMB": 6.7
            }
        },
        "description": "High efflux pumps (chemo resistance) + High CA-125 burden",
        "completeness_score": 0.88
    },

    # S3: "Low burden + inflamed" (best-case for IO-ish, better prognosis)
    "S3_Inflamed_CA125low": {
        "tumor_context_additions": {
            "ca125_value": 180.0, "ca125_units": "U/mL", "ca125_date": "2025-11-17",
            "expression": {
                **BASELINE_EXPR,  # Start with all required genes
                # Moderate VEGF
                "VEGFA": 8.8, "KDR": 8.0, "FLT1": 7.6,
                # Low efflux
                "ABCB1": 7.4, "ABCC1": 7.2, "ABCG2": 7.3,
                # More "HRD-like" (DDR downregulated)
                "BRCA1": 7.2, "BRCA2": 6.6, "RAD51C": 6.4, "PALB2": 6.8,
                "ATM": 7.0, "ATR": 6.9, "CHEK1": 7.1,
                # Push immune activation up
                "CD274": 8.4, "CXCL9": 8.1, "GZMB": 8.0,
                "IFNG": 7.8, "TNF": 7.5
            }
        },
        "description": "Low CA-125 burden + High immune activation (best-case IO scenario)",
        "completeness_score": 0.82
    }
}

# Default scenario (backward compatibility)
L3_SCENARIO = L3_SCENARIOS["S1_VEGFhigh_CA125high"]
```

#### **Update `/analyze` Endpoint for L3**

```python
    # L3 Preview (multiple scenarios)
    if level.lower() in ["l3", "all"]:
        # Select scenario
        scenario_key = scenario_id or "S1_VEGFhigh_CA125high"  # Default
        if scenario_key not in L3_SCENARIOS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid L3 scenario_id: {scenario_key}. Valid: {list(L3_SCENARIOS.keys())}"
            )
        
        scenario = L3_SCENARIOS[scenario_key]
        l3_profile = copy.deepcopy(AYESHA_BASE_PROFILE)
        
        # Add L2 data first (NGS + HRD)
        l2_scenario = L2_SCENARIOS.get("S1_HRDhigh_TMBhigh")  # Use optimistic L2
        l3_profile["somatic_mutations"] = l2_scenario["somatic_mutations"]
        l3_profile["tumor_context"].update(l2_scenario["tumor_context_additions"])
        
        # Add L3 scenario data (expression + CA-125)
        l3_profile["tumor_context"].update(scenario["tumor_context_additions"])
        l3_profile["tumor_context"]["completeness_score"] = scenario["completeness_score"]
        
        l3_result = await run_therapy_fit_analysis(l3_profile, "L3", is_preview=True)
        l3_result["preview_context"] = {
            "status": "PREVIEW",
            "scenario_id": scenario_key,
            "scenario_description": scenario["description"],
            "message": f"Research preview: {scenario['description']}",
            "data_needed": ["RNA expression data", "CA-125 lab values"],
            "scenario_notes": {
                "ca125_value": f"CA-125={scenario['tumor_context_additions']['ca125_value']} U/mL",
                "expression_pathways": "Pathway-specific expression overrides applied",
                "note": "Expression values include all required OVARIAN_PATHWAYS genes"
            }
        }
        
        results["l3"] = l3_result
```

---

### **Phase 4: Add Scenario Listing Endpoint (P2 - 30 min)**

```python
@router.get("/scenarios")
async def list_available_scenarios():
    """List all available L2 and L3 scenarios."""
    return {
        "l2_scenarios": {
            key: {
                "description": scenario["description"],
                "completeness_score": scenario["completeness_score"],
                "tumor_context_additions": {
                    "hrd_score": scenario["tumor_context_additions"].get("hrd_score"),
                    "hrd_status": scenario["tumor_context_additions"].get("hrd_status"),
                    "tmb": scenario["tumor_context_additions"].get("tmb"),
                    "tmb_status": scenario["tumor_context_additions"].get("tmb_status")
                }
            }
            for key, scenario in L2_SCENARIOS.items()
        },
        "l3_scenarios": {
            key: {
                "description": scenario["description"],
                "completeness_score": scenario["completeness_score"],
                "tumor_context_additions": {
                    "ca125_value": scenario["tumor_context_additions"].get("ca125_value"),
                    "expression_genes_count": len(scenario["tumor_context_additions"].get("expression", {}))
                }
            }
            for key, scenario in L3_SCENARIOS.items()
        }
    }
```

---

## 📋 Implementation Checklist

### **P0 - Critical Bug Fix**
- [ ] Fix `calculate_completeness_level()` signature: `(profile)` not `(tumor_context)`
- [ ] Read `germline_mutations` from `profile.get("germline_mutations")`
- [ ] Read `somatic_mutations` from `profile.get("somatic_mutations")`
- [ ] Update all call sites (lines 316, 337)
- [ ] Test completeness calculation with L1/L2/L3 profiles

### **P1 - Multiple Scenarios**
- [ ] Create `BASELINE_EXPR` dict with all required genes (~100+)
- [ ] Create `L2_SCENARIOS` dict (4 scenarios: S1-S4)
- [ ] Create `L3_SCENARIOS` dict (3 scenarios: S1-S3)
- [ ] Update `/analyze` endpoint to accept `scenario_id` query param
- [ ] Add scenario selection logic for L2 and L3
- [ ] Update `preview_context` to include scenario_id and description
- [ ] Add `/scenarios` endpoint to list available scenarios

### **P2 - Testing & Validation**
- [ ] Test each L2 scenario produces different efficacy/confidence
- [ ] Test each L3 scenario produces different pathway scores
- [ ] Verify all required genes present in L3 scenarios (no missing gene errors)
- [ ] Verify completeness scores are correct (0.70-0.80 for L2, 0.82-0.88 for L3)
- [ ] Update documentation with scenario examples

---

## 🎯 Expected Outcomes

### **After Fixes**

**L2 Scenarios**:
- S1 (HRD-high/TMB-high): Highest PARP + IO efficacy
- S2 (HRD-high/TMB-low): High PARP, lower IO
- S3 (HRD-low/TMB-low): Lower PARP, lower IO
- S4 (HRD-low/TMB-high): Lower PARP, higher IO

**L3 Scenarios**:
- S1 (VEGF-high/CA-125-high): Higher Bev efficacy, worse prognosis
- S2 (Efflux-high/CA-125-high): Lower chemo efficacy (resistance), worse prognosis
- S3 (Inflamed/CA-125-low): Higher IO efficacy, better prognosis

**User Experience**:
- Can compare scenarios: `/analyze?level=l2&scenario_id=S1_HRDhigh_TMBhigh` vs `S3_HRDlow_TMBlow`
- See how different biomarker combinations change predictions
- Understand value of different data types

---

## 📝 Files to Modify

1. `api/routers/ayesha_therapy_fit.py`:
   - Fix `calculate_completeness_level()` (lines 141-199)
   - Add `BASELINE_EXPR` (after imports)
   - Replace `L2_SCENARIO` with `L2_SCENARIOS` (lines 72-94)
   - Replace `L3_SCENARIO` with `L3_SCENARIOS` (lines 98-138)
   - Update `/analyze` endpoint (lines 348-450)
   - Add `/scenarios` endpoint (new)

2. `therapy_fit_validation/docs/AYESHA_CONSOLIDATED_PLAN.md`:
   - Update to mention multiple scenarios
   - Add scenario selection examples

---

**Status**: 📋 **READY TO IMPLEMENT** - All fixes identified, plan complete
