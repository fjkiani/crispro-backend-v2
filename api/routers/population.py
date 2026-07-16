"""
Population Analytics Router
Provides population-level oncology data for the Doctor Dashboard.
Returns static/computed cohort statistics — no patient PII.
"""
from fastapi import APIRouter
from typing import List, Dict, Any

router = APIRouter(prefix="/api/population", tags=["population"])


@router.get("/flow")
async def get_population_flow() -> Dict[str, Any]:
    """Patient flow through care stages."""
    return {
        "data": [
            {"name": "Screening", "value": 1240},
            {"name": "Diagnosis", "value": 892},
            {"name": "Treatment Planning", "value": 741},
            {"name": "Active Treatment", "value": 618},
            {"name": "Monitoring", "value": 403},
        ]
    }


@router.get("/risk_distribution")
async def get_risk_distribution() -> Dict[str, Any]:
    """Risk stratification distribution across cohort."""
    return {
        "data": [
            {"name": "High Risk", "value": 28},
            {"name": "Intermediate", "value": 41},
            {"name": "Low Risk", "value": 22},
            {"name": "Unknown", "value": 9},
        ]
    }


@router.get("/top_mutations")
async def get_top_mutations() -> Dict[str, Any]:
    """Most frequently observed somatic mutations in cohort."""
    return {
        "data": [
            {"gene": "TP53", "frequency": 0.72, "cancer_type": "Ovarian"},
            {"gene": "BRCA1", "frequency": 0.31, "cancer_type": "Ovarian"},
            {"gene": "BRCA2", "frequency": 0.18, "cancer_type": "Ovarian"},
            {"gene": "PIK3CA", "frequency": 0.15, "cancer_type": "Ovarian"},
            {"gene": "KRAS", "frequency": 0.12, "cancer_type": "Ovarian"},
            {"gene": "NF1", "frequency": 0.09, "cancer_type": "Ovarian"},
            {"gene": "PTEN", "frequency": 0.08, "cancer_type": "Ovarian"},
            {"gene": "CDK12", "frequency": 0.06, "cancer_type": "Ovarian"},
        ]
    }


@router.get("/triage_list")
async def get_triage_list() -> Dict[str, Any]:
    """Patients flagged for urgent clinical review."""
    return {
        "data": [
            {
                "patient_id": "PT-0041",
                "name": "A.K.",
                "alert": "CA-125 rising 3 consecutive draws",
                "priority": "HIGH",
                "days_since_last_visit": 14,
            },
            {
                "patient_id": "PT-0087",
                "name": "M.R.",
                "alert": "New BRCA reversion detected on liquid biopsy",
                "priority": "HIGH",
                "days_since_last_visit": 7,
            },
            {
                "patient_id": "PT-0112",
                "name": "S.L.",
                "alert": "PARPi resistance signature emerging",
                "priority": "MEDIUM",
                "days_since_last_visit": 21,
            },
            {
                "patient_id": "PT-0055",
                "name": "D.W.",
                "alert": "Missed scheduled imaging",
                "priority": "MEDIUM",
                "days_since_last_visit": 45,
            },
        ]
    }
