# 🎯 THERAPY FIT VALIDATION

**Status:** ✅ **ORGANIZED**  
**Location:** `oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/`  
**Master Index:** [00_MASTER_INDEX.md](00_MASTER_INDEX.md) - **START HERE**

---

## 🚀 QUICK START

### **What is Therapy Fit?**
Therapy Fit = **WIWFM (Will It Work For Me)** = Drug efficacy ranking using S/P/E framework

**API Endpoint:** `POST /api/efficacy/predict`

**Key Outputs:**
- Per-drug ranking with `efficacy_score`, `confidence`, `evidence_tier`, `badges`
- S/P/E breakdown (Sequence 30%, Pathway 40%, Evidence 30%)
- Insights chips (functionality, chromatin, essentiality, regulatory)
- Complete provenance tracking

### **Run Validation**
```bash
cd therapy_fit_validation
python3 scripts/validation/validate_therapy_fit_tcga_ov_platinum.py
```

### **View Latest Results**
```bash
cat receipts/latest/tcga_ov_platinum_wiwfm_summary.json
```

---

## 📁 DIRECTORY STRUCTURE

```
therapy_fit_validation/
├── 00_MASTER_INDEX.md (Navigation hub - START HERE)
├── README.md (This file)
├── docs/
│   ├── 01_WHAT_IS_THERAPY_FIT.md (Core concept)
│   ├── 02_HOW_TO_USE.md (Production plan)
│   ├── 03_VALIDATION_RESULTS.md (Validation reports)
│   ├── 04_SL_INTEGRATION.md (SL integration)
│   ├── 05_AYESHA_IMPLEMENTATION.md (Ayesha-specific)
│   └── archive/ (Old implementation reports)
├── scripts/
│   ├── validation/ (Validation scripts)
│   ├── data_extraction/ (Data extraction)
│   ├── analysis/ (Analysis scripts)
│   └── demo/ (Demo scripts)
├── data/ (Input data)
├── receipts/
│   ├── latest/ (Most recent run)
│   └── runs/ (All runs)
└── results/ (Test results)
```

---

## 📚 KEY DOCUMENTATION

### **Core Docs (5 files)**
1. **[01_WHAT_IS_THERAPY_FIT.md](docs/01_WHAT_IS_THERAPY_FIT.md)** - Core concept
2. **[02_HOW_TO_USE.md](docs/02_HOW_TO_USE.md)** - Production plan
3. **[03_VALIDATION_RESULTS.md](docs/03_VALIDATION_RESULTS.md)** - Validation reports
4. **[04_SL_INTEGRATION.md](docs/04_SL_INTEGRATION.md)** - SL integration
5. **[05_AYESHA_IMPLEMENTATION.md](docs/05_AYESHA_IMPLEMENTATION.md)** - Ayesha-specific

### **Key Scripts**
- `scripts/validation/validate_therapy_fit_tcga_ov_platinum.py` - TCGA-OV validation
- `scripts/demo/demo_therapy_fit.py` - Demo script
- `scripts/test_therapy_fit_endpoint.py` - Endpoint testing

### **Key Results**
- `receipts/latest/tcga_ov_platinum_wiwfm_per_patient.jsonl` - 321 patients
- `receipts/latest/tcga_ov_platinum_wiwfm_summary.json` - Summary with pathway RR

---

## 🔗 RELATED FILES (Outside This Directory)

### **Backend Code**
- `api/routers/ayesha_therapy_fit.py` - Therapy Fit API endpoint
- `api/services/ayesha_care_plan/drug_efficacy_service.py` - Drug efficacy service
- `api/services/efficacy_orchestrator/orchestrator.py` - S/P/E orchestrator

### **Concept Documentation**
- `.cursor/rules/concepts/therapy_fit_concept.mdc` - Core concept
- `.cursor/MOAT/THERAPY_FIT_TEST_CASES.md` - Test cases

---

## 📊 VALIDATION RESULTS

### **TCGA-OV Platinum Response (321 patients)**
- **MAPK Pathway:** RR=1.96 (p<0.05) - **SIGNIFICANT**
- **PI3K Pathway:** RR=1.11 (p=0.02) - **SIGNIFICANT**
- **Latest Run:** `receipts/runs/EVO2_BAL_FULL_40P_10M_HRDCTX_20260125T220834Z/`

### **SL Integration**
- **MBD4+TP53 → PARP:** SL-Detected badges working
- **Test Output:** `results/sl_integration_test_output.json`

---

## ⚠️ KNOWN ISSUES

1. **Duplicate nested paths:** `therapy_fit_validation/oncology-coPilot/...` (needs cleanup)
2. **Too many docs:** 30+ documentation files (consolidation in progress)
3. **Old runs:** Multiple old run directories (archiving in progress)

---

## ✅ CONSOLIDATION STATUS

- [x] Master index created
- [ ] Documentation consolidated (5 master files)
- [ ] Scripts organized (subdirectories)
- [ ] Results cleaned (archive old runs)
- [ ] Duplicates deleted (nested paths)

**See:** [THERAPY_FIT_CONSOLIDATION_PLAN.md](../publications/04-mm-drug-efficacy/submission_package(MM)/THERAPY_FIT_CONSOLIDATION_PLAN.md) for full plan

---**Last Updated:** January 28, 2025