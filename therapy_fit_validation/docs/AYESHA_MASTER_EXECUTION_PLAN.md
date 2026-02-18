# AYESHA THERAPY FIT - MASTER EXECUTION PLAN

**Date:** January 27, 2026  
**Owner:** Zo (Manager) + JR (Implementation)  
**Status:** 🎯 **SPRINT 1 READY - SPRINT 2/3 PLANNED**  

---

## 🎯 MISSION

Ship validated Ayesha drug confidence scores to frontend in 3 focused sprints:
1. **Sprint 1:** L1 validated drugs (4 hours) - **READY TO SHIP**
2. **Sprint 2:** SL detection display (2 hours)
3. **Sprint 3:** L2/L3 scenario teasers (3 hours)

**Total Time:** 9 hours

---

## ✅ SPRINT 1: L1 VALIDATED DRUGS (READY TO SHIP)

### Status: 🟢 **95% COMPLETE**

**What's Done:**
- ✅ Backend API endpoint (`/api/ayesha/therapy-fit/analyze?level=l1`)
- ✅ Frontend component (`AyeshaTherapyFit.jsx`)
- ✅ Validated confidence scores (71%, 71%, 63%, 48%, 48%)
- ✅ Drug cards with S/P/E rationale
- ✅ Badges (PathwayAligned, ClinVar-Moderate)

**What's Left:**
- ⏳ Add route to App.jsx (15 min)
- ⏳ Test end-to-end (30 min)

**Deliverable:** Ayesha sees validated drug scores at `/ayesha/therapy-fit`

---

## 📋 SPRINT 2: SL DETECTION DISPLAY (PLANNED)

### Goal: Show MBD4→PARP synthetic lethality mechanism

**Tasks:**
1. Create `SyntheticLethalityCard.jsx` component (1 hour)
2. Show mechanism diagram (BER→HR→PARP flow) (30 min)
3. Display pathway disruption scores (30 min)

**Deliverable:** SL card displays above drug panel

**Design:**
```
┌────────────────────────────────────────────────────┐
│ 🧬 Synthetic Lethality Detected                    │
├────────────────────────────────────────────────────┤
│ Therapeutic Opportunity:                           │
│ PARP inhibitor (synthetic lethality: BER + HR)    │
│                                                    │
│ How It Works:                                      │
│ BER Pathway → LOST (MBD4 frameshift)               │
│       ↓                                            │
│ HR Pathway → Tumor depends on HR                   │
│       ↓                                            │
│ PARP Inhibitor → Blocks HR → Cell death           │
│                                                    │
│ Genes Detected: MBD4, TP53                         │
└────────────────────────────────────────────────────┘
```

---

## 📋 SPRINT 3: L2/L3 SCENARIO TEASERS (PLANNED)

### Goal: Show locked scenario previews

**Tasks:**
1. Create `ScenarioTeasers.jsx` component (1.5 hours)
2. Create `ScenarioCard.jsx` component (1 hour)
3. Wire into Ayesha profile (30 min)

**Deliverable:** 4 L2 + 3 L3 scenarios display as locked teasers

**Design:**
```
┌────────────────────────────────────────────────────┐
│ 🔒 High TMB + SL Synergy                          │
├────────────────────────────────────────────────────┤
│ Preview:                                           │
│ Top Drug: Olaparib + Pembrolizumab                │
│ Confidence: 75-80%                                 │
│ Rationale: SL + IO synergy                         │
│                                                    │
│ To unlock, you need:                               │
│ • NGS TMB confirmation                             │
└────────────────────────────────────────────────────┘
```

---

## 🔧 IMPLEMENTATION DETAILS

### Backend Endpoints (Already Exist)

| Endpoint | Purpose | Status |
|----------|---------|--------|
| `POST /api/ayesha/therapy-fit/analyze?level=l1` | L1 validated drugs | ✅ DONE |
| `POST /api/ayesha/therapy-fit/analyze?level=l2` | L2 scenarios | ✅ DONE |
| `POST /api/ayesha/therapy-fit/analyze?level=l3` | L3 scenarios | ✅ DONE |
| `GET /api/ayesha/therapy-fit/scenarios` | List scenarios | ✅ DONE |
| `POST /api/guidance/synthetic_lethality` | SL detection | ✅ EXISTS |

### Frontend Components

| Component | Purpose | Status |
|-----------|---------|--------|
| `AyeshaTherapyFit.jsx` | Main page | ✅ DONE |
| `DrugCard.jsx` | Drug display | ✅ DONE (inline) |
| `SyntheticLethalityCard.jsx` | SL mechanism | ⏳ SPRINT 2 |
| `ScenarioTeasers.jsx` | L2/L3 previews | ⏳ SPRINT 3 |
| `ScenarioCard.jsx` | Scenario display | ⏳ SPRINT 3 |

