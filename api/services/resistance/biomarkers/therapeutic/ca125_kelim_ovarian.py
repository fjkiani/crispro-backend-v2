"""
CA-125 KELIM Calculator — log-linear estimation of the elimination rate K.

Model:  ln(CA-125) = intercept - K * t     (t = days from treatment start)

Returns BOTH the raw decay constant K (day^-1) and the standardised KELIM
score (K / K_ref, dimensionless). Categorisation is delegated to
api.services.ca125_reference.categorize_kelim and always operates on the
standardised score.

FIXED (was P0): this module previously categorised with
    'favorable' if k_value >= 1.0 else 'unfavorable'
which compares a raw rate constant (range ~0.005-0.20 day^-1) against the
cutoff for the STANDARDISED score. Raw K >= 1.0 implies a 16.6-hour CA-125
half-life, so the favorable branch was unreachable and every patient -
including complete responders - was labelled unfavorable.

Also fixed:
  * Below-limit-of-quantification (BLQ) readings are excluded from the slope.
    Including floored values flattens the regression and biases K downward
    (measured at -16% for a fast responder whose late points hit the floor).
  * Minimum time span enforced; two points hours apart no longer yield a K.
  * Half-life is reported for any positive K instead of silently returning
    None below K = 0.01 (which discarded real slow responders).

References: You et al. JCO 2022 (GOG-0218); Colomban et al. EBioMedicine 2023.
RUO - Not for clinical use.
"""

import math
from typing import Any, Dict, List, Optional

import numpy as np

try:
    from api.services.ca125_reference import (
        CA125_DEFAULT_LLOQ_U_PER_ML,
        CA125_ULN_U_PER_ML,
        DEFAULT_TREATMENT_CONTEXT,
        MIN_READINGS_FOR_KELIM,
        MIN_TIME_SPAN_DAYS,
        categorize_kelim,
    )
except ImportError:  # pragma: no cover - direct-path import fallback
    from ca125_reference import (  # type: ignore
        CA125_DEFAULT_LLOQ_U_PER_ML,
        CA125_ULN_U_PER_ML,
        DEFAULT_TREATMENT_CONTEXT,
        MIN_READINGS_FOR_KELIM,
        MIN_TIME_SPAN_DAYS,
        categorize_kelim,
    )


def compute_kelim_from_measurements(
    measurements: List[Dict[str, Any]],
    treatment_context: str = DEFAULT_TREATMENT_CONTEXT,
    lloq: float = CA125_DEFAULT_LLOQ_U_PER_ML,
) -> Optional[Dict[str, Any]]:
    """Estimate K and the standardised KELIM score from serial CA-125.

    Args:
        measurements: dicts with 'days_from_start' (number) and 'value' (U/mL).
        treatment_context: adjuvant | neoadjuvant | parp_sensitive | parp_resistant.
        lloq: assay lower limit of quantification; values at or below are
              treated as censored and excluded from the slope fit.

    Returns:
        dict, or None when the data cannot support an estimate.
    """
    parsed, n_blq, n_invalid = [], 0, 0
    for m in measurements or []:
        try:
            d = float(m["days_from_start"])
            v = float(m["value"])
        except (KeyError, TypeError, ValueError):
            n_invalid += 1
            continue
        if v <= 0:
            n_invalid += 1
            continue
        if v <= lloq:
            n_blq += 1          # censored: retained in provenance, excluded from fit
            continue
        parsed.append((d, v))

    parsed.sort(key=lambda x: x[0])

    if len(parsed) < MIN_READINGS_FOR_KELIM:
        return None

    X = np.array([d for d, _ in parsed], dtype=float)
    Y = np.log(np.array([v for _, v in parsed], dtype=float))

    time_span = float(X.max() - X.min())
    if time_span < MIN_TIME_SPAN_DAYS:
        return None

    try:
        slope, intercept = np.polyfit(X, Y, 1)
    except Exception:
        return None
    if not np.isfinite(slope) or not np.isfinite(intercept):
        return None

    k_value = float(-slope)

    Y_pred = slope * X + intercept
    ss_res = float(np.sum((Y - Y_pred) ** 2))
    ss_tot = float(np.sum((Y - np.mean(Y)) ** 2))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

    verdict = categorize_kelim(k_value, treatment_context)

    return {
        # raw rate constant, day^-1 - NEVER threshold this against 1.0
        "kelim_k_value": k_value,
        # standardised, dimensionless - this is what 1.0 / 0.5 apply to
        "kelim_std_score": verdict["std_kelim"],
        "kelim_category": verdict["kelim_category"],
        "kelim_reference_k": verdict["k_reference"],
        "treatment_context": verdict["treatment_context"],
        "kelim_model_r2": float(r_squared),
        "num_measurements": len(parsed),
        "num_blq_excluded": n_blq,
        "num_invalid_dropped": n_invalid,
        "time_span_days": time_span,
        "ca125_normalized_by_cycle3": _check_normalization(parsed, cycle_days=63),
        "ca125_time_to_50pct_reduction_days": _calc_halftime(k_value),
        "modeling_approach": "local_log_linear_blq_censored",
    }


def _check_normalization(parsed, cycle_days: int = 63,
                         upper_limit_normal: float = CA125_ULN_U_PER_ML) -> Optional[bool]:
    """Is the latest reading on or before cycle 3 below the ULN?"""
    candidates = [(d, v) for d, v in parsed if d <= cycle_days]
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return bool(candidates[0][1] < upper_limit_normal)


def _calc_halftime(k_value: Optional[float]) -> Optional[float]:
    """t_1/2 = ln(2)/K, for any positive K. None only when K <= 0 (not declining)."""
    if k_value is None or k_value <= 0:
        return None
    return round(math.log(2) / k_value, 1)
