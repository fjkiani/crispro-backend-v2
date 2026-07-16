"""
SAE Policy Constants
====================
Manager-approved thresholds and weights.
Source: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (C1-C10)

DO NOT MODIFY WITHOUT MANAGER AUTHORIZATION.

Pathway Interpretation thresholds validated on GSE160626+GSE214302
(n=36 OV patients, AUC=0.787 DDR, AUC=0.700 E2F, Feb 2026).
"""

# ── Pathway burden thresholds (C1, C2) ─────────────────────────────────────────
PATHWAY_THRESHOLD_HIGH     = 0.70
PATHWAY_THRESHOLD_MODERATE = 0.40

# ── HRR gene list (C3) ─────────────────────────────────────────────────────────
HRR_GENES = [
    "BRCA1", "BRCA2", "PALB2", "RAD51C",
    "RAD51D", "BRIP1", "BARD1", "ATM",
]
ESSENTIALITY_CONTRIBUTION_WEIGHT = 0.15  # Modest lift (C3)

# ── Exon disruption threshold (C4) ─────────────────────────────────────────────
EXON_DISRUPTION_THRESHOLD = 0.65  # Only apply when essentiality > threshold

# ── DNA Repair Capacity formula weights (C5) ───────────────────────────────────
# ⚔️ MANAGER APPROVED: 0.6/0.2/0.2 (Jan 13, 2025). Do not change.
DNA_REPAIR_CAPACITY_WEIGHTS = {
    "pathway_ddr":      0.60,
    "essentiality_hrr": 0.20,
    "exon_disruption":  0.20,
}

# ── Mechanism fit thresholds (C6) ──────────────────────────────────────────────
MECHANISM_FIT_MIN_THRESHOLD = 0.50
MECHANISM_FIT_ALPHA         = 0.7   # Eligibility weight
MECHANISM_FIT_BETA          = 0.3   # Mechanism fit weight

# ── Resistance detection thresholds (C7) ───────────────────────────────────────
RESISTANCE_HRD_DROP_THRESHOLD       = 15    # HRD drop >= 15 points
RESISTANCE_DNA_REPAIR_DROP_THRESHOLD = 0.20 # DNA repair drop >= 0.20

# ── Hint tile priority order (C8) ──────────────────────────────────────────────
HINT_PRIORITY_ORDER = ["next_test", "trial_matched", "monitoring", "avoid"]

# ── Mechanism Map color thresholds (C9, post-NGS only) ─────────────────────────
MECHANISM_MAP_COLOR_THRESHOLDS = {
    "green":  0.70,
    "yellow": 0.40,
}

# ── Pathway interpretation z-score thresholds (Serial SAE — US-SAE-01) ─────────
# Validated on GSE160626+GSE214302, n=36, Feb 2026.
ZSCORE_SUPPRESSED_THRESHOLD =  -0.5
ZSCORE_ELEVATED_THRESHOLD   =   0.5
BURDEN_TO_ZSCORE_SCALE      =   3.0  # Maps 0-1 burden → -1.5..+1.5


def classify_zscore(z) -> str:
    """Classify a pathway z-score as 'suppressed' | 'normal' | 'elevated' | 'unknown'.

    Thresholds from GSE160626+GSE214302 validation:
      suppressed: z < -0.5  (bottom quartile)
      elevated:   z > 0.5   (top quartile)
      normal:     -0.5 <= z <= 0.5

    Returns 'unknown' for None or non-numeric inputs.
    """
    if z is None:
        return "unknown"
    try:
        z = float(z)
    except (ValueError, TypeError):
        return "unknown"
    if z < ZSCORE_SUPPRESSED_THRESHOLD:
        return "suppressed"
    if z > ZSCORE_ELEVATED_THRESHOLD:
        return "elevated"
    return "normal"
