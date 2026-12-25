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


# ---------------------------------------------------------------------------
# evo2_7b @ 4096bp calibration (PROVISIONAL - pilot panel, n=6 vs 6)
# ---------------------------------------------------------------------------
# The 12.0-nat gate and the delta_0=8.0 Hill curve above were both calibrated on
# evo2_1b magnitudes. On evo2_7b scored at 4096bp, a 15-variant Ensembl-verified
# pilot (6 ClinVar pathogenic vs 6 gnomAD AF>1% benign) measured:
#     pathogenic_min = 7.51 (DNMT3A p.R882H), pathogenic_median = 27.03
#     benign_max     = 6.57 (TP53 p.P72R, AF 0.716), benign_median = 1.33
#     AUROC = 1.0000 (the only window with clean separation)
# So 12.0 rejects 2/6 true pathogenics here (DNMT3A 7.51, IDH2 p.R140Q 11.84).
# n=12 is far too small to declare a validated cutpoint, so 7.0 is treated as a
# PROVISIONAL band edge, never as a validated threshold, and every result scored
# in that band carries EVO2_7B_PROVISIONAL_CALIBRATION so no downstream consumer
# can mistake it for the 1B-validated HIGH band.
EVO2_7B_BAND_HIGH_NATS = 12.0
EVO2_7B_BAND_MODERATE_NATS = 7.0
EVO2_7B_CALIBRATION_STATUS = "PROVISIONAL_PILOT_N12_4096BP_PENDING_LARGE_BENCHMARK"

BAND_HIGH_CONFIDENCE = "HIGH_CONFIDENCE"
BAND_MODERATE_PROVISIONAL = "MODERATE_PROVISIONAL"
BAND_LOW_OR_BENIGN = "LOW_OR_BENIGN_RANGE"

# Anchors for the 7B@4096 calibration curve, piecewise-linear in [0,1].
# 0.70 is pinned at the HIGH edge because heuristic_controller already treats
# calibrated disruption >= 0.70 as a primary driver; 0.45 sits just above the
# measured benign ceiling (6.57 -> 0.422) so a common polymorphism cannot reach
# the MODERATE band on calibrated score alone.
_EVO2_7B_ANCHORS = (
    (0.0, 0.0),
    (EVO2_7B_BAND_MODERATE_NATS, 0.45),
    (EVO2_7B_BAND_HIGH_NATS, 0.70),
    (60.0, 0.98),
)


def is_wide_window_tier(model_id: Any) -> bool:
    """True for the tiers whose nats were calibrated at 4096bp (7B / 40B)."""
    m = str(model_id or "").strip().lower().replace("-", "_")
    return m in {"evo2_7b", "evo2_40b", "7b", "40b"}


def uses_7b_wide_calibration(model_id: Any, window_bp: Any) -> bool:
    """
    The provisional 7B bands only apply to a 7B/40B score measured at >=4096bp.

    A 7B score taken at 1024bp is NOT comparable to the pilot (PDGFRA p.S755P
    reads 0.97 nats at 1024bp and 8.34 at 4096bp on the same variant), so it must
    keep the legacy curve rather than borrow the wide-window bands.
    """
    try:
        return is_wide_window_tier(model_id) and int(window_bp or 0) >= 4096
    except Exception:
        return False


def calibrate_evo2_nats_tiered(
    total_nats: float,
    model_id: Any = None,
    window_bp: Any = None,
) -> float:
    """
    Calibrate nats -> [0,1], using the 7B@4096 anchors when they apply.

    Falls back to the 1B-validated Hill curve for every other tier/window, so
    legacy evo2_1b behaviour is byte-identical.
    """
    if not uses_7b_wide_calibration(model_id, window_bp):
        return calibrate_evo2_nats(total_nats)
    try:
        x = max(0.0, float(total_nats or 0.0))
    except Exception:
        return 0.0
    if x <= 0.0:
        return 0.0
    anchors = _EVO2_7B_ANCHORS
    if x >= anchors[-1][0]:
        # Saturate smoothly past the top anchor instead of clipping flat at 0.98.
        return min(1.0, anchors[-1][1] + (1.0 - anchors[-1][1]) * (1.0 - anchors[-1][0] / x))
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 <= x <= x1:
            span = x1 - x0
            frac = 0.0 if span <= 0 else (x - x0) / span
            return min(1.0, max(0.0, y0 + frac * (y1 - y0)))
    return calibrate_evo2_nats(total_nats)


def evo2_disruption_band(
    total_nats: Any,
    model_id: Any = None,
    window_bp: Any = None,
) -> str:
    """
    Three-band verdict on sequence disruption.

    For evo2_7b/40b at >=4096bp the MODERATE_PROVISIONAL band (7.0 <= nats < 12.0)
    exists because the pilot put two true ClinVar pathogenics there. For every
    other tier the band edges collapse onto the single 1B-validated 12.0 gate, so
    nothing between 7 and 12 is promoted on a tier that was never measured there.
    """
    try:
        x = float(total_nats or 0.0)
    except Exception:
        return BAND_LOW_OR_BENIGN
    if x >= EVO2_7B_BAND_HIGH_NATS:
        return BAND_HIGH_CONFIDENCE
    if uses_7b_wide_calibration(model_id, window_bp) and x >= EVO2_7B_BAND_MODERATE_NATS:
        return BAND_MODERATE_PROVISIONAL
    return BAND_LOW_OR_BENIGN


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