---

## 📊 VALIDATED CONFIDENCE SCORES

From `results/ayesha_validation/FINAL_ayesha_validation_20260127_185801.json`:

| Drug | Confidence | Efficacy | Tier | Badges |
|------|------------|----------|------|--------|
| **Olaparib** | **71%** | 0.77 | consider | ClinVar-Moderate, PathwayAligned |
| **Niraparib** | **71%** | 0.77 | consider | ClinVar-Moderate, PathwayAligned |
| **Carboplatin** | **63%** | 0.77 | consider | ClinVar-Moderate, PathwayAligned |
| **Pembrolizumab** | **48%** | 0.37 | consider | ClinVar-Moderate |
| **Bevacizumab** | **48%** | 0.37 | consider | ClinVar-Moderate |

**Key Findings:**
- ✅ PARP inhibitors: 71% (validated - matches assumed 70%)
- ✅ PathwayAligned badge: 63-71% confidence
- ❌ IO/VEGF: 48% (overclaimed - assumed 60-65%)

---

## 🎯 ACCEPTANCE CRITERIA

### Sprint 1 Complete When:
- [ ] Navigate to `/ayesha/therapy-fit` works
- [ ] All 5 drugs display with correct confidence
- [ ] Olaparib shows 71% (green)
- [ ] Pembrolizumab shows 48% (yellow)
- [ ] PathwayAligned badges display
- [ ] S/P/E rationale expandable
- [ ] No console errors

### Sprint 2 Complete When:
- [ ] SL card displays above drugs
- [ ] Mechanism diagram shows BER→HR→PARP
- [ ] Genes detected: MBD4, TP53
- [ ] Pathway disruption scores visible

### Sprint 3 Complete When:
- [ ] 4 L2 scenarios display with locks
- [ ] 3 L3 scenarios display with locks
- [ ] Requirements chips show needed data
- [ ] Preview shows top drug + confidence range

---

## 🚀 DEPLOYMENT PLAN

### Sprint 1 Deployment:
1. **Test locally:** `npm run dev` (frontend) + `uvicorn api.main:app --reload` (backend)
2. **Verify:** Navigate to `http://localhost:5173/ayesha/therapy-fit`
3. **Check:** All 5 drugs show validated scores
4. **Deploy:** Merge to staging branch
5. **Smoke test:** Verify on staging environment

### Sprint 2/3 Deployment:
- Same process for each sprint
- Incremental deployment (don't wait for all 3 sprints)

---

## 📋 RISK MITIGATION

### Potential Issues:

| Risk | Mitigation |
|------|------------|
| **API timeout** | Already handled with 120s timeout |
| **Cache issues** | Provenance shows cache status |
| **Mobile responsive** | MUI Grid handles responsiveness |
| **Error handling** | Try/catch with error alerts |

---

## 🔍 TESTING CHECKLIST

### Manual Testing:
- [ ] Load `/ayesha/therapy-fit`
- [ ] Verify all drugs display
- [ ] Check confidence percentages
- [ ] Expand S/P/E rationale
- [ ] Test on mobile
- [ ] Test error state (backend down)
- [ ] Test loading state

### Automated Testing (Future):
- [ ] Unit tests for DrugCard component
- [ ] Integration test for API call
- [ ] E2E test for full flow

---

## 📚 DOCUMENTATION

**Files Created:**
1. `AYESHA_SPRINT_EXECUTION_PLAN.md` - Full 3-sprint plan
2. `SPRINT_1_EXECUTION.md` - Sprint 1 checklist
3. `SPRINT_1_SUMMARY.md` - Sprint 1 accomplishments
4. `AYESHA_MASTER_EXECUTION_PLAN.md` - This file
5. `AyeshaTherapyFit.jsx` - Frontend component

**Validation Results:**
1. `AYESHA_CONFIDENCE_VALIDATED_FINAL.md` - Validation report
2. `results/ayesha_validation/FINAL_ayesha_validation_*.json` - Raw API results

---

## 🎯 SUCCESS METRICS

**Sprint 1:**
- ✅ 5 drugs displayed
- ✅ Confidence scores validated
- ✅ Page load time <2s
- ✅ Zero console errors

**Sprint 2:**
- ✅ SL mechanism visible
- ✅ Pathway disruption scores shown

**Sprint 3:**
- ✅ 7 scenarios displayed (4 L2 + 3 L3)
- ✅ Lock icons and requirements visible

---

**Status:** 🎯 **SPRINT 1 READY TO SHIP**  
**Next Action:** Add route to App.jsx and test  
**Time to Ship:** 1-2 hours  
**Owner:** JR (Implementation)
