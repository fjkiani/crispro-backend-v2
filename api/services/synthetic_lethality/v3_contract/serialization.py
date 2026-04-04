"""Normalize SL JSON/dict shapes: audits and scripts often see different matrix placement."""

from __future__ import annotations

from typing import Any, Dict, Mapping


def extract_evidence_matrix_dict(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """
    Return evidence_matrix as a plain dict.

    Bridge artifacts and ``asdict()`` dumps may nest under ``provenance``;
    HTTP-shaped payloads hoist ``evidence_matrix`` to the root (see
    ``build_synthetic_lethality_api_dict``). Prefer root, then provenance.
    """
    em = payload.get("evidence_matrix")
    if isinstance(em, dict):
        return dict(em)
    prov = payload.get("provenance")
    if isinstance(prov, dict):
        em2 = prov.get("evidence_matrix")
        if isinstance(em2, dict):
            return dict(em2)
    return {}
