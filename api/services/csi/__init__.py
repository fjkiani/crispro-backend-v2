"""
CSI (Clinical Scoring Integrator) v0

Predictive core for Holistic Clinical Benefit Score.
Provides mechanism-fit (M) and baseline-risk (P_contrib) components.

CSI v0 is the preferred source for M and part of P in Holistic Score.
Holistic Score gracefully falls back to direct computation if CSI unavailable.

Research Use Only - Not for Clinical Decision Making
"""

from .service import (
    compute_csi_v0,
    CSIService
)

__all__ = [
    "compute_csi_v0",
    "CSIService"
]
