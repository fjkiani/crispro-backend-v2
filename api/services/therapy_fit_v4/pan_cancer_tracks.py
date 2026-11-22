"""Pan-Cancer Solid Tumor Tracks (CRC, BrM/GBM, NSCLC, Breast, Melanoma) & AACR 2026 SL for Therapy Fit v4."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from .schemas import RankedDrugV4, Tier1GenomicInput, Tier2TranscriptomicInput, Tier3KineticsInput

_GI_LINEAGES = {
    "crc",
    "colorectal",
    "colorectal_cancer",
    "coadread",
    "gastric",
    "stad",
    "endometrial",
    "ucec",
    "ucs",
}
_DOOR2_FIVE_LINEAGES = {
    "hgsoc",
    "ovarian",
    "ovarian_cancer",
    "ovarian_cancer_hgs",
    "breast",
    "gbm",
    "brm",
    "cns",
    "nsclc",
    "lung",
    "luad",
    "lusc",
    "melanoma",
    "skcm",
    "crc",
    "colorectal",
    "colorectal_cancer",
    "coadread",
}


def build_upstream_ber_door1_candidates(
    cancer: str,
    t1: Tier1GenomicInput,
    t3: Tier3KineticsInput,
    immuno: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Pan-cancer Door 1 for upstream BER glycosylase LOF."""
    gi = cancer in _GI_LINEAGES
    blacklisted: List[Dict[str, Any]] = []
    if gi:
        primary = {
            "drug_name": "5-FU (FOLFOX) + Ceralasertib (ATR)",
            "drug_class": "Antimetabolite BER SL + ATR Kinase Inhibitor",
            "fda_approved": True,
            "moa": {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45},
            "composite_boost": 0.94,
            "evidence_summary": (
                "GI/Colorectal Upstream BER Glycosylase Law: MBD4-LOF 5-FU LN_IC50 Δmed≈-0.86 "
                "(p_2s≈0.043, p_1s≈0.022) + Ceralasertib ATR SL; PARPi demoted (step-position NULL)."
            ),
            "receipts": {"five_fu_p_2s": 0.0431, "five_fu_p_1s": 0.0216, "lineage": "GI"},
        }
        rationale = "Pan-Cancer Door 1 Upstream BER (GI): 5-FU/FOLFOX + Ceralasertib."
    else:
        primary = {
            "drug_name": "Gemcitabine + Ceralasertib (ATR)",
            "drug_class": "Nucleoside Analog BER SL + ATR Kinase Inhibitor",
            "fda_approved": True,
            "moa": {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45},
            "composite_boost": 0.95,
            "evidence_summary": (
                "Gyn/Panc/Lung/Bladder Upstream BER Glycosylase Law: Gemcitabine + Ceralasertib ATR SL "
                "(MBD4-LOF Ceralasertib TP53-mut p=0.0060, q=0.036); PARPi demoted."
            ),
            "receipts": {"ceralasertib_tp53_p": 0.0060, "bh_q": 0.036, "lineage": "GYN_PANC_LUNG_BLADDER"},
        }
        rationale = "Pan-Cancer Door 1 Upstream BER (Gyn/Panc/Lung/Bladder): Gemcitabine + Ceralasertib."

    candidates = [primary]
    tmb_hi = (t1.tmb_score is not None and float(t1.tmb_score) >= 10.0) or t1.msi_status == "MSI-H"
    if tmb_hi and not immuno["flagged"]:
        candidates.append(
            {
                "drug_name": "Pembrolizumab (Anti-PD-1)",
                "drug_class": "Immune Checkpoint Blockade",
                "fda_approved": True,
                "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                "composite_boost": 0.82,
                "evidence_summary": (
                    "CpG>TpG / TMB≥10 hypermutator with intact B2M/CGAS/JAK — Anti-PD-1 eligible."
                ),
                "receipts": {"tmb_score": t1.tmb_score, "msi_status": t1.msi_status},
            }
        )
    elif tmb_hi and immuno["flagged"]:
        blacklisted.append(
            {
                "drug_name": "Pembrolizumab / Anti-PD-1 monotherapy",
                "status": immuno["flag"],
                "reason": (
                    f"{immuno['flag']}: B2M/CGAS/JAK co-mutation predicts immunoediting escape "
                    f"(DepMap B2M p={immuno['depmap_p']['B2M']}, CGAS p={immuno['depmap_p']['CGAS']}); "
                    "prefer Gemcitabine/5-FU + Ceralasertib over Anti-PD-1 monotherapy."
                ),
            }
        )
    blacklisted.append(
        {
            "drug_name": "Olaparib / Talazoparib / Niraparib monotherapy",
            "status": "UPSTREAM_BER_PARPI_NULL",
            "reason": (
                "Upstream DNA glycosylase LOF does not open SSB/DSB → PARPi null "
                "(5-PARPi null p=0.841; PARP1 TOST equivalence)."
            ),
        }
    )
    return candidates, blacklisted, rationale


def build_pan_cancer_door2_senolytic_candidates() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """5-lineage Door 2: Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK; blacklist Vismodegib/Venetoclax/Vorinostat/Olaparib."""
    candidates = [
        {
            "drug_name": "Dasatinib",
            "drug_class": "SRC/YES1 Senolytic TKI",
            "fda_approved": True,
            "door": "DOOR_2",
            "moa": {"SRC_FAK_SENOLYTIC": 1.0, "BCL_XL_SENOLYTIC": 0.65},
            "composite_boost": 0.96,
            "evidence_summary": "5-lineage Door 2: Dasatinib 5.8x–14.5x lower IC50 (OV/Breast/GBM/NSCLC/Melanoma/CRC).",
            "receipts": {"enrichment_range": "5.8x-14.5x"},
        },
        {
            "drug_name": "Navitoclax (BCL-xL)",
            "drug_class": "BCL-xL Senolytic",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"BCL_XL_SENOLYTIC": 1.0},
            "composite_boost": 0.93,
            "evidence_summary": "5-lineage Door 2: Navitoclax/BCL-xL q<0.05 across all 5 lineages.",
            "receipts": {"q_lt_0_05_all_lineages": True},
        },
        {
            "drug_name": "Paricalcitol / Doxercalciferol (VDR)",
            "drug_class": "VDR Differentiation Agonist",
            "fda_approved": True,
            "door": "DOOR_2",
            "moa": {"VDR_DIFFERENTIATION": 1.0},
            "composite_boost": 0.78,
            "evidence_summary": "Door 2 VDR agonist — stromal/hibernation differentiation axis.",
            "receipts": {},
        },
        {
            "drug_name": "AZD2014 / GNE-317 (mTORC1/2)",
            "drug_class": "mTORC1/2 Inhibitor",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"PI3K_AKT_MTOR": 1.0},
            "composite_boost": 0.80,
            "evidence_summary": "Door 2 mTORC1/2 blockade in hibernation/EMT persisters.",
            "receipts": {},
        },
        {
            "drug_name": "GSK2256098C (FAK1i)",
            "drug_class": "FAK1/PTK2 Inhibitor",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"SRC_FAK_SENOLYTIC": 1.0},
            "composite_boost": 0.76,
            "evidence_summary": "Door 2 FAK1 inhibitor for mesenchymal/hibernation adhesion signaling.",
            "receipts": {},
        },
    ]
    blacklisted = [
        {"drug_name": "Vismodegib", "reason": "BLACKLISTED_DOOR_2: myCAF collapse hazard"},
        {"drug_name": "Venetoclax", "reason": "BLACKLISTED_DOOR_2: BCL-2 selective (fails BCL-xL dependency)"},
        {"drug_name": "Vorinostat", "reason": "BLACKLISTED_DOOR_2: Non-selective HDACi"},
        {"drug_name": "Olaparib", "reason": "BLACKLISTED_DOOR_2: PARPi not indicated in Door 2 hibernation"},
    ]
    return candidates, blacklisted


def evaluate_crc_standard_backbone_router(
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    is_door2_rna: bool = False,
) -> Dict[str, Any]:
    """Deterministic CRC Standard-Backbone Router: mFOLFOX6 vs FOLFIRI vs FOLFOXIRI vs Door 2.

    Validated on N=58 DepMap Bowel lines + N=939 Pan-Solid GDSC1/2 lines + N=485 TCGA-COADREAD MSS CRC
    + 7 Phase 3 human CRC trials (N=10,585; docs/proofs/standard_backbone_icon7_folfox_folfiri_receipt.json):
      - FOLFOX_Oxaliplatin_5FU_Index = z_proliferation_106 + z_FOXM1 + z_SLC31A1 - z_ERCC1 - z_XRCC1 - z_TYMS - z_NFE2L2 - H_clean
      - FOLFIRI_Irinotecan_TOP1_Index = z_TOP1 + z_SLFN11 - z_ABCB1 - z_ABCG2
      - Triplet_FOLFOXIRI_ICD_Index = 0.5 * FOLFOX_Oxaliplatin_5FU_Index + 0.5 * FOLFIRI_Irinotecan_TOP1_Index
      - YAP_TEAD_3 = mean_z(YAP1, WWTR1, TEAD1)
    """
    h_clean = float(t2.post_H_clean) if t2.post_H_clean is not None else (
        ((float(t2.z_stress_34_clean) - float(t2.z_proliferation_106)) / 1.5858534)
        if (t2.z_stress_34_clean is not None and t2.z_proliferation_106 is not None)
        else (1.20 if is_door2_rna else -0.20)
    )
    z_prolif = float(t2.z_proliferation_106) if t2.z_proliferation_106 is not None else (-h_clean if h_clean < 0 else 0.0)
    z_foxm1 = float(t2.z_FOXM1) if t2.z_FOXM1 is not None else 0.0
    z_slc31a1 = float(t2.z_SLC31A1) if t2.z_SLC31A1 is not None else 0.20
    z_ercc1 = float(t2.z_ERCC1) if getattr(t2, "z_ERCC1", None) is not None else 0.0
    z_xrcc1 = float(t2.z_XRCC1) if getattr(t2, "z_XRCC1", None) is not None else 0.0
    z_tyms = float(t2.z_TYMS) if getattr(t2, "z_TYMS", None) is not None else 0.0
    z_nfe2l2 = float(t2.z_NFE2L2) if getattr(t2, "z_NFE2L2", None) is not None else 0.0

    z_top1 = float(t2.z_TOP1) if t2.z_TOP1 is not None else (float(t2.top1_slfn11_score) if t2.top1_slfn11_score is not None else 0.25)
    z_slfn11 = float(t2.z_SLFN11) if t2.z_SLFN11 is not None else (float(t2.top1_slfn11_score) if t2.top1_slfn11_score is not None else 0.25)
    z_abcb1 = float(t2.z_ABCB1) if t2.z_ABCB1 is not None else 0.0
    z_abcg2 = float(t2.z_ABCG2) if getattr(t2, "z_ABCG2", None) is not None else 0.0
    z_stat3 = float(t2.z_STAT3) if getattr(t2, "z_STAT3", None) is not None else 0.0

    yap_parts = [
        float(v)
        for v in (t2.z_YAP1, t2.z_WWTR1, getattr(t2, "z_TEAD1", None))
        if v is not None
    ]
    yap_tead_3 = sum(yap_parts) / len(yap_parts) if yap_parts else (0.85 if is_door2_rna else 0.0)
    bcl2l1 = float(t2.z_BCL2L1) if t2.z_BCL2L1 is not None else 0.0
    noxa = float(t2.z_PMAIP1) if t2.z_PMAIP1 is not None else 0.0
    mcl1 = float(t2.z_MCL1) if t2.z_MCL1 is not None else 0.0
    s_sen = float(t2.post_S_sen) if t2.post_S_sen is not None else (h_clean + bcl2l1 + noxa - mcl1)

    folfox_raw = z_prolif + z_foxm1 + z_slc31a1 - z_ercc1 - z_xrcc1 - z_tyms - z_nfe2l2 - h_clean
    folfiri_raw = z_top1 + z_slfn11 - z_abcb1 - z_abcg2
    # Empirical TCGA-COADREAD N=485 MSS raw-sum SDs: folfox_raw SD = 3.2787058, folfiri_raw SD = 1.7983338
    folfox_idx = float(t2.folfox_index_z) if getattr(t2, "folfox_index_z", None) is not None else (folfox_raw / 3.2787058)
    folfiri_idx = float(t2.folfiri_index_z) if getattr(t2, "folfiri_index_z", None) is not None else (folfiri_raw / 1.7983338)
    triplet_idx = 0.5 * folfox_idx + 0.5 * folfiri_idx

    has_explicit_backbone_rna = any(
        v is not None
        for v in (
            getattr(t2, "folfox_index_z", None),
            getattr(t2, "folfiri_index_z", None),
            getattr(t2, "z_ERCC1", None),
            getattr(t2, "z_XRCC1", None),
            getattr(t2, "z_TYMS", None),
            t2.z_TOP1,
            t2.z_SLFN11,
            t2.z_YAP1,
            t2.z_WWTR1,
            getattr(t2, "z_TEAD1", None),
            getattr(t2, "z_STAT3", None),
        )
    )
    # Exact parity with exploit_standard_backbones_icon7_and_folfox.py::classify_crc_backbone (485/485 TCGA match)
    if (
        (h_clean > 0.5 and (yap_tead_3 > 0.5 or z_stat3 > 0.5) and folfox_idx < 0.0)
        or (is_door2_rna and not has_explicit_backbone_rna)
    ):
        decision = "DOOR2_HIBERNATING_YAP_STAT3_RESCUE"
        recommended_backbone = "Avoid upfront mFOLFOX6 futile neuropathy; prime with Door 2 Senolytic / YAP-FAK-BCL-xL (WEHI-539 / Navitoclax / Dasatinib)"
    elif folfox_idx >= 0.35 and folfiri_idx >= 0.35:
        decision = "FOLFOXIRI_TRIPLET_ICD_SURGE"
        recommended_backbone = "FOLFOXIRI + Bevacizumab (Dual Oxaliplatin + Irinotecan ICD Surge)"
    elif folfox_idx >= 0.0 and folfox_idx >= (folfiri_idx - 0.25):
        decision = "mFOLFOX6_OXALIPLATIN_ICD_READY"
        recommended_backbone = "mFOLFOX6 + Bevacizumab (or Anti-EGFR if Left-sided Extended RAS/BRAF-WT)"
    elif folfiri_idx >= 0.0:
        decision = "SWITCH_FOLFIRI_TOP1_SLFN11_BACKBONE"
        recommended_backbone = "FOLFIRI + Bevacizumab / Ziv-Aflibercept (Oxaliplatin-Resistant / TOP1-SLFN11 Sensitive)"
    else:
        decision = "DUAL_CHEMO_LOW_ICD_TARGETED_PRIME"
        recommended_backbone = "Targeted-First / Reduced-Neurotoxicity Backbone (Low Oxaliplatin & TOP1 Sensitivity)"

    folfox_idx = round(folfox_idx, 4)
    folfiri_idx = round(folfiri_idx, 4)
    triplet_idx = round(triplet_idx, 4)

    # PGx guardrails (DPYD / UGT1A1)
    dpyd_alert = bool(t1.pgx.dpyd and str(t1.pgx.dpyd).upper() not in {"WT", "NORMAL", "*1/*1"})
    ugt1a1_alert = bool(t1.pgx.ugt1a1 and "*28" in str(t1.pgx.ugt1a1))

    return {
        "router_version": "CRC_STANDARD_BACKBONE_ROUTER_V1",
        "decision": decision,
        "recommended_backbone": recommended_backbone,
        "FOLFOX_Oxaliplatin_5FU_Index": folfox_idx,
        "FOLFIRI_Irinotecan_TOP1_Index": folfiri_idx,
        "Triplet_FOLFOXIRI_ICD_Index": triplet_idx,
        "H_clean_34g": round(h_clean, 4),
        "S_sen": round(s_sen, 4),
        "YAP_TEAD_3": round(yap_tead_3, 4),
        "pgx_backbone_flags": {
            "dpyd_5fu_dose_reduction_required": dpyd_alert,
            "ugt1a1_irinotecan_dose_reduction_required": ugt1a1_alert,
        },
        "tcga_485_priors": {
            "stc1010_156_split": {
                "mFOLFOX6_or_FOLFOXIRI_ICD_Ready_pct": 35.3,
                "Switch_to_FOLFIRI_pct": 19.2,
                "Door2_Hibernating_or_Dual_Low_ICD_pct": 45.5,
            },
            "daraxonrasib_117_split": {
                "mFOLFOX6_or_FOLFOXIRI_ICD_Ready_pct": 43.6,
                "Switch_to_FOLFIRI_pct": 23.9,
                "Door2_Hibernating_or_Dual_Low_ICD_pct": 32.5,
            },
        },
    }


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
    """Route Track B (CRC), Track C (BrM/GBM), and Track D (NSCLC/Breast/Melanoma)."""
    ranked_drugs: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []
    two_door_receipt: Dict[str, Any] = {}
    pan_cancer_routing: Dict[str, Any] = {}

    if cancer in {"crc", "colorectal", "colorectal_cancer", "coadread"}:
        mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
        has_ras = t1.kras_mut or t1.nras_mut or bool(mut_genes & {"KRAS", "NRAS"})
        backbone_router = evaluate_crc_standard_backbone_router(t1, t2, is_door2_rna=is_door2_rna)
        is_ceacam5_adc = bool(
            t2.ceacam5_top1_high
            or (t2.ceacam5_expr is not None and t2.ceacam5_expr >= 1.0 and (t2.top1_slfn11_score is None or t2.top1_slfn11_score >= 0.5))
        )
        is_gate2_hot = bool(
            (t2.hobit_gnly_score is not None and t2.hobit_gnly_score >= 0.5)
            or t1.msi_status == "MSI-H"
        )
        if is_door2_rna:
            d2_cands, d2_bl = build_pan_cancer_door2_senolytic_candidates()
            active_door = "DOOR_2_HIBERNATION_SENOLYTIC"
            door_rationale = "CRC Door 2 five-lineage senolytic (Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK)."
            for item in d2_cands:
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=0,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="CRC_DOOR_2_SENOLYTIC",
                        pgx_status=pgx_flag,
                    )
                )
            ranked_drugs.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
            for idx, d in enumerate(ranked_drugs, 1):
                d.rank = idx
            blacklisted = d2_bl
            pan_cancer_routing = {
                "tumor_track": "CRC_DOOR_2_FIVE_LINEAGE",
                "immunoediting_escape": immuno_status,
                "standard_backbone_router": backbone_router,
            }
        elif ber_status["active"]:
            ber_cands, ber_bl, ber_rationale = build_upstream_ber_door1_candidates(
                cancer="crc", t1=t1, t3=t3, immuno=immuno_status
            )
            active_door = "DOOR_1_UPSTREAM_BER_GI"
            door_rationale = ber_rationale
            for item in ber_cands:
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=0,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="CRC_UPSTREAM_BER_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
            ranked_drugs.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
            for idx, d in enumerate(ranked_drugs, 1):
                d.rank = idx
            blacklisted = ber_bl
            pan_cancer_routing = {
                "tumor_track": "CRC_UPSTREAM_BER_DOOR_1",
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
                "standard_backbone_router": backbone_router,
            }
        else:
            bb_dec = backbone_router["decision"]
            bb_rec = backbone_router["recommended_backbone"]
            crc_arms = [
                {
                    "drug_name": "STC-1010 (Allogeneic ICD Cancer Vaccine + Low-Dose Cyclophosphamide)",
                    "drug_class": f"Immunogenic Cell Death (ICD) Vaccine + Treg Depletion [{bb_dec}]",
                    "door": "GATE_2_IO",
                    "fda_approved": False,
                    "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                    "priority": 1 if (is_gate2_hot and not is_ceacam5_adc) else 2,
                    "evidence_summary": (
                        f"Gate-2 Hot Effector-Competent CRC (n = 156 two-door / 146 3-arm; HOBIT/GNLY+ effector niche). "
                        f"Standard-Backbone Router ({bb_dec}): {bb_rec}."
                    ),
                    "receipts": {
                        "cohort_n": 146,
                        "two_door_gate2_hot_n": 156,
                        "gate": "Gate-2 Hot",
                        "signature": "HOBIT_GNLY",
                        "standard_backbone_decision": bb_dec,
                        "recommended_backbone": bb_rec,
                    },
                },
                {
                    "drug_name": "Daraxonrasib (RMC-6236)",
                    "drug_class": f"Pan-RAS(ON) Multi-Selective Tri-Complex Inhibitor [{bb_dec}]",
                    "door": "GATE_2_KRAS",
                    "fda_approved": False,
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "priority": 1 if (has_ras and not is_gate2_hot and not is_ceacam5_adc) else 2,
                    "evidence_summary": (
                        f"Gate-2 Cold RAS-Mutant CRC (n = 151 3-arm / 117 two-door; 19/19 Stage IV KRAS G12D/V routed to Pan-RAS(ON)). "
                        f"Standard-Backbone Router ({bb_dec}): {bb_rec}."
                    ),
                    "receipts": {
                        "cohort_n": 151,
                        "two_door_gate2_cold_n": 117,
                        "stage_iv_g12dv_routed": "19/19",
                        "gate": "Gate-2 Cold RAS-mut",
                        "standard_backbone_decision": bb_dec,
                        "recommended_backbone": bb_rec,
                    },
                },
                {
                    "drug_name": "SGN-CEACAM5C (Precemtabart tocentecan / M9140)",
                    "drug_class": "Anti-CEACAM5 TOP1i Antibody-Drug Conjugate",
                    "door": "GATE_2_ADC",
                    "fda_approved": False,
                    "moa": {"ADC_SURFACE_TOP1": 1.0},
                    "priority": 1 if is_ceacam5_adc else 3,
                    "evidence_summary": (
                        f"CEACAM5-Hi + TOP1/SLFN11+ Payload-Sensitive CRC (n = 102; FOLFIRI_Irinotecan_TOP1_Index={backbone_router['FOLFIRI_Irinotecan_TOP1_Index']})."
                    ),
                    "receipts": {
                        "cohort_n": 102,
                        "gate": "CEACAM5-Hi + TOP1/SLFN11+",
                        "FOLFIRI_Irinotecan_TOP1_Index": backbone_router["FOLFIRI_Irinotecan_TOP1_Index"],
                    },
                },
            ]
            crc_arms.sort(key=lambda x: (x["priority"], -score_moa_bilinear_fn(patient_8d, x["moa"], bilinear_contract)))
            active_door = crc_arms[0]["door"]
            door_rationale = (
                f"CRC 3-Arm Arbiter routed primary allocation to {crc_arms[0]['drug_name']}; "
                f"Standard-Backbone Router ({bb_dec}) -> {bb_rec}."
            )
            for idx, item in enumerate(crc_arms, start=1):
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door=item["door"],
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.6 * (1.0 if idx == 1 else 0.65) + 0.4 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="PRIMARY_CRC_ROUTE" if idx == 1 else "SECONDARY_CRC_OPTION",
                        pgx_status=pgx_flag,
                    )
                )
            pan_cancer_routing = {
                "tumor_track": "CRC_3_ARM_ARBITER",
                "selected_arm": crc_arms[0]["drug_name"],
                "cohorts": {"STC-1010_Gate2_Hot_n": 146, "Daraxonrasib_Gate2_Cold_RAS_n": 151, "SGN_CEACAM5C_TOP1_n": 102},
                "standard_backbone_router": backbone_router,
            }
        return active_door, door_rationale, ranked_drugs, blacklisted, two_door_receipt, pan_cancer_routing

    if cancer in {"gbm", "brm", "glioblastoma", "brain_metastasis"}:
        two_door_receipt = {
            "contract": brm_contract.get("contract_version", "brm_gbm_two_door_v1"),
            "door_1_proliferative_ddr_egfr": brm_contract.get("door_1_proliferative_ddr_egfr"),
            "door_2_brain_adapted_hibernation_senolytic": brm_contract.get("door_2_brain_adapted_hibernation_senolytic"),
            "door_2_myeloid_microglia_axis": brm_contract.get("door_2_myeloid_microglia_axis"),
        }
        is_brm_door2 = bool(is_door2_rna or t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high or t2.bace1_tmem119_high)
        if is_brm_door2:
            active_door = "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
            door_rationale = (
                "BrM/GBM Door 2 Brain-Adapted Hibernation / Astrocytic-Microglial Lock: "
                "Routes to Dasatinib (14.5x in GBM, q=0.013), AZD2014 (8.33x, p=0.0004), "
                "GNE-317 (4.85x, p=0.0012), GSK2256098C (FAK1i, 2.78x, p=0.0411), and Verubecestat (BACE1 dual lock)."
            )
            brm_door2 = [
                {
                    "drug_name": "Dasatinib",
                    "drug_class": "SRC/YES1 Brain-Penetrant Senolytic Kinase Inhibitor",
                    "fda_approved": True,
                    "moa": {"SRC_FAK_SENOLYTIC": 1.0},
                    "boost": 0.96,
                    "evidence_summary": "GBM/BrM Door 2 Senolytic (#1): 14.5x enrichment in GBM mesenchymal/hibernation state (BH q = 0.013).",
                    "receipts": {"gbm_fold_enrichment": 14.5, "q": 0.013, "delta_ic50_um": -17.34, "p": 0.000185},
                },
                {
                    "drug_name": "AZD2014 (Vistusertib)",
                    "drug_class": "Dual mTORC1/2 Inhibitor",
                    "fda_approved": False,
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "boost": 0.92,
                    "evidence_summary": "BrM/GBM Door 2 mTORC1/2 Inhibitor (#2): 8.33x enrichment in brain-adapted state (p = 0.0004).",
                    "receipts": {"fold_enrichment": 8.33, "p": 0.000412, "delta_ic50_um": -3.14},
                },
                {
                    "drug_name": "GNE-317",
                    "drug_class": "BBB-Penetrant Dual PI3K/mTOR Inhibitor",
                    "fda_approved": False,
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "boost": 0.89,
                    "evidence_summary": "BrM/GBM Door 2 BBB-Penetrant PI3K/mTORi (#3): Engineered to bypass P-gp/BCRP efflux (4.85x, p = 0.0012).",
                    "receipts": {"fold_enrichment": 4.85, "p": 0.0012},
                },
                {
                    "drug_name": "GSK2256098C",
                    "drug_class": "FAK1 (PTK2) Inhibitor (Alliance A071401 Validated)",
                    "fda_approved": False,
                    "moa": {"SRC_FAK_SENOLYTIC": 1.0},
                    "boost": 0.86,
                    "evidence_summary": "BrM/GBM Door 2 FAK1 Inhibitor (#4): 2.78x sensitivity shift in brain-metastatic lines (p = 0.0411).",
                    "receipts": {"fold_enrichment": 2.78, "p": 0.0411, "delta_ic50_um": -23.16},
                },
                {
                    "drug_name": "Verubecestat (MK-8931)",
                    "drug_class": "BBB-Penetrant BACE1 Inhibitor (Dual Tumor/Myeloid Lock)",
                    "fda_approved": False,
                    "moa": {"BACE1_MYELOID_REPROGRAM": 1.0},
                    "boost": 0.84,
                    "evidence_summary": "BrM/GBM Door 2 BACE1 Inhibitor (#5): Dual tumor-intrinsic + TMEM119+ microglial myeloid reprogramming.",
                    "receipts": {"bace1_brain_vs_extracranial_p": 0.0252, "microglia_bace1_tmem119_rho": 0.677, "microglia_p": 2.49e-13},
                },
            ]
            for idx, item in enumerate(brm_door2, start=1):
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.95 * item["boost"] + 0.05 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_2",
                        pgx_status=pgx_flag,
                    )
                )
        else:
            active_door = "DOOR_1_PROLIFERATIVE_RTK_DDR"
            door_rationale = "BrM/GBM Door 1 Proliferative / RTK-Addicted or Replication-Stressed State: Routes to Osimertinib / Zorifertinib / Ceralasertib."
            brm_door1 = [
                {
                    "drug_name": "Osimertinib / Zorifertinib (AZD3759)",
                    "drug_class": "CNS-Penetrant 3rd-Gen EGFR TKI",
                    "fda_approved": True,
                    "moa": {"EGFR_HER2_RTK": 1.0},
                    "boost": 0.94,
                    "evidence_summary": "Door 1 CNS-Penetrant EGFR TKI (#1): 12.1x sensitivity enrichment in EGFR-driven lines (p = 0.0085).",
                    "receipts": {"fold_enrichment": 12.1, "p": 0.00851, "delta_ic50_um": -11.55},
                },
                {
                    "drug_name": "Ceralasertib (AZD6738)",
                    "drug_class": "CNS-Active ATR Kinase Inhibitor",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0},
                    "boost": 0.89,
                    "evidence_summary": "Door 1 Replication Stress ATRi (#2): Targets proliferative DDR dependency in brain metastases.",
                    "receipts": {"bilinear_loto_auroc": 0.665, "bilinear_loto_p": 0.0172},
                },
            ]
            for idx, item in enumerate(brm_door1, start=1):
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.85 * item["boost"] + 0.15 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
        pan_cancer_routing = {"tumor_track": "BRM_GBM_TWO_DOOR", "active_door": active_door}
        return active_door, door_rationale, ranked_drugs, blacklisted, two_door_receipt, pan_cancer_routing

    # Track D: NSCLC, Breast, Melanoma
    if is_door2_rna and cancer in _DOOR2_FIVE_LINEAGES:
        d2_cands, d2_bl = build_pan_cancer_door2_senolytic_candidates()
        active_door = "DOOR_2_HIBERNATION_SENOLYTIC"
        door_rationale = (
            f"Pan-Cancer ({cancer.upper()}) Door 2 five-lineage senolytic: "
            "Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK; blacklist Vismodegib/Venetoclax/Vorinostat/Olaparib."
        )
        for idx, item in enumerate(d2_cands, start=1):
            b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
            ranked_drugs.append(
                RankedDrugV4(
                    rank=idx,
                    drug_name=item["drug_name"],
                    drug_class=item["drug_class"],
                    door="DOOR_2",
                    fda_approved=item["fda_approved"],
                    bilinear_8d_score=b_score,
                    composite_score=round(0.92 * item["composite_boost"] + 0.08 * max(0.0, b_score), 4),
                    evidence_summary=item["evidence_summary"],
                    statistical_receipts=item["receipts"],
                    gate_status="PAN_CANCER_DOOR_2_SENOLYTIC",
                    pgx_status=pgx_flag,
                )
            )
        blacklisted = d2_bl
        pan_cancer_routing = {
            "tumor_track": f"{cancer.upper()}_DOOR_2_FIVE_LINEAGE",
            "upstream_ber": ber_status,
            "immunoediting_escape": immuno_status,
        }
    elif ber_status["active"]:
        ber_cands, ber_bl, ber_rationale = build_upstream_ber_door1_candidates(
            cancer=cancer, t1=t1, t3=t3, immuno=immuno_status
        )
        active_door = "DOOR_1_UPSTREAM_BER"
        door_rationale = ber_rationale
        for idx, item in enumerate(ber_cands, start=1):
            b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
            ranked_drugs.append(
                RankedDrugV4(
                    rank=idx,
                    drug_name=item["drug_name"],
                    drug_class=item["drug_class"],
                    door="DOOR_1",
                    fda_approved=item["fda_approved"],
                    bilinear_8d_score=b_score,
                    composite_score=round(0.80 * item["composite_boost"] + 0.20 * max(0.0, b_score), 4),
                    evidence_summary=item["evidence_summary"],
                    statistical_receipts=item["receipts"],
                    gate_status="PAN_CANCER_UPSTREAM_BER_DOOR_1",
                    pgx_status=pgx_flag,
                )
            )
        blacklisted = ber_bl
        pan_cancer_routing = {
            "tumor_track": f"{cancer.upper()}_UPSTREAM_BER_DOOR_1",
            "upstream_ber": ber_status,
            "immunoediting_escape": immuno_status,
        }
    else:
        active_door = "DOOR_2_HIBERNATION_SENOLYTIC" if is_door2_rna else "DOOR_1_DRIVER_AND_SL"
        door_rationale = f"Pan-Cancer ({cancer.upper()}) 8D Bilinear Decoder + Two-Door routing ({active_door})."
        candidates_by_cancer: Dict[str, List[Dict[str, Any]]] = {
            "nsclc": [
                {
                    "drug_name": "Osimertinib (Tagrisso)",
                    "drug_class": "3rd-Gen EGFR TKI",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"EGFR_HER2_RTK": 1.0},
                    "evidence_summary": "NSCLC EGFR-addicted primary driver therapy (d3_rtk_egfr_addiction).",
                },
                {
                    "drug_name": "Daraxonrasib (RMC-6236) / Sotorasib",
                    "drug_class": "RAS(ON) / KRAS G12C Inhibitor",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "evidence_summary": "NSCLC KRAS-mutant MAPK axis blockade (d4_ras_raf_oncogenic).",
                },
                {
                    "drug_name": "Ceralasertib (AZD6738) + Durvalumab (HUDSON)",
                    "drug_class": "ATR Inhibitor + Anti-PD-L1",
                    "fda_approved": False,
                    "door": "DOOR_1",
                    "moa": {"ATR_WEE1_DDR": 0.7, "ICD_VACCINE_CHECKPOINT": 0.3},
                    "evidence_summary": "NSCLC DDR/Replication-Stress + IO combination (Bilinear LOTO AUROC = 0.665).",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Senolytic Combination",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Door 2 TKI-persister / mesenchymal hibernation clearance.",
                },
            ],
            "breast": [
                {
                    "drug_name": "Trastuzumab Deruxtecan (T-DXd)",
                    "drug_class": "Anti-HER2 TOP1i ADC",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"EGFR_HER2_RTK": 0.5, "ADC_SURFACE_TOP1": 0.5},
                    "evidence_summary": "HER2+/HER2-low TOP1 payload delivery.",
                },
                {
                    "drug_name": "Ceralasertib / Gemcitabine + Carboplatin",
                    "drug_class": "ATR / Replication Stress SL",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"ATR_WEE1_DDR": 0.6, "NUCLEOSIDE_BER_SL": 0.4},
                    "evidence_summary": "TNBC / HRD-negative replication stress & BER synthetic lethality.",
                },
                {
                    "drug_name": "Alpelisib / Capivasertib (PI3K/AKT)",
                    "drug_class": "PI3K/AKT Pathway Inhibitor",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "evidence_summary": "PIK3CA/PTEN-altered luminal/HER2 escape blockade.",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Senolytic Combination",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Post-chemo residual disease hibernation clearance (H_clean > 1.0165).",
                },
            ],
            "melanoma": [
                {
                    "drug_name": "Nivolumab + Ipilimumab / Relatlimab",
                    "drug_class": "Dual Immune Checkpoint Blockade",
                    "fda_approved": True,
                    "door": "GATE_2_IO",
                    "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                    "evidence_summary": "Effector-competent / TMB-high melanoma checkpoint blockade.",
                },
                {
                    "drug_name": "Dabrafenib + Trametinib / Encorafenib + Binimetinib",
                    "drug_class": "BRAF + MEK Vertical MAPK Inhibition",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "evidence_summary": "BRAF V600E/K vertical MAPK addiction blockade.",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Dedifferentiated / Neural-Crest Persister Senolytic",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Targets AXL+/SRC+ dedifferentiated Dormant Door 2 melanoma persisters.",
                },
            ],
        }
        pool = candidates_by_cancer.get(cancer, candidates_by_cancer["nsclc"])
        scored_pool = []
        for item in pool:
            b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
            door_match_bonus = (
                0.35
                if (is_door2_rna and item["door"] == "DOOR_2")
                or (not is_door2_rna and item["door"] != "DOOR_2")
                else 0.0
            )
            scored_pool.append((b_score + door_match_bonus, b_score, item))
        scored_pool.sort(key=lambda x: -x[0])

        for idx, (comp, b_score, item) in enumerate(scored_pool, start=1):
            ranked_drugs.append(
                RankedDrugV4(
                    rank=idx,
                    drug_name=item["drug_name"],
                    drug_class=item["drug_class"],
                    door=item["door"],
                    fda_approved=item["fda_approved"],
                    bilinear_8d_score=b_score,
                    composite_score=round(comp, 4),
                    evidence_summary=item["evidence_summary"],
                    statistical_receipts={"bilinear_8d_score": b_score},
                    gate_status="PAN_CANCER_RANKED",
                    pgx_status=pgx_flag,
                )
            )
        pan_cancer_routing = {
            "tumor_track": f"{cancer.upper()}_BILINEAR_TWO_DOOR",
            "top_recommendation": ranked_drugs[0].drug_name if ranked_drugs else None,
            "upstream_ber": ber_status,
            "immunoediting_escape": immuno_status,
        }
    return active_door, door_rationale, ranked_drugs, blacklisted, two_door_receipt, pan_cancer_routing
