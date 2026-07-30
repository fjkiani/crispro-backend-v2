# 🔬 Biomarker Intelligence — Capabilities Assessment (Ovarian Cancer)

**Updated:** February 23 2026  
**Scope:** Ovarian Cancer (HGSOC) only  
**Status:** Current state only — no aspirational claims

---

## What Is Actually Built

### Service: `BiomarkerIntelligenceService`
**File:** `biomarker_intelligence.py` (407 lines)  
**Endpoint:** `POST /api/biomarker/intelligence` ✅ Live

**Core method:** `analyze_biomarker(disease_type, biomarker_type, current_value, baseline_value, cycle, treatment_ongoing)`

**Returns:**
```python
{
    "biomarker_type": "ca125",
    "burden_class": "SIGNIFICANT",     # MINIMAL/MODERATE/SIGNIFICANT/EXTENSIVE
    "burden_score": 0.73,              # log-scaled 0–1
    "forecast": {...},                 # cycle 3/6 milestones
    "resistance_signals": [...],       # warning flags
    "monitoring_strategy": {...},      # frequency + rationale
    "clinical_notes": "...",           # plain-text interpretation
    "provenance": {...}
}
```

---

## Ovarian Cancer (CA-125) — What Works

### ✅ PROGNOSTIC — Operational
| Capability | Status | Code |
|------------|--------|------|
| Burden classification | ✅ | `_classify_burden()` |
| Burden score (log-scaled) | ✅ | `_calculate_burden_score()` |
| Cycle 3 forecast (70% drop expected) | ✅ | `_generate_forecast()` |
| Cycle 6 forecast (90% drop expected) | ✅ | `_generate_forecast()` |
| Actual drop % vs expected | ✅ | `_generate_forecast()` |
| Clinical notes (plain text) | ✅ | `_generate_clinical_notes()` |

**CA-125 Thresholds (GCIG-aligned):**
- MINIMAL: 0–100 U/mL
- MODERATE: 100–500 U/mL
- SIGNIFICANT: 500–1,000 U/mL
- EXTENSIVE: 1,000+ U/mL

---

### ✅ PREDICTIVE (Resistance Detection) — Operational
| Signal | Threshold | Severity |
|--------|-----------|----------|
| `ON_THERAPY_RISE` | CA-125 > baseline on treatment | HIGH |
| `INADEQUATE_RESPONSE_CYCLE3` | < 50% drop by cycle 3 | HIGH |
| `MINIMAL_RESPONSE` | < 30% drop by cycle 2+ | MODERATE |

**Note:** Resistance signals only fire when `treatment_ongoing=True` AND `baseline_value` is provided.

---

### ✅ MONITORING — Operational
| Context | Frequency |
|---------|-----------|
| On treatment (any cycle) | Every 3 weeks (pre-cycle) |
| Off treatment — EXTENSIVE burden | Every 2 weeks |
| Off treatment — SIGNIFICANT burden | Every 4 weeks |
| Surveillance / MINIMAL | Every 3 months |

---

### ✅ Biomarker Gates (Trial Matching) — Operational
**File:** `scoring/gates/biomarker_gates.py`

| Gate | Logic | Used In |
|------|-------|---------|
| `FOLR1Gate` | FOLR1+/– vs trial requirement | Trial eligibility |
| `PlatinumGate` | Sensitive/Resistant vs trial | Trial eligibility |
| `HRDGate` | HRD+/– vs trial | Trial eligibility |
| `MMRGate` | pMMR/dMMR vs trial | Trial eligibility |

---

### ✅ Evo2+Gates PARP Sensitivity — Operational (Feb 23 2026)
**File:** `api/services/evo2_gates_service.py`  
**Endpoint:** `POST /api/ayesha/resistance/simulate` → `evo2_prediction`

| Scenario | BRCA | HRD | Score |
|---|---|---|---|
| A_HIGH — Classical synthetic lethality | Mutant | ≥42 | 0.95 |
| B_LOW — Reversion risk | Mutant | <42 | 0.35 |
| C_PHENOCOPY — BRCAness | WT | ≥42 | 0.75 |
| D_RESISTANT — HR-proficient | WT | <42 | 0.05 |

Validated: TCGA-OV, HR=0.69, +20.1 months OS. All 4 scenarios confirmed live over HTTP.

---

### ✅ SAE pathway_interpretation — Operational (Feb 23 2026)
**File:** `api/services/sae_feature_service.py`  
**Endpoint:** `POST /api/ayesha/complete_care_v2` → `sae_features.pathway_interpretation`

```python
{
    "DDR": "suppressed | normal | elevated",
    "E2F": "suppressed | normal | elevated | unknown",
    "PI3K": "suppressed | normal | elevated",
    "evidence_note": "GSE160626+GSE214302, n=36, AUC=0.787 (DDR), 0.700 (E2F)",
    "related_to_kill_chain": bool,
    "data_modality": "NGS_proxy",
    "modality_note": str,
}
```

### ✅ DDR Suppression → Kill Chain Unified Trigger (Feb 23 2026)
**File:** `_detect_resistance()` in `sae_feature_service.py`  
DDR pathway suppression (`pathway_burden_ddr < 0.40`) is now Trigger 2 in the 2-of-3 resistance rule, unified with DNA repair capacity drop. No competing UI alerts.

---

## What Is NOT Built (Ovarian, Confirmed)

| Capability | Status | Note |
|------------|--------|------|
| Diagnostic panel (HE4 + CA-125) | ❌ Not implemented | No HE4 config |
| Pre-treatment response prediction | ❌ Not implemented | Forecast only post-baseline |
| Survival curve / Kaplan-Meier | ❌ Not implemented | HR data in scripts only |
| Serial trend analysis (US-SAE-03) | ⏳ HELD | Requires regimen-level storage — Day 3 |
| Recurrence detection | ❌ Not implemented | |
| Safety / toxicity monitoring | ❌ Not implemented | |
| Live Evo2 model inference (Modal) | ⏳ Alpha decision | Gates are validated constants; Modal not wired |

---

## Integration Points (Confirmed)

| Integration | Status |
|-------------|--------|
| `complete_care_v2` → `sae_features.pathway_interpretation` | ✅ Live (Feb 23 2026) |
| `resistance/simulate` → `evo2_prediction` | ✅ Live (Feb 23 2026) |
| `complete_care_universal.py` — extracts CA-125 | ✅ Active (lines 876-892) |
| `CA125Tracker.jsx` component | ✅ Active frontend display |
| `AyeshaSAEFeaturesCard.jsx` — pathway_interpretation rendering | ✅ Live (Alpha shipped Feb 23 2026) |
| Resistance Prophet — biomarker kinetics feed | ⚠️ Partial (no `analyze_kinetics()`) |
| `/api/insights/predict_protein_functionality_change` | ❌ 404 — falls back to 0.5 default |
| `/api/insights/predict_gene_essentiality` | ❌ 404 — falls back to 0.5 default |

---

**Last Updated:** February 23 2026 | **Updated By:** Zo 🔱 | **Mars Rules Active**
