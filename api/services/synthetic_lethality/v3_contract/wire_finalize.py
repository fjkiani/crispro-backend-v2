"""Last-mile HTTP wire contract: matrix gating, bridge engine id, provenance.evo2.

Runs after translate+merge and again at JSON build so stale processes or bypassed
paths still return the v3→v2 bridge shape expected by localhost acceptance tests.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict

from ..models import DrugRecommendation, SyntheticLethalityResult

from .constants import BRIDGE_ENGINE_ID
from .matrix import (
    all_evidence_matrix_rows_negative,
    evidence_matrix_has_validated_lever,
    matrix_axis_tiers,
    matrix_negative_blocks_drug,
    select_suggested_therapy_validated_only,
)

logger = logging.getLogger(__name__)

# Fail-closed Gate-1 labels: both a real sub-threshold score and an unscored
# allele must drop recommended drugs. The labels stay distinct for consumers.
_FAIL_CLOSED_ANCHOR_GATES = {
    "EVO2_SUBTHRESHOLD_BENIGN_SUPPRESSED",
    "EVO2_NOT_ASSESSABLE",
}


def finalize_synthetic_lethality_wire(result: SyntheticLethalityResult) -> None:
    """
    Enforce:
    - recommended_drugs dropped when matrix axis is negative unless override_reason
    - provenance.engine canonical bridge id; raw sprint id preserved as upstream_engine
    - provenance.evo2 always present and evo2_used aligned with result.evo2_used
    - synthetic_lethality_detected / suggested_therapy consistent with gated drugs
    """
    prov: Dict[str, Any] = dict(result.provenance or {})
    em = prov.get("evidence_matrix")
    em_dict = em if isinstance(em, dict) else {}

    if str(prov.get("anchor_gate") or "") in _FAIL_CLOSED_ANCHOR_GATES:
        result.recommended_drugs = []
        result.suggested_therapy = None
        result.synthetic_lethality_detected = False

    pre_n = len(result.recommended_drugs or [])
    axis_tiers: Dict[str, str] = {}
    if em_dict.get("rows"):
        axis_tiers = matrix_axis_tiers(em_dict)
        if all_evidence_matrix_rows_negative(em_dict):
            result.recommended_drugs = [
                d for d in (result.recommended_drugs or []) if getattr(d, "override_reason", None)
            ]
        else:
            kept: list[DrugRecommendation] = []
            for d in result.recommended_drugs or []:
                if matrix_negative_blocks_drug(d, axis_tiers):
                    continue
                kept.append(d)
            result.recommended_drugs = kept

    post_n = len(result.recommended_drugs or [])
    debug = os.getenv("SL_DEBUG_WIRE", "").strip().lower() in ("1", "true", "yes")
    if debug and em_dict.get("rows"):
        logger.info(
            "SL_DEBUG_WIRE finalize matrix_axis_tiers=%s pre_drugs=%s post_drugs=%s "
            "all_matrix_negative=%s",
            {k: axis_tiers.get(k) for k in sorted(axis_tiers.keys())[:8]},
            pre_n,
            post_n,
            all_evidence_matrix_rows_negative(em_dict),
        )

    eng = prov.get("engine")
    if isinstance(eng, str) and eng.startswith("sl_agent"):
        if prov.get("upstream_engine") is None:
            prov["upstream_engine"] = eng
        prov["engine"] = BRIDGE_ENGINE_ID
    elif isinstance(eng, str) and eng and eng != BRIDGE_ENGINE_ID and not prov.get("upstream_engine"):
        prov["upstream_engine"] = eng
        prov["engine"] = BRIDGE_ENGINE_ID

    evo = dict(prov.get("evo2") or {})
    evo["evo2_used"] = bool(result.evo2_used)
    if not evo or len(evo) <= 1 and "patient_variant_scoring_attempts" not in evo:
        evo.setdefault(
            "reason",
            "wire_finalize_backfill",
        )
        evo.setdefault(
            "note",
            "provenance.evo2 was missing or empty before finalize; "
            "evo2_used mirrors root result.evo2_used; run merge for full attempts.",
        )
        evo.setdefault("v2_style_evo2_receipt", "wire_finalize_minimal")
    prov["evo2"] = evo
    prov.setdefault("wire_finalize", True)

    result.provenance = prov

    # Root boolean: any drug survived matrix gating (0-modality negative axes excluded per Bug C).
    has_validated = (
        evidence_matrix_has_validated_lever(em_dict)
        if em_dict.get("rows")
        else False
    )
    if str((result.provenance or {}).get("anchor_gate") or "") in _FAIL_CLOSED_ANCHOR_GATES:
        result.recommended_drugs = []
        result.synthetic_lethality_detected = False
        result.suggested_therapy = None
        return

    result.synthetic_lethality_detected = post_n > 0
    result.suggested_therapy = (
        select_suggested_therapy_validated_only(result.recommended_drugs or [], axis_tiers)
        if has_validated
        else (
            (result.recommended_drugs[0].drug_name if result.recommended_drugs else None)
            if post_n > 0
            else None
        )
    )
