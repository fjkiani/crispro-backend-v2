# Questions for Manager - Scenario Implementation

**Date**: January 26, 2025  
**Context**: Implementing multiple L2/L3 scenarios based on manager feedback

---

## 🎯 Questions

### **Q1: BASELINE_EXPR Values - What Should We Use?**

**Manager's Guidance**: 
> "Create a BASELINE_EXPR dict for all required genes (e.g., constant 7.5 log2(TPM+1) or a per-pathway baseline)."

**Options**:
1. **Simple constant**: 7.5 for all ~100+ genes (fastest)
2. **Per-pathway baselines**: DDR=7.5, PI3K=8.0, VEGF=8.5, MAPK=7.8, EFFLUX=8.0 (manager's suggestion)
3. **Real TCGA-OV medians**: Extract from TCGA-OV patients (most accurate, but requires extraction script)

**Question**: Which approach should we use for initial implementation?
- **Recommendation**: Start with per-pathway baselines (Option 2) for immediate implementation, then optionally replace with real medians later?

---

### **Q2: L3 Scenario L2 Base - How Should L3 Build on L2?**

**Current Understanding**: L3 scenarios need L2 data (NGS + HRD + TMB) as a base, then add expression + CA-125.

**Options**:
1. **Fixed L2 base**: All L3 scenarios use the same L2 scenario (e.g., `S1_HRDhigh_TMBhigh`) as base
2. **Configurable L2 base**: Each L3 scenario specifies which L2 scenario it builds on
3. **Independent L3**: L3 scenarios include their own HRD/TMB values (no L2 dependency)

**Question**: Which approach should we use?
- **Recommendation**: Option 1 (fixed L2 base) for simplicity, or Option 2 for more flexibility?

---

### **Q3: Completeness Score - Hard-Coded or Calculated?**

**Manager's Guidance**:
> "update completeness score accordingly (0.70–0.80 for L2)"

**Current Code**: Scenarios have hard-coded `completeness_score` values (0.75, 0.72, 0.70, etc.)

**Options**:
1. **Hard-coded in scenarios**: Each scenario specifies its completeness_score (as manager's examples show)
2. **Calculated dynamically**: Compute completeness based on what fields are present
3. **Hybrid**: Calculate but allow scenario override

**Question**: Should we keep hard-coded values in scenarios, or calculate dynamically?
- **Recommendation**: Keep hard-coded (simpler, matches manager's examples)?

---

### **Q4: Default Scenario Selection - Which Should Be Default?**

**Manager's Examples**: S1 is always the first/optimistic scenario (HRD-high/TMB-high for L2, VEGF-high/CA-125-high for L3)

**Question**: When `scenario_id` is not provided, should we:
- Default to `S1_HRDhigh_TMBhigh` for L2?
- Default to `S1_VEGFhigh_CA125high` for L3?
- Or use different defaults?

**Recommendation**: Use S1 (optimistic) as default for both - matches manager's examples and shows "best-case" predictions?

---

### **Q5: Expression Gene Coverage - Full List or Subset?**

**Manager's L3 Examples**: Show ~15 genes (VEGFA, KDR, ABCB1, BRCA1, CD274, etc.)

**Reality**: We need ~100+ genes (all from `OVARIAN_PATHWAYS`)

**Question**: Should I:
1. Generate complete `BASELINE_EXPR` with ALL required genes (~100+)
2. Then apply scenario-specific overrides to the subset shown in manager's examples
3. This ensures no missing gene errors while still showing pathway-specific tilts

**Recommendation**: Yes, this matches manager's guidance: "Ensure every required gene is present by final merge: expr = {**BASELINE_EXPR, **scenario_overrides}"

---

### **Q6: Scenario Validation - Should We Validate Scenario Combinations?**

**Question**: Should we validate that:
- L2 scenarios have valid HRD/TMB ranges?
- L3 scenarios have all required genes in expression dict?
- Completeness scores match the level (L2: 0.70-0.80, L3: 0.82-0.88)?

**Recommendation**: Add validation with clear error messages?

---

## 📋 Summary - What I Can Implement Without Questions

**I can implement immediately**:
1. ✅ Fix `calculate_completeness_level()` bug (P0) - clear fix
2. ✅ Create L2_SCENARIOS with 4 scenarios (S1-S4) - manager's examples are clear
3. ✅ Create L3_SCENARIOS with 3 scenarios (S1-S3) - manager's examples are clear
4. ✅ Add `scenario_id` query param support - straightforward
5. ✅ Generate BASELINE_EXPR with all required genes - I have the gene list
6. ✅ Add `/scenarios` listing endpoint - straightforward

**I need clarification on**:
- Q1: BASELINE_EXPR values (constant vs per-pathway vs real medians)
- Q2: L3 L2 base (fixed vs configurable)
- Q3: Completeness score (hard-coded vs calculated)
- Q4: Default scenario (already have recommendation)
- Q5: Expression coverage (already have recommendation)
- Q6: Validation (already have recommendation)

---

## 🚀 Proposed Approach (If Manager Doesn't Respond)

**I'll implement with reasonable defaults**:

1. **BASELINE_EXPR**: Use per-pathway baselines (DDR=7.5, PI3K=8.0, VEGF=8.5, MAPK=7.8, EFFLUX=8.0)
2. **L3 L2 Base**: Use fixed `S1_HRDhigh_TMBhigh` as base for all L3 scenarios
3. **Completeness**: Keep hard-coded values in scenarios (0.75, 0.72, 0.70 for L2; 0.85, 0.88, 0.82 for L3)
4. **Defaults**: Use S1 (optimistic) as default for both L2 and L3
5. **Expression**: Generate complete BASELINE_EXPR with all ~100+ genes, apply scenario overrides
6. **Validation**: Add basic validation (check scenario_id exists, check required fields)

**This matches manager's examples and guidance while being implementable immediately.**

---

**Status**: 📋 **QUESTIONS READY** - Waiting for manager clarification (or will proceed with defaults)
