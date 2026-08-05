"""
CA-125 Reference Constants and KELIM Standardization — Single Source of Truth
=============================================================================

Every CA-125 threshold and every KELIM categorisation in this codebase must
come from here. Prior to this module the same constants were redefined in
ca125_intelligence.py, complete_care_universal/config.py, ca125_kinetics.py and
ca125_kelim_ovarian.py, and drifted apart.

CRITICAL UNITS CONTRACT
-----------------------
    K           raw elimination rate constant, units day^-1.
                Physiological range in ovarian cancer: ~0.005 - 0.20.
                From the log-linear fit ln(CA125(t)) = ln(CA125_0) - K*t.

    std_kelim   STANDARDISED KELIM score, dimensionless: std_kelim = K / K_ref.
                This is the quantity the literature thresholds at 1.0.

These are NOT interchangeable. Comparing raw K against 1.0 is a unit error: it
implies a CA-125 half-life of ln(2)/1.0 = 16.6 hours, which never occurs. Any
threshold of 1.0 or 0.5 in the KELIM literature refers to std_kelim.

References
----------
You et al., JCO 2022 (GOG-0218, n=1662)          -> adjuvant K_ref
van Wagensveld et al., J Gynecol Oncol 2024      -> neoadjuvant K_ref
Colomban et al., EBioMedicine 2023 (ARIEL2)      -> PARP K_ref

RUO - Not for clinical use.
"""

from typing import Any, Dict, Optional

# ── Assay-level constants (U/mL) ─────────────────────────────────────────────
CA125_ULN_U_PER_ML: float = 35.0
CA125_DEFAULT_LLOQ_U_PER_ML: float = 2.0

CA125_BURDEN_THRESHOLDS: Dict[str, float] = {
    "normal": 35.0,
    "moderate": 100.0,
    "significant": 500.0,
}

# ── KELIM reference elimination rates (day^-1) by treatment context ──────────
K_REFERENCE: Dict[str, float] = {
    "adjuvant": 0.0631,
    "neoadjuvant": 0.0500,
    "parp_sensitive": 0.0200,
    "parp_resistant": 0.0100,
}
DEFAULT_TREATMENT_CONTEXT = "adjuvant"

# ── Standardised KELIM decision boundaries (dimensionless) ───────────────────
STD_KELIM_FAVORABLE: float = 1.0
STD_KELIM_UNFAVORABLE: float = 0.5

# ── Canonical category vocabulary (lowercase is canonical) ───────────────────
CAT_FAVORABLE = "favorable"
CAT_INTERMEDIATE = "intermediate"
CAT_UNFAVORABLE = "unfavorable"
CAT_INSUFFICIENT = "insufficient_data"
KELIM_CATEGORIES = (CAT_FAVORABLE, CAT_INTERMEDIATE, CAT_UNFAVORABLE, CAT_INSUFFICIENT)

_CATEGORY_ALIASES = {
    "favourable": CAT_FAVORABLE,
    "unfavourable": CAT_UNFAVORABLE,
    "insufficient": CAT_INSUFFICIENT,
    "insufficient_data": CAT_INSUFFICIENT,
    "none": CAT_INSUFFICIENT,
    "unknown": CAT_INSUFFICIENT,
}

# ── Fit quality gates ────────────────────────────────────────────────────────
MIN_READINGS_FOR_KELIM: int = 3
MIN_TIME_SPAN_DAYS: float = 14.0
KELIM_MODELING_WINDOW_DAYS: float = 100.0


def resolve_k_reference(treatment_context: Optional[str]) -> float:
    """Return K_ref for a treatment context, defaulting to adjuvant."""
    if not treatment_context:
        return K_REFERENCE[DEFAULT_TREATMENT_CONTEXT]
    return K_REFERENCE.get(str(treatment_context).strip().lower(),
                           K_REFERENCE[DEFAULT_TREATMENT_CONTEXT])


def normalize_category(value: Any) -> str:
    """Map any casing/spelling variant onto the canonical vocabulary.

    Guards the producer/consumer contract: producers emitted 'unfavorable'
    while consumers compared against 'Unfavorable', so the comparison was
    always False and the branch was dead.
    """
    if value is None:
        return CAT_INSUFFICIENT
    v = str(value).strip().lower()
    v = _CATEGORY_ALIASES.get(v, v)
    return v if v in KELIM_CATEGORIES else CAT_INSUFFICIENT


def standardize_kelim(k_value: Optional[float],
                      treatment_context: str = DEFAULT_TREATMENT_CONTEXT) -> Optional[float]:
    """Convert raw K (day^-1) to the dimensionless standardised KELIM score."""
    if k_value is None:
        return None
    return float(k_value) / resolve_k_reference(treatment_context)


def categorize_kelim(k_value: Optional[float],
                     treatment_context: str = DEFAULT_TREATMENT_CONTEXT) -> Dict[str, Any]:
    """Standardise raw K then threshold. The ONLY sanctioned categoriser.

    Returns dict with std_kelim, kelim_category, k_reference, treatment_context.
    """
    ctx = (treatment_context or DEFAULT_TREATMENT_CONTEXT).strip().lower()
    k_ref = resolve_k_reference(ctx)

    if k_value is None:
        return {"std_kelim": None, "kelim_category": CAT_INSUFFICIENT,
                "k_reference": k_ref, "treatment_context": ctx}

    std = float(k_value) / k_ref

    if k_value <= 0:
        # Negative/zero K means CA-125 is flat or rising: never favorable.
        category = CAT_UNFAVORABLE
    elif std >= STD_KELIM_FAVORABLE:
        category = CAT_FAVORABLE
    elif std >= STD_KELIM_UNFAVORABLE:
        category = CAT_INTERMEDIATE
    else:
        category = CAT_UNFAVORABLE

    return {"std_kelim": round(std, 4), "kelim_category": category,
            "k_reference": k_ref, "treatment_context": ctx}


def is_resistance_signal(std_kelim: Optional[float], k_value: Optional[float] = None) -> bool:
    """Signal-3 rule: unfavorable chemosensitivity (std_kelim < 0.5) or rising marker.

    Absent data is NOT a resistance signal, but it is also not reassurance;
    callers must branch on insufficient_data separately.
    """
    if k_value is not None and k_value <= 0:
        return True
    if std_kelim is None:
        return False
    return std_kelim < STD_KELIM_UNFAVORABLE


def classify_burden(ca125_value: Optional[float]) -> str:
    """Disease-burden bucket from a single CA-125 value (U/mL)."""
    if ca125_value is None:
        return "unknown"
    v = float(ca125_value)
    if v <= CA125_BURDEN_THRESHOLDS["normal"]:
        return "NORMAL"
    if v <= CA125_BURDEN_THRESHOLDS["moderate"]:
        return "MODERATE"
    if v <= CA125_BURDEN_THRESHOLDS["significant"]:
        return "SIGNIFICANT"
    return "HIGH"
