"""
v3_adapter — Translates v3 sl_agent output → v2 SyntheticLethalityResult contract.

Implementation is modularized under `v3_contract/`. This module re-exports the
public surface so imports like `from ...v3_adapter import SyntheticLethalityAgent`
remain stable.

RESEARCH USE ONLY. Not validated for clinical decision-making.
"""

from __future__ import annotations

from .v3_contract import (
    HeuristicController,
    SyntheticLethalityAgent,
    NEGATIVE_TIER,
    _parse_rs_features_for_multimodal,
    _translate_to_v2_single,
)

__all__ = [
    "HeuristicController",
    "SyntheticLethalityAgent",
    "NEGATIVE_TIER",
    "_parse_rs_features_for_multimodal",
    "_translate_to_v2_single",
]
