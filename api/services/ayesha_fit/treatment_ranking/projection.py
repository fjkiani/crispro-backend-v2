"""Build treatment_ranking projection from efficacy + SL + registry (read-only)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

from api.services.ayesha_fit.treatment_ranking.mbd4_hierarchy import (
    build_atr_wee1_manuscript_axis,
    is_mbd4_context,
)
from api.services.ayesha_fit.treatment_ranking.policies import (
    REASON_STATIC_PANEL_NO_RECEIPT,
    REASON_WATCH_HISTORICAL,
    evaluate_product_hard_block,
    is_watch_historical,
)
from api.services.ayesha_fit.treatment_ranking.registry import (
    has_structured_manifest,
    normalize_drug_key,
    registry_index,
    resolve_registry_candidate,
)
from api.services.synthetic_lethality.v3_contract.matrix import (
    matrix_axis_tiers,
    tier_is_negative,
)

CONTRACT_VERSION = "treatment_ranking_v1"
POLICY_VERSION = "projection_contract_v1_approved"

_SL_SUPPORTED = {"supported"}
_SL_CONTEXTUAL = {"consider", "mechanistic"}


def _sl_axis_hint(drug_name: str) -> Optional[str]:
    n = (drug_name or "").lower()
    if "cytidine" in n or "gemcitabine" in n or "cytarabine" in n:
        return "cytidine_analogs"
    if "parp" in n:
        return "parp_inhibitors"
    if "atr" in n or "wee1" in n or "chk1" in n:
        return "atr_wee1"
    if "immunotherapy" in n or "checkpoint" in n or "pd-1" in n or "pd-l1" in n:
        return "immunotherapy"
    return None


def _claim_level_for_sl_tier(evidence_tier: str) -> str:
    t = (evidence_tier or "").strip().lower()
    if t == "supported":
        return "validated_primary"
    return "exploratory_contextual"


def _matrix_tiers_from_sl(sl_payload: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not isinstance(sl_payload, dict):
        return {}
    gating = sl_payload.get("gating") or {}
    tiers = gating.get("matrix_axis_tiers")
    if isinstance(tiers, dict) and tiers:
        return {str(k): str(v) for k, v in tiers.items()}
    prov = sl_payload.get("provenance") or {}
    em = prov.get("evidence_matrix") or {}
    if isinstance(em, dict):
        return matrix_axis_tiers(em)
    return {}


def build_treatment_ranking(
    *,
    efficacy_drugs: Optional[List[Dict[str, Any]]] = None,
    sl_payload: Optional[Dict[str, Any]] = None,
    profile: Optional[Dict[str, Any]] = None,
    include_excluded_details: bool = False,
) -> Dict[str, Any]:
    """
    Project treatment-facing lanes without mutating ``efficacy_drugs``.

    Lanes:
      - recommended: class-level SL Supported (+ MBD4 cytidine backbone)
      - contextual: SL Consider/Mechanistic classes, WATCH_HISTORICAL,
        receipt-backed registry rows
      - manuscript_candidate_axes: typed MBD4 ATR/WEE1/CHK1 axis (not SL class)
      - excluded_summary: counts by product-policy / no-receipt reasons
    """
    drugs = list(efficacy_drugs or [])
    idx = registry_index()
    excluded_counts: Counter = Counter()
    excluded_details: List[Dict[str, Any]] = []
    recommended: List[Dict[str, Any]] = []
    contextual: List[Dict[str, Any]] = []
    manuscript_axes: List[Dict[str, Any]] = []
    seen_contextual_keys: set = set()
    seen_recommended_keys: set = set()

    axis_tiers = _matrix_tiers_from_sl(sl_payload)

    # --- SL class objects ---
    sl_recs: List[Dict[str, Any]] = []
    if isinstance(sl_payload, dict) and not sl_payload.get("error"):
        raw = sl_payload.get("recommended_drugs") or []
        if isinstance(raw, list):
            sl_recs = [r for r in raw if isinstance(r, dict)]

    for rec in sl_recs:
        name = rec.get("drug_name") or rec.get("name") or ""
        axis = _sl_axis_hint(str(name))
        # Negative live matrix suppresses SL-derived class for that axis only.
        if axis and tier_is_negative(axis_tiers.get(axis)):
            excluded_counts["sl_matrix_negative_class_suppressed"] += 1
            if include_excluded_details:
                excluded_details.append(
                    {
                        "object": name,
                        "display_kind": "therapy_class",
                        "reason_code": "sl_matrix_negative_class_suppressed",
                        "axis": axis,
                        "matrix_tier": axis_tiers.get(axis),
                        "classification": "PRODUCT_POLICY",
                    }
                )
            continue

        # Never treat ATR as SL therapy_class for MBD4 projection even if leaked.
        if axis == "atr_wee1":
            excluded_counts["atr_not_sl_therapy_class"] += 1
            continue

        tier = str(rec.get("evidence_tier") or "").strip()
        tier_l = tier.lower()
        item = {
            "display_kind": "therapy_class",
            "drug_name": name,
            "evidence_namespace": "synthetic_lethality",
            "sl_evidence_tier": tier,
            "confidence": rec.get("confidence"),
            "axis_hint": axis,
            "is_static_panel_fallback": False,
            "candidate_sources": ["synthetic_lethality"],
            "classification": "PRODUCT_DISPLAY_POLICY",
        }
        key = normalize_drug_key(name) or name

        if tier_l in _SL_SUPPORTED:
            item["lane"] = "recommended"
            item["claim_level"] = _claim_level_for_sl_tier(tier)
            if is_mbd4_context(profile, sl_payload) and axis == "cytidine_analogs":
                item["evidence_origin"] = "live_positive_sl_class_plus_manuscript_frozen_hierarchy"
                item["claim_level"] = "validated_primary"
            else:
                item["evidence_origin"] = "live_positive_sl_class"
            if key not in seen_recommended_keys:
                recommended.append(item)
                seen_recommended_keys.add(key)
        elif tier_l in _SL_CONTEXTUAL:
            item["lane"] = "contextual"
            item["claim_level"] = "exploratory_contextual"
            item["evidence_origin"] = "live_sl_class"
            if key not in seen_contextual_keys:
                contextual.append(item)
                seen_contextual_keys.add(key)
        else:
            excluded_counts["sl_tier_unmapped"] += 1

    # --- MBD4 manuscript ATR axis (typed; independent of SL emission) ---
    if is_mbd4_context(profile, sl_payload):
        manuscript_axes.append(build_atr_wee1_manuscript_axis(sl_payload))

    # --- Efficacy / registry individuals (no recommended without approved receipt predicate) ---
    for drug in drugs:
        if not isinstance(drug, dict):
            continue
        name = drug.get("name") or drug.get("drug_name") or ""
        cand = resolve_registry_candidate(name, idx)

        block = evaluate_product_hard_block(cand) if cand else None
        if block:
            reason, audit = block
            excluded_counts[reason] += 1
            if include_excluded_details:
                excluded_details.append(
                    {
                        "object": name,
                        "display_kind": "individual_drug",
                        "reason_code": reason,
                        "audit": audit,
                        "classification": "PRODUCT_POLICY",
                    }
                )
            continue

        if cand and is_watch_historical(cand):
            key = normalize_drug_key(name)
            if key and key not in seen_contextual_keys:
                contextual.append(
                    {
                        "display_kind": "individual_drug",
                        "drug_name": name,
                        "lane": "contextual",
                        "evidence_namespace": "registry",
                        "claim_level": "exploratory_contextual",
                        "evidence_origin": "registry_watch_historical",
                        "warning": "historical_warning",
                        "reason_code": REASON_WATCH_HISTORICAL,
                        "kill_chain_action": "WATCH_HISTORICAL",
                        "candidate_sources": ["registry"],
                        "is_static_panel_fallback": False,
                        "classification": "PRODUCT_POLICY",
                        "registry_manifest_present": has_structured_manifest(cand),
                    }
                )
                seen_contextual_keys.add(key)
            continue

        if cand and has_structured_manifest(cand):
            key = normalize_drug_key(name) or normalize_drug_key(cand.get("drug_name"))
            if key and key not in seen_contextual_keys and key not in seen_recommended_keys:
                contextual.append(
                    {
                        "display_kind": "individual_drug",
                        "drug_name": cand.get("name") or name,
                        "lane": "contextual",
                        "evidence_namespace": "registry",
                        "claim_level": "exploratory_contextual",
                        "evidence_origin": "registry_structured_manifest",
                        "candidate_sources": ["registry", "static_panel"],
                        "is_static_panel_fallback": False,
                        "classification": "PRODUCT_POLICY",
                        "registry_evidence_tier_label": cand.get("evidence_tier"),
                        "note": (
                            "Contextual eligibility from structured NCT/PMID manifest only; "
                            "registry labels are not rank policy."
                        ),
                    }
                )
                seen_contextual_keys.add(key)
            continue

        # Static-panel (or unlabeled) individual: never recommended in v1.
        excluded_counts[REASON_STATIC_PANEL_NO_RECEIPT] += 1
        if include_excluded_details:
            excluded_details.append(
                {
                    "object": name,
                    "display_kind": "individual_drug",
                    "reason_code": REASON_STATIC_PANEL_NO_RECEIPT,
                    "classification": "PRODUCT_POLICY",
                    "note": (
                        "Panel membership / pathway relevance / raw efficacy score "
                        "cannot yield recommended until an approved individual "
                        "efficacy-evidence receipt predicate exists."
                    ),
                }
            )

    # Registry-only contextual: receipt-backed rows not already on the efficacy panel.
    panel_keys = {
        normalize_drug_key(d.get("name") or d.get("drug_name"))
        for d in drugs
        if isinstance(d, dict)
    }
    for key, cand in idx.items():
        if key in panel_keys or key in seen_contextual_keys or key in seen_recommended_keys:
            continue
        block = evaluate_product_hard_block(cand)
        if block:
            reason, audit = block
            excluded_counts[reason] += 1
            if include_excluded_details:
                excluded_details.append(
                    {
                        "object": cand.get("drug_name") or key,
                        "display_kind": "individual_drug",
                        "reason_code": reason,
                        "audit": audit,
                        "classification": "PRODUCT_POLICY",
                        "candidate_sources": ["registry"],
                    }
                )
            continue
        if is_watch_historical(cand):
            contextual.append(
                {
                    "display_kind": "individual_drug",
                    "drug_name": cand.get("name") or cand.get("drug_name"),
                    "lane": "contextual",
                    "evidence_namespace": "registry",
                    "claim_level": "exploratory_contextual",
                    "evidence_origin": "registry_watch_historical",
                    "warning": "historical_warning",
                    "reason_code": REASON_WATCH_HISTORICAL,
                    "kill_chain_action": "WATCH_HISTORICAL",
                    "candidate_sources": ["registry"],
                    "is_static_panel_fallback": False,
                    "classification": "PRODUCT_POLICY",
                }
            )
            seen_contextual_keys.add(key)
            continue
        if has_structured_manifest(cand):
            # v1: do not auto-catalogue every registry manifest row into the
            # treatment payload (would recreate universe merge). Only surface
            # panel-overlapping or watch-historical paths above.
            continue

    out: Dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "policy_version": POLICY_VERSION,
        "recommended": recommended,
        "contextual": contextual,
        "manuscript_candidate_axes": manuscript_axes,
        "excluded_summary": {
            "total": int(sum(excluded_counts.values())),
            "counts_by_reason": dict(sorted(excluded_counts.items())),
        },
        "provenance": {
            "raw_efficacy_unchanged": True,
            "efficacy_drugs_read_only_count": len(drugs),
            "product_policies_applied": [
                "hard_block_fail_exposure_mismatch",
                "hard_block_score_floor_zero",
                "hard_block_quarantine",
                "watch_historical_contextual_warning",
                "no_individual_recommended_without_receipt_predicate",
                "registry_manifest_contextual_only",
                "sl_class_level_only",
                "mbd4_manuscript_atr_axis",
            ],
            "classification_note": (
                "Hard-blocks and MBD4 lanes are PRODUCT POLICY applied by this "
                "projection; they are not auto-enforced by the efficacy route today."
            ),
            "mbd4_context": is_mbd4_context(profile, sl_payload),
        },
    }
    if include_excluded_details:
        out["excluded_details"] = excluded_details
    return out
