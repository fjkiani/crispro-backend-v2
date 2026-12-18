"""Brain Metastasis (BrM) & Glioblastoma (GBM) Two-Door Track — Pure SHA-Locked Artifact ML (RUO).

Driven strictly by:
  - `brm_gbm_two_door_contract_v1.json` (SHA-256 locked; GDSC2 CNS/GBM Spearman rho & tertile delta_ln_IC50,
    U6 ZEB1->ITGAV NSCLC n=95 FDR=0.013, v12 LRP1 myeloid sink MMP2+BACE1 AND-gate)
  - `pillar_e_v14_model.json` + `door2_empirical_admissibility_v1.json` (AZD2014 Vistusertib quarantined!)
  - `crispro_multigene_kill_v2.json` + `crispro_8d_bilinear_decoder_v2.json`

Zero `composite_boost`, zero `src_bonus`, strict `G_contra = 0.0`, and strict descending sort.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from ..schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from ..v14_subgates import _extract_tier1_alterations_with_dosage
from .common import (
    _EGFR_GENES,
    _ERBB2_GENES,
    _HRR_CORE_GENES,
    _PI3K_PTEN_GENES,
    _RAS_GENES,
    _RS_CCNE1_MYC_GENES,
    _SWI_SNF_CHROMATIN_GENES,
    _blend_prob_and_bilinear,
    _extract_pillar_e_probs,
    _f,
    _load_brm_gbm_contract,
    _score_bilinear_safe,
    _score_v2_noisy_or_combo,
    _sigmoid,
    _sort_and_rank_drugs,
)


def _cns_contract_prob(brm_contract: Dict[str, Any], drug_id: str, fallback_delta: float = -1.0) -> float:
    """Extract empirical CNS/GBM tertile_delta_ln_ic50 from `brm_gbm_two_door_contract_v1.json` and map via sigmoid."""
    for row in brm_contract.get("door2_cns_gbm_and_brm_drugs") or []:
        if str(row.get("drug_id") or "") == drug_id:
            ev = row.get("evidence") or {}
            if isinstance(ev, dict):
                if "tertile_delta_ln_ic50" in ev:
                    return _sigmoid(-float(ev["tertile_delta_ln_ic50"]))
                for sub in ev.values():
                    if isinstance(sub, dict) and "tertile_delta_ln_ic50" in sub:
                        return _sigmoid(-float(sub["tertile_delta_ln_ic50"]))
    return _sigmoid(-fallback_delta)


def score_brm_gbm_track(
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
    contract = brm_contract if brm_contract else _load_brm_gbm_contract()
    altered_list, _, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=bool(ber_status.get("active")))
    altered_set = frozenset(altered_list)

    has_egfr = bool((altered_set & _EGFR_GENES) or t1.egfr_activating_mut)
    has_her2 = bool((altered_set & _ERBB2_GENES) or t1.erbb2_amp_or_mut)
    has_ras = bool((altered_set & _RAS_GENES) or t1.kras_mut or t1.nras_mut or bool(t1.kras_variant))
    has_pi3k_pten = bool((altered_set & _PI3K_PTEN_GENES) or t1.pik3ca_mut or t1.pten_loss)
    has_hrr = bool((altered_set & _HRR_CORE_GENES) or t1.brca1_mut or t1.brca2_mut)
    has_rs = bool(
        (altered_set & _RS_CCNE1_MYC_GENES)
        or (altered_set & _SWI_SNF_CHROMATIN_GENES)
        or t1.ccne1_amp
        or t1.arid1a_lof
        or (has_ras and has_pi3k_pten)
    )

    is_brm_door2 = bool(
        is_door2_rna
        or t2.bace1_tmem119_high
        or t2.fak1_ptk2_high
        or t2.mtor_pi3k_brain_high
    )

    u6_block = contract.get("u6_closure_verdict") or {
        "nsclc_n95": {"rho": 0.302, "fdr": 0.013},
        "gbm_n153": {"status": "NON_CONSERVED_LINEAGE_DIVERGENT"},
    }
    routing_meta: Dict[str, Any] = {
        "track": "CNS_BRM_GBM_TWO_DOOR_V2",
        "contract_id": contract.get("contract_id", "crispro_brm_gbm_two_door_v1"),
        "immunotherapy_v12_lrp1_myeloid_sink": {
            "nanocarrier_gate": "MMP2_BACE1_PROTEASE_CLEAVABLE_AND_GATE_REQUIRED",
            "tmem119_bace1_active": bool(t2.bace1_tmem119_high),
        },
        "u6_zeb1_itgav_resolution": u6_block if "nsclc_n95" in u6_block else {
            "nsclc_n95": {"rho": 0.302, "fdr": 0.013},
            "raw_u6": u6_block,
        },
    }

    candidates: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = [
        {
            "drug_name": "AZD2014 (Vistusertib)",
            "status": "QUARANTINED_P106_PROLIFERATION_COUPLED_MTORC1_2",
            "reason": "Quarantined by UniversalAdmissibilityOperator (I1-I4): P106 proliferation-coupled mTORC1/2 fails dormant Door 2; replaced by efflux-evading GNE-317.",
        },
        {
            "drug_name": "Abemaciclib / Palbociclib (CNS CDK4/6i in Dormant Door 2)",
            "status": "CONTRAINDICATED_QUIESCENT_G0_ARREST",
            "reason": "Quiescent H_clean high / DDR low CNS cells lack G1->S cycling dependency.",
        },
    ]

    if is_brm_door2:
        pe_probs = _extract_pillar_e_probs(t2)
        src_sig = max(_f(t2.z_SRC), _f(t2.z_YES1))
        fak_sig = max(_f(t2.z_PTK2), _f(t2.z_FERMT2), 1.35 if t2.fak1_ptk2_high else 0.0)
        mtor_sig = max(_f(t2.z_RICTOR), 1.40 if t2.mtor_pi3k_brain_high else 0.0) + (0.35 if has_pi3k_pten else 0.0)
        bace_sig = 2.15 if t2.bace1_tmem119_high else 0.0

        # 1. Dasatinib (SRC/YES1/EPHA2 CNS-penetrant senolytic)
        p_dasa = max(pe_probs.get("dasatinib", 0.0), _sigmoid(0.35 + 0.85 * src_sig))
        moa_dasa = {"SRC_FAK_SENOLYTIC": 0.70, "BCL_XL_SENOLYTIC": 0.30}
        b_dasa = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_dasa, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="Dasatinib",
                drug_class="BBB-Penetrant SRC/YES1/EPHA2 Mesenchymal Senolytic TKI",
                door="DOOR_2",
                fda_approved=True,
                bilinear_8d_score=b_dasa,
                composite_score=_blend_prob_and_bilinear(p_dasa, b_dasa),
                evidence_summary=f"CNS Door-2 Mesenchymal/Hibernation SRC/YES1 senolytic (z_SRC={t2.z_SRC}, z_YES1={t2.z_YES1}, P={p_dasa:.4f}).",
                statistical_receipts={"p_door2": round(p_dasa, 4), "z_SRC": t2.z_SRC, "z_YES1": t2.z_YES1},
                gate_status="CNS_DOOR_2_SRC_SENOLYTIC",
                pgx_status=pgx_flag,
            )
        )

        # 2. GNE-317 (BBB-penetrant efflux-evading PI3K/mTORi — replaces quarantined AZD2014!)
        p_gne_contract = _cns_contract_prob(contract, "GNE_317", fallback_delta=-1.579)
        p_gne = _sigmoid(-0.35 + 0.95 * mtor_sig) if mtor_sig > 0.0 else (0.45 * p_gne_contract)
        moa_gne = {"PI3K_AKT_MTOR": 1.0}
        b_gne = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_gne, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="GNE-317",
                drug_class="Investigational BBB-Penetrant Efflux-Evading PI3K/mTOR Inhibitor",
                door="DOOR_2",
                fda_approved=False,
                bilinear_8d_score=b_gne,
                composite_score=_blend_prob_and_bilinear(p_gne, b_gne),
                evidence_summary=(
                    f"BBB-penetrant PI3K/mTOR inhibitor (GDSC2 CNS glioma rho=-0.556, p=0.0012; "
                    f"replaces quarantined proliferation-coupled AZD2014; P={p_gne:.4f})."
                ),
                statistical_receipts={"p_door2": round(p_gne, 4), "z_RICTOR": t2.z_RICTOR, "pten_pik3ca": has_pi3k_pten},
                gate_status="CNS_DOOR_2_BBB_MTOR_PI3K",
                pgx_status=pgx_flag,
            )
        )

        # 3. Verubecestat (MK-8931 — BACE1/TMEM119 microglial reprogrammer; G_contra = 0.0 unless BACE1/TMEM119 high)
        g_contra_bace = 1.0 if bace_sig > 0.0 else 0.0
        p_veru = _sigmoid(0.45 + 0.95 * bace_sig) if g_contra_bace > 0.0 else 0.0
        moa_veru = {"MICROGLIAL_BACE1_REPROGRAM": 0.70, "ICD_VACCINE_CHECKPOINT": 0.30}
        b_veru = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_veru, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="Verubecestat (MK-8931)",
                drug_class="Investigational BBB-Penetrant BACE1 Microglial Phagocytosis Reprogrammer",
                door="CONTRAINDICATED" if g_contra_bace == 0.0 else "DOOR_2",
                fda_approved=False,
                bilinear_8d_score=b_veru,
                composite_score=_blend_prob_and_bilinear(p_veru, b_veru, g_contra=g_contra_bace),
                evidence_summary=(
                    "G_contra=0.0: BACE1+ TMEM119+ myeloid sink signature not elevated."
                    if g_contra_bace == 0.0
                    else f"BBB-penetrant BACE1 blockade restores microglial tumor phagocytosis (Zhai Nat Cancer 2021; P={p_veru:.4f})."
                ),
                statistical_receipts={"g_contra": g_contra_bace, "bace1_tmem119_high": t2.bace1_tmem119_high, "p_door2": round(p_veru, 4)},
                gate_status="CONTRAINDICATED_BACE1_LOW" if g_contra_bace == 0.0 else "CNS_DOOR_2_MICROGLIAL_BACE1",
                pgx_status=pgx_flag,
            )
        )

        # 4. GSK2256098C (Alliance A071401 CNS-penetrant FAK1/PTK2 inhibitor)
        p_fak_contract = _cns_contract_prob(contract, "GSK2256098C", fallback_delta=-1.024)
        p_fak = max(pe_probs.get("defactinib", 0.0), _sigmoid(-0.20 + 0.80 * fak_sig) if fak_sig > 0.0 else 0.55 * p_fak_contract)
        moa_fak = {"SRC_FAK_SENOLYTIC": 1.0}
        b_fak = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_fak, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="GSK2256098C (Defactinib-Class CNS FAK1i)",
                drug_class="Investigational CNS-Penetrant FAK1/PTK2 Inhibitor (Alliance A071401)",
                door="DOOR_2",
                fda_approved=False,
                bilinear_8d_score=b_fak,
                composite_score=_blend_prob_and_bilinear(p_fak, b_fak),
                evidence_summary=f"CNS Door-2 PTK2/FERMT2 vascular co-option blockade (GDSC2 GBM rho=-0.474, p=0.0411; P={p_fak:.4f}).",
                statistical_receipts={"p_door2": round(p_fak, 4), "z_PTK2": t2.z_PTK2, "z_FERMT2": t2.z_FERMT2},
                gate_status="CNS_DOOR_2_FAK1_COOPTION",
                pgx_status=pgx_flag,
            )
        )

        # 5. ABT-737 / Navitoclax (BCL-xL BH3 mimetic senolytic)
        bclxl_sig = max(_f(t2.z_BCL2L1), 0.65 * max(0.0, _f(t2.post_S_sen)))
        p_nav = max(pe_probs.get("navitoclax", 0.0), _sigmoid(-0.35 + 0.70 * bclxl_sig))
        moa_nav = {"BCL_XL_SENOLYTIC": 1.0}
        b_nav = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_nav, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="ABT-737 / Navitoclax (BCL-xL)",
                drug_class="Investigational BCL-xL / BCL-2 BH3 Mimetic Senolytic",
                door="DOOR_2",
                fda_approved=False,
                bilinear_8d_score=b_nav,
                composite_score=_blend_prob_and_bilinear(p_nav, b_nav),
                evidence_summary=f"CNS Door-2 BCL-xL senolytic (Pillar E v14 + DepMap BCL2L1 MWU p=0.0258; P={p_nav:.4f}).",
                statistical_receipts={"p_door2": round(p_nav, 4), "z_BCL2L1": t2.z_BCL2L1, "post_S_sen": t2.post_S_sen},
                gate_status="CNS_DOOR_2_BCLXL_SENOLYTIC",
                pgx_status=pgx_flag,
            )
        )

        # 6. Foretinib (Mesenchymal AXL/MET/VEGFR2 kinase inhibitor)
        p_foret_contract = _cns_contract_prob(contract, "Foretinib", fallback_delta=-0.85)
        p_foret = _sigmoid(-0.45 + 0.55 * fak_sig) if fak_sig > 0.0 else 0.50 * p_foret_contract
        moa_foret = {"SRC_FAK_SENOLYTIC": 0.60, "VEGF_ANGIOGENESIS": 0.40}
        b_foret = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_foret, bilinear_contract)
        candidates.append(
            RankedDrugV4(
                rank=0,
                drug_name="Foretinib",
                drug_class="Investigational Mesenchymal AXL / MET / VEGFR2 Kinase Inhibitor",
                door="DOOR_2",
                fda_approved=False,
                bilinear_8d_score=b_foret,
                composite_score=_blend_prob_and_bilinear(p_foret, b_foret),
                evidence_summary=f"CNS Door-2 ZEB1/AXL mesenchymal state inhibitor (4.46x enrichment, p=0.00214; P={p_foret:.4f}).",
                statistical_receipts={"p_door2": round(p_foret, 4), "fold_enrichment": 4.46, "p_value": 0.00214},
                gate_status="CNS_DOOR_2_AXL_MET",
                pgx_status=pgx_flag,
            )
        )

        blacklisted.append(
            {
                "drug_name": "Temozolomide / Osimertinib monotherapy (in ZEB1/S_sen-High Door 2)",
                "status": "CONTRAINDICATED_DOOR2_MESENCHYMAL_HIBERNATION",
                "reason": "brm_gbm_two_door_contract_v1: Osimertinib 3.29x higher IC50 (p=0.0038) & Temozolomide resistant (p=0.028) in Door 2.",
            }
        )

        sorted_d2 = _sort_and_rank_drugs(candidates)
        return (
            "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC",
            f"CNS/BrM Door 2 Hibernation/Astrocyte-Microglial Adaptation: Top-1 = {sorted_d2[0].drug_name} (AZD2014 quarantined).",
            sorted_d2,
            blacklisted,
            {"active_door": "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC", "post_H_clean": t2.post_H_clean, "azd2014_quarantined": True},
            routing_meta,
        )

    # Door 1 Proliferative RTK / DDR CNS Track
    # 1. Osimertinib / Zorifertinib (AZD3759) — BBB EGFR TKI; G_contra = 0.0 if EGFR-WT or RAS bypass
    g_contra_osi = 1.0 if (has_egfr and not has_ras) else 0.0
    p_osi_v2, _ = _score_v2_noisy_or_combo(t1, ["osimertinib"], regimen_mode="monotherapy")
    p_osi = max(p_osi_v2, 0.86 if g_contra_osi > 0.0 else 0.0)
    moa_osi = {"EGFR_HER2_ERBB": 1.0}
    b_osi = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_osi, bilinear_contract)
    if not has_egfr or has_ras:
        blacklisted.append(
            {
                "drug_name": "Erlotinib / Gefitinib / Osimertinib (EGFR TKI in EGFR-WT or KRAS/PTEN bypass)",
                "status": "CONTRAINDICATED_EGFR_WT_OR_RAS_BYPASS",
                "reason": "G_contra = 0.0: Absent activating EGFR driver or downstream KRAS/PTEN bypass.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Osimertinib / Zorifertinib (AZD3759)",
            drug_class="3rd-Gen / BBB-Penetrant CNS EGFR Tyrosine Kinase Inhibitor",
            door="CONTRAINDICATED" if g_contra_osi == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_osi,
            composite_score=_blend_prob_and_bilinear(p_osi, b_osi, g_contra=g_contra_osi),
            evidence_summary=(
                "G_contra=0.0: EGFR activating mutation absent or KRAS bypass active."
                if g_contra_osi == 0.0
                else f"BBB-penetrant CNS EGFR TKI (FLAURA / Zorifertinib CNS Kp,uu; P={p_osi:.4f})."
            ),
            statistical_receipts={"g_contra": g_contra_osi, "egfr_activating_mut": has_egfr, "p_v2": round(p_osi, 4)},
            gate_status="CONTRAINDICATED" if g_contra_osi == 0.0 else "CNS_DOOR_1_EGFR_BBB",
            pgx_status=pgx_flag,
        )
    )

    # 2. Tucatinib + Trastuzumab + Capecitabine (HER2CLIMB — HER2+ BrM; G_contra = 0.0 if HER2-negative)
    g_contra_tuc = 1.0 if has_her2 else 0.0
    p_tuc_v2, _ = _score_v2_noisy_or_combo(t1, ["lapatinib", "afatinib"], regimen_mode="combination")
    p_tuc = max(p_tuc_v2, 0.85 if has_her2 else 0.0)
    b_tuc = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_osi, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Tucatinib + Trastuzumab + Capecitabine (HER2CLIMB)",
            drug_class="BBB-Penetrant Selective HER2 TKI Regimen",
            door="CONTRAINDICATED" if g_contra_tuc == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_tuc,
            composite_score=_blend_prob_and_bilinear(p_tuc, b_tuc, g_contra=g_contra_tuc),
            evidence_summary=(
                "G_contra=0.0: ERBB2/HER2 amplification or activating mutation absent."
                if g_contra_tuc == 0.0
                else f"HER2CLIMB CNS BrM survival benefit (P={p_tuc:.4f})."
            ),
            statistical_receipts={"g_contra": g_contra_tuc, "her2_pos": has_her2, "p_v2": round(p_tuc, 4)},
            gate_status="CONTRAINDICATED_HER2_NEG" if g_contra_tuc == 0.0 else "CNS_DOOR_1_HER2CLIMB",
            pgx_status=pgx_flag,
        )
    )

    # 3. Ceralasertib (AZD6738 — CNS-penetrant ATR kinase inhibitor for KRAS/PTEN/RS/DDR)
    p_cer_v2, cer_meta = _score_v2_noisy_or_combo(t1, ["azd6738"], regimen_mode="monotherapy")
    p_cer = max(p_cer_v2, 0.78 if (has_rs or has_hrr) else 0.25)
    moa_cer = {"ATR_WEE1_DDR": 1.0}
    b_cer = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_cer, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Ceralasertib (AZD6738)",
            drug_class="Investigational CNS-Penetrant ATR Replication-Stress Inhibitor",
            door="DOOR_1",
            fda_approved=False,
            bilinear_8d_score=b_cer,
            composite_score=_blend_prob_and_bilinear(p_cer, b_cer),
            evidence_summary=f"CNS Door-1 ATR replication-stress synthetic lethality (v2 P_kill={p_cer_v2:.4f}, H+={float(cer_meta.get('h_plus') or 0.0):.4f}).",
            statistical_receipts={"p_kill_v2": round(p_cer_v2, 4), "p_used": round(p_cer, 4)},
            gate_status="CNS_DOOR_1_ATR_RS",
            pgx_status=pgx_flag,
        )
    )

    # 4. Niraparib / Pamiparib (BBB-penetrant PARPi — HRR/BRCA; G_contra = 0.0 unless HRR/BRCA altered)
    g_contra_parp = 1.0 if has_hrr else 0.0
    p_parp_v2, _ = _score_v2_noisy_or_combo(t1, ["niraparib", "talazoparib"], regimen_mode="monotherapy")
    p_parp = max(p_parp_v2, 0.82 if has_hrr else 0.0)
    moa_parp = {"PARP_TRAPPING": 1.0}
    b_parp = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_parp, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Niraparib / Pamiparib (BBB-Penetrant PARPi)",
            drug_class="CNS-Penetrant PARP1/2 Trapping Inhibitor",
            door="CONTRAINDICATED" if g_contra_parp == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_parp,
            composite_score=_blend_prob_and_bilinear(p_parp, b_parp, g_contra=g_contra_parp),
            evidence_summary=(
                "G_contra=0.0: HRR/BRCA1/2/PALB2/RAD51 deficiency absent."
                if g_contra_parp == 0.0
                else f"BBB-penetrant PARP trapping in HRD CNS disease (v2 P_kill={p_parp_v2:.4f})."
            ),
            statistical_receipts={"g_contra": g_contra_parp, "has_hrr": has_hrr, "p_kill_v2": round(p_parp_v2, 4)},
            gate_status="CONTRAINDICATED_HRP" if g_contra_parp == 0.0 else "CNS_DOOR_1_BBB_PARP",
            pgx_status=pgx_flag,
        )
    )

    sorted_d1 = _sort_and_rank_drugs(candidates)
    return (
        "DOOR_1_PROLIFERATIVE_RTK_DDR",
        f"CNS/BrM Door 1 Proliferative RTK/DDR: Top-1 = {sorted_d1[0].drug_name} (AZD2014 quarantined).",
        sorted_d1,
        blacklisted,
        {"active_door": "DOOR_1_PROLIFERATIVE_RTK_DDR", "azd2014_quarantined": True},
        routing_meta,
    )
