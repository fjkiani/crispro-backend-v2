# Ayesha Multi-Level Therapy Fit Plan

## 🎯 Mission

Enable Ayesha to see Therapy Fit predictions at **all levels (L1, L2, L3)** with:
- **L1**: Actual data (germline + IHC) - Real predictions
- **L2**: Preview scenario (adds NGS + HRD) - Shows what predictions would be
- **L3**: Preview scenario (adds expression + CA-125) - Shows full potential

**Key Principle**: Show meaningful predictions even for locked levels, not empty responses.

---

## 📊 Implementation Strategy

### Backend Architecture

**File**: `api/routers/ayesha_therapy_fit.py`

**Key Components**:

1. **Base Profile (L1)**: Ayesha's actual data
   - Germline: MBD4 homozygous, PDGFRA VUS
   - Somatic: TP53 mutant (IHC evidence only)
   - IHC: PD-L1+, ER+, PR-, p53 mutant
   - Completeness: 0.55 (L1)

2. **L2 Scenario**: Adds simulated data
   - NGS: TP53 p.R273H (inferred from IHC)
   - HRD: 52 (high, expected from MBD4+TP53)
   - TMB: 25 (high, from MBD4 hypermutation)
   - Completeness: 0.75 (L2)

3. **L3 Scenario**: Adds more simulated data
   - Expression: Representative values for MBD4+TP53 HGSOC
   - CA-125: 2842 U/mL (extensive burden)
   - Completeness: 0.92 (L3)

### API Endpoints

#### 1. Get All Levels Analysis
```http
POST /api/ayesha/therapy-fit/analyze?level=all
```

**Response Structure**:
```json
{
  "patient_id": "AK",
  "analysis_date": "2026-01-25T...",
  "levels_analyzed": ["l1", "l2", "l3"],
  "results": {
    "l1": {
      "level": "L1",
      "is_preview": false,
      "completeness": {...},
      "drugs": [...],
      "pathway_scores": {...}
    },
    "l2": {
      "level": "L2",
      "is_preview": true,
      "preview_context": {
        "status": "PREVIEW",
        "message": "This is a research preview...",
        "data_needed": ["NGS somatic mutations", "HRD score"],
        "scenario_notes": {...}
      },
      "drugs": [...],
      ...
    },
    "l3": {
      "level": "L3",
      "is_preview": true,
      "preview_context": {...},
      "drugs": [...],
      ...
    }
  }
}
```

#### 2. Get Specific Level
```http
POST /api/ayesha/therapy-fit/analyze?level=l2
```

#### 3. Query Specific Drug Across Levels
```http
GET /api/ayesha/therapy-fit/drug/olaparib?level=all
```

**Response**:
```json
{
  "drug": "olaparib",
  "results": {
    "l1": {
      "found": true,
      "efficacy_score": 0.65,
      "confidence": 0.58,
      "is_preview": false,
      ...
    },
    "l2": {
      "found": true,
      "efficacy_score": 0.72,
      "confidence": 0.68,
      "is_preview": true,
      "preview_context": {...}
    },
    "l3": {
      "found": true,
      "efficacy_score": 0.75,
      "confidence": 0.73,
      "is_preview": true,
      "preview_context": {...}
    }
  }
}
```

---

## 🔬 Scenario Data Rationale

### L2 Scenario Data

**TP53 p.R273H**:
- Rationale: IHC shows "mutant type" → common HGSOC hotspot
- Source: Inferred from IHC evidence
- Genomic coordinates: chr17:7673802 G>A

**HRD Score = 52**:
- Rationale: MBD4 homozygous + TP53 mutant → DDR pathway defective
- Expected: HRD-high in this profile
- Source: Based on MBD4_TP53_MASTER_ANALYSIS.md validation

**TMB = 25**:
- Rationale: MBD4 homozygous → hypermutation phenotype
- Expected: High TMB from MBD4-associated neoplasia
- Source: JR_AGENT_TASKS.md

### L3 Scenario Data

**Expression Values**:
- Rationale: Representative values for MBD4+TP53 HGSOC
- DDR pathway: Downregulated (expected in DDR-defective)
- PI3K/VEGF: Moderate activity
- Source: Based on ovarian pathway model expectations

**CA-125 = 2842 U/mL**:
- Rationale: Extensive burden (from JR_AGENT_TASKS.md)
- Enables: Response monitoring, KELIM forecasting
- Source: Profile data

---

## 🎨 User Experience

### Dashboard View

```
┌─────────────────────────────────────────────────────────┐
│  THERAPY FIT ANALYSIS - ALL LEVELS                     │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  📊 L1 (Actual Data) - 55% Complete                    │
│  ✅ Germline + IHC biomarkers                           │
│  Confidence Cap: 0.6                                    │
│  [View L1 Predictions]                                  │
│                                                          │
│  🔓 L2 (Preview) - 75% Complete                        │
│  ⚠️ PREVIEW: Shows predictions with NGS + HRD           │
│  Data Needed: NGS mutations, HRD score                 │
│  [View L2 Preview]                                      │
│                                                          │
│  🔓 L3 (Preview) - 92% Complete                        │
│  ⚠️ PREVIEW: Shows predictions with full data          │
│  Data Needed: Expression, CA-125                       │
│  [View L3 Preview]                                      │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

### Drug Comparison View

```
OLAPARIB ACROSS ALL LEVELS

L1 (Actual):
  Efficacy: 0.65 | Confidence: 0.58 (capped at 0.6)
  Status: ✅ Real prediction

L2 (Preview):
  Efficacy: 0.72 | Confidence: 0.68 (no cap)
  Status: ⚠️ PREVIEW - Data needed: NGS + HRD
  Note: HRD=52 unlocks better PARP predictions

L3 (Preview):
  Efficacy: 0.75 | Confidence: 0.73 (no cap)
  Status: ⚠️ PREVIEW - Data needed: Expression + CA-125
  Note: Pathway gates fully engage
```

---

## 🔧 Implementation Details

### Scenario Data Sources

1. **L2 Scenario**:
   - TP53 variant: Inferred from IHC (common hotspot)
   - HRD score: Based on MBD4+TP53 profile (expected high)
   - TMB: Based on MBD4 hypermutation phenotype

2. **L3 Scenario**:
   - Expression: Representative values for pathway model
   - CA-125: From profile data (2842 U/mL)

### Preview Context

Each preview level includes:
- `status`: "PREVIEW"
- `message`: Clear explanation
- `data_needed`: List of missing data
- `scenario_notes`: Rationale for simulated values

### Graceful Handling

- All levels run the **full framework** (not hardcoded)
- Preview levels clearly marked
- Scenario data based on biological rationale
- Shows what predictions would be, not empty responses

---

## ✅ Status

**Backend**: ✅ Complete
- Multi-level analysis endpoint
- Preview context for L2/L3
- Drug query across levels
- Scenario data with rationale

**Next Steps**:
1. Test with real backend
2. Integrate with frontend
3. Add UI for level comparison
4. Show preview badges clearly

---

## 📝 Files

1. **`api/routers/ayesha_therapy_fit.py`** - Multi-level router (✅ Complete)
2. **`docs/AYESHA_MULTI_LEVEL_PLAN.md`** - This file
