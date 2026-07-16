"""
SAE Feature Service — Backward-Compat Shim
============================================
This file is intentionally thin. All logic has moved to api.services.sae.*

Existing callers keep working without any changes:
  from api.services.sae_feature_service import compute_sae_features   ✅
  from api.services.sae_feature_service import SAEFeatureService        ✅
  from api.services.sae_feature_service import classify_zscore          ✅
  from api.services.sae_feature_service import SAEFeatures              ✅

New code should import directly from the package:
  from api.services.sae import compute_sae_features
  from api.services.sae import SAEFeatureService
  from api.services.sae.scoring import detect_resistance
"""

# Re-export everything from the new package so all existing imports continue working.
from api.services.sae import (  # noqa: F401
    # Constants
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
    # Models
    SAEFeatures,
    # Scoring
    build_pathway_interpretation,
    compute_cross_resistance_risk,
    compute_dna_repair_capacity,
    compute_essentiality_hrr,
    compute_exon_disruption_score,
    compute_sae_diagnostics,
    detect_resistance,
    # Service
    SAEFeatureService,
    compute_sae_features,
    get_sae_feature_service,
)
