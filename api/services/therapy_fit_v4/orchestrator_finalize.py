"""Post-routing assembly: pillars, trials, claim8, and TherapyFitV4Response."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.trials.door_matched_lift import (
    door_lift_table4_receipt,
    ranked_trials_8d_for_active_door,
)
from api.services.trials.moa_609_ranker import rank_trials_609_signed8d

from .genomic_resolvers import _append_aacr2026_mechanistic_sl_drugs
from .ml_regime_fusion import _fuse_ml_and_claim8_two_regime
from .ovarian_two_door_track import is_ovarian_cancer_type
from .pillar_e_v12_integration import build_pillar_e_v12_receipt
from .pillar_e_v14_integration import build_adc_surface_from_tier2, build_pillar_e_v14_receipt
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    TherapyFitV4Request,
    TherapyFitV4Response,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .v14_subgates import compute_v14_orthogonal_subgates


def finalize_therapy_fit_v4_score(
    *,
    req: TherapyFitV4Request,
    cancer: str,
    patient_8d: Dict[str, float],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    artifact_locks: Dict[str, str],
    bilinear_contract: Dict[str, Any],
    moa_class_scores: Dict[str, float],
    parp_gate: PARP1FalsificationReceipt,
    pgx_flag: str,
    active_door: str,
    door_rationale: str,
    ranked_drugs: List[RankedDrugV4],
    blacklisted: List[Dict[str, Any]],
    two_door_receipt: Dict[str, Any],
    pan_cancer_routing: Optional[Dict[str, Any]],
    post_h_clean: Optional[float],
    ber_status: Dict[str, Any],
    rna_present: bool,
) -> TherapyFitV4Response:
    tier_completeness = {
        "tier1_dna_present": bool(
            t1.mutations
            or t1.mbd4_lof
            or t1.tp53_mut
            or t1.kras_mut
            or t1.braf_mut
            or t1.egfr_activating_mut
            or t1.brca1_mut
            or t1.brca2_mut
            or t1.ccne1_amp
        ),
        "tier2_rna_present": rna_present,
        "tier3_kinetics_present": bool(t3.kelim_k is not None or t3.ca125_baseline is not None or t3.ca125_series),
    }

    if "v14_orthogonal_subgates" not in two_door_receipt:
        two_door_receipt["v14_orthogonal_subgates"] = compute_v14_orthogonal_subgates(
            t1, t2, t3, ber_active=ber_status["active"]
        )

    ranked_trials_8d = ranked_trials_8d_for_active_door(active_door)
    table4_lift = door_lift_table4_receipt(active_door)

    post_s_sen = t2.post_S_sen
    pillar_e_v12 = build_pillar_e_v12_receipt(
        cancer_type=cancer,
        tier2=t2,
        post_h_clean=post_h_clean,
        post_s_sen=post_s_sen,
        model_sha256=artifact_locks["pillar_e_v12_model.json"],
        standalone_sha256=artifact_locks["pillar_e_v12_standalone.py"],
    )

    adc_surface = (build_adc_surface_from_tier2(t2) or None) if is_ovarian_cancer_type(cancer) else None
    pillar_e_v14 = build_pillar_e_v14_receipt(
        cancer_type=cancer,
        tier2=t2,
        post_h_clean=post_h_clean,
        post_s_sen=post_s_sen,
        artifact_locks=artifact_locks,
        adc_surface=adc_surface,
        strict_molecular=bool(t2.pillar_e_molecular),
    )

    ranked_drugs, aacr_sl_notes = _append_aacr2026_mechanistic_sl_drugs(
        ranked_drugs,
        t1,
        patient_8d,
        bilinear_contract,
        pgx_flag,
        active_door=active_door,
    )
    if pan_cancer_routing is None:
        pan_cancer_routing = {}
    pan_cancer_routing["aacr2026_mechanistic_sl"] = aacr_sl_notes

    trials_609_res = rank_trials_609_signed8d(
        patient_8d,
        top_k=10,
        disease_query=cancer,
        active_door=active_door,
        contraindicated_blacklist=blacklisted,
        parp_falsified=bool(parp_gate.falsified) if is_ovarian_cancer_type(cancer) else False,
        v14_subgates=two_door_receipt.get("v14_orthogonal_subgates"),
    )
    pan_cancer_routing["ranked_trials_609_top10"] = trials_609_res.get("ranked") or []

    claim8_two_regime = _fuse_ml_and_claim8_two_regime(
        ranked_drugs=ranked_drugs,
        patient_8d=patient_8d,
        t1=t1,
        t2=t2,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
        artifact_locks=artifact_locks,
    )

    emp_store = get_empirical_gene_drug_matrix()
    sae_next_hit_trajectory = {
        "v2_therapy_switch_hazards": {
            "artifact_sha256": emp_store.multigene_v2_canonical_sha256,
            "ber_gem_carbo_combo": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "MBD4", "consequence": "frameshift_variant", "zygosity": "homozygous"},
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["gemcitabine", "carboplatin"],
                regimen_mode="combination",
            ),
            "reversion_atr_ceralasertib": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["ceralasertib"],
                regimen_mode="monotherapy",
            ),
            "reversion_wee1_adavosertib": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["adavosertib", "lunresertib"],
                regimen_mode="combination",
            ),
        }
    }

    return TherapyFitV4Response(
        patient_id=req.patient_id,
        cancer_type=cancer,
        active_door=active_door,
        door_rationale=door_rationale,
        patient_8d_vector=patient_8d,
        two_door_arbiter_receipt=two_door_receipt,
        bilinear_decoder_receipt={
            "contract_version": bilinear_contract.get("schema_version") or bilinear_contract.get("contract_version"),
            "architecture": bilinear_contract.get("model_id") or bilinear_contract.get("architecture"),
            "moa_class_scores_15d": moa_class_scores,
            "loto_benchmark_summary": bilinear_contract.get("loto_validation_summary")
            or bilinear_contract.get("loto_benchmark_summary"),
            "table4_door_matched_lift": table4_lift,
            "claim8_two_regime": claim8_two_regime,
        },
        parp_falsification_gate=parp_gate if is_ovarian_cancer_type(cancer) else None,
        ranked_drugs=ranked_drugs,
        ranked_trials_8d=ranked_trials_8d,
        blacklisted_drugs=blacklisted,
        pan_cancer_routing=pan_cancer_routing,
        tier_completeness=tier_completeness,
        artifact_locks=artifact_locks,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
        sae_next_hit_trajectory=sae_next_hit_trajectory,
    )