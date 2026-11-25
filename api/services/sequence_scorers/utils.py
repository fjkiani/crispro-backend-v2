"""
Sequence Scorers Utils: Shared utility functions for scoring.
"""
from typing import Any


def calibrate_evo2_nats(total_nats: float, delta_0: float = 8.0) -> float:
    """
    Smooth 2nd-order Hill calibration of un-averaged Evo2 sequence log-likelihood shock
    (Delta_LL_nats = L_eff * |delta_mean(L_eff)|) onto [0, 1].

    Half-saturation delta_0 = 8.0 nats (~3.35e-4 likelihood ratio):
      - Passenger VUS / synonymous (~1-2.5 nats) -> 0.02 - 0.09
      - Common benign polymorphism (~3-4 nats)   -> 0.12 - 0.20
      - Pathogenic missense (~18-25 nats)        -> 0.84 - 0.91
      - Frameshift / stop LOF (~45-70 nats)      -> 0.97 - 0.99
    """
    try:
        x = max(0.0, float(total_nats or 0.0))
        if x <= 0.0:
            return 0.0
        d0_sq = float(delta_0) ** 2
        x_sq = x ** 2
        return min(1.0, max(0.0, x_sq / (x_sq + d0_sq)))
    except Exception:
        return 0.0


def classify_evo2_impact(calibrated_pct: float, total_nats: float = 0.0) -> str:
    """Classify Evo2 sequence disruption impact from calibrated [0,1] shock."""
    try:
        p = float(calibrated_pct or 0.0)
        if p >= 0.95 or float(total_nats or 0.0) >= 35.0:
            return "catastrophic_impact"
        if p >= 0.80:
            return "major_impact"
        if p >= 0.50:
            return "moderate_impact"
        if p >= 0.20:
            return "minor_impact"
        return "no_impact"
    except Exception:
        return "no_impact"


def percentile_like(value: float) -> float:
    """Lightweight piecewise mapping to approximate percentiles in [0,1]."""
    try:
        v = float(max(0.0, value))
        if v <= 0.005:
            return 0.05
        if v <= 0.01:
            return 0.10
        if v <= 0.02:
            return 0.20
        if v <= 0.05:
            return 0.50
        if v <= 0.10:
            return 0.80
        return 1.0
    except Exception:
        return 0.0


def classify_impact_level(score: float) -> str:
    """Classify impact level based on score magnitude."""
    try:
        v = abs(float(score or 0.0))
        if v >= 20000:
            return "catastrophic_impact"
        if v >= 10000:
            return "major_impact"
        if v >= 1000:
            return "moderate_impact"
        if v >= 100:
            return "minor_impact"
        return "no_impact"
    except Exception:
        return "no_impact"


def safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert value to float."""
    try:
        return float(value or default)
    except (ValueError, TypeError):
        return default


def safe_int(value: Any, default: int = 0) -> int:
    """Safely convert value to int."""
    try:
        return int(value or default)
    except (ValueError, TypeError):
        return default


def safe_str(value: Any, default: str = "") -> str:
    """Safely convert value to string."""
    try:
        return str(value or default)
    except Exception:
        return default


