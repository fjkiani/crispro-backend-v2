"""
Surrogate Validation Platform API Router

Endpoints:
1. POST /api/surrogate/validate - Validate a surrogate biomarker hypothesis
2. GET /api/surrogate/health - Health check
"""

import logging
from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any

from api.services.surrogate_validator import SurrogateValidator
from api.services.surrogate_validator.models import (
    SurrogateValidationRequest,
    SurrogateValidationResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/surrogate", tags=["surrogate-validation"])


def get_surrogate_validator() -> SurrogateValidator:
    """Dependency for SurrogateValidator."""
    return SurrogateValidator()


@router.post("/validate", response_model=SurrogateValidationResponse)
async def validate_surrogate_hypothesis(
    request: SurrogateValidationRequest,
    validator: SurrogateValidator = Depends(get_surrogate_validator),
):
    """
    Validate a surrogate biomarker hypothesis.
    
    Example request:
    ```json
    {
        "biomarker": {
            "name": "ECW/TBW Surrogate",
            "formula": "(BMI / albumin) * (1 + (age - 60) * 0.01)",
            "threshold": 0.42,
            "threshold_direction": "greater",
            "source": "Katsura et al. 2023"
        },
        "endpoint": {
            "name": "Platinum Resistance",
            "field": "pfs_days",
            "threshold": 180,
            "operator": "<"
        },
        "disease": "ovarian_cancer",
        "cohort_source": "path/to/tcga_ov_enriched_v3.json",
        "comparator": {
            "name": "BRCA/HRD Alone",
            "predictors": ["brca_mutated", "hrd_high"]
        },
        "output_dir": "publications/07-ecw-tbw-resistance/"
    }
    ```
    """
    try:
        result = await validator.validate_surrogate_hypothesis(request)
        return result
    except Exception as e:
        logger.error(f"Surrogate validation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "surrogate-validation-platform",
    }



















