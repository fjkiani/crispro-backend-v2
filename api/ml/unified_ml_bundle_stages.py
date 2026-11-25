"""Assemble UnifiedML stage payloads for therapy-fit bundle (RUO)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.ml.crispro_unified_ml import get_crispro_unified_ml
from api.services.models.s3_nmf_extractor import MacintyreS3NMFExtractor, S3ExtractionError
from api.services.trials.moa_609_ranker import (
    SIGNED_AXIS_ORDER,
    patient_dict_to_signed_list,
    rank_trials_609_signed8d,
)
def _patient_8d_dict(
    therapy_fit_v4: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not therapy_fit_v4 or not isinstance(therapy_fit_v4, dict):
        return None
    v = therapy_fit_v4.get("patient_8d_vector")
    if isinstance(v, dict) and v:
        return v
    return None


def _stage1_s3(cn_segments: Optional[List[Dict[str, Any]]], specimen_timing: str) -> Dict[str, Any]:
    if not cn_segments:
        return {
            "status": "skipped",
            "reason": "cn_segments not provided on bundle request",
            "ruo": True,
        }
    try:
        extractor = MacintyreS3NMFExtractor()
        rows = extractor.extract_and_score_s3(cn_segments, specimen_timing=specimen_timing or "diagnosis")
        return {
            "status": "ok",
            "method": extractor.METHOD,
            "genome_build": extractor.GENOME_BUILD,
            "specimen_timing": specimen_timing or "diagnosis",
            "n_samples": len(rows),
            "s3_scores": rows,
            "ruo": True,
        }
    except S3ExtractionError as exc:
        return {"status": "error", "error": str(exc), "ruo": True}
    except Exception as exc:  # noqa: BLE001
        return {"status": "degraded", "error": str(exc), "ruo": True}


def _stage2a_bilinear(patient_8d: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not patient_8d:
        return {
            "status": "skipped",
            "reason": "patient 8D vector unavailable",
            "ruo": True,
        }
    try:
        ml = get_crispro_unified_ml()
        ordered = [float(patient_8d.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
        moa = ml.predict_bilinear_8d(ordered)
        return {
            "status": "ok",
            "patient_8d_ordered": dict(zip(SIGNED_AXIS_ORDER, ordered)),
            "moa_scores_15": moa,
            "decoder": "crispro_8d_bilinear_decoder_v2",
            "ruo": True,
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": str(exc), "ruo": True}


def _stage2a_trials_609(
    patient_8d: Optional[Dict[str, Any]],
    top_k: int = 10,
    *,
    disease_query: Optional[str] = "ovarian cancer hgsoc",
    active_door: Optional[str] = None,
    contraindicated_blacklist: Optional[List[Dict[str, Any]]] = None,
    parp_falsified: bool = False,
    v14_subgates: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    if not patient_8d:
        return {
            "status": "skipped",
            "reason": "patient 8D vector unavailable",
            "ruo": True,
        }
    payload = rank_trials_609_signed8d(
        patient_8d,
        top_k=top_k,
        disease_query=disease_query,
        active_door=active_door,
        contraindicated_blacklist=contraindicated_blacklist,
        parp_falsified=parp_falsified,
        v14_subgates=v14_subgates,
    )
    if payload.get("status") == "ok":
        return payload
    return {**payload, "status": payload.get("status", "degraded")}


def build_unified_ml_bundle_stages(
    *,
    cn_segments: Optional[List[Dict[str, Any]]] = None,
    cn_specimen_timing: Optional[str] = None,
    therapy_fit_v4: Optional[Dict[str, Any]] = None,
    three_compartment: Optional[Dict[str, Any]] = None,
    include_three_compartment: bool = True,
    trials_609_top_k: int = 10,
    anchor_genes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    patient_8d = _patient_8d_dict(therapy_fit_v4)
    active_door = (therapy_fit_v4 or {}).get("active_door") if isinstance(therapy_fit_v4, dict) else None
    blacklist = (therapy_fit_v4 or {}).get("blacklisted_drugs") if isinstance(therapy_fit_v4, dict) else None
    parp_gate = (therapy_fit_v4 or {}).get("parp_falsification_gate") if isinstance(therapy_fit_v4, dict) else None
    parp_falsified = bool(isinstance(parp_gate, dict) and parp_gate.get("falsified"))
    v14_subgates = (
        ((therapy_fit_v4 or {}).get("two_door_arbiter_receipt") or {}).get("v14_orthogonal_subgates")
        if isinstance(therapy_fit_v4, dict)
        else None
    )
    stage2d: Dict[str, Any]
    if not include_three_compartment:
        stage2d = {
            "status": "skipped",
            "reason": "include_three_compartment=false",
            "ruo": True,
        }
    elif three_compartment:
        stage2d = {
            "status": three_compartment.get("status", "ok"),
            **three_compartment,
            "stage": "cart_ici_v3",
        }
    else:
        stage2d = {
            "status": "skipped",
            "reason": "three_compartment not computed",
            "ruo": True,
        }

    return {
        "status": "ok",
        "ruo": True,
        "stages": {
            "stage1_s3_macintyre": _stage1_s3(cn_segments, cn_specimen_timing or "diagnosis"),
            "stage2a_bilinear_8d_moa": _stage2a_bilinear(patient_8d),
            "stage2a_trials_609_bilinear": _stage2a_trials_609(
                patient_8d,
                top_k=trials_609_top_k,
                active_door=active_door,
                contraindicated_blacklist=blacklist,
                parp_falsified=parp_falsified,
                v14_subgates=v14_subgates,
            ),
            "stage2_s2_sl_loao": _stage2_s2_sl(
                therapy_fit_v4=therapy_fit_v4,
                anchor_genes=anchor_genes,
            ),
            "stage2d_cart_ici_v3": stage2d,
        },
        "patient_8d_vector": patient_8d or {k: 0.0 for k in SIGNED_AXIS_ORDER},
    }


def _stage2_s2_sl(
    *,
    therapy_fit_v4: Optional[Dict[str, Any]] = None,
    anchor_genes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """SL S2 LOAO supervision receipt + live pure-NumPy portable JSON inference (joblib blocked)."""
    try:
        ml = get_crispro_unified_ml()
        contract = ml.sl_s2_supervision_contract()
        if contract.get("status") != "receipt_verified":
            return {"status": "error", "error": "receipt_not_verified", "ruo": True}

        genes: List[str] = list(anchor_genes or [])
        if not genes and isinstance(therapy_fit_v4, dict):
            for k in ("driver_genes", "mutated_genes", "anchor_genes"):
                val = therapy_fit_v4.get(k)
                if isinstance(val, list):
                    genes.extend(str(x).upper() for x in val if x)

        live_leaderboards: Dict[str, List[Dict[str, Any]]] = {}
        for g in dict.fromkeys(genes):
            lb = ml.predict_sl_s2_leaderboard(g, eval_mode="loao_heldout")
            if lb:
                live_leaderboards[g] = lb[:10]

        return {
            "status": "receipt_verified",
            **contract,
            "live_portable_leaderboards": live_leaderboards,
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": str(exc), "ruo": True}