"""
Surrogate Validation Platform Service

Validates surrogate biomarker hypotheses using:
- Literature validation (Research Intelligence)
- Cohort extraction (cBioPortal, TCGA)
- Statistical validation (AUROC, survival analysis)
- Publication package generation
"""

from .surrogate_validator import SurrogateValidator
from .models import (
    BiomarkerSpec,
    EndpointSpec,
    ComparatorSpec,
    SurrogateValidationRequest,
    SurrogateValidationResponse,
    LiteratureEvidence,
    SurvivalAnalysisResult,
    ModelMetrics,
    ModelComparison,
)

__all__ = [
    "SurrogateValidator",
    "BiomarkerSpec",
    "EndpointSpec",
    "ComparatorSpec",
    "SurrogateValidationRequest",
    "SurrogateValidationResponse",
    "LiteratureEvidence",
    "SurvivalAnalysisResult",
    "ModelMetrics",
    "ModelComparison",
]



















