"""
Kill Chain Policy — Backward-Compat Shim
==========================================
This file is intentionally thin. All logic has moved to api.services.kill_chain.*

Existing callers keep working without any changes:
  from api.services.kill_chain_policy import KillChainPolicy                    ✅
  from api.services.kill_chain_policy import KillChainState                     ✅
  from api.services.kill_chain_policy import compute_resistance_aware_score     ✅
  from api.services.kill_chain_policy import ResistanceClass                    ✅

New code should import directly from the package:
  from api.services.kill_chain import KillChainPolicy
  from api.services.kill_chain.vectors import RESISTANCE_VECTOR_DELTAS
"""

from api.services.kill_chain import (  # noqa: F401
    # Models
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
    # Vectors
    BASE_STRIKE_VECTOR,
    GENE_TO_RESISTANCE_CLASS,
    RESISTANCE_VECTOR_DELTAS,
    # Policy
    KillChainPolicy,
    compute_resistance_aware_score,
)

# Legacy aliases kept for any code that used the old private names
_BASE_STRIKE_VECTOR         = BASE_STRIKE_VECTOR
_RESISTANCE_VECTOR_DELTAS   = RESISTANCE_VECTOR_DELTAS
_GENE_TO_RESISTANCE_CLASS   = GENE_TO_RESISTANCE_CLASS
