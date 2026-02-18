"""
Pydantic Models for Surrogate Validation Platform
"""
from typing import Dict, List, Any, Optional, Union
from pydantic import BaseModel, Field


class BiomarkerSpec(BaseModel):
    """Specification for a surrogate biomarker."""
    name: str = Field(..., description="Biomarker name (e.g., 'ECW/TBW Surrogate')")
    formula: str = Field(..., description="Python expression for computing biomarker (e.g., '(BMI / albumin) * (1 + (age - 60) * 0.01)')")
    threshold: float = Field(..., description="Threshold value for high/low grouping")
    threshold_direction: str = Field(default="greater", description="'greater' (high > threshold) or 'less' (high < threshold)")
    source: Optional[str] = Field(None, description="Source/reference for formula (e.g., 'Katsura et al. 2023')")


class EndpointSpec(BaseModel):
    """Specification for an endpoint (outcome)."""
    name: str = Field(..., description="Endpoint name (e.g., 'Platinum Resistance')")
    field: str = Field(..., description="Field name in cohort data (e.g., 'pfs_days')")
    threshold: float = Field(..., description="Threshold value")
    operator: str = Field(..., description="Comparison operator ('<', '>', '<=', '>=')")


class ComparatorSpec(BaseModel):
    """Specification for a baseline/comparator model."""
    name: str = Field(..., description="Comparator model name (e.g., 'BRCA/HRD Alone')")
    predictors: List[str] = Field(..., description="List of predictor variable names")


class SurrogateValidationRequest(BaseModel):
    """Request for validating a surrogate biomarker hypothesis."""
    biomarker: BiomarkerSpec = Field(..., description="Surrogate biomarker specification")
    endpoint: EndpointSpec = Field(..., description="Endpoint specification")
    disease: str = Field(..., description="Disease/cancer type (e.g., 'ovarian_cancer')")
    cohort_source: str = Field(..., description="Cohort source (e.g., 'tcga_ov_pan_can_atlas_2018' or path to JSON)")
    comparator: Optional[ComparatorSpec] = Field(None, description="Baseline/comparator model specification")
    output_dir: Optional[str] = Field(None, description="Output directory for publication package")


class LiteratureEvidence(BaseModel):
    """Literature validation evidence."""
    papers_found: int = Field(..., description="Number of papers found")
    key_papers: List[Dict[str, Any]] = Field(default_factory=list, description="Key papers with effect sizes")
    keyword_ground_truth: Dict[str, int] = Field(default_factory=dict, description="PubMed keyword frequencies")
    mechanism_synthesis: Optional[str] = Field(None, description="LLM-extracted biological mechanism")
    evidence_tier: str = Field(..., description="Evidence tier: 'Supported', 'Consider', or 'Insufficient'")


class SurvivalAnalysisResult(BaseModel):
    """Survival analysis results."""
    logrank_p_value: Optional[float] = Field(None, description="Log-rank test p-value")
    logrank_statistic: Optional[float] = Field(None, description="Log-rank test statistic")
    median_survival_high: Optional[float] = Field(None, description="Median survival for high group (days)")
    median_survival_low: Optional[float] = Field(None, description="Median survival for low group (days)")
    cox_hr: Optional[float] = Field(None, description="Cox hazard ratio (high vs low)")
    cox_hr_ci: Optional[List[float]] = Field(None, description="Cox HR 95% confidence interval")
    cox_p_value: Optional[float] = Field(None, description="Cox regression p-value")


class ModelMetrics(BaseModel):
    """Model performance metrics."""
    auroc: float = Field(..., description="Area under ROC curve")
    auroc_ci: List[float] = Field(..., description="AUROC 95% confidence interval")
    sensitivity: float = Field(..., description="Sensitivity (recall)")
    specificity: float = Field(..., description="Specificity")
    ppv: float = Field(..., description="Positive predictive value (precision)")
    npv: float = Field(..., description="Negative predictive value")


class ModelComparison(BaseModel):
    """Model comparison results."""
    improvement: float = Field(..., description="AUROC improvement (surrogate - baseline)")
    improvement_pct: float = Field(..., description="AUROC improvement percentage")
    is_significant: bool = Field(..., description="Whether improvement is statistically significant (p < 0.05)")
    delong_p_value: float = Field(..., description="DeLong test p-value")


class SurrogateValidationResponse(BaseModel):
    """Response from surrogate validation."""
    hypothesis: str = Field(..., description="Validated hypothesis statement")
    cohort: Dict[str, Any] = Field(..., description="Cohort information")
    literature_evidence: Optional[LiteratureEvidence] = Field(None, description="Literature validation results")
    survival_analysis: Optional[SurvivalAnalysisResult] = Field(None, description="Survival analysis results")
    baseline_model: Optional[ModelMetrics] = Field(None, description="Baseline model metrics")
    surrogate_model: Optional[ModelMetrics] = Field(None, description="Surrogate model metrics")
    model_comparison: Optional[ModelComparison] = Field(None, description="Model comparison results")
    output_files: Dict[str, str] = Field(default_factory=dict, description="Paths to generated output files")
    status: str = Field(..., description="Validation status: 'complete', 'partial', or 'failed'")



















