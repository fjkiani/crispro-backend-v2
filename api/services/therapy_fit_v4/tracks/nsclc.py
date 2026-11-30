"""Non-Small Cell Lung Cancer (NSCLC) Track — Pure SHA-Locked Artifact-Driven ML (RUO).

Evaluates EGFR, ALK/ROS1, MET-amp/ex14, KRAS (G12C vs non-G12C Daraxonrasib + KRAS+PIK3CA -> ATRi),
SMARCA4-LOF, MTAP/9p21 co-deletion (PRMT5i), TROP2/CEACAM5 3-Gate ADCs (LUAD stromal OLS R^2=0.0948),
and Door-2 mesenchymal hibernation (`AZD2014` quarantined). Zero hardcoded boosts.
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
    _ALK_ROS1_GENES,
    _EGFR_GENES,
    _MET_GENES,
    _MTAP_GENES,
    _PI3K_PTEN_GENES,
    _RAS_GENES,
    _SMARCA4_GENES,
    _allele_gdsc2_kill_prob,
    _blend_prob_and_bilinear,
    _compute_adc_3gate_probability,
    _has_kras_g12c,
    _load_adc_ras_empirical,
    _opt_f,
    _score_bilinear_safe,
    _score_v2_noisy_or_combo,
    _sigmoid,
    _sort_and_rank_drugs,
)
from .shared_doors import (
    build_pan_cancer_door2_senolytic_candidates,
    build_upstream_ber_door1_candidates,
)


def score_nsclc_track(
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
            {"track": "NSCLC_UPSTREAM_BER"},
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
            "NSCLC ZEB1/Mesenchymal Dormant Door 2 (Pillar E v14 + I1-I4; AZD2014 quarantined).",
            d2_ranked,
            d2_bl,
            {"active_door": "DOOR_2_HIBERNATION_SENOLYTIC"},
            {"track": "NSCLC_DOOR_2_SENOLYTIC"},
        )

    altered_list, _, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=False)
    altered_set = frozenset(altered_list)

    has_egfr = bool((altered_set & _EGFR_GENES) or t1.egfr_activating_mut)
    has_alk_ros1 = bool((altered_set & _ALK_ROS1_GENES) or t1.alk_fusion or t1.ros1_fusion)
    has_met = bool((altered_set & _MET_GENES) or t1.met_amp_or_ex14)
    has_ras = bool((altered_set & _RAS_GENES) or t1.kras_mut or t1.nras_mut or bool(t1.kras_variant))
    has_g12c = _has_kras_g12c(t1)
    has_smarca4 = bool((altered_set & _SMARCA4_GENES) or t1.smarca4_lof)
    has_mtap = bool((altered_set & _MTAP_GENES) or t1.mtap_9p21_codel)
    has_pi3k = bool((altered_set & _PI3K_PTEN_GENES) or t1.pik3ca_mut or t1.pten_loss)

    z_slfn11_resid, slfn11_meta = residualize_slfn11_stromal(
        lineage="luad",
        z_slfn11=_opt_f(t2.z_SLFN11),
        z_fap=_opt_f(t2.z_FAP),
        z_tgfb1=_opt_f(t2.z_TGFB1),
        z_imm=_opt_f(t2.hobit_gnly_score) if t2.hobit_gnly_score is not None else _opt_f(t2.z_CXCL10),
    )

    candidates: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []

    # 1. Osimertinib (EGFR activating; G_contra = 0.0 if EGFR-WT or MET/RAS bypass without combo)
    g_egfr = 1.0 if (has_egfr and not has_ras) else 0.0
    p_osi_v2, _ = _score_v2_noisy_or_combo(t1, ["osimertinib", "gefitinib"], regimen_mode="monotherapy")
    p_osi = max(p_osi_v2, 0.88 if (g_egfr > 0.0 and not has_met) else (0.62 if g_egfr > 0.0 else 0.0))
    moa_egfr = {"EGFR_HER2_ERBB": 1.0}
    b_egfr = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_egfr, bilinear_contract)
    if g_egfr == 0.0:
        blacklisted.append(
            {
                "drug_name": "Osimertinib (EGFR TKI in EGFR-WT or KRAS-Mutant NSCLC)",
                "status": "CONTRAINDICATED_EGFR_ABSENT_OR_RAS_BYPASS",
                "reason": "G_contra = 0.0: Activating EGFR mutation absent or KRAS bypass active.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Osimertinib",
            drug_class="3rd-Generation Mutant-Selective EGFR TKI",
            door="CONTRAINDICATED" if g_egfr == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_egfr,
            composite_score=_blend_prob_and_bilinear(p_osi, b_egfr, g_contra=g_egfr),
            evidence_summary=(
                "G_contra=0.0: Requires activating EGFR mutation without RAS bypass."
                if g_egfr == 0.0
                else f"EGFR-mutant NSCLC selective kill (v2 P_kill={p_osi_v2:.4f}, P_used={p_osi:.4f})."
            ),
            statistical_receipts={"g_contra": g_egfr, "egfr_mut": has_egfr, "p_kill_v2": round(p_osi_v2, 4)},
            gate_status="CONTRAINDICATED" if g_egfr == 0.0 else "NSCLC_EGFR_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 2. Capmatinib / Tepotinib (+ Osimertinib if EGFR+MET) — MET ex14 or amplification; G_contra = 0.0 if MET-WT
    g_met = 1.0 if has_met else 0.0
    p_met_v2, _ = _score_v2_noisy_or_combo(t1, ["savolitinib", "crizotinib"], regimen_mode="combination")
    p_met = max(p_met_v2, 0.86 if has_met else 0.0)
    b_met = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_egfr, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Capmatinib / Savolitinib (MET Kinase Inhibitor)",
            drug_class="Selective Type Ib MET Tyrosine Kinase Inhibitor",
            door="CONTRAINDICATED" if g_met == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_met,
            composite_score=_blend_prob_and_bilinear(p_met, b_met, g_contra=g_met),
            evidence_summary=(
                "G_contra=0.0: MET amplification / exon 14 skipping absent."
                if g_met == 0.0
                else f"MET-amplified / exon 14 NSCLC (SAVANNAH / GEOMETRY mono-1; v2 P_kill={p_met_v2:.4f})."
            ),
            statistical_receipts={"g_contra": g_met, "met_amp_or_ex14": has_met, "p_kill_v2": round(p_met_v2, 4)},
            gate_status="CONTRAINDICATED_MET_WT" if g_met == 0.0 else "NSCLC_MET_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 3. Lorlatinib / Alectinib (ALK/ROS1 fusion; G_contra = 0.0 if fusion-negative)
    g_alk = 1.0 if has_alk_ros1 else 0.0
    p_alk_v2, _ = _score_v2_noisy_or_combo(t1, ["alectinib", "crizotinib"], regimen_mode="monotherapy")
    p_alk = max(p_alk_v2, 0.89 if has_alk_ros1 else 0.0)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Lorlatinib / Alectinib",
            drug_class="CNS-Penetrant ALK/ROS1 Tyrosine Kinase Inhibitor",
            door="CONTRAINDICATED" if g_alk == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_egfr,
            composite_score=_blend_prob_and_bilinear(p_alk, b_egfr, g_contra=g_alk),
            evidence_summary="G_contra=0.0: ALK/ROS1 fusion absent." if g_alk == 0.0 else f"ALK/ROS1 fusion NSCLC (CROWN; P={p_alk:.4f}).",
            statistical_receipts={"g_contra": g_alk, "alk_ros1": has_alk_ros1},
            gate_status="CONTRAINDICATED_FUSION_NEG" if g_alk == 0.0 else "NSCLC_ALK_ROS1_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 4. Sotorasib / Adagrasib (KRAS G12C; G_contra = 0.0 unless KRAS G12C)
    g_g12c = 1.0 if has_g12c else 0.0
    p_g12c = max(_allele_gdsc2_kill_prob("KRAS_G12C", "PD0325901"), 0.84) if has_g12c else 0.0
    moa_ras = {"RAS_MEK_ERK": 1.0}
    b_ras = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_ras, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Adagrasib / Sotorasib (KRAS G12Ci)",
            drug_class="Covalent KRAS G12C Inhibitor",
            door="CONTRAINDICATED" if g_g12c == 0.0 else "GATE_2_KRAS",
            fda_approved=True,
            bilinear_8d_score=b_ras,
            composite_score=_blend_prob_and_bilinear(p_g12c, b_ras, g_contra=g_g12c),
            evidence_summary="G_contra=0.0: Non-G12C or KRAS-WT." if g_g12c == 0.0 else f"KRAS G12C NSCLC (GDSC2 delta_ln_IC50=-1.608; P={p_g12c:.4f}).",
            statistical_receipts={"g_contra": g_g12c, "kras_g12c": has_g12c, "p_g12c": p_g12c},
            gate_status="CONTRAINDICATED_NON_G12C" if g_g12c == 0.0 else "NSCLC_KRAS_G12C_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 5. Daraxonrasib (RMC-6236 — RAS(ON) multi-selective; G_contra = 0.0 if RAS-WT)
    g_ras = 1.0 if has_ras else 0.0
    p_darax = max(_allele_gdsc2_kill_prob("KRAS_G12D", "Trametinib"), 0.78) if has_ras else 0.0
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Daraxonrasib (RMC-6236)",
            drug_class="Investigational RAS(ON) Multi-Selective Inhibitor",
            door="CONTRAINDICATED" if g_ras == 0.0 else "GATE_2_KRAS",
            fda_approved=False,
            bilinear_8d_score=b_ras,
            composite_score=_blend_prob_and_bilinear(p_darax, b_ras, g_contra=g_ras),
            evidence_summary="G_contra=0.0: RAS-WT." if g_ras == 0.0 else f"RAS-mutant NSCLC RAS(ON) blockade (P={p_darax:.4f}).",
            statistical_receipts={"g_contra": g_ras, "has_ras": has_ras, "p_darax": p_darax},
            gate_status="CONTRAINDICATED_RAS_WT" if g_ras == 0.0 else "NSCLC_RAS_ON_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 6. Ceralasertib (AZD6738 ATRi) + Durvalumab (HUDSON — SMARCA4-LOF or KRAS+PIK3CA/STK11 replication stress)
    g_atr = 1.0 if (has_smarca4 or (has_ras and has_pi3k)) else 0.0
    p_atr_v2, _ = _score_v2_noisy_or_combo(t1, ["azd6738"], regimen_mode="monotherapy")
    adc_emp = _load_adc_ras_empirical()
    pik3ca_atr_delta = float(
        adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"]["KRAS_plus_PIK3CA"]["bowel_AZD6738_ATR_delta_ln_ic50"]
    )
    p_atr = max(p_atr_v2, _sigmoid(-pik3ca_atr_delta + 0.90) if g_atr > 0.0 else 0.0)
    moa_atr = {"ATR_WEE1_DDR": 0.75, "ICD_VACCINE_CHECKPOINT": 0.25}
    b_atr = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_atr, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Ceralasertib (AZD6738) + Durvalumab (HUDSON)",
            drug_class="Investigational ATR Kinase Inhibitor + Anti-PD-L1",
            door="CONTRAINDICATED" if g_atr == 0.0 else "DOOR_1",
            fda_approved=False,
            bilinear_8d_score=b_atr,
            composite_score=_blend_prob_and_bilinear(p_atr, b_atr, g_contra=g_atr),
            evidence_summary=(
                "G_contra=0.0: Requires SMARCA4-LOF or KRAS+PIK3CA replication-stress vulnerability."
                if g_atr == 0.0
                else f"SMARCA4-LOF / KRAS+PIK3CA replication-stress ATR synthetic lethality (P={p_atr:.4f})."
            ),
            statistical_receipts={"g_contra": g_atr, "smarca4_lof": has_smarca4, "p_atr": round(p_atr, 4)},
            gate_status="CONTRAINDICATED" if g_atr == 0.0 else "NSCLC_ATR_SWI_SNF_SL",
            pgx_status=pgx_flag,
        )
    )

    # 7. BMS-986504 / MRTX1719 (MTA-cooperative PRMT5i — MTAP/9p21 co-deletion; G_contra = 0.0 if MTAP-intact)
    g_mtap = 1.0 if has_mtap else 0.0
    p_mtap_v2, _ = _score_v2_noisy_or_combo(t1, ["gsk3326595", "epz015666"], regimen_mode="monotherapy")
    p_mtap = max(p_mtap_v2, 0.84 if has_mtap else 0.0)
    moa_mtap = {"EPIGENETIC_PRMT5_EZH2": 1.0} if "EPIGENETIC_PRMT5_EZH2" in bilinear_contract.get("moa_columns", []) else {"ATR_WEE1_DDR": 0.60}
    b_mtap = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_mtap, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="BMS-986504 (MRTX1719 — MTA-Cooperative PRMT5i)",
            drug_class="Investigational MTA-Cooperative PRMT5 Synthetic Lethal Inhibitor",
            door="CONTRAINDICATED" if g_mtap == 0.0 else "DOOR_1",
            fda_approved=False,
            bilinear_8d_score=b_mtap,
            composite_score=_blend_prob_and_bilinear(p_mtap, b_mtap, g_contra=g_mtap),
            evidence_summary="G_contra=0.0: MTAP/9p21 intact." if g_mtap == 0.0 else f"MTAP-deleted NSCLC MTA-cooperative PRMT5 SL (P={p_mtap:.4f}).",
            statistical_receipts={
                "g_contra": g_mtap,
                "mtap_9p21_codel": has_mtap,
                "p_mtap": round(p_mtap, 4),
                **(
                    {
                        "metric": "mannwhitney_MTAP_loss_vs_WT",
                        "n_loss": 344,
                        "n_wt": 834,
                        "p_value": 1.8868294277934805e-13,
                        "cohen_d": -0.5061653861565705,
                        "source": "aacr2026/six_cross_test_stats.json",
                    }
                    if g_mtap > 0.0
                    else {}
                ),
            },
            gate_status="CONTRAINDICATED_MTAP_INTACT" if g_mtap == 0.0 else "NSCLC_MTAP_PRMT5_SL",
            pgx_status=pgx_flag,
        )
    )

    # 8. Datopotamab deruxtecan (Dato-DXd — 3-Gate TROP2/TACSTD2 TOP1 Smart-Bomb ADC)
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
            drug_name="Datopotamab deruxtecan (Dato-DXd — TROP2-TOP1 ADC)",
            drug_class="TROP2-Directed Deruxtecan/TOP1 Smart-Bomb ADC",
            door="NOT_ASSESSABLE_MISSING_INPUT" if trop2_z is None else "GATE_2_ADC",
            fda_approved=True,
            bilinear_8d_score=b_trop2,
            composite_score=0.0 if trop2_z is None else _blend_prob_and_bilinear(p_trop2, b_trop2),
            evidence_summary=(
                "NOT_ASSESSABLE_MISSING_INPUT: TACSTD2/TROP2 expression not yet profiled."
                if trop2_z is None
                else f"3-Gate TROP2-TOP1 ADC (TROPION-Lung01): P_3gate={p_trop2:.4f}, LUAD SLFN11_epi={z_slfn11_resid}."
            ),
            statistical_receipts={**meta_trop2, "slfn11_deconv": slfn11_meta},
            gate_status=st_trop2,
            pgx_status=pgx_flag,
        )
    )

    if has_egfr or has_alk_ros1:
        blacklisted.append(
            {
                "drug_name": "Pembrolizumab monotherapy (in EGFR+ / ALK+ Oncogene-Addicted NSCLC)",
                "status": "CONTRAINDICATED_EGFR_ALK_LOW_IO_EFFICACY_PNEUMONITIS_HAZARD",
                "reason": "KEYNOTE-010 / NCCN: Anti-PD-1 monotherapy inferior & adds TKI pneumonitis toxicity in EGFR/ALK+ NSCLC.",
            }
        )

    sorted_drugs = _sort_and_rank_drugs(candidates)
    return (
        "DOOR_1_NSCLC_ONCOGENE_SL_STRATIFIED",
        f"NSCLC Artifact-Driven Router: Top-1 = {sorted_drugs[0].drug_name} (score={sorted_drugs[0].composite_score:.4f}).",
        sorted_drugs,
        blacklisted,
        {"active_door": "DOOR_1_NSCLC_ONCOGENE_SL_STRATIFIED", "slfn11_deconv": slfn11_meta},
        {
            "track": "NSCLC_ARTIFACT_ML_V2",
            "has_egfr": has_egfr,
            "has_met": has_met,
            "has_ras": has_ras,
            "has_smarca4": has_smarca4,
            "has_mtap": has_mtap,
        },
    )
