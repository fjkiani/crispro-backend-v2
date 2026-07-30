# Therapy Fit RNA Expression Data: Rationale & Agent Prompt

## 1. What Do We Need This For?

### The Problem
**Current AUROC: 0.5325** (near-random performance, p=0.818, not significant)

The Therapy Fit model has a **validated ovarian pathway resistance prediction model** (GSE165897, AUC=0.750) that requires RNA expression data to function. Without it:
- Pathway-based resistance prediction is **skipped**
- Model falls back to mutation-only logic (weak signal)
- AUROC remains near random (0.53)

### The Solution
Adding RNA expression data for ~100 genes across 5 pathways enables:
- **Pathway-based resistance prediction** (GSE165897 model)
- **Composite resistance scoring** (validated ρ=-0.674, p=0.023)
- **Expected AUROC improvement**: 0.53 → >0.60

---

## 2. What Are We Trying to Prove?

### Primary Goal
**Prove that pathway-based resistance prediction improves platinum response prediction in ovarian cancer**

### Specific Claims
1. **Pathway Gates Work**: When RNA expression is available, ovarian pathway gates engage and improve predictions
2. **Validated Model Applies**: The GSE165897 model (AUC=0.750) works on TCGA-OV data
3. **Signal Exists**: With expression data, AUROC improves from near-random (0.53) to clinically meaningful (>0.60)

### What We're NOT Proving
- ❌ Clinical utility (needs prospective validation)
- ❌ Treatment selection benefit (needs RCT)
- ❌ Improved patient outcomes (needs longitudinal follow-up)

### What We ARE Proving
- ✅ Pathway-based prediction improves AUROC
- ✅ Expression data unlocks validated resistance signals
- ✅ Model architecture works as designed

---

## 3. How Would This Help Ayesha?

### For Ayesha (Clinical/Research Context)
1. **Validates the Model**: Proves Therapy Fit works for ovarian cancer with real TCGA data
2. **Enables Clinical Use**: Once validated, Ayesha can use Therapy Fit for ovarian cancer patients with confidence
3. **Unlocks Pathway Insights**: Expression data reveals pathway-level resistance mechanisms (DDR, PI3K, VEGF)
4. **Improves Predictions**: Better AUROC → better treatment recommendations → better patient outcomes

### For the Project
1. **Completes Validation**: Finishes the TCGA-OV validation that's been partially done
2. **Proves Architecture**: Demonstrates that pathway gates work as designed
3. **Enables Production**: Moves Therapy Fit closer to production-ready status

---

## 4. Full Agent Prompt for Data Extraction

```
MISSION: Extract RNA expression data for TCGA-OV ovarian cancer patients

CONTEXT:
- We're validating Therapy Fit model for ovarian cancer platinum response prediction
- Current AUROC is 0.53 (near-random) because pathway gates need RNA expression data
- Adding expression data should improve AUROC to >0.60

DATA SOURCE:
- Study: ov_tcga (TCGA Ovarian Cancer) in cBioPortal
- Use cBioPortal MCP server: tools/cbioportal-mcp/cbioportal_mcp/
- Alternative: TCGA GDC Data Portal or pre-computed expression matrices

REQUIRED DATA:
1. Patient IDs: Match to existing cohort in tcga_ov_469_runner_contract.json
2. Expression Values: RNA-seq expression (TPM or FPKM) for ~100 genes
3. Genes Required: See RNA_EXPRESSION_DATA_SPEC.md for full list (5 pathways: DDR, PI3K, VEGF, MAPK, EFFLUX)
4. Format: JSON with patient_id → {gene: expression_value, ...}

OUTPUT FORMAT:
{
  "TCGA-XX-XXXX": {
    "BRCA1": 2.3,
    "BRCA2": 1.8,
    "RAD51C": 0.9,
    "PIK3CA": 1.2,
    // ... all ~100 genes across 5 pathways
  },
  // ... all patients in cohort
}

INTEGRATION:
- Add to tcga_ov_469_runner_contract.json under biomarkers.expression
- Code already wired: validate_therapy_fit_tcga_ov_platinum.py lines 408-414
- Expected impact: AUROC 0.53 → >0.60

STEPS:
1. Connect to cBioPortal API (study: ov_tcga)
2. Find RNA-seq molecular profile (look for "rna_seq" or "mrna" in profile name)
3. For each patient in cohort, fetch expression values for required genes
4. Map gene IDs (Entrez/Ensembl) to HUGO symbols
5. Output JSON matching patient IDs in cohort

VALIDATION:
- Check that all ~100 genes are present (or as many as available)
- Verify patient IDs match cohort
- Confirm expression values are numeric (TPM/FPKM, not log-transformed OK)
```

---

## 5. Have We Tried the Tools?

### Status: NOT YET TESTED

**Available Tools**:
1. ✅ `tools/cbioportal-mcp/cbioportal_mcp/` - cBioPortal MCP server
2. ✅ `scripts/data_acquisition/mcp_servers/BioMed-MCP/` - BioMed MCP server
3. ❌ Direct cBioPortal API calls (via httpx)

**What Needs Testing**:
1. **cBioPortal MCP**: Can we fetch molecular profiles for `ov_tcga`?
2. **Expression Data**: Can we get RNA-seq expression values for specific genes?
3. **Patient Mapping**: Can we match TCGA patient IDs to our cohort?

**Next Steps**:
1. Test cBioPortal MCP connection
2. List molecular profiles for `ov_tcga` study
3. Find RNA-seq expression profile
4. Fetch expression data for sample patients
5. Validate format and integration

---

## 6. Expected Workflow

### Phase 1: Data Extraction (Agent Task)
```
Agent → cBioPortal MCP → RNA-seq expression → JSON output
```

### Phase 2: Integration (Code Already Ready)
```python
# In convert_tcga_ov_469_to_runner_contract.py
biomarkers["expression"] = extracted_expression_data

# In validate_therapy_fit_tcga_ov_platinum.py (already wired)
tumor_context["expression"] = biomarkers.get("expression")
```

### Phase 3: Validation Run
```bash
python validate_therapy_fit_tcga_ov_platinum.py \
  --cohort tcga_ov_469_runner_contract.json \
  --max-patients 200 \
  --resume
```

### Phase 4: Outcomes Analysis
```bash
python validate_therapy_fit_outcomes.py \
  --scalar-mode platinum_efficacy \
  receipts/runs/.../tcga_ov_platinum_wiwfm_per_patient.jsonl
```

**Expected Result**: AUROC >0.60 (vs current 0.53)

---

## 7. Why This Matters

### Current State
- ✅ Infrastructure ready (code wired, gates implemented)
- ✅ HRD biomarkers integrated
- ❌ Expression data missing → pathway gates not engaged
- ❌ AUROC stuck at 0.53 (near-random)

### With Expression Data
- ✅ Pathway gates fully engaged (GSE165897 model active)
- ✅ Composite resistance scoring (validated model)
- ✅ Expected AUROC >0.60 (clinically meaningful)
- ✅ Validation complete → enables production use

### Bottom Line
**This is the missing piece that unlocks the validated pathway-based resistance prediction model.** Without it, we're leaving performance on the table.
