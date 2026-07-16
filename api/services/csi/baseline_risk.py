"""
CSI v0 Baseline Risk Component (P_contrib)

Computes baseline prognostic risk from timing features and clinical covariates.
This is the P_contrib component for Holistic Clinical Benefit Score.

Reuses logic from holistic_clinical_benefit.prognostic_risk but as standalone component.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, Optional, Any
import logging

logger = logging.getLogger(__name__)


def compute_csi_baseline_risk(
    timing_features: Optional[Dict[str, Any]],
    disease_site: Optional[str],
    regimen_class: Optional[str],
    clinical_features: Optional[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None
) -> float:
    """
    Compute CSI baseline risk score (P_contrib).
    
    This is the baseline prognostic component for the P score in Holistic Clinical Benefit Score.
    Uses timing features (PFI, PTPI, TFI, line of therapy) and baseline covariates.
    
    Args:
        timing_features: Timing features from Timing Engine (optional)
            - PFI_days, PFI_category
            - PTPI_days
            - TFI_days
            - line_of_therapy
            - PFS_days, OS_days (if available)
        disease_site: Disease site (ovary, breast, pancreas, prostate, etc.)
        regimen_class: Regimen class (platinum, PARPi, ATRi, etc.)
        clinical_features: Clinical features dict (optional)
            - stage: Cancer stage
            - performance_status: ECOG/PS score
            - age: Patient age
        config: Optional configuration dict
    
    Returns:
        Baseline risk score [0, 1]
        - 1.0 = Excellent baseline prognosis (sensitive, first-line, long PFI)
        - 0.5 = Neutral (default if missing data)
        - <0.5 = Poor baseline prognosis (resistant, later-line, short PFI)
    """
    # Default neutral score if no data
    if not timing_features and not clinical_features:
        logger.debug("No baseline risk data available - using neutral score 0.5")
        return 0.5
    
    score = 0.5  # Start at neutral
    
    # Factor 1: PFI category (platinum sensitivity)
    if timing_features:
        pfi_category = timing_features.get("PFI_category")
        if pfi_category == "sensitive":  # >12 months
            score += 0.3
        elif pfi_category == "partially_sensitive":  # 6-12 months
            score += 0.15
        elif pfi_category == "resistant":  # <6 months
            score -= 0.2
        
        # Factor 2: Line of therapy (earlier = better prognosis)
        line_of_therapy = timing_features.get("line_of_therapy")
        if line_of_therapy == 1:
            score += 0.15
        elif line_of_therapy == 2:
            score += 0.05
        elif line_of_therapy and line_of_therapy >= 3:
            score -= 0.1
        
        # Factor 3: PTPI (longer interval = better prognosis for DDR-targeted)
        ptpi_days = timing_features.get("PTPI_days")
        if ptpi_days is not None:
            if ptpi_days >= 365:  # >12 months
                score += 0.1
            elif ptpi_days >= 180:  # 6-12 months
                score += 0.05
            elif ptpi_days < 90:  # <3 months
                score -= 0.1
    
    # Factor 4: Baseline covariates (stage, performance status)
    if clinical_features:
        stage = clinical_features.get("stage")
        if stage:
            # Early stage = better prognosis
            if stage in ["I", "II", "Stage I", "Stage II"]:
                score += 0.1
            elif stage in ["IV", "Stage IV"]:
                score -= 0.1
        
        performance_status = clinical_features.get("performance_status")
        if performance_status:
            # Lower PS = better prognosis (0-1 = good, 2+ = worse)
            try:
                ps = int(performance_status)
                if ps <= 1:
                    score += 0.05
                elif ps >= 2:
                    score -= 0.1
            except (ValueError, TypeError):
                pass
    
    # Ensure score stays in [0, 1] range
    score = max(0.0, min(1.0, score))
    
    return round(score, 3)
