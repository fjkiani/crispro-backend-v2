"""
Diagnostic Fit Component (D)

Assesses diagnostic context: disease site, tumor subtype, required biomarkers.
Returns score [0, 1] where 1.0 = perfect diagnostic fit, 0.0 = major conflicts.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, Optional, Any
import logging

logger = logging.getLogger(__name__)


def compute_diagnostic_fit(
    ddr_features: Optional[Dict[str, Any]],
    disease_site: Optional[str],
    clinical_features: Optional[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None
) -> float:
    """
    Compute Diagnostic Fit score (D).
    
    Goal: "Is this the right diagnostic context?"
    
    Starts from 1.0 and subtracts penalties for:
    - Missing essential diagnostic info (unknown histology or disease_site)
    - CUP (cancer of unknown primary) / discordant markers if flagged
    - Missing required biomarkers when necessary
    
    Args:
        ddr_features: DDR features from DDR_bin engine (optional)
            - Contains DDR_bin_status, BRCA_pathogenic, HRD_status, etc.
        disease_site: Disease site (ovary, breast, pancreas, prostate, etc.)
        clinical_features: Clinical features dict (optional)
            - tumor_subtype: HGSOC, TNBC, etc.
            - cup_flag: Cancer of unknown primary (boolean)
            - discordant_markers: Discordant markers flag (boolean)
        config: Optional configuration dict
    
    Returns:
        Diagnostic fit score [0, 1]
        - 1.0 = Perfect diagnostic context
        - 0.5 = Neutral (default if missing data)
        - <0.5 = Major diagnostic conflicts
    """
    # Default neutral score if no data
    if not disease_site and not ddr_features and not clinical_features:
        logger.debug("No diagnostic data available - using neutral score 0.5")
        return 0.5
    
    score = 1.0
    
    # Penalty 1: Missing disease_site (-0.3)
    if not disease_site or disease_site.lower() in ["unknown", "unspecified"]:
        score -= 0.3
        logger.debug("Missing disease_site - penalty -0.3")
    
    # Penalty 2: CUP (Cancer of Unknown Primary) (-0.4)
    if clinical_features:
        cup_flag = clinical_features.get("cup_flag", False)
        if cup_flag:
            score -= 0.4
            logger.debug("CUP detected - penalty -0.4")
    
    # Penalty 3: Discordant markers (-0.2)
    if clinical_features:
        discordant_markers = clinical_features.get("discordant_markers", False)
        if discordant_markers:
            score -= 0.2
            logger.debug("Discordant markers - penalty -0.2")
    
    # Penalty 4: Missing required biomarkers when DDR-targeted regimen
    # (This would require regimen context - for now, just check if DDR features are missing when expected)
    # Future: Could check if regimen requires BRCA/HRD but DDR features are unavailable
    
    # Ensure score stays in [0, 1] range
    score = max(0.0, min(1.0, score))
    
    return round(score, 3)
