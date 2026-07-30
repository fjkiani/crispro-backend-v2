"""
api.services.kill_chain — Kill Chain Resistance Detection Package
==================================================================
Public API. Import from this package in all callers.

Sub-modules:
  models     — KillChainState, ResistanceClass, signal constants, CA125/HRD entries
  vectors    — BASE_STRIKE_VECTOR, RESISTANCE_VECTOR_DELTAS, GENE_TO_RESISTANCE_CLASS
  policy     — KillChainPolicy state machine + compute_resistance_aware_score()

Backward-compat note: api.services.kill_chain_policy re-exports everything
from here so existing imports continue to work without modification.
"""

from .models import (
    CA125Entry,
    CONFIDENCE_HIGH,
    CONFIDENCE_WATCH,
    HRDEntry,
    HRD_SHIFT_THRESHOLD,
    KillChainState,
    REPAIR_SHIFT_THRESHOLD,
    ResistanceClass,
    RESISTANCE_RISK_DEFAULT,
    RESISTANCE_RISK_DEFAULT_RUO,
    RESISTANCE_RISK_MODERATE,
    RESISTANCE_RISK_SEVERE,
    SIGNAL_CA125_RISING,
    SIGNAL_CTDNA_MRD,
    SIGNAL_HRD_SHIFT,
    SIGNAL_REPAIR_SHIFT,
)
from .vectors import (
    BASE_STRIKE_VECTOR,
    GENE_TO_RESISTANCE_CLASS,
    RESISTANCE_VECTOR_DELTAS,
)
from .policy import (
    KillChainPolicy,
    compute_resistance_aware_score,
)

__all__ = [
    # Models
    "CA125Entry",
    "CONFIDENCE_HIGH",
    "CONFIDENCE_WATCH",
    "HRDEntry",
    "HRD_SHIFT_THRESHOLD",
    "KillChainState",
    "REPAIR_SHIFT_THRESHOLD",
    "ResistanceClass",
    "RESISTANCE_RISK_DEFAULT",
    "RESISTANCE_RISK_DEFAULT_RUO",
    "RESISTANCE_RISK_MODERATE",
    "RESISTANCE_RISK_SEVERE",
    "SIGNAL_CA125_RISING",
    "SIGNAL_CTDNA_MRD",
    "SIGNAL_HRD_SHIFT",
    "SIGNAL_REPAIR_SHIFT",
    # Vectors
    "BASE_STRIKE_VECTOR",
    "GENE_TO_RESISTANCE_CLASS",
    "RESISTANCE_VECTOR_DELTAS",
    # Policy
    "KillChainPolicy",
    "compute_resistance_aware_score",
]
