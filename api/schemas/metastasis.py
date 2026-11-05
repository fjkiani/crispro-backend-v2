"""
Pydantic schemas for 8-step Metastasis Cascade Assessment (RUO).
Backed by api/config/metastasis_rules_v1.0.1.json.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class MetastasisAssessRequest(BaseModel):
    mutations: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Patient variants (e.g. [{'gene': 'BRAF', 'hgvs_p': 'V600E'}])",
    )
    disease: Optional[str] = Field(default="PanCancer")
    patient_id: Optional[str] = Field(default=None)
    options: Dict[str, Any] = Field(default_factory=dict)


class MetastasisStepResult(BaseModel):
    step: str
    description: str
    score: float
    matched_primary_genes: List[str] = Field(default_factory=list)
    matched_secondary_genes: List[str] = Field(default_factory=list)
    trials: List[str] = Field(default_factory=list)
    pmids: List[str] = Field(default_factory=list)
    rationale: List[str] = Field(default_factory=list)


class MetastasisDriverLink(BaseModel):
    gene: str
    variant: Optional[str] = None
    step_links: List[str] = Field(default_factory=list)
    role: str = "driver"


class MetastasisAssessResponse(BaseModel):
    overall_risk: float
    steps: List[MetastasisStepResult]
    drivers: List[MetastasisDriverLink]
    provenance: Dict[str, Any]
    ruo_disclaimer: str = "RESEARCH USE ONLY — Deterministic 8-step metastatic cascade rule assessment."
