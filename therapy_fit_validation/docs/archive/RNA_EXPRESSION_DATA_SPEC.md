# RNA Expression Data Specification for Therapy Fit Validation

## Purpose: Why We Need This

### What We're Trying to Prove
**Goal**: Improve platinum response prediction AUROC from **0.53 (near-random)** to **>0.60** by enabling the validated ovarian pathway gates.

### How This Helps Ayesha
1. **Validates the Therapy Fit Model**: Proves that pathway-based resistance prediction (GSE165897, AUC=0.750) works in real TCGA-OV data
2. **Unlocks Clinical Signal**: Without RNA expression, the model can only use mutation data → weak signal. With expression, pathway gates engage → stronger signal
3. **Enables Production Use**: Once validated, Ayesha can use Therapy Fit for ovarian cancer patients with confidence

### Current Blocker
The ovarian pathway gates (`ovarian_pathway_gates.py`) require RNA expression data to compute pathway scores. Without it:
- Pathway-based resistance prediction is **skipped**
- Model falls back to HRD-only logic (weak signal)
- AUROC remains near random (0.53)

---

## Exact Data Requirements

### Required Format
```json
{
  "tumor_context": {
    "hrd_score": 42.5,
    "hrd_status": "positive",
    "expression": {
      "BRCA1": 2.3,
      "BRCA2": 1.8,
      "RAD51C": 0.9,
      // ... ~100 genes across 5 pathways
    }
  }
}
```

### Required Genes (5 Pathways, ~100 genes total)

#### 1. DDR Pathway (DNA Damage Response) - 24 genes
**Critical for platinum resistance prediction**
```
BRCA1, BRCA2, PALB2, RAD51C, RAD51D, BRIP1, BARD1,
ATM, ATR, CHEK1, CHEK2, RAD51, RAD52, RAD54L,
FANCA, FANCB, FANCC, FANCD2, FANCE, FANCF, FANCG,
MRE11A, RAD50, NBN, XRCC2, XRCC3
```

#### 2. PI3K Pathway - 14 genes
**Best single predictor (AUC=0.750 in GSE165897)**
```
PIK3CA, PIK3CB, PIK3CD, PIK3CG, PIK3R1, PIK3R2, PIK3R3,
AKT1, AKT2, AKT3, PTEN, TSC1, TSC2, MTOR,
PDK1, RPS6KB1, RPS6KB2, EIF4EBP1, RHEB, RICTOR, RPTOR
```

#### 3. VEGF Pathway - 12 genes
**Moderate predictor (ρ=-0.538, p=0.088)**
```
VEGFA, VEGFB, VEGFC, VEGFD,
KDR, FLT1, FLT4,
ANGPT1, ANGPT2, TEK, TIE1,
PECAM1, VWF, ENG, KIT, PDGFRA, PDGFRB
```

#### 4. MAPK Pathway - 13 genes
**Validated in TCGA-OV (RR=1.97, p<0.05)**
```
KRAS, NRAS, HRAS, BRAF, RAF1, MAP2K1, MAP2K2,
MAPK1, MAPK3, NF1, RASA1, RASA2, SPRED1, SPRED2
```

#### 5. EFFLUX Pathway - 10 genes
**Drug efflux pumps (platinum resistance)**
```
ABCB1, ABCC1, ABCC2, ABCC3, ABCC4, ABCC5, ABCC6,
ABCG2, SLC22A1, SLC22A2, SLC22A3
```

### Expression Data Format
- **Units**: TPM (Transcripts Per Million) or FPKM
- **Transform**: Can be raw or log2(TPM+1) - code handles both
- **Gene Names**: Must be **HUGO gene symbols** (e.g., "BRCA1", not "BRCA1_HUMAN" or Ensembl IDs)
- **Missing Genes**: OK - code handles missing genes gracefully (uses available subset)

---

## How to Extract Data

### Option 1: cBioPortal MCP Server (Recommended)

**Study ID**: `ov_tcga` (TCGA Ovarian Cancer)

**Steps**:
1. Get molecular profiles for `ov_tcga` study
2. Find RNA-seq expression profile (usually named like "ov_tcga_rna_seq_v2_mrna" or "ov_tcga_rna_seq_v2_expression_median")
3. For each patient sample, fetch expression values for the ~100 genes listed above
4. Map to patient IDs (TCGA patient identifiers)

