"""v3 → v2 adapter split: matrix gating, translate, agent, bootstrap."""

from .agent import HeuristicController, SyntheticLethalityAgent
from .constants import MATRIX_POSITIVE_TIERS, NEGATIVE_TIER
from .errors import error_result
from .engine_bootstrap import SLQueryInput, V3_AVAILABLE, _V3Orchestrator
from .rs_features import _parse_rs_features_for_multimodal, parse_rs_features_for_multimodal
from .serialization import extract_evidence_matrix_dict
from .translate import _translate_to_v2_single, translate_to_v2_single

__all__ = [
    "HeuristicController",
    "SyntheticLethalityAgent",
    "NEGATIVE_TIER",
    "MATRIX_POSITIVE_TIERS",
    "error_result",
    "SLQueryInput",
    "V3_AVAILABLE",
    "_V3Orchestrator",
    "_parse_rs_features_for_multimodal",
    "parse_rs_features_for_multimodal",
    "_translate_to_v2_single",
    "translate_to_v2_single",
    "extract_evidence_matrix_dict",
]
