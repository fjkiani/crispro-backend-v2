"""
CSI v0 Models

Data classes and types for CSI v0 computation.
"""

from dataclasses import dataclass, asdict
from typing import Dict, List, Any, Optional


@dataclass
class CSIv0Result:
    """
    CSI v0 Output
    
    Provides predictive core components for Holistic Clinical Benefit Score:
    - mechanism_fit: Mechanism alignment score [0, 1] (M component)
    - baseline_risk: Baseline prognostic risk score [0, 1] (P_contrib component)
    - mechanism_alignment: Per-pathway alignment breakdown
    - provenance: Source tracking
    """
    
    # Mechanism fit (M component)
    mechanism_fit: float  # 0.0 - 1.0
    
    # Baseline risk (P_contrib component)
    baseline_risk: float  # 0.0 - 1.0
    
    # Detailed breakdown
    mechanism_alignment: Dict[str, float]  # Per-pathway alignment (DDR, MAPK, PI3K, etc.)
    
    # Provenance
    provenance: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response"""
        return asdict(self)
    
    def to_holistic_score_input(self) -> Dict[str, Any]:
        """
        Convert to format expected by Holistic Clinical Benefit Score.
        
        Returns dict with keys:
        - mechanism_fit: M component
        - baseline_risk: P_contrib component
        - mechanism_alignment: Per-pathway breakdown
        """
        return {
            "mechanism_fit": self.mechanism_fit,
            "baseline_risk": self.baseline_risk,
            "mechanism_alignment": self.mechanism_alignment,
            "provenance": self.provenance
        }
