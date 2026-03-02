"""
Kill Chain — Data Models & Enums
=================================
All dataclasses, enums, and signal constants used by the Kill Chain policy.
Separated so they can be imported independently of the state-machine logic.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict


# ── State Enum ─────────────────────────────────────────────────────────────────

class KillChainState(str, Enum):
    BASELINE            = "baseline"
    STRIKE_ACTIVE       = "strike_active"
    MONITORING          = "monitoring"
    RESISTANCE_DETECTED = "resistance_detected"
    SWITCHING           = "switching"


# ── Resistance Classes ──────────────────────────────────────────────────────────

class ResistanceClass(str, Enum):
    BRCA_REVERSION      = "BRCA_REVERSION"
    CCNE1_AMPLIFICATION = "CCNE1_AMPLIFICATION"
    PTEN_LOSS_BYPASS    = "PTEN_LOSS_BYPASS"
    UNKNOWN             = "UNKNOWN"


# ── Time-series entries ─────────────────────────────────────────────────────────

@dataclass
class CA125Entry:
    value: float
    date:  str   # ISO8601


@dataclass
class HRDEntry:
    hrd_score:       float  # 0-100 (higher = more HRD; >42 = positive)
    repair_capacity: float  # 0.0-1.0 (lower = less repair capacity)
    date:            str    # ISO8601


# ── Active Signal Flags ──────────────────────────────────────────────────────────
# Named constants for the 2-of-3 logic.

SIGNAL_CA125_RISING  = "CA125_RISING"     # 3 consecutive strictly-rising values
SIGNAL_HRD_SHIFT     = "HRD_SHIFT"        # HRD score drop > 10 pts from baseline
SIGNAL_REPAIR_SHIFT  = "REPAIR_SHIFT"     # repair_capacity change > 0.2 from baseline
SIGNAL_CTDNA_MRD     = "CTDNA_MRD"        # ctDNA/MRD rising or detected at concerning level

# Detection thresholds
HRD_SHIFT_THRESHOLD    = 10.0   # points drop in hrd_score
REPAIR_SHIFT_THRESHOLD = 0.2    # absolute change in repair_capacity (any direction)

# Confidence labels emitted by 2-of-3 logic
CONFIDENCE_HIGH  = "HIGH"   # ≥2 signals, CA-125 is one of them
CONFIDENCE_WATCH = "WATCH"  # 1 signal only — continue monitoring


# ── Resistance Risk Score Defaults ──────────────────────────────────────────────
# Semantics: SAFETY score.  1.0 = safe/low-risk,  0.0 = high-risk.
# Role in holistic formula: additive (higher score → better ranking).

RESISTANCE_RISK_DEFAULT      = 0.5    # Neutral RUO default — not patient-derived
RESISTANCE_RISK_DEFAULT_RUO  = True
RESISTANCE_RISK_SEVERE       = 0.2   # High resistance probability
RESISTANCE_RISK_MODERATE     = 0.4
