"""
Prognostic Risk Component (P)

Predicts expected outlook on a regimen regardless of exact mechanism.
Uses timing features (PFI, PTPI, TFI, line of therapy) and baseline covariates.

CSI Integration: If CSI outputs available, use CSI's baseline-risk component.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, Optional, Any
import logging

logger = logging.getLogger(__name__)


def compute_prognostic_risk(
    timing_features: Optional[Dict[str, Any]],
    disease_site: Optional[str],
    regimen_class: Optional[str],
    clinical_features: Optional[Dict[str, Any]],
    csi_outputs: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None
) -> float:
    """
    Compute Prognostic Risk score (P).
    
    Goal: "What is my expected outlook on this regimen, regardless of exact mechanism?"
    
    Uses timing features:
    - PFI_days or PFI_category (platinum-free interval)
    - PTPI_days (platinum-to-PARPi interval)
    - TFI_days (treatment-free interval)
    - line_of_therapy
    - Baseline prognostic covariates (stage, performance status)
    
    CSI Integration: If CSI outputs available, use CSI's baseline-risk component.
    Otherwise, use simple disease-specific model.
    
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
        csi_outputs: CSI outputs if available (optional)
            - baseline_risk: Baseline risk component from CSI
            - P_contrib: Prognostic contribution from CSI
        config: Optional configuration dict
    
    Returns:
        Prognostic risk score [0, 1]
        - 1.0 = Excellent prognosis (sensitive, first-line, long PFI)
        - 0.5 = Neutral (default if missing data)
        - <0.5 = Poor prognosis (resistant, later-line, short PFI)
    """
    # CSI Integration: Use CSI's baseline-risk if available
    if csi_outputs and csi_outputs.get("baseline_risk") is not None:
        p_from_csi = csi_outputs.get("baseline_risk")
        if isinstance(p_from_csi, (int, float)) and 0.0 <= p_from_csi <= 1.0:
            logger.debug(f"Using CSI baseline-risk: {p_from_csi}")
            return round(float(p_from_csi), 3)
    
    # Default neutral score if no data
    if not timing_features and not clinical_features:
        logger.debug("No prognostic data available - using neutral score 0.5")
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
