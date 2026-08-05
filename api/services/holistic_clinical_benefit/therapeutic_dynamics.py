"""
Therapeutic Dynamics Component (T)

Assesses if the current regimen is working now.
Uses kinetic biomarkers (KELIM, CA-125 early decline, PSA early decline).

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, Optional, Any
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def compute_therapeutic_dynamics(
    kinetic_features: Optional[Dict[str, Any]],
    regimen_start_date: Optional[datetime],
    current_date: Optional[datetime],
    disease_site: Optional[str],
    regimen_class: Optional[str],
    config: Optional[Dict[str, Any]] = None
) -> float:
    """
    Compute Therapeutic Response Dynamics score (T).
    
    Goal: "Is the current regimen working now?"
    
    Uses kinetic features:
    - kelim_k_value or kelim_std (KELIM rate constant)
    - kelim_category (favorable/unfavorable)
    - CA-125 / PSA early % decline
    - Normalization by cycle 3 (yes/no)
    
    Early in a regimen (few or no biomarker points), set T to neutral prior (0.5).
    After enough data, map kinetic metrics to T via disease-specific rules.
    
    Args:
        kinetic_features: Kinetic features from Kinetic Engine (optional)
            - kelim_k_value: KELIM rate constant (if available)
            - kelim_category: "favorable" | "unfavorable" | "intermediate" | "insufficient"
            - ca125_percent_change_day21: Early decline % (if available)
            - ca125_percent_change_day42: Mid-early decline % (if available)
            - ca125_normalized_by_cycle3: Boolean (if available)
            - Similar for PSA if prostate cancer
        regimen_start_date: When regimen started (optional)
        current_date: Current date (optional, defaults to now)
        disease_site: Disease site (ovary, breast, pancreas, prostate, etc.)
        regimen_class: Regimen class (optional)
        config: Optional configuration dict
    
    Returns:
        Therapeutic dynamics score [0, 1]
        - 1.0 = Excellent response (favorable KELIM, fast decline, early normalization)
        - 0.5 = Neutral (default if insufficient data or unknown)
        - <0.5 = Poor response (unfavorable KELIM, rising markers)
    """
    # Default neutral score if no data
    if not kinetic_features:
        logger.debug("No kinetic data available - using neutral score 0.5")
        return 0.5
    
    # Early in regimen: use neutral prior if insufficient data
    if regimen_start_date and current_date:
        days_on_treatment = (current_date - regimen_start_date).days
        if days_on_treatment < 30:  # Less than 1 month
            logger.debug(f"Early in regimen ({days_on_treatment} days) - using neutral score 0.5")
            return 0.5
    
    score = 0.5  # Start at neutral
    
    # Factor 1: KELIM category (primary metric for ovarian)
    kelim_category = kinetic_features.get("kelim_category")
    kelim_k_value = kinetic_features.get("kelim_k_value")
    
    # RES-OV-P0-010: thresholds below are on the STANDARDISED KELIM score
    # (std_kelim = K / K_ref), not the raw rate constant K.
    from api.services.ca125_reference import (
        CAT_FAVORABLE, CAT_INSUFFICIENT, CAT_INTERMEDIATE, CAT_UNFAVORABLE,
        normalize_category,
    )
    kelim_category = normalize_category(kelim_category) if kelim_category else None

    if kelim_category:
        if kelim_category == CAT_FAVORABLE:  # std_kelim >= 1.0
            score += 0.4
        elif kelim_category == CAT_INTERMEDIATE:  # 0.5 <= std_kelim < 1.0
            score += 0.1
        elif kelim_category == CAT_UNFAVORABLE:  # std_kelim < 0.5
            score -= 0.3
        elif kelim_category == CAT_INSUFFICIENT:
            # Don't adjust - stay neutral if insufficient data
            pass
    
    # Factor 2: CA-125 early decline (ovarian)
    if disease_site and "ovary" in disease_site.lower():
        ca125_change_21 = kinetic_features.get("ca125_percent_change_day21")
        ca125_change_42 = kinetic_features.get("ca125_percent_change_day42")
        ca125_normalized = kinetic_features.get("ca125_normalized_by_cycle3", False)
        
        # Early decline (day 21)
        if ca125_change_21 is not None:
            if ca125_change_21 <= -50:  # ≥50% decline
                score += 0.2
            elif ca125_change_21 <= -30:  # 30-50% decline
                score += 0.1
            elif ca125_change_21 > 20:  # Rising
                score -= 0.3
        
        # Mid-early decline (day 42)
        if ca125_change_42 is not None:
            if ca125_change_42 <= -50:
                score += 0.15
            elif ca125_change_42 > 20:  # Rising
                score -= 0.2
        
        # Normalization by cycle 3
        if ca125_normalized:
            score += 0.1
    
    # Factor 3: PSA early decline (prostate) - similar logic
    if disease_site and "prostate" in disease_site.lower():
        psa_change_21 = kinetic_features.get("psa_percent_change_day21")
        psa_change_42 = kinetic_features.get("psa_percent_change_day42")
        
        if psa_change_21 is not None:
            if psa_change_21 <= -50:
                score += 0.2
            elif psa_change_21 > 20:
                score -= 0.3
    
    # Ensure score stays in [0, 1] range
    score = max(0.0, min(1.0, score))
    
    return round(score, 3)
