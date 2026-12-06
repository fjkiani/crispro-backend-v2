"""Therapy Fit v4 Core Dual-Engine Arbiter (Two-Door + Signed 8D Bilinear + Pillar E v14 Subgates)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.services.trials.bilinear_ml_loto import resolve_moa_class_list

from .artifact_locks import (
    EXPECTED_BILINEAR_SHA256 as _EXPECTED_BILINEAR_SHA256_IMPORTED,
    EXPECTED_BRM_GBM_SHA256,
    EXPECTED_PILLAR_E_V12_MODEL_SHA256,
    EXPECTED_PILLAR_E_V12_STANDALONE_SHA256,
    EXPECTED_V9_SHA256,
    PARP1_EXPR_MIN_FOR_TRAP,
    PARP1_GDSC2_MU,
    PARP1_GDSC2_SD,
    RNF144A_GDSC2_MU,
    RNF144A_GDSC2_SD,
    S_SEN_CUT,
    TRAPPING_INDEX_CUT,
    _BILINEAR_JSON_PATH,
    _BRM_GBM_JSON_PATH,
    _MOA_ALIAS_MAP,
    _PILLAR_E_MODEL_JSON_PATH,
    _PILLAR_E_STANDALONE_PATH,
    _RESOURCES_DIR,
    _SAE_BENIGN_PEAK,
    _SAE_CATALYTIC_NATURE,
    _SAE_CATALYTIC_PEAK,
    _UPSTREAM_BER_GLYCOSYLASES,
    _MBD4_GLYCOSYLASE,
    _MBD4_MBD,
    _V9_PY_PATH,
    _load_locked_artifacts,
    _sha256_file,
)
from .genomic_resolvers import (
    _append_aacr2026_mechanistic_sl_drugs,
    _clamp,
    _mut_genes,
    _parse_mbd4_aa,
    resolve_crebbp_lof_status,
    resolve_immunoediting_escape,
    resolve_mbd4_lof_status,
    resolve_mtap_caap1_9p21_codel,
    resolve_upstream_ber_lof,
)
from .ml_regime_fusion import _fuse_ml_and_claim8_two_regime
from .orchestrator_finalize import finalize_therapy_fit_v4_score
from .ovarian_two_door_track import is_ovarian_cancer_type, run_ovarian_two_door_track
from .pan_cancer_tracks import score_non_ovarian_pan_cancer_track
from .schemas import RankedDrugV4, TherapyFitV4Request, TherapyFitV4Response
from .two_door_arbiter import DDR_CUT, H_CUT
from .vector_and_parp_gates import (
    _panel_z,
    _resolve_post_nact_door,
    _resolve_trapping_index,
    _rnf144a_gate_active,
    build_patient_8d_vector,
    evaluate_parp_falsification_gate,
    score_moa_bilinear,
)
from .v14_subgates import compute_v14_orthogonal_subgates, is_tier2_rna_present

# Manuscript pin regex reads this literal from engine.py (Pub 14 verify_manuscript_numbers.py).
EXPECTED_BILINEAR_SHA256 = "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"
if _EXPECTED_BILINEAR_SHA256_IMPORTED != EXPECTED_BILINEAR_SHA256:
    raise RuntimeError("EXPECTED_BILINEAR_SHA256 drift vs artifact_locks")

# Backward-compatible aliases (historical monolith import paths).
compute_signed_8d_patient_vector = build_patient_8d_vector
compute_patient_8d_vector = build_patient_8d_vector
_score_moa_bilinear = score_moa_bilinear
_compute_patient_8d = build_patient_8d_vector


def _load_bilinear_contract():
    return _load_locked_artifacts()[0]


load_bilinear_contract = _load_bilinear_contract


def score_therapy_fit_v4(req: TherapyFitV4Request) -> TherapyFitV4Response:
    """Execute dual-engine Therapy Fit v4 scoring (Two-Door Arbiter + Signed 8D Bilinear + Pillar E v14 Subgates)."""
    bilinear_contract, brm_contract, artifact_locks = _load_locked_artifacts()
    patient_8d = build_patient_8d_vector(req)
    cancer = req.cancer_type.strip().lower()
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    t3 = req.tier3_kinetics

    pgx_flag = "SAFE"
    if t1.pgx.dpyd in {"*2A", "PM", "DEFICIENT"}:
        pgx_flag = "DPYD_HIGH_RISK_AVOID_5FU"
    elif t1.pgx.ugt1a1 in {"*28/*28", "PM", "DEFICIENT"}:
        pgx_flag = "UGT1A1_HIGH_RISK_REDUCE_TOP1_DOSE"

    moa_classes_active = resolve_moa_class_list(bilinear_contract)
    moa_class_scores = {
        cls_name: score_moa_bilinear(patient_8d, {cls_name: 1.0}, bilinear_contract)
        for cls_name in moa_classes_active
    }

    parp_gate = evaluate_parp_falsification_gate(req)
    ranked_drugs: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []
    two_door_receipt: Dict[str, Any] = {}
    pan_cancer_routing: Optional[Dict[str, Any]] = None

    post_h_clean = t2.post_H_clean
    if post_h_clean is None and t2.z_stress_34_clean is not None and t2.z_proliferation_106 is not None:
        post_h_clean = t2.z_stress_34_clean - t2.z_proliferation_106

    active_door, door_rationale = _resolve_post_nact_door(
        timepoint=t2.timepoint,
        post_h_clean=post_h_clean,
        post_ddr=t2.post_DDR,
        post_s_sen=t2.post_S_sen,
    )
    is_door2_rna = active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    ber_status = resolve_upstream_ber_lof(t1)
    immuno_status = resolve_immunoediting_escape(t1)
    rna_present = is_tier2_rna_present(t2)

    if is_ovarian_cancer_type(cancer):
        (
            active_door,
            door_rationale,
            ranked_drugs,
            blacklisted,
            two_door_receipt,
            pan_cancer_routing,
        ) = run_ovarian_two_door_track(
            req=req,
            t1=t1,
            t2=t2,
            t3=t3,
                    patient_8d=patient_8d,
                    bilinear_contract=bilinear_contract,
            parp_gate=parp_gate,
            ber_status=ber_status,
            immuno_status=immuno_status,
                    pgx_flag=pgx_flag,
            active_door=active_door,
            door_rationale=door_rationale,
            post_h_clean=post_h_clean,
            score_moa_bilinear_fn=score_moa_bilinear,
        )
    else:
        (
            active_door,
            door_rationale,
            ranked_drugs,
            blacklisted,
            two_door_receipt,
            pan_cancer_routing,
        ) = score_non_ovarian_pan_cancer_track(
            cancer=cancer,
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
            score_moa_bilinear_fn=score_moa_bilinear,
        )

    return finalize_therapy_fit_v4_score(
        req=req,
        cancer=cancer,
        patient_8d=patient_8d,
        t1=t1,
        t2=t2,
        t3=t3,
        artifact_locks=artifact_locks,
        bilinear_contract=bilinear_contract,
        moa_class_scores=moa_class_scores,
        parp_gate=parp_gate,
        pgx_flag=pgx_flag,
        active_door=active_door,
        door_rationale=door_rationale,
        ranked_drugs=ranked_drugs,
        blacklisted=blacklisted,
        two_door_receipt=two_door_receipt,
        pan_cancer_routing=pan_cancer_routing,
        post_h_clean=post_h_clean,
        ber_status=ber_status,
        rna_present=rna_present,
    )


__all__ = [
    "DDR_CUT",
    "H_CUT",
    "S_SEN_CUT",
    "TRAPPING_INDEX_CUT",
    "PARP1_EXPR_MIN_FOR_TRAP",
    "PARP1_GDSC2_MU",
    "PARP1_GDSC2_SD",
    "RNF144A_GDSC2_MU",
    "RNF144A_GDSC2_SD",
    "EXPECTED_BILINEAR_SHA256",
    "EXPECTED_BRM_GBM_SHA256",
    "EXPECTED_V9_SHA256",
    "EXPECTED_PILLAR_E_V12_MODEL_SHA256",
    "EXPECTED_PILLAR_E_V12_STANDALONE_SHA256",
    "_BILINEAR_JSON_PATH",
    "_BRM_GBM_JSON_PATH",
    "_V9_PY_PATH",
    "_PILLAR_E_MODEL_JSON_PATH",
    "_PILLAR_E_STANDALONE_PATH",
    "_RESOURCES_DIR",
    "_MOA_ALIAS_MAP",
    "_UPSTREAM_BER_GLYCOSYLASES",
    "_SAE_BENIGN_PEAK",
    "_SAE_CATALYTIC_PEAK",
    "_SAE_CATALYTIC_NATURE",
    "_MBD4_GLYCOSYLASE",
    "_MBD4_MBD",
    "_load_locked_artifacts",
    "_sha256_file",
    "_load_bilinear_contract",
    "load_bilinear_contract",
    "_clamp",
    "_mut_genes",
    "_parse_mbd4_aa",
    "_append_aacr2026_mechanistic_sl_drugs",
    "resolve_mbd4_lof_status",
    "resolve_upstream_ber_lof",
    "resolve_crebbp_lof_status",
    "resolve_mtap_caap1_9p21_codel",
    "resolve_immunoediting_escape",
    "build_patient_8d_vector",
    "compute_patient_8d_vector",
    "compute_signed_8d_patient_vector",
    "score_moa_bilinear",
    "_score_moa_bilinear",
    "_compute_patient_8d",
    "_panel_z",
    "_resolve_post_nact_door",
    "_resolve_trapping_index",
    "_rnf144a_gate_active",
    "evaluate_parp_falsification_gate",
    "_fuse_ml_and_claim8_two_regime",
    "compute_v14_orthogonal_subgates",
    "score_therapy_fit_v4",
]