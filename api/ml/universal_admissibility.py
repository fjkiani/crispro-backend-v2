"""Canonical re-export of the SHA-locked 4-inequality UniversalAdmissibilityOperator (RUO).

Zero hardcoded drug names, gene names, or MoA string branches.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from api.services.therapy_fit_v4.empirical_admissibility import (
    EXPECTED_DOOR2_CANONICAL_SHA256,
    AdmissibilityVerdict,
    UniversalAdmissibilityOperator,
    get_universal_admissibility_operator,
    normalize_compound_token,
)

_API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE_PATH = (
    _API_ROOT / "resources" / "models" / "door2_empirical_admissibility_v1.json"
)


@lru_cache(maxsize=2)
def load_door2_admissibility_bundle(path: Optional[str] = None) -> Dict[str, Any]:
    """Load and SHA-verify door2_empirical_admissibility_v1.json."""
    p = Path(path) if path else DEFAULT_BUNDLE_PATH
    raw_bytes = p.read_bytes()
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    payload = json.loads(raw_bytes.decode("utf-8"))
    declared = str(payload.get("canonical_payload_sha256") or "")
    verify_copy = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(verify_copy, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if computed != declared or computed != EXPECTED_DOOR2_CANONICAL_SHA256:
        raise RuntimeError(
            f"door2 admissibility canonical sha mismatch for {p}: "
            f"computed={computed}, declared={declared}"
        )
    payload.setdefault("provenance", {})["raw_file_sha256"] = raw_sha
    return payload


__all__ = [
    "AdmissibilityVerdict",
    "DEFAULT_BUNDLE_PATH",
    "EXPECTED_DOOR2_CANONICAL_SHA256",
    "UniversalAdmissibilityOperator",
    "get_universal_admissibility_operator",
    "load_door2_admissibility_bundle",
    "normalize_compound_token",
]
