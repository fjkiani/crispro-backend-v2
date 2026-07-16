"""
api.services.sae — SAE Feature Package
========================================
Public API. Import from this package in all callers.

Sub-modules (add new computation here):
  constants  — policy thresholds, z-score classifier
  models     — SAEFeatures dataclass
  scoring    — stateless scoring functions (C3-C8, pathway interpretation)
  service    — SAEFeatureService orchestrator + convenience compute_sae_features()

Backward-compat note: api.services.sae_feature_service re-exports everything
from here so existing imports continue to work without modification.
"""

from .constants import (
    BURDEN_TO_ZSCORE_SCALE,
    DNA_REPAIR_CAPACITY_WEIGHTS,
    ESSENTIALITY_CONTRIBUTION_WEIGHT,
    EXON_DISRUPTION_THRESHOLD,
    HINT_PRIORITY_ORDER,
    HRR_GENES,
    MECHANISM_FIT_ALPHA,
    MECHANISM_FIT_BETA,
    MECHANISM_FIT_MIN_THRESHOLD,
    MECHANISM_MAP_COLOR_THRESHOLDS,
    PATHWAY_THRESHOLD_HIGH,
    PATHWAY_THRESHOLD_MODERATE,
    RESISTANCE_DNA_REPAIR_DROP_THRESHOLD,
    RESISTANCE_HRD_DROP_THRESHOLD,
    ZSCORE_ELEVATED_THRESHOLD,
    ZSCORE_SUPPRESSED_THRESHOLD,
    classify_zscore,
)
from .models import SAEFeatures
from .scoring import (
    build_pathway_interpretation,
    compute_cross_resistance_risk,
    compute_dna_repair_capacity,
    compute_essentiality_hrr,
    compute_exon_disruption_score,
    compute_sae_diagnostics,
    detect_resistance,
)
from .service import (
    SAEFeatureService,
    compute_sae_features,
    get_sae_feature_service,
)

__all__ = [
    # Constants
    "BURDEN_TO_ZSCORE_SCALE",
    "DNA_REPAIR_CAPACITY_WEIGHTS",
    "ESSENTIALITY_CONTRIBUTION_WEIGHT",
    "EXON_DISRUPTION_THRESHOLD",
    "HINT_PRIORITY_ORDER",
    "HRR_GENES",
    "MECHANISM_FIT_ALPHA",
    "MECHANISM_FIT_BETA",
    "MECHANISM_FIT_MIN_THRESHOLD",
    "MECHANISM_MAP_COLOR_THRESHOLDS",
    "PATHWAY_THRESHOLD_HIGH",
    "PATHWAY_THRESHOLD_MODERATE",
    "RESISTANCE_DNA_REPAIR_DROP_THRESHOLD",
    "RESISTANCE_HRD_DROP_THRESHOLD",
    "ZSCORE_ELEVATED_THRESHOLD",
    "ZSCORE_SUPPRESSED_THRESHOLD",
    "classify_zscore",
    # Models
    "SAEFeatures",
    # Scoring
    "build_pathway_interpretation",
    "compute_cross_resistance_risk",
    "compute_dna_repair_capacity",
    "compute_essentiality_hrr",
    "compute_exon_disruption_score",
    "compute_sae_diagnostics",
    "detect_resistance",
    # Service
    "SAEFeatureService",
    "compute_sae_features",
    "get_sae_feature_service",
]
