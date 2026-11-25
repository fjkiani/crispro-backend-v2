"""Re-export of the SHA-locked 4-inequality UniversalAdmissibilityOperator (RUO).

Zero hardcoded drug names, gene names, or MoA string branches.
"""
from __future__ import annotations

from api.ml.universal_admissibility import (
    DEFAULT_BUNDLE_PATH as _DEFAULT_ARTIFACT_PATH,
    EXPECTED_DOOR2_CANONICAL_SHA256,
    AdmissibilityVerdict,
    StatisticalAdmissibilityOperator,
    StatisticalAdmissibilityVerdict,
    UniversalAdmissibilityOperator,
    get_statistical_admissibility_operator,
    get_universal_admissibility_operator,
    load_door2_admissibility_bundle,
    normalize_compound_token,
)

__all__ = [
    "_DEFAULT_ARTIFACT_PATH",
    "AdmissibilityVerdict",
    "EXPECTED_DOOR2_CANONICAL_SHA256",
    "StatisticalAdmissibilityOperator",
    "StatisticalAdmissibilityVerdict",
    "UniversalAdmissibilityOperator",
    "get_statistical_admissibility_operator",
    "get_universal_admissibility_operator",
    "load_door2_admissibility_bundle",
    "normalize_compound_token",
]
