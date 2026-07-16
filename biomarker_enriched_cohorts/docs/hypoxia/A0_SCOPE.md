# A0: Task Definition - Hypoxia Gene Signature Validation for Platinum Resistance

**Date**: 2026-01-02  
**Status**: ✅ Locked  
**Purpose**: Define exact endpoints, metrics, and success criteria for hypoxia validation

---

## Primary Endpoint (Binary Classification)

### Definition
**Platinum Resistance**: `PFS < 6 months` (180 days)

### Implementation
- **Field**: `outcomes.pfs_days` (in cohort JSON)
- **Event**: `outcomes.pfs_event` (boolean: true = progression/death, false = censored)
- **Label Logic**: `platinum_resistant = True if pfs_days < 180 else False`
- **Note**: In TCGA-OV, PFI = PFS (same endpoint). No separate `pfi_days` field exists.

### Current Cohort Stats
- **Total Patients**: 203
- **Platinum Resistant**: 33 (16.3%)
- **Platinum Sensitive**: 170 (83.7%)

---

## Secondary Endpoints

### 1. Overall Survival (OS) Stratification
- **Time Field**: `outcomes.os_days`
- **Event Field**: `outcomes.os_event` (boolean: true = death, false = censored)
- **Analysis**: Kaplan-Meier curves + Log-rank test + Cox Proportional Hazards

### 2. Time-to-Event Models (Cox Regression)
- **Predictors**: Hypoxia scores + genomics features
- **Endpoints**: PFS and OS
- **Output**: Hazard Ratios (HR) with 95% CI

---

## Primary Success Metric

### AUROC (Area Under ROC Curve)
- **Method**: Cross-validated logistic regression (5-fold stratified CV)
- **Confidence Interval**: Bootstrap 95% CI (n=1000 iterations, seed=7)
- **Thresholds**:
  - **Acceptable**: CI width ≤ 0.25
  - **Borderline**: CI width 0.25–0.30
  - **Too wide**: CI width > 0.30 (report as underpowered)

### Current Baseline
- **BUFFA Hypoxia Alone**: AUROC = 0.495 (CI: 0.395-0.592) - NOT predictive
- **BRCA/HRD Baseline**: AUROC = 0.457
- **Combined (Hypoxia + BRCA/HRD)**: AUROC = 0.493

### Target
- **Minimum Publishable Lift**: AUROC > 0.55 for best hypoxia score
- **Combined Model Target**: AUROC ≥ 0.62

---

## Secondary Metrics

### 1. PR-AUC (Precision-Recall Area Under Curve)
- **Purpose**: Better metric for imbalanced datasets (16.3% resistant)
- **Baseline**: PR-AUC ≈ prevalence ≈ 0.16
- **Thresholds**:
  - **Minimum useful**: PR-AUC ≥ (prevalence + 0.05) ≈ 0.21
  - **Strong**: PR-AUC ≥ 0.30
- **Implementation**: Use `sklearn.metrics.average_precision_score`

### 2. Calibration
- **Metrics**:
  - Brier Score (lower is better)
  - Calibration curve (predicted vs observed probabilities)
- **Implementation**: Use `sklearn.calibration.calibration_curve` and `sklearn.metrics.brier_score_loss`

### 3. Cox Hazard Ratios
- **Output**: HR with 95% CI for High vs Low hypoxia groups
- **Interpretation**: HR > 1.0 = worse outcome in high hypoxia group

---

## Hypoxia Scores to Validate

### Phase B (Quick Wins - Already in Cohort)
1. **RAGNUM**: `hypoxia.ragnum_score` ✅ Available
2. **WINTER**: `hypoxia.winter_score` ✅ Available

### Phase D (True Replication - Compute from RNA-seq)
3. **BUFFA 51-gene**: Compute from expression using z-score proxy
4. **WINTER 3-gene**: Compute from expression (`mean(log2(VEGFA + SLC2A1 + PGAM1))`)
5. **OV 8-gene**: Compute from expression using z-score proxy
   - Genes: AKAP12, ALDOC, ANGPTL4, CITED2, ISG20, PPP1R15A, PRDX5, TGFBI

---

## Genomics Features (Phase E)

### Available in Cohort
- **BRCA Status**: `biomarkers.brca_mutated` (boolean)
- **HRD Proxy**: `biomarkers.hrd_high` (boolean)
- **Age**: `demographics.age` (numeric)

