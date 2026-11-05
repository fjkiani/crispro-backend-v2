"""Frozen MBD4 manuscript hierarchy for treatment projection.

Product policy — not a reinterpretation of the live SL matrix.
ATR/WEE1/CHK1 is emitted as display_kind=manuscript_candidate_axis,
never as an SL-emitted therapy_class or static-panel fallback.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.services.synthetic_lethality.v3_contract.matrix import (
    matrix_axis_tiers,
    tier_is_negative,
)

SOURCE_ARTIFACT = "mbd4_manuscript_freeze"
AXIS_KEY_ATR = "atr_wee1_chk1"
MATRIX_AXIS_ATR = "atr_wee1"


def _genes_from_profile(profile: Optional[Dict[str, Any]]) -> List[str]:
    if not profile:
        return []
    genes: List[str] = []
    for m in profile.get("mutations") or []:
        if isinstance(m, dict) and m.get("gene"):
            genes.append(str(m["gene"]).upper())
    tc = profile.get("tumor_context") or {}
    for m in tc.get("somatic_mutations") or []:
        if isinstance(m, dict) and m.get("gene"):
            genes.append(str(m["gene"]).upper())
    return genes


def is_mbd4_context(
    profile: Optional[Dict[str, Any]],
    sl_payload: Optional[Dict[str, Any]],
) -> bool:
    genes = set(_genes_from_profile(profile))
    if "MBD4" in genes:
        return True
    if not isinstance(sl_payload, dict):
        return False
    gating = sl_payload.get("gating") or {}
    if str(gating.get("primary_sl_gene") or "").upper() == "MBD4":
        return True
    prov = sl_payload.get("provenance") or {}
    if str(prov.get("primary_sl_gene") or "").upper() == "MBD4":
        return True
    em = prov.get("evidence_matrix") or {}
    if str(em.get("query_gene") or "").upper() == "MBD4":
        return True
    return False


def _live_atr_matrix_status(sl_payload: Optional[Dict[str, Any]]) -> str:
    if not isinstance(sl_payload, dict):
        return "unknown"
    gating = sl_payload.get("gating") or {}
    tiers = gating.get("matrix_axis_tiers")
    if not isinstance(tiers, dict):
        prov = sl_payload.get("provenance") or {}
        em = prov.get("evidence_matrix") or {}
        tiers = matrix_axis_tiers(em) if isinstance(em, dict) else {}
    raw = tiers.get(MATRIX_AXIS_ATR) if isinstance(tiers, dict) else None
    if raw is None or raw == "":
        return "unknown"
    if tier_is_negative(raw):
        return "not_supported_negative"
    return str(raw)


def build_atr_wee1_manuscript_axis(
    sl_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    live_status = _live_atr_matrix_status(sl_payload)
    conflict = None
    explanation = None
    if live_status == "not_supported_negative":
        conflict = "manuscript_hierarchy_vs_live_matrix"
        explanation = (
            "The live matrix lacks a typed manuscript-claim modality and must not "
            "silently overwrite the frozen manuscript hierarchy."
        )

    return {
        "display_kind": "manuscript_candidate_axis",
        "axis_key": AXIS_KEY_ATR,
        "label": "ATR / WEE1 / CHK1 checkpoint inhibition",
        "evidence_origin": "manuscript_frozen_hierarchy",
        "claim_level": "strong_mechanistic_candidate",
        "source_artifact": SOURCE_ARTIFACT,
        "is_static_panel_fallback": False,
        "live_matrix_status": live_status,
        "conflict_status": conflict,
        "conflict_explanation": explanation,
        "lane": "manuscript_candidate_axis",
        "classification": "PRODUCT_POLICY",
        "note": (
            "Strong manuscript-backed mechanistic checkpoint-dependency axis; "
            "lead secondary MBD4 candidate, not clinically validated. "
            "Not an SL-emitted therapy_class and not a static-panel drug fallback."
        ),
    }
