"""
Kill Chain — Data Models & Enums
=================================
All dataclasses, enums, and signal constants used by the Kill Chain policy.
Separated so they can be imported independently of the state-machine logic.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional


# ── State Enum ─────────────────────────────────────────────────────────────────

class KillChainState(str, Enum):
    BASELINE            = "baseline"
    STRIKE_ACTIVE       = "strike_active"
    MONITORING          = "monitoring"
    RESISTANCE_DETECTED = "resistance_detected"
    SWITCHING           = "switching"


# ── Resistance Classes ──────────────────────────────────────────────────────────

class ResistanceClass(str, Enum):
    BRCA_REVERSION              = "BRCA_REVERSION"
    CCNE1_AMPLIFICATION         = "CCNE1_AMPLIFICATION"
    PTEN_LOSS_BYPASS            = "PTEN_LOSS_BYPASS"
    CDK12_TDP                    = "CDK12_TDP"
    HR_RESTORATION_NON_REVERSION = "HR_RESTORATION_NON_REVERSION"
    LINEAGE_PLASTICITY           = "LINEAGE_PLASTICITY"
    DRUG_EFFLUX                  = "DRUG_EFFLUX"
    ANTIGEN_PRESENTATION_LOSS    = "ANTIGEN_PRESENTATION_LOSS"
    SLFN11_SILENCING             = "SLFN11_SILENCING"
    NRF2_ACTIVATION              = "NRF2_ACTIVATION"
    DRUG_UPTAKE_LOSS             = "DRUG_UPTAKE_LOSS"
    UNKNOWN                      = "UNKNOWN"
    MAPK_BYPASS                  = "MAPK_BYPASS"


# ── Time-series entries ─────────────────────────────────────────────────────────

@dataclass
class CA125Entry:
    value: float
    date:  str   # ISO8601


@dataclass
class HRDEntry:
    hrd_score:       Optional[float] = None  # 0-100 (higher = more HRD; >42 = positive)
    repair_capacity: float = 0.0  # 0.0-1.0 (lower = less repair capacity)
    date:            str = ""    # ISO8601


# ── Active Signal Flags ──────────────────────────────────────────────────────────
# Named constants for the 2-of-3 logic.

SIGNAL_CA125_RISING  = "CA125_RISING"     # 3 consecutive strictly-rising values
SIGNAL_HRD_SHIFT     = "HRD_SHIFT"        # HRD score drop > 10 pts from baseline
SIGNAL_REPAIR_SHIFT  = "REPAIR_SHIFT"     # repair_capacity change > 0.2 from baseline
SIGNAL_CTDNA_MRD     = "CTDNA_MRD"        # ctDNA/MRD rising or detected at concerning level
SIGNAL_HRD_BASELINE  = "HRD_BASELINE"     # HRD_sum < 42 at intake → predicted PARPi-resistant
SIGNAL_SLFN11_PRIOR  = "SLFN11_PRIOR"     # SLFN11 silencing detected or population prior applied
SIGNAL_NRF2_ACTIVATION = "NRF2_ACTIVATION"   # Disruption of KEAP1/CUL3/RBX1 complex (PMID: 25114896)
SIGNAL_SLC31A1_LOSS    = "SLC31A1_LOSS"      # Loss of CTR1 lead to plat resistance (PMID: 32816860)
# Evo2+Gates genomic pathogenicity (from evo2_gates_service SCENARIO_C / SCENARIO_D)
SIGNAL_EVO2_C_PHENOCOPY = "EVO2_C_PHENOCOPY"  # BRCA-WT + HRD-high → BRCAness phenocopy
SIGNAL_EVO2_D_RESISTANT = "EVO2_D_RESISTANT"  # BRCA-WT + HRD-low → HR-proficient / PARPi-resistant

# Detection thresholds
HRD_SHIFT_THRESHOLD    = 10.0   # points drop in hrd_score
REPAIR_SHIFT_THRESHOLD = 0.2    # absolute change in repair_capacity (any direction)
SLC31A1_LOG2FC_THRESHOLD = -1.5 # log2FC < -1.5 = loss of expression

# Gene sets
NRF2_COMPLEX_GENES = ["RBX1", "KEAP1", "CUL3"]

# Confidence labels emitted by 2-of-3 logic
CONFIDENCE_HIGH  = "HIGH"   # ≥2 signals, at least 1 is ACTIVE (temporal change)
CONFIDENCE_WATCH = "WATCH"  # 1 signal only — continue monitoring
CONFIDENCE_INTAKE_RISK = "INTAKE_RISK"  # ≥2 BASELINE-only signals at intake


# ── Signal Classification: Baseline vs Active ─────────────────────────────────
# BASELINE signals = static intake observations (present at diagnosis, no temporal change)
# ACTIVE signals   = temporal changes that indicate emerging resistance DURING treatment
#
# Rule: RESISTANCE_DETECTED requires at least 1 ACTIVE signal.
# Two BASELINE signals alone → MONITORING with intake_risk_flag, NOT RESISTANCE_DETECTED.
# This prevents false alarms from intake-only data before treatment has started.

BASELINE_SIGNALS = frozenset({
    SIGNAL_HRD_BASELINE,   # HRD_sum < 42 at intake → predicted PARPi-resistant
    SIGNAL_SLFN11_PRIOR,   # Population prior or single-timepoint methylation
    SIGNAL_EVO2_D_RESISTANT,  # Genomic PARPi-resistant class at intake (Evo2 gates D)
})

ACTIVE_SIGNALS = frozenset({
    SIGNAL_CA125_RISING,     # Temporal: 3 consecutive rises
    SIGNAL_HRD_SHIFT,        # Temporal: HRD score DROP from baseline
    SIGNAL_REPAIR_SHIFT,     # Temporal: repair capacity CHANGE from baseline
    SIGNAL_CTDNA_MRD,        # Temporal: ctDNA detected/rising
    SIGNAL_NRF2_ACTIVATION,  # Active disruption of NRF2 pathway
    SIGNAL_SLC31A1_LOSS,     # Active loss of drug uptake transporter
})

# Concordance classification for conflict resolution
# "rising" = signals that indicate worsening resistance
# "improving" = signals that indicate treatment response
SIGNAL_DIRECTION = {
    SIGNAL_CA125_RISING:     "rising",
    SIGNAL_CTDNA_MRD:        "rising",
    SIGNAL_NRF2_ACTIVATION:  "rising",
    SIGNAL_SLC31A1_LOSS:     "rising",
    SIGNAL_HRD_SHIFT:        "ambiguous",  # Could be HRD dropping (bad) or noise
    SIGNAL_REPAIR_SHIFT:     "rising",  # HR restoration / repair shift = acquired resistance trajectory
    SIGNAL_HRD_BASELINE:     "static",
    SIGNAL_SLFN11_PRIOR:     "static",
    SIGNAL_EVO2_C_PHENOCOPY: "static",
    SIGNAL_EVO2_D_RESISTANT: "static",
}


# ── Resistance Risk Score Defaults ──────────────────────────────────────────────
# Semantics: SAFETY score.  1.0 = safe/low-risk,  0.0 = high-risk.
# Role in holistic formula: additive (higher score → better ranking).

RESISTANCE_RISK_DEFAULT      = 0.5    # Neutral RUO default — not patient-derived
RESISTANCE_RISK_DEFAULT_RUO  = True
RESISTANCE_RISK_SEVERE       = 0.2   # High resistance probability
RESISTANCE_RISK_MODERATE     = 0.4


# ── Therapy Fit bridge heuristics (RUO policy weights — NOT empirically fitted) ──
BRIDGE_G_CONTRA_DEFAULT_MAX           = 1.0
BRIDGE_DELTA_D1_DDR_RS_REPAIR_OR_HRD  = -0.30
BRIDGE_DELTA_D8_ANGIO_CA125_RISING    =  0.20
BRIDGE_DELTA_D5_IO_CTDNA              = -0.15
BRIDGE_DELTA_D1_DDR_RS_CTDNA          = -0.10
BRIDGE_DELTA_D8_ANGIO_NRF2            = -0.25
BRIDGE_DELTA_D1_DDR_RS_SLC31A1        = -0.20
BRIDGE_G_CONTRA_PARP_MIN              =  0.55
BRIDGE_G_CONTRA_DEFAULT_NRF2_MIN      =  0.82
BRIDGE_G_CONTRA_PLATINUM_MIN          =  0.60
BRIDGE_PFI_REVERSION_PROB_THRESHOLD   =  0.30
BRIDGE_PFI_PARP_FLOOR_MIN             =  0.35
BRIDGE_CALIBRATION_STATUS             = "UNVERIFIED_HEURISTIC_POLICY_V1"


# ── HRD Baseline Thresholds ────────────────────────────────────────────────────
# Source: Marquard et al. 2015 Biomarker Research (DOI: 10.1186/s40364-015-0033-4)
# 442 TCGA-OV patients: mean HRD_sum=57.6, 79.4% ≥42, 20.6% <42
HRD_SUM_THRESHOLD          = 42     # Myriad MyChoice cutoff: ≥42 = HRD+, <42 = HR-proficient
HRD_SUM_HIGH_CONFIDENCE    = 71     # Actual TCGA-OV Q3 (75th percentile) from 442-patient dataset

# ── SLFN11 Population Prior ────────────────────────────────────────────────────
# Source: GEO GSE65820 (HM450K, 119 HGSOC samples)
# Probe cg18608055: 40/119 (33.6%) silenced (β > 0.5)
SLFN11_POPULATION_SILENCING_RATE = 0.336   # 33.6% of OV patients have SLFN11 silenced
SLFN11_METHYLATION_THRESHOLD     = 0.5     # β > 0.5 = promoter hypermethylated

# ── PFI → Reversion Probability Curve ──────────────────────────────────────────
# ⚠️  NOT EMPIRICAL — literature-informed estimates.
# The ARIEL2 dataset (Lin KK 2019, PMID: 30425037) has only 5 confirmed reversion
# patients with PFI data. That is NOT enough for a real empirical curve.
# These values are informed by clinical literature on platinum sensitivity and
# reversion frequency, but the exact numbers are ESTIMATES, not computed from data.
# They should be recalibrated when more paired longitudinal data is available.
PFI_REVERSION_CURVE = {
    # PFI_months_max → reversion_probability (literature-informed, NOT empirical)
    3:  0.60,   # Refractory (<3m) — very high reversion risk (estimate)
    6:  0.45,   # Resistant (3-6m) — high risk (estimate)
    12: 0.30,   # Partially sensitive (6-12m) — moderate risk (estimate)
    24: 0.15,   # Sensitive (12-24m) — lower but non-trivial (estimate)
    999: 0.05,  # Highly sensitive (>24m) — low reversion risk (estimate)
}
