"""
SPE Engine — Structural Pharmacology Engine for HGSOC subgroup stratification.

Productized from publications/11-artistry7-hgsoc-subgroup.
All gene panels and thresholds are frozen from the TCGA discovery cohort (n=427).
RUO: Research Use Only.
"""

from .scorer import (
    compute_m2_risk_score,
    compute_metformin_score,
    compute_spe_composite,
    assign_tier,
    score_patient,
    SPEResult,
)

__all__ = [
    "compute_m2_risk_score",
    "compute_metformin_score",
    "compute_spe_composite",
    "assign_tier",
    "score_patient",
    "SPEResult",
]