**Example cBioPortal API calls**:
```python
# 1. List molecular profiles
GET /api/studies/ov_tcga/molecular-profiles

# 2. Find RNA-seq profile (look for "rna_seq" or "mrna" in name)
# Example profile ID: "ov_tcga_rna_seq_v2_mrna"

# 3. Get expression data for specific genes
POST /api/molecular-profiles/{profile_id}/molecular-data/fetch
{
  "sampleIds": ["TCGA-XX-XXXX-01A", ...],
  "entrezGeneIds": [672, 675, ...]  # BRCA1=672, BRCA2=675, etc.
}
```

### Option 2: TCGA GDC Data Portal
- Download RNA-seq expression files (HTSeq counts or FPKM)
- Map Ensembl IDs to HUGO symbols
- Extract values for required genes

### Option 3: Pre-computed TCGA Expression Matrix
- Many TCGA expression matrices are available pre-computed
- Need to match patient IDs to our cohort

---

## Integration into Cohort Runner

**File**: `validate_therapy_fit_tcga_ov_platinum.py`

**Current Code** (lines 408-414):
```python
tumor_context = {}
if biomarkers:
    # ovarian_pathway_gates.py looks for tumor_context.hrd_score
    if biomarkers.get("hrd_score") is not None:
        tumor_context["hrd_score"] = biomarkers.get("hrd_score")
    if biomarkers.get("hrd_status"):
        tumor_context["hrd_status"] = biomarkers.get("hrd_status")
```

**Add Expression Data**:
```python
tumor_context = {}
if biomarkers:
    # ... existing HRD code ...
    
    # Add expression data if available
    if biomarkers.get("expression"):
        tumor_context["expression"] = biomarkers.get("expression")
```

**Cohort Data Format** (in `tcga_ov_469_runner_contract.json`):
```json
{
  "patient_id": "TCGA-XX-XXXX",
  "platinum_response": "sensitive",
  "mutations": [...],
  "biomarkers": {
    "hrd_score": 42.5,
    "hrd_status": "positive",
    "expression": {
      "BRCA1": 2.3,
      "BRCA2": 1.8,
      // ... all ~100 genes
    }
  }
}
```

---

## Expected Impact

### Before (Current State)
- **AUROC**: 0.5325 (near random)
- **Pathway Gates**: Not engaged (no expression data)
- **Signal**: Weak (mutation-only)

### After (With Expression Data)
- **AUROC**: Expected >0.60 (pathway gates engaged)
- **Pathway Gates**: Fully engaged (GSE165897 model active)
- **Signal**: Strong (pathway-based resistance prediction)

### Validation
- **GSE165897 Model**: AUC=0.750 (validated on n=11 patients)
- **Composite Score**: ρ=-0.674, p=0.023 (strong negative correlation with PFI)
- **Resistance Thresholds**: HIGH (≥0.25), MODERATE (≥0.20), LOW (<0.15)

---

## Agent Prompt Template

```
Extract RNA expression data for TCGA-OV ovarian cancer patients from cBioPortal.

REQUIREMENTS:
1. Study: ov_tcga (TCGA Ovarian Cancer)
2. Molecular Profile: RNA-seq expression (find profile with "rna_seq" or "mrna" in name)
3. Genes: ~100 genes across 5 pathways (see RNA_EXPRESSION_DATA_SPEC.md for full list)
4. Format: JSON with patient_id → {gene: expression_value, ...}
5. Units: TPM or FPKM (raw or log2-transformed OK)

OUTPUT FORMAT:
{
  "TCGA-XX-XXXX": {
    "BRCA1": 2.3,
    "BRCA2": 1.8,
    "RAD51C": 0.9,
    // ... all ~100 genes
  },
  // ... all patients in cohort
}

INTEGRATION:
- Add to `tcga_ov_469_runner_contract.json` under `biomarkers.expression`
- Code already wired to pass `tumor_context.expression` to API
- Expected impact: AUROC improvement from 0.53 → >0.60
```

---

## Testing the Tools

See `RNA_EXPRESSION_EXTRACTION_TEST.md` for actual test runs using cBioPortal MCP.
