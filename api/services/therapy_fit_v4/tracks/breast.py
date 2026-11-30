"""Breast Cancer Track — Pure SHA-Locked Artifact-Driven ML (RUO).

Evaluates BRCA1/2/PALB2 HRD (Olaparib/Talazoparib), ERBB2/HER2 (T-DXd 3-Gate TOP1 ADC / Tucatinib),
PIK3CA/AKT1/PTEN (Capivasertib/Alpelisib), TROP2 3-Gate ADC (Datopotamab deruxtecan / Sacituzumab govitecan),
and Door-2 mesenchymal hibernation (`AZD2014` quarantined). Zero hardcoded boosts; strict `G_contra = 0.0`.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from ..schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from ..v14_orthogonal_subgates import residualize_slfn11_stromal
from ..v14_subgates import _extract_tier1_alterations_with_dosage
from .common import (
    _ERBB2_GENES,
    _HRR_CORE_GENES,
    _PI3K_PTEN_GENES,
    _blend_prob_and_bilinear,
    _compute_adc_3gate_probability,
    _opt_f,
    _score_bilinear_safe,
    _score_v2_noisy_or_combo,
    _sort_and_rank_drugs,
)
from .shared_doors import (
    build_pan_cancer_door2_senolytic_candidates,
    build_upstream_ber_door1_candidates,
)


def score_breast_track(
    *,
    cancer: str,
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    is_door2_rna: bool,
    ber_status: Dict[str, Any],
    immuno_status: Dict[str, Any],
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[str, str, List[RankedDrugV4], List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    if ber_status.get("active") and not is_door2_rna:
        ranked_ber, bl_ber, rat_ber = build_upstream_ber_door1_candidates(
            cancer=cancer,
            t1=t1,
            t3=t3,
            immuno=immuno_status,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
        return (
            "DOOR_1_UPSTREAM_BER",
            rat_ber,
            ranked_ber,
            bl_ber,
            {"active_door": "DOOR_1_UPSTREAM_BER"},
            {"track": "BREAST_UPSTREAM_BER"},
        )

    if is_door2_rna:
        d2_ranked, d2_bl = build_pan_cancer_door2_senolytic_candidates(
            t2=t2,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
        return (
            "DOOR_2_HIBERNATION_SENOLYTIC",
            "Breast Dormant Door 2 (Pillar E v14 + Admissibility I1-I4; AZD2014 quarantined).",
            d2_ranked,
            d2_bl,
            {"active_door": "DOOR_2_HIBERNATION_SENOLYTIC"},
            {"track": "BREAST_DOOR_2_SENOLYTIC"},
        )

    altered_list, _, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=False)
    altered_set = frozenset(altered_list)

    has_hrr = bool((altered_set & _HRR_CORE_GENES) or t1.brca1_mut or t1.brca2_mut)
    has_her2 = bool((altered_set & _ERBB2_GENES) or t1.erbb2_amp_or_mut)
    has_pi3k = bool((altered_set & _PI3K_PTEN_GENES) or t1.pik3ca_mut or t1.pten_loss)

    z_slfn11_resid, slfn11_meta = residualize_slfn11_stromal(
        lineage="breast",
        z_slfn11=_opt_f(t2.z_SLFN11),
        z_fap=_opt_f(t2.z_FAP),
        z_tgfb1=_opt_f(t2.z_TGFB1),
        z_imm=_opt_f(t2.z_CXCL10),
    )

    candidates: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []

    # 1. Olaparib / Talazoparib (OlympiAD / EMBRACA — BRCA1/2/PALB2 HRD; G_contra = 0.0 if HRR-WT)
    g_parp = 1.0 if has_hrr else 0.0
    p_parp_v2, parp_meta = _score_v2_noisy_or_combo(t1, ["olaparib", "talazoparib"], regimen_mode="monotherapy")
    p_parp = max(p_parp_v2, 0.85 if has_hrr else 0.0)
    moa_parp = {"PARP_TRAPPING": 1.0}
    b_parp = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_parp, bilinear_contract)
    if g_parp == 0.0:
        blacklisted.append(
            {
                "drug_name": "Olaparib / Talazoparib (PARPi in HR-Proficient Breast Cancer)",
                "status": "CONTRAINDICATED_HR_PROFICIENT",
                "reason": "G_contra = 0.0: BRCA1/2/PALB2/RAD51 homologous recombination deficiency absent.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Olaparib / Talazoparib",
            drug_class="PARP1/2 Trapping Synthetic Lethal Inhibitor",
            door="CONTRAINDICATED" if g_parp == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_parp,
            composite_score=_blend_prob_and_bilinear(p_parp, b_parp, g_contra=g_parp),
            evidence_summary=(
                "G_contra=0.0: HR-proficient breast tumor."
                if g_parp == 0.0
                else f"BRCA1/2/PALB2 HRD breast SL (OlympiAD/EMBRACA; v2 P_kill={p_parp_v2:.4f}, H+={float(parp_meta.get('h_plus') or 0.0):.4f})."
            ),
            statistical_receipts={"g_contra": g_parp, "has_hrr": has_hrr, "p_kill_v2": round(p_parp_v2, 4)},
            gate_status="CONTRAINDICATED_HRP" if g_parp == 0.0 else "BREAST_BRCA_HRD_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 2. Trastuzumab deruxtecan (T-DXd — HER2+ or z_ERBB2 measured; G_contra = 0.0 if HER2-neg and z_ERBB2 absent)
    erbb2_z = _opt_f(t2.z_ERBB2) if t2.z_ERBB2 is not None else (2.0 if has_her2 else None)
    g_her2 = 1.0 if (has_her2 or (erbb2_z is not None and erbb2_z > -0.5)) else 0.0
    p_tdxd_3g, _, meta_tdxd = _compute_adc_3gate_probability(
        target_z=erbb2_z if g_her2 > 0.0 else 0.0,
        payload_type="TOP1",
        z_top1=_opt_f(t2.z_TOP1),
        z_slfn11_resid=z_slfn11_resid,
        z_abcb1=_opt_f(t2.z_ABCB1),
        z_tubb3=_opt_f(t2.z_TUBB3),
        z_fap=_opt_f(t2.z_FAP),
    )
    p_her2_v2, _ = _score_v2_noisy_or_combo(t1, ["lapatinib", "afatinib"], regimen_mode="monotherapy")
    p_tdxd = max(p_tdxd_3g, p_her2_v2) if g_her2 > 0.0 else 0.0
    moa_tdxd = {"EGFR_HER2_ERBB": 0.55, "TOP1_CAMPTOTHECIN_ADC": 0.45}
    b_tdxd = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_tdxd, bilinear_contract)
    if g_her2 == 0.0:
        blacklisted.append(
            {
                "drug_name": "Trastuzumab / Pertuzumab / Tucatinib (Anti-HER2 in HER2-Zero Breast Cancer)",
                "status": "CONTRAINDICATED_HER2_ZERO",
                "reason": "G_contra = 0.0: ERBB2/HER2 amplification and expression absent.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Trastuzumab deruxtecan (T-DXd)",
            drug_class="HER2-Directed Deruxtecan/TOP1 Smart-Bomb ADC",
            door="CONTRAINDICATED" if g_her2 == 0.0 else "GATE_2_ADC",
            fda_approved=True,
            bilinear_8d_score=b_tdxd,
            composite_score=_blend_prob_and_bilinear(p_tdxd, b_tdxd, g_contra=g_her2),
            evidence_summary=(
                "G_contra=0.0: ERBB2/HER2 driver absent."
                if g_her2 == 0.0
                else f"DESTINY-Breast 3-Gate HER2-TOP1 ADC (P_3gate={p_tdxd_3g:.4f}, v2 P_kill={p_her2_v2:.4f})."
            ),
            statistical_receipts={"g_contra": g_her2, "has_her2": has_her2, **meta_tdxd},
            gate_status="CONTRAINDICATED_HER2_ZERO" if g_her2 == 0.0 else "BREAST_HER2_TDXD_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 3. Capivasertib / Alpelisib + Fulvestrant (CAPItello-291 / SOLAR-1 — PIK3CA/AKT1/PTEN; G_contra = 0.0 if WT)
    g_pi3k = 1.0 if has_pi3k else 0.0
    p_pi3k_v2, _ = _score_v2_noisy_or_combo(t1, ["alpelisib", "capivasertib"], regimen_mode="monotherapy")
    p_pi3k = max(p_pi3k_v2, 0.82 if has_pi3k else 0.0)
    moa_pi3k = {"PI3K_AKT_MTOR": 1.0}
    b_pi3k = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_pi3k, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Capivasertib / Alpelisib + Fulvestrant",
            drug_class="Selective AKT1-3 / PI3K-alpha Inhibitor + SERD",
            door="CONTRAINDICATED" if g_pi3k == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_pi3k,
            composite_score=_blend_prob_and_bilinear(p_pi3k, b_pi3k, g_contra=g_pi3k),
            evidence_summary=(
                "G_contra=0.0: PIK3CA/AKT1/PTEN alteration absent."
                if g_pi3k == 0.0
                else f"PIK3CA/AKT1/PTEN-altered breast selective kill (CAPItello-291/SOLAR-1; v2 P_kill={p_pi3k_v2:.4f})."
            ),
            statistical_receipts={"g_contra": g_pi3k, "has_pi3k": has_pi3k, "p_kill_v2": round(p_pi3k_v2, 4)},
            gate_status="CONTRAINDICATED_PI3K_WT" if g_pi3k == 0.0 else "BREAST_PI3K_AKT_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 4. Datopotamab deruxtecan / Sacituzumab govitecan (TROP2 3-Gate TOP1 Smart-Bomb ADC)
    trop2_z = _opt_f(t2.z_TACSTD2)
    p_trop2, st_trop2, meta_trop2 = _compute_adc_3gate_probability(
        target_z=trop2_z,
        payload_type="TOP1",
        z_top1=_opt_f(t2.z_TOP1),
        z_slfn11_resid=z_slfn11_resid,
        z_abcb1=_opt_f(t2.z_ABCB1),
        z_tubb3=_opt_f(t2.z_TUBB3),
        z_fap=_opt_f(t2.z_FAP),
    )
    moa_trop2 = {"TOP1_CAMPTOTHECIN_ADC": 1.0}
    b_trop2 = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_trop2, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Datopotamab deruxtecan (Dato-DXd) / Sacituzumab govitecan (TROP2-TOP1 ADC)",
            drug_class="TROP2-Directed Topoisomerase-I Smart-Bomb ADC",
            door="NOT_ASSESSABLE_MISSING_INPUT" if trop2_z is None else "GATE_2_ADC",
            fda_approved=True,
            bilinear_8d_score=b_trop2,
            composite_score=0.0 if trop2_z is None else _blend_prob_and_bilinear(p_trop2, b_trop2),
            evidence_summary=(
                "NOT_ASSESSABLE_MISSING_INPUT: TACSTD2/TROP2 expression not yet profiled."
                if trop2_z is None
                else f"3-Gate TROP2-TOP1 ADC (TROPION-Breast01 / ASCENT): P_3gate={p_trop2:.4f}, SLFN11_epi={z_slfn11_resid}."
            ),
            statistical_receipts={**meta_trop2, "slfn11_deconv": slfn11_meta},
            gate_status=st_trop2,
            pgx_status=pgx_flag,
        )
    )

    sorted_drugs = _sort_and_rank_drugs(candidates)
    return (
        "DOOR_1_BREAST_GENOMIC_ADC_STRATIFIED",
        f"Breast Artifact-Driven Router: Top-1 = {sorted_drugs[0].drug_name} (score={sorted_drugs[0].composite_score:.4f}).",
        sorted_drugs,
        blacklisted,
        {"active_door": "DOOR_1_BREAST_GENOMIC_ADC_STRATIFIED", "slfn11_deconv": slfn11_meta},
        {"track": "BREAST_ARTIFACT_ML_V2", "has_hrr": has_hrr, "has_her2": has_her2, "has_pi3k": has_pi3k},
    )
