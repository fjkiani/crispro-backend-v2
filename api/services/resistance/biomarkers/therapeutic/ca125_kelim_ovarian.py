"""
CA-125 KELIM Calculator (Shim)
Implementing the log-linear regression model for Kinetic ELIMination rate constant (K).

Model:
ln(CA-125) = Intercept - K * t

Where:
- t is days from treatment start
- K is the elimination rate constant (decay rate)

References:
- You et al. (2013): KELIM model validation
- Standard cutoff: K >= 1.0 is Favorable (Sensitive)
"""

import math
import numpy as np

def compute_kelim_from_measurements(measurements):
    """
    Compute KELIM K-value from serial measurements.
    
    Args:
        measurements (list[dict]): List of dicts with 'days_from_start' (int) and 'value' (float).
                                   Expects filtered list (e.g. -30 to 100 days).
    
    Returns:
        dict: {
            'kelim_k_value': float,
            'kelim_category': str ('favorable'|'unfavorable'),
            'kelim_model_r2': float,
            'num_measurements': int
        } or None if insufficient data.
    """
    # 1. Validation Clean
    clean_data = []
    for m in measurements:
        try:
            d = float(m['days_from_start'])
            v = float(m['value'])
            
            # Baseline is usually day 0, but we accept -30 to +7 as baseline window
            # We want to model the DECAY, so we typically look at data starting from day 0 onwards?
            # Or does KELIM include the baseline point?
            # Standard KELIM uses baseline + subsequent points to fit the decay curve.
            # Log transform requires value > 0
            if v > 0:
                clean_data.append((d, math.log(v)))
        except (ValueError, TypeError):
            continue
            
    # Need at least 3 points for a reliable regression, though 2 is mathematically possible
    if len(clean_data) < 3:
        return None
        
    # 2. Prepare for Regression
    # X = days, Y = ln(CA125)
    X = np.array([x[0] for x in clean_data])
    Y = np.array([x[1] for x in clean_data])
    
    # 3. Linear Regression (Least Squares)
    # y = mx + c
    # Here, slope m corresponds to -K
    # So K = -m
    
    # Using numpy polyfit for robust simple regression
    # degree 1 = linear
    try:
        slope, intercept = np.polyfit(X, Y, 1)
        
        # Calculate R-squared
        # Predict Y
        Y_pred = slope * X + intercept
        # Residual sum of squares
        ss_res = np.sum((Y - Y_pred) ** 2)
        # Total sum of squares
        ss_tot = np.sum((Y - np.mean(Y)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot != 0 else 0
        
        k_value = -slope # Negate slope to get K (decay constant)
        
        # 4. Categorize
        # Cutoff is typically 1.0 (some papers use 0.5 or defined by cohort median)
        # Master doc says: "K >= 1.0 suggests favorable response"
        category = 'favorable' if k_value >= 1.0 else 'unfavorable'
        
        # Sanity check: If K is negative, it means CA-125 is INCREASING (Slope is positive)
        # This is definitely unfavorable / resistant
        if k_value < 0:
            category = 'unfavorable'
            
        return {
            'kelim_k_value': float(k_value),
            'kelim_category': category,
            'kelim_model_r2': float(r_squared),
            'num_measurements': len(clean_data),
            # Add raw derived features for frontend card
            'ca125_normalized_by_cycle3': _check_normalization(clean_data, cycle_days=63), # approx 3 cycles (21*3)
            'ca125_time_to_50pct_reduction_days': _calc_halftime(k_value)
        }
        
    except Exception as e:
        # Fallback for Singular Matrix or other math errors
        return None

def _check_normalization(clean_data, cycle_days=63, upper_limit_normal=35.0):
    """Check if the latest measurement before cycle 3 end is normalized (<35)."""
    # Find measurement closest to cycle 3 end but not after
    candidates = [ (d, math.exp(ln_v)) for d, ln_v in clean_data if d <= cycle_days ]
    if not candidates:
        return None
    
    # Sort by day descending to get latest
    candidates.sort(key=lambda x: x[0], reverse=True)
    last_val = candidates[0][1]
    return last_val < upper_limit_normal

def _calc_halftime(k_value):
    """Calculate time to 50% reduction: t_1/2 = ln(2) / K"""
    if k_value <= 0.01: # Avoid divide by zero or negative
        return None
    return round(math.log(2) / k_value, 1)
