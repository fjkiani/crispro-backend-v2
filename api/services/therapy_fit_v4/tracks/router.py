"""Top-level Pan-Cancer solid tumor track dispatcher for Therapy Fit v4."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from ..schemas import RankedDrugV4, Tier1GenomicInput, Tier2TranscriptomicInput, Tier3KineticsInput
from .breast import score_breast_track
from .brm_gbm import score_brm_gbm_track
from .common import _BREAST_ALIASES, _CNS_ALIASES, _CRC_ALIASES, _MELANOMA_ALIASES, _NSCLC_ALIASES
from .crc import score_crc_track
from .melanoma import score_melanoma_track
from .nsclc import score_nsclc_track


def score_non_ovarian_pan_cancer_track(
    *,
    cancer: str,
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    brm_contract: Dict[str, Any],
    is_door2_rna: bool,
    ber_status: Dict[str, Any],
    immuno_status: Dict[str, Any],
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[str, str, List[RankedDrugV4], List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    """Dispatch non-ovarian solid tumor tracks to modular per-lineage scorers."""
    c_norm = str(cancer or "").strip().lower()
    if c_norm in _CRC_ALIASES:
        return score_crc_track(
            cancer=c_norm,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
    if c_norm in _CNS_ALIASES:
        return score_brm_gbm_track(
            cancer=c_norm,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            brm_contract=brm_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
    if c_norm in _BREAST_ALIASES:
        return score_breast_track(
            cancer=c_norm,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
    if c_norm in _MELANOMA_ALIASES:
        return score_melanoma_track(
            cancer=c_norm,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
    if c_norm in _NSCLC_ALIASES:
        return score_nsclc_track(
            cancer=c_norm,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
    return score_nsclc_track(
        cancer=c_norm or "pan_solid",
        t1=t1,
        t2=t2,
        t3=t3,
        patient_8d=patient_8d,
        bilinear_contract=bilinear_contract,
        is_door2_rna=is_door2_rna,
        ber_status=ber_status,
        immuno_status=immuno_status,
        pgx_flag=pgx_flag,
        score_moa_bilinear_fn=score_moa_bilinear_fn,
    )
