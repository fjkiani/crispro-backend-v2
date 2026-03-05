"""
PLCO API Router
================
FastAPI endpoints for querying PLCO data from Supabase.
Frontend-ready: designed for benchmark/analysis screens.

Mounts at: /api/plco/
"""
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
import os, sys
from pathlib import Path

# Allow import of config from scripts
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "scripts" / "plco"))
from core.config import get_supabase_client, TABLE_PATIENTS, TABLE_CA125, TABLE_COVARIATES

router = APIRouter(prefix="/api/plco", tags=["PLCO Research Data"])


# ── Response Models ────────────────────────────────────────────────────────────

class PLCOSummary(BaseModel):
    total_patients: int
    cancer_positive: int
    cancer_rate_pct: float
    arm1_count: int
    arm2_count: int
    ca125_rows: int


class CA125KineticsRow(BaseModel):
    plco_id: str
    ovar_cancer: int
    ovar_stage: Optional[float]
    ovar_grade: Optional[float]
    ca125_t0: Optional[float]
    ca125_t1: Optional[float]
    ca125_t2: Optional[float]
    ca125_t3: Optional[float]
    ca125_t4: Optional[float]
    ca125_t5: Optional[float]
    ca125_rise_delta: Optional[float]
    ca125_peak: Optional[float]


class BenchmarkResult(BaseModel):
    benchmark: str
    metric: str
    value: float
    unit: str
    n_samples: int


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/summary", response_model=PLCOSummary)
async def get_plco_summary():
    """
    Get high-level PLCO dataset summary.
    Used by the frontend dashboard header.
    """
    try:
        client = get_supabase_client()

        total = client.table(TABLE_PATIENTS).select("*", count="exact").limit(1).execute().count or 0
        positive = client.table(TABLE_PATIENTS).select("*", count="exact").eq("ovar_cancer", 1).execute().count or 0
        arm1 = client.table(TABLE_PATIENTS).select("*", count="exact").eq("arm", 1).execute().count or 0
        arm2 = client.table(TABLE_PATIENTS).select("*", count="exact").eq("arm", 2).execute().count or 0
        ca125_count = client.table(TABLE_CA125).select("*", count="exact").limit(1).execute().count or 0

        return PLCOSummary(
            total_patients=total,
            cancer_positive=positive,
            cancer_rate_pct=round(positive / total * 100, 4) if total else 0,
            arm1_count=arm1,
            arm2_count=arm2,
            ca125_rows=ca125_count,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/ca125-kinetics", response_model=List[CA125KineticsRow])
async def get_ca125_kinetics(
    cancer_only: bool = Query(False, description="Only return cancer-positive cases"),
    limit: int = Query(100, le=1000, description="Max rows to return"),
    offset: int = Query(0, description="Pagination offset"),
    min_rise_delta: Optional[float] = Query(None, description="Filter by min CA-125 rise delta"),
):
    """
    Query the pre-computed PLCO CA-125 kinetics materialized view.
    Returns longitudinal CA-125 with computed rise_delta for each patient.
    Used for Layer 4 kinetics model development and frontend benchmarks.
    """
    try:
        client = get_supabase_client()
        query = client.table("plco_cancer_kinetics").select("*")

        if cancer_only:
            query = query.eq("ovar_cancer", 1)
        if min_rise_delta is not None:
            query = query.gte("ca125_rise_delta", min_rise_delta)

        res = query.range(offset, offset + limit - 1).execute()
        return res.data or []
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/benchmark/ca125-threshold", response_model=List[BenchmarkResult])
async def benchmark_ca125_threshold(
    threshold: float = Query(35.0, description="CA-125 threshold U/mL (standard: 35)"),
):
    """
    Benchmark: what is the sensitivity/specificity of a CA-125 threshold
    for detecting ovarian cancer in the PLCO population?
    Uses peak CA-125 value across all timepoints.
    Used by frontend analysis/benchmark screen.
    """
    try:
        client = get_supabase_client()
        # Pull all cases with kinetics data
        res = client.table("plco_cancer_kinetics").select(
            "ovar_cancer, ca125_peak"
        ).not_.is_("ca125_peak", "null").execute()

        data = res.data or []
        n = len(data)
        if n == 0:
            raise HTTPException(status_code=404, detail="No kinetics data available")

        tp = sum(1 for r in data if r["ovar_cancer"] == 1 and (r["ca125_peak"] or 0) >= threshold)
        fn = sum(1 for r in data if r["ovar_cancer"] == 1 and (r["ca125_peak"] or 0) < threshold)
        fp = sum(1 for r in data if r["ovar_cancer"] == 0 and (r["ca125_peak"] or 0) >= threshold)
        tn = sum(1 for r in data if r["ovar_cancer"] == 0 and (r["ca125_peak"] or 0) < threshold)

        sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0
        specificity = tn / (tn + fp) if (tn + fp) > 0 else 0
        ppv = tp / (tp + fp) if (tp + fp) > 0 else 0
        npv = tn / (tn + fn) if (tn + fn) > 0 else 0

        return [
            BenchmarkResult(benchmark=f"CA-125 ≥ {threshold}", metric="sensitivity", value=round(sensitivity, 4), unit="ratio", n_samples=n),
            BenchmarkResult(benchmark=f"CA-125 ≥ {threshold}", metric="specificity", value=round(specificity, 4), unit="ratio", n_samples=n),
            BenchmarkResult(benchmark=f"CA-125 ≥ {threshold}", metric="ppv", value=round(ppv, 4), unit="ratio", n_samples=n),
            BenchmarkResult(benchmark=f"CA-125 ≥ {threshold}", metric="npv", value=round(npv, 4), unit="ratio", n_samples=n),
        ]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/patients/{plco_id}")
async def get_patient(plco_id: str):
    """
    Get full profile for a single PLCO patient.
    Joins patient, CA-125 series, and covariates.
    """
    try:
        client = get_supabase_client()

        patient = client.table(TABLE_PATIENTS).select("*").eq("plco_id", plco_id).single().execute()
        if not patient.data:
            raise HTTPException(status_code=404, detail=f"Patient {plco_id} not found")

        ca125 = client.table(TABLE_CA125).select("*").eq("plco_id", plco_id).order("timepoint").execute()
        covariates = client.table(TABLE_COVARIATES).select("*").eq("plco_id", plco_id).single().execute()

        return {
            "patient":    patient.data,
            "ca125":      ca125.data or [],
            "covariates": covariates.data,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