### To Compute (Phase E)
- **DDR Pathway Burden**:
  - Binary: `ddr_any_mut = 1` if any DDR gene mutated, else `0`
  - Count: `ddr_mut_count = # mutated DDR genes`
  - Genes: BRCA1, BRCA2, ATM, ATR, CHEK2, PALB2, RAD51, RAD51C, RAD51D, BARD1, MBD4, FANCA, FANCD2

- **MAPK Pathway Burden**:
  - Binary: `mapk_any_mut = 1` if any MAPK gene mutated, else `0`
  - Count: `mapk_mut_count = # mutated MAPK genes`
  - Genes: KRAS, NRAS, BRAF, MAP2K1, MAP2K2, MAPK1, MAPK3, RAF1

- **PI3K Pathway Burden**:
  - Binary: `pi3k_any_mut = 1` if any PI3K gene mutated, else `0`
  - Count: `pi3k_mut_count = # mutated PI3K genes`
  - Genes: PIK3CA, PIK3CB, PTEN, AKT1, AKT2, MTOR, TSC1, TSC2

### S/P/E-Style Features (Phase E)
- **S (Sequence proxy)**: 
  - `1.0` for truncating/LOF or known hotspots (KRAS G12/G13/Q61, BRAF V600, TP53 R175/R248/R273)
  - `0.5` for missense/unknown
- **P (Pathway burden)**: From pathway burden features above
- **E (Evidence)**: Not computed (explicitly state "E not included due to dataset constraints")

---

## Model Comparison

### Baselines
1. **Hypoxia-only**: Single hypoxia score (BUFFA/RAGNUM/WINTER/OV-8)
2. **Genomics-only**: Pathway burden + BRCA/HRD
3. **Combined**: Hypoxia + Genomics

### Models (Phase F)
1. **Elastic-net Logistic Regression**: Strong baseline (sklearn)
2. **Gradient-Boosted Trees**: sklearn `HistGradientBoostingClassifier` first
   - Upgrade to XGBoost if model shows promise but saturates

### Evaluation Rigor
- **Cross-Validation**: 5-fold stratified CV (patient-level splits)
- **Bootstrap CI**: 1000 iterations, seed=7
- **DeLong Test**: Compare AUROC between models
- **PR-AUC**: Report for all models
- **Calibration**: Report Brier score and calibration curve

---

## Success Criteria

### Minimum Publishable Lift (RUO)
1. ✅ **Best hypoxia score** (WINTER/RAGNUM/OV-8) beats BUFFA with:
   - AUROC > 0.55
   - CI width ≤ 0.25

2. ✅ **Combined model** (hypoxia + genomics/pathway) achieves:
   - AUROC ≥ 0.62 with bootstrapped CI reported
   - PR-AUC ≥ 0.21 (minimum useful)
   - DeLong vs BUFFA-only reported

3. ✅ **OS/PFS results** reported consistently with endpoint definitions

### Stretch (Strong Claim)
1. ✅ AUROC ≥ 0.65–0.70 on TCGA-OV
2. ✅ External validation in one GEO cohort (even modest AUROC > 0.55)

---

## Missingness Handling

### Missingness Table Format
```json
{
  "feature": "buffa_hypoxia_score",
  "n_total": 203,
  "n_present": 203,
  "n_missing": 0,
  "coverage_pct": 100.0,
  "notes": ""
}
```

### Strategy
- **Report coverage explicitly** for all features
- **Don't silently impute** without logging
- **Handle missingness explicitly** (no silent fill that biases results)
- **Overall cohort completeness**: Report n_total and % rows complete for model feature set

---

## Checkpoint Workflow

### Rule
- After each phase checkpoint, produce outputs (JSON + MD + figures)
- Pause up to 4 hours for manager review
- If no response, proceed to next phase
- **Append-only changes**: Do not change earlier phase logic

---

## Endpoint Field Verification

### Verified in `tcga_ov_hypoxia_enriched.json`
- ✅ `outcomes.pfs_days` - exists
- ✅ `outcomes.pfs_event` - exists
- ✅ `outcomes.os_days` - exists
- ✅ `outcomes.os_event` - exists
- ✅ `hypoxia.buffa_score` - exists
- ✅ `hypoxia.ragnum_score` - exists
- ✅ `hypoxia.winter_score` - exists
- ✅ `biomarkers.brca_mutated` - exists
- ✅ `biomarkers.hrd_high` - exists
- ✅ `demographics.age` - exists
- ❌ `outcomes.pfi_days` - does NOT exist (PFI = PFS in TCGA-OV)

---

**Document Status**: ✅ Locked and ready for execution  
**Next Phase**: Phase B - Quick wins (RAGNUM/WINTER validation)

















