# Ayesha Therapy Fit Demo Guide

## Quick Start

### 1. Run Completeness Analysis

```bash
python oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/scripts/analyze_ayesha_therapy_fit.py
```

**Shows:**
- Current level: L1 (55% complete)
- What's available: Germline + IHC biomarkers
- What's missing: NGS mutations, HRD score, expression data
- Confidence cap: 0.6 (L1 limitation)

### 2. Query Specific Drug (e.g., Ivermectin)

```bash
python oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/scripts/analyze_ayesha_therapy_fit.py --drug ivermectin
```

**Shows:**
- Whether Ivermectin is in the drug panel
- Efficacy score and confidence
- Rationale (why recommended or not)
- Pathway alignment (if any)

### 3. Get Top Recommendations

```bash
python oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/scripts/analyze_ayesha_therapy_fit.py
```

**Shows top 20 drugs ranked by:**
- Efficacy score
- Confidence
- Evidence tier
- Pathway alignment

---

## API Endpoints (If Backend Running)

### 1. Get Completeness Analysis

```http
GET /api/ayesha/therapy-fit/completeness
```

**Response:**
```json
{
  "level": "L1",
  "level_name": "Partial",
  "completeness_score": 0.55,
  "confidence_cap": 0.6,
  "missing": [
    "HRD score",
    "TMB score",
    "RNA expression data"
  ],
  "unlocks_l2": [],
  "unlocks_l3": [],
  "recommendations": {
    "to_l2": "Add NGS somatic mutations + HRD score",
    "to_l3": "Add RNA expression data + CA-125 values"
  }
}
```

### 2. Get Drug Recommendations

```http
POST /api/ayesha/therapy-fit/analyze
```

**Response:**
```json
{
  "patient_id": "AK",
  "analysis_date": "2026-01-25T...",
  "completeness": {...},
  "drugs": [
    {
      "name": "Olaparib",
      "efficacy_score": 0.65,
      "confidence": 0.58,
      "evidence_tier": "consider",
      "rationale": ["MBD4 + TP53 → DDR pathway"],
      "badges": ["PathwayAligned"]
    },
    ...
  ]
}
```

### 3. Query Specific Drug

```http
GET /api/ayesha/therapy-fit/drug/ivermectin
```

**Response (if not found):**
```json
{
  "drug": "ivermectin",
  "found": false,
  "message": "'ivermectin' not found in drug panel",
  "note": "This drug may not be in the Therapy Fit panel...",
  "suggestions": [...]
}
```

**Response (if found):**
```json
{
  "drug": "carboplatin",
  "found": true,
  "efficacy_score": 0.62,
  "confidence": 0.55,
  "evidence_tier": "consider",
  "rationale": [...],
  "badges": ["StandardOfCare"],
  "completeness_impact": {
    "current_level": "L1",
    "confidence_cap": 0.6,
    "note": "Confidence capped at 0.6 due to L1 data"
  }
}
```

---

## What Ayesha Sees When She Logs In

### Dashboard View

```
┌─────────────────────────────────────────────────────────┐
│  YOUR THERAPY FIT ANALYSIS                            │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  📊 Data Completeness                                   │
│  [████████░░] L1 (55% complete)                        │
│                                                          │
│  ✅ You Have:                                          │
│     • Germline mutations (MBD4, PDGFRA)                 │
│     • IHC biomarkers (PD-L1+, ER+, PR-, p53 mutant)     │
│                                                          │
│  ❌ Missing (Unlocks Better Predictions):              │
│     • NGS somatic mutations → Unlocks L2                 │
│     • HRD score → Better PARP/platinum predictions      │
│     • RNA expression → Pathway-based predictions        │
│     • CA-125 values → Response monitoring               │
│                                                          │
│  💡 Tip: Upload NGS report to unlock L2 predictions   │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

### Drug Recommendations View

```
TOP RECOMMENDATIONS FOR YOU

1. Olaparib (PARP inhibitor)
   ⭐⭐⭐⭐⭐ Efficacy: 0.65 | Confidence: 0.58
   Why: MBD4 + TP53 → DDR pathway → PARP inhibitors effective
   Badge: PathwayAligned

2. Carboplatin (Platinum agent)
   ⭐⭐⭐⭐ Efficacy: 0.62 | Confidence: 0.55
   Why: Standard for ovarian cancer, DDR pathway
   Badge: StandardOfCare

3. Pembrolizumab (Checkpoint inhibitor)
   ⭐⭐⭐⭐ Efficacy: 0.58 | Confidence: 0.52
   Why: PD-L1+ (CPS=10) → Immunotherapy eligible
   Badge: BiomarkerAligned

[Search for specific drug: "ivermectin" → See below]
```

### Specific Drug Query View

```
SEARCH: "Ivermectin"

❌ Not Found in Drug Panel

Ivermectin is an antiparasitic drug (anthelmintic) with no
known mechanism of action for cancer treatment.

For Your Cancer (Ovarian HGSOC):
  • Consider: PARP inhibitors (olaparib, niraparib)
  • Consider: Platinum agents (carboplatin, cisplatin)
  • Consider: Checkpoint inhibitors (pembrolizumab)

For Parasitic Infections:
  • Ivermectin is appropriate and effective
```

---

## Completeness Levels Explained

### L0 (<30%): Minimal Data
- **Has**: Basic demographics
- **Missing**: Everything else
- **Confidence Cap**: 0.4
- **Value**: Very limited

### L1 (30-70%): Partial Data ← **Ayesha's Current Level**
- **Has**: Germline mutations + IHC biomarkers
- **Missing**: NGS mutations, HRD score, expression data
- **Confidence Cap**: 0.6
- **Value**: Good recommendations, but confidence limited

### L2 (70-90%): Good Data
- **Has**: NGS mutations + HRD score + biomarkers
- **Missing**: Expression data, CA-125
- **Confidence Cap**: None (no cap)
- **Value**: Better predictions, pathway gates engage

### L3 (≥90%): Complete Data
- **Has**: Everything (NGS + HRD + expression + CA-125)
- **Missing**: Nothing
- **Confidence Cap**: None
- **Value**: Best predictions, full pathway-based analysis

---

## Example: Querying Ivermectin

**Question**: "What about Ivermectin for Ayesha?"

**Answer**:
1. Ivermectin is not in the Therapy Fit drug panel
2. It's an antiparasitic drug, not indicated for cancer
3. No pathway alignment with MBD4, TP53, or ovarian cancer
4. Alternative recommendations provided (PARP, platinum, IO)

**Why This Matters**:
- Patients may ask about off-label or alternative treatments
- Therapy Fit can quickly assess any drug in the panel
- Provides transparent rationale for recommendations
- Suggests appropriate alternatives

---

## Next Steps

1. **Run the analysis script** to see current recommendations
2. **Test drug queries** (e.g., `--drug ivermectin`)
3. **Show completeness dashboard** to Ayesha/doctor
4. **Explain what unlocks L2/L3** (motivates data upload)
