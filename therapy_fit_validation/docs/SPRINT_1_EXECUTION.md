# AYESHA SPRINT 1 - EXECUTION CHECKLIST

**Date:** January 27, 2026  
**Goal:** Ship validated L1 drug scores to Ayesha frontend  
**Time:** 4 hours  
**Status:** 🎯 READY TO EXECUTE  

---

## ✅ WHAT WE HAVE (Validated)

From `results/ayesha_validation/FINAL_ayesha_validation_20260127_185801.json`:

| Drug | Confidence | Status |
|------|------------|--------|
| **Olaparib** | **71%** | ✅ VALIDATED |
| **Niraparib** | **71%** | ✅ VALIDATED |
| **Carboplatin** | **63%** | ✅ VALIDATED |
| **Pembrolizumab** | **48%** | ✅ VALIDATED |
| **Bevacizumab** | **48%** | ✅ VALIDATED |

---

## 🎯 SPRINT 1 TASKS

### Task 1: Backend Already Exists ✅

**File:** `/api/routers/ayesha_therapy_fit.py`

**Endpoint:** `POST /api/ayesha/therapy-fit/analyze?level=l1`

**Status:** ✅ **ALREADY IMPLEMENTED**

**What it does:**
- Calls `/api/efficacy/predict` with Ayesha's mutations
- Returns validated S/P/E scores
- Includes pathway alignment, badges, rationale

**Test it:**
```bash
curl -X POST "http://localhost:8000/api/ayesha/therapy-fit/analyze?level=l1"
```

---

### Task 2: Create Simple Frontend Component (2 hours)

**File:** `oncology-frontend/src/pages/AyeshaTherapyFit.jsx`

```jsx
import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Container,
  Typography,
  Grid,
  Card,
  CardContent,
  LinearProgress,
  Chip,
  Box,
  Alert,
  AlertTitle
} from '@mui/material';

export function AyeshaTherapyFit() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['ayesha-therapy-fit-l1'],
    queryFn: async () => {
      const response = await fetch('/api/ayesha/therapy-fit/analyze?level=l1', {
        method: 'POST'
      });
      if (!response.ok) throw new Error('Failed to load therapy fit');
      return response.json();
    }
  });
  
  if (isLoading) return <Typography>Loading...</Typography>;
  if (error) return <Typography color="error">Error: {error.message}</Typography>;
  
  const l1Data = data?.results?.l1;
  const drugs = l1Data?.drugs || [];
  
  return (
    <Container maxWidth="lg" sx={{ py: 4 }}>
      <Typography variant="h4" gutterBottom>
        Ayesha's Therapy Fit Analysis
      </Typography>
      
      <Typography variant="body1" color="text.secondary" gutterBottom>
        Level 1 - Based on current data (germline mutations + IHC biomarkers)
      </Typography>
      
      <Grid container spacing={3} sx={{ mt: 2 }}>
        {drugs.map((drug) => (
          <Grid item xs={12} md={6} key={drug.name}>
            <DrugCard drug={drug} />
          </Grid>
        ))}
      </Grid>
    </Container>
  );
}

function DrugCard({ drug }) {
  const confidence = drug.confidence || 0;
  const confidencePercent = Math.round(confidence * 100);
  
  const getColor = (conf) => {
    if (conf >= 0.7) return 'success';
    if (conf >= 0.5) return 'warning';
    return 'default';
  };
  
  return (
    <Card>
      <CardContent>
        {/* Header */}
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
          <Typography variant="h6">{drug.name}</Typography>
          <Chip 
            label={`${confidencePercent}%`}
            color={getColor(confidence)}
            size="large"
          />
        </Box>
        
        {/* Confidence Bar */}
        <LinearProgress 
          variant="determinate" 
          value={confidencePercent}
          color={getColor(confidence)}
          sx={{ height: 10, borderRadius: 1, mb: 2 }}
        />
        
        {/* Badges */}
        {drug.badges && drug.badges.length > 0 && (
          <Box display="flex" gap={1} mb={2} flexWrap="wrap">
            {drug.badges.map((badge) => (
              <Chip key={badge} label={badge} size="small" variant="outlined" />
            ))}
          </Box>
        )}
        
        {/* Efficacy & Tier */}
        <Box display="flex" justifyContent="space-between" mb={2}>
          <Typography variant="body2" color="text.secondary">
            Efficacy: {drug.efficacy_score?.toFixed(2)}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Tier: {drug.evidence_tier}
          </Typography>
        </Box>
        
        {/* Rationale */}
        {drug.rationale && drug.rationale.length > 0 && (
          <Box sx={{ bgcolor: 'background.default', p: 2, borderRadius: 1 }}>
            <Typography variant="caption" color="text.secondary" gutterBottom>
              Why this confidence:
            </Typography>
            {drug.rationale.map((r, i) => (
              <Typography key={i} variant="body2" sx={{ mt: 0.5 }}>
                • {r.type}: {r.percentile ? `${(r.percentile * 100).toFixed(0)}%` : r.strength}
              </Typography>
            ))}
          </Box>
        )}
      </CardContent>
    </Card>
  );
}
```

**Deliverable:** Simple page showing validated drug scores

---

### Task 3: Add Route to App (15 min)

**File:** `oncology-frontend/src/App.jsx`

```jsx
import { AyeshaTherapyFit } from './pages/AyeshaTherapyFit';

// In routes:
<Route path="/ayesha/therapy-fit" element={<AyeshaTherapyFit />} />
```

---

### Task 4: Test End-to-End (30 min)

1. **Start backend:**
   ```bash
   cd oncology-backend-minimal
   uvicorn api.main:app --reload
   ```

2. **Start frontend:**
   ```bash
   cd oncology-frontend
   npm run dev
   ```

3. **Navigate to:** `http://localhost:5173/ayesha/therapy-fit`

4. **Verify:**
   - ✅ Olaparib shows 71%
   - ✅ Niraparib shows 71%
   - ✅ Carboplatin shows 63%
   - ✅ Pembrolizumab shows 48%
   - ✅ Bevacizumab shows 48%
   - ✅ Badges display (PathwayAligned, ClinVar-Moderate)
   - ✅ S/P/E rationale shows

---

## 📋 ACCEPTANCE CRITERIA

- [ ] Backend endpoint returns validated scores
- [ ] Frontend displays all 5 drugs
- [ ] Confidence percentages match validation results
- [ ] Badges display correctly
- [ ] S/P/E rationale visible
- [ ] Page loads in <2 seconds

---

## 🚀 NEXT SPRINT

**Sprint 2:** Add SL detection card (2 hours)
**Sprint 3:** Add L2/L3 scenario teasers (3 hours)

---

**Status:** 🎯 **READY - Execute Task 2 (Frontend Component)**  
**Blocker:** None - backend already works  
**Time Estimate:** 2-3 hours total
