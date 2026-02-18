# Therapy Fit Value Proposition for Ayesha (AK)

## Executive Summary

**If Ayesha or her doctor logged in right now**, Therapy Fit can provide:

1. ✅ **Immediate Drug Recommendations** - Based on her MBD4 + TP53 profile
2. ✅ **Completeness Level Analysis** - Shows L1 status and what's needed for L2/L3
3. ✅ **Confidence Transparency** - Explains why confidence is capped at 0.6 (L1 data)
4. ✅ **Specific Drug Queries** - Can answer "What about Ivermectin?" or any drug
5. ✅ **Pathway-Based Insights** - Explains DDR pathway implications for PARP/platinum

---

## Current Status: L1 (Partial Data)

### ✅ What Ayesha Has (L1)

- **Germline Mutations**: MBD4 homozygous pathogenic (p.K431Nfs*54), PDGFRA VUS
- **Somatic Mutations**: TP53 mutant (IHC evidence)
- **IHC Biomarkers**: PD-L1+ (CPS=10), ER weakly+ (50%), PR-, p53 mutant
- **Completeness Score**: 0.55 (L1)
- **Confidence Cap**: 0.6 (due to L1 data)

### ❌ What's Missing (Blocks L2/L3)

1. **NGS Somatic Mutations** - Only IHC evidence for TP53, missing genomic coordinates
2. **HRD Score** - Critical for PARP/platinum predictions
3. **TMB Score** - Important for immunotherapy predictions
4. **RNA Expression Data** - Needed for ovarian pathway gates (GSE165897 model)
5. **CA-125 Lab Values** - Needed for response monitoring

---

## What Therapy Fit Can Do RIGHT NOW

### 1. Drug Recommendations (L1 Data)

**Based on her profile:**
- **MBD4 homozygous** → DDR pathway implications
- **TP53 mutant** → High-grade serous carcinoma confirmed
- **PD-L1+ (CPS=10)** → Checkpoint inhibitor eligibility
- **ER weakly+ (50%)** → Hormone therapy consideration

**Expected Recommendations:**
- PARP inhibitors (olaparib, niraparib) - MBD4 + TP53 suggest DDR pathway
- Platinum agents (carboplatin, cisplatin) - Standard for ovarian cancer
- Checkpoint inhibitors (pembrolizumab, nivolumab) - PD-L1+ (CPS=10)
- Hormone therapy (letrozole, anastrozole) - ER weakly+ (50%)

**Confidence**: Capped at 0.6 (L1 data limitation)

### 2. Completeness Level Dashboard

**Shows:**
- Current level: **L1 (Partial)**
- What's available: Germline + IHC biomarkers
- What's missing: NGS mutations, HRD score, expression data, CA-125
- What unlocks L2: Add NGS + HRD → pathway-based resistance prediction
- What unlocks L3: Add expression + CA-125 → full pathway gates + kinetics

**Visual Indicator:**
```
[████████░░] L1 (55% complete)
  ↑
  Add NGS + HRD → L2 (70%+)
  Add expression + CA-125 → L3 (90%+)
```

### 3. Specific Drug Queries

**Example: "What about Ivermectin?"**

Therapy Fit can:
- Check if Ivermectin is in the drug panel
- Analyze its mechanism of action vs. Ayesha's mutations
- Provide efficacy score and confidence
- Explain why it's recommended (or not)
- Show pathway alignment (if any)

**Response Format:**
```json
{
  "drug": "Ivermectin",
  "efficacy_score": 0.0,
  "confidence": 0.0,
  "evidence_tier": "insufficient",
  "rationale": "No known mechanism of action for ovarian cancer or MBD4/TP53 mutations",
  "note": "Ivermectin is an antiparasitic drug, not indicated for cancer treatment"
}
```

### 4. Pathway-Based Insights

**DDR Pathway (MBD4 + TP53):**
- MBD4 homozygous → DNA repair deficiency
- TP53 mutant → Loss of tumor suppressor
- **Implication**: May benefit from PARP inhibitors or platinum agents
- **Confidence**: Moderate (L1 data, missing HRD score)

**Immunotherapy Pathway (PD-L1+):**
- PD-L1 CPS=10 → Checkpoint inhibitor eligible
- **Implication**: Pembrolizumab or nivolumab may be effective
- **Confidence**: Moderate (L1 data, missing TMB)

---

## What Unlocks with Better Data

### L2 Unlocks (Add NGS + HRD)

**With NGS somatic mutations:**
- Full genomic coordinates for TP53
- Additional mutations discovered
- Better sequence scoring (Evo2)
- More accurate pathway predictions

**With HRD score:**
- PARP inhibitor eligibility (HRD+ → better response)
- Platinum resistance prediction
- Pathway-based gates engage

**Result**: Confidence cap removed, better predictions

### L3 Unlocks (Add Expression + CA-125)

**With RNA expression data:**
- Ovarian pathway gates fully engage (GSE165897 model)
- Pathway-based resistance prediction (AUC=0.750)
- Composite resistance scoring
- Better platinum response prediction

**With CA-125 values:**
- Response monitoring
- Resistance detection
- Kinetics analysis

**Result**: Full pathway-based predictions, highest confidence

---

## User Experience: If Ayesha Logged In

### Dashboard View

```
┌─────────────────────────────────────────────────────────┐
│  THERAPY FIT ANALYSIS FOR AK                            │
├─────────────────────────────────────────────────────────┤
│  Completeness: L1 (55%) [████████░░]                   │
│  Confidence Cap: 0.6 (L1 data limitation)              │
│                                                          │
│  ✅ Available:                                          │
│     • Germline mutations (MBD4, PDGFRA)                  │
│     • IHC biomarkers (PD-L1+, ER+, PR-, p53 mutant)      │
│                                                          │
│  ❌ Missing:                                            │
│     • NGS somatic mutations (genomic coordinates)        │
│     • HRD score                                          │
│     • RNA expression data                                │
│     • CA-125 lab values                                  │
│                                                          │
│  🔓 Unlock L2: Add NGS + HRD → Better predictions       │
│  🔓 Unlock L3: Add expression + CA-125 → Full analysis  │
└─────────────────────────────────────────────────────────┘
```

### Drug Recommendations View

```
TOP RECOMMENDATIONS (Confidence: 0.6 max due to L1 data)

1. Olaparib (PARP inhibitor)
   Efficacy: 0.65 | Confidence: 0.58 | Tier: consider
   Rationale: MBD4 homozygous + TP53 mutant → DDR pathway
   Badges: PathwayAligned

2. Carboplatin (Platinum agent)
   Efficacy: 0.62 | Confidence: 0.55 | Tier: consider
   Rationale: Standard for ovarian cancer, DDR pathway
   Badges: StandardOfCare

3. Pembrolizumab (Checkpoint inhibitor)
   Efficacy: 0.58 | Confidence: 0.52 | Tier: consider
   Rationale: PD-L1+ (CPS=10) → immunotherapy eligible
   Badges: BiomarkerAligned

[Query specific drug: "ivermectin" → See below]
```

### Specific Drug Query View

```
DRUG QUERY: Ivermectin

Efficacy: 0.0
Confidence: 0.0
Tier: insufficient

Rationale:
  Ivermectin is an antiparasitic drug (anthelmintic) with no
  known mechanism of action for cancer treatment. No pathway
  alignment with MBD4, TP53, or ovarian cancer pathways.

Alternative Recommendations:
  • For parasitic infections: Ivermectin is appropriate
  • For ovarian cancer: Consider PARP inhibitors or platinum agents
```

---

## Implementation: API Endpoints

### 1. Get Therapy Fit Analysis

```http
POST /api/efficacy/predict
{
  "patient_id": "AK",
  "mutations": [...],
  "disease": "ovarian_cancer",
  "germline_status": "positive",
  "tumor_context": {...}
}
```

### 2. Get Completeness Analysis

```http
GET /api/patients/AK/completeness
```

Returns:
- Current level (L0/L1/L2/L3)
- What's available
- What's missing
- What unlocks next level

### 3. Query Specific Drug

```http
POST /api/efficacy/predict?drug=ivermectin
{
  "patient_id": "AK",
  "mutations": [...],
  ...
}
```

---

## Next Steps for Ayesha

1. **Upload NGS Report** → Unlocks L2, removes confidence cap
2. **Get HRD Score** → Enables PARP/platinum pathway gates
3. **Upload Expression Data** → Enables ovarian pathway gates (GSE165897)
4. **Upload CA-125 Values** → Enables response monitoring

Each step improves predictions and unlocks new capabilities.
