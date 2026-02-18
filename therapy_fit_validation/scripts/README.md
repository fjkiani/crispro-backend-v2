# 📜 Therapy Fit Scripts - Organized by Purpose

**Date:** January 28, 2025  
**Status:** ✅ **ORGANIZED** - Scripts organized into 4 subdirectories

---

## 📁 Directory Structure

```
scripts/
├── validation/ (5 scripts)
│   ├── validate_therapy_fit_tcga_ov_platinum.py - Main TCGA-OV validation
│   ├── validate_therapy_fit_metrics.py - Metrics validation
│   ├── validate_therapy_fit_outcomes.py - Outcomes validation
│   ├── verify_469_validation.py - 469-patient verification
│   └── preflight_therapy_fit_outputs.py - Preflight gates
├── data_extraction/ (4 scripts)
│   ├── extract_rna_expression_cbioportal.py - RNA expression extraction
│   ├── extract_realistic_expression_for_ayesha.py - Ayesha expression data
│   ├── convert_tcga_ov_469_to_runner_contract.py - Contract conversion
│   └── merge_expression_into_cohort.py - Expression merging
├── analysis/ (2 scripts)
│   ├── analyze_ayesha_therapy_fit.py - Ayesha-specific analysis
│   └── generate_therapy_fit_results.py - Results generation
└── demo/ (4 scripts)
    ├── demo_therapy_fit.py - Demo script
    ├── test_therapy_fit_endpoint.py - Endpoint testing
    ├── run_therapy_fit_test_cases.py - Test cases
    └── simulate_test_output.py - Output simulation
```

---

## 🚀 Quick Start

### **Main Validation**
```bash
python3 validation/validate_therapy_fit_tcga_ov_platinum.py
```

### **Data Extraction**
```bash
python3 data_extraction/extract_rna_expression_cbioportal.py
```

### **Demo/Testing**
```bash
python3 demo/demo_therapy_fit.py
python3 demo/test_therapy_fit_endpoint.py
```

---

## 📋 Script Categories

### **1. Validation Scripts** (`validation/`)
**Purpose:** Validate Therapy Fit predictions against ground truth

- **`validate_therapy_fit_tcga_ov_platinum.py`** - Main validation script
  - Validates TCGA-OV platinum response predictions
  - Computes pathway separation (MAPK, PI3K, NF1)
  - Generates summary JSON with RR, CI, p-values

- **`validate_therapy_fit_metrics.py`** - Metrics validation
  - Validates efficacy scores, confidence, tiers
  - Checks badge generation

- **`validate_therapy_fit_outcomes.py`** - Outcomes validation
  - Validates outcome predictions
  - Compares predicted vs actual response

- **`verify_469_validation.py`** - 469-patient verification
  - Verifies full 469-patient cohort processing

- **`preflight_therapy_fit_outputs.py`** - Preflight gates
  - Validates outputs before full validation
  - Checks efficacy non-zero, tier diversity, insights working

### **2. Data Extraction Scripts** (`data_extraction/`)
**Purpose:** Extract and prepare data for Therapy Fit validation

- **`extract_rna_expression_cbioportal.py`** - RNA expression extraction
  - Extracts RNA expression data from cBioPortal
  - Generates expression profiles for TCGA-OV

- **`extract_realistic_expression_for_ayesha.py`** - Ayesha expression data
  - Extracts realistic expression data for Ayesha's profile

- **`convert_tcga_ov_469_to_runner_contract.py`** - Contract conversion
  - Converts TCGA-OV data to runner contract format
  - Prepares data for cohort runner

- **`merge_expression_into_cohort.py`** - Expression merging
  - Merges expression data into cohort files

### **3. Analysis Scripts** (`analysis/`)
**Purpose:** Analyze Therapy Fit results and generate reports

- **`analyze_ayesha_therapy_fit.py`** - Ayesha-specific analysis
  - Analyzes Therapy Fit results for Ayesha's profile
  - Generates Ayesha-specific reports

- **`generate_therapy_fit_results.py`** - Results generation
  - Generates summary results from validation runs
  - Creates reports and visualizations

### **4. Demo/Test Scripts** (`demo/`)
**Purpose:** Demo and testing scripts

- **`demo_therapy_fit.py`** - Demo script
  - Demonstrates Therapy Fit functionality
  - Shows example usage

- **`test_therapy_fit_endpoint.py`** - Endpoint testing
  - Tests `/api/efficacy/predict` endpoint
  - Validates API responses

- **`run_therapy_fit_test_cases.py`** - Test cases
  - Runs test cases for Therapy Fit
  - Validates specific scenarios

- **`simulate_test_output.py`** - Output simulation
  - Simulates test outputs for development

---

## 🔗 Related Backend Code

**API Endpoints:**
- `api/routers/ayesha_therapy_fit.py` - Therapy Fit API endpoint
- `api/routers/efficacy.py` - Main efficacy endpoint (`/api/efficacy/predict`)

**Services:**
- `api/services/efficacy_orchestrator/` - S/P/E orchestrator
- `api/services/ayesha_care_plan/` - Ayesha care plan service

---

**Last Updated:** January 28, 2025
