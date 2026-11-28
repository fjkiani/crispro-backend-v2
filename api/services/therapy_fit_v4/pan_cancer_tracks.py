"""Pan-Cancer Solid Tumor Tracks (CRC, BrM/GBM, NSCLC, Breast, Melanoma) & AACR 2026 SL for Therapy Fit v4."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from .schemas import RankedDrugV4, Tier1GenomicInput, Tier2TranscriptomicInput, Tier3KineticsInput
from .v14_subgates import _load_adc_ras_empirical_model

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
            "drug_name": "ABT-737 / Navitoclax (BCL-xL)",
            "drug_class": "BCL-xL Senolytic",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"BCL_XL_SENOLYTIC": 1.0},
            "composite_boost": 0.93,
            "evidence_summary": (
                "Door 2 BCL-xL axis: ABT-737 35-drug Family 1 BH q=0.0402; "
                "Navitoclax Family 1 BH q=0.133 (PRISM vs Venetoclax q=0.0075); "
                "BCL2L1 CRISPR dependency BH q=8.63e-6."
            ),
            "receipts": {
                "abt737_family1_35drug_bh_q": 0.0402,
                "navitoclax_family1_35drug_bh_q": 0.133,
                "bcl2l1_crispr_bh_q": 8.63e-6,
            },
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


def evaluate_crc_pgx_backbone_safety(t1: Tier1GenomicInput) -> Dict[str, Any]:
    """Retain validated PGx toxicity guardrails (DPYD / UGT1A1) only.

    Falsification Audit (Test 2c): The hand-crafted RNA FOLFOX_Oxaliplatin_5FU_Index /
    FOLFIRI_Irinotecan_TOP1_Index backbone router (CRC_STANDARD_BACKBONE_ROUTER_V1) was
    stripped from production because:
      - FOLFOX_Index collapses to null after lineage-demeaning pan-solid LN_IC50
        (Oxaliplatin r=-0.0579 p=0.2132; 5-FU r=-0.0551 p=0.2356, N=464-465; Simpson's paradox),
      - In Bowel lines it fails completely (n=33: Oxaliplatin r=-0.1283 p=0.4766,
        5-FU r=-0.0605 p=0.7381; n=43: r=-0.0107 p=0.9456, 5-FU r=+0.0877 p=0.5758)
        with wrong-sign TYMS and NFE2L2,
      - FOLFIRI_Index fails in Bowel (Irinotecan p=0.0570 [n=33] / 0.0895 [n=43];
        SN-38 p=0.2117 [n=33] / 0.1483 [n=42]) with dead TOP1/SLFN11/ABCB1, and
      - 0 / 10,585 patients across the 7 Phase 3 CRC IPD trials have tumor RNA expression.
    """
    dpyd_alert = bool(t1.pgx.dpyd and str(t1.pgx.dpyd).upper() not in {"WT", "NORMAL", "*1/*1"})
    ugt1a1_alert = bool(t1.pgx.ugt1a1 and "*28" in str(t1.pgx.ugt1a1))
    return {
        "dpyd_5fu_dose_reduction_required": dpyd_alert,
        "ugt1a1_irinotecan_dose_reduction_required": ugt1a1_alert,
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
        adc_emp = _load_adc_ras_empirical_model()
        crc_part = adc_emp["crc_485_1l_2l_partition"]
        ols_crc = adc_emp["stromal_residualization_ols"]["crc_tcga_n483"]["two_var_fap_tgfb1_only"]
        comut_mod = adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"]

        mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
        has_ras = bool(t1.kras_mut or t1.nras_mut or (mut_genes & {"KRAS", "NRAS"}))
        has_braf = bool(t1.braf_mut or getattr(t1, "braf_v600e", False) or ("BRAF" in mut_genes))
        has_tp53 = bool(t1.tp53_mut or ("TP53" in mut_genes))
        has_pik3ca = bool(t1.pik3ca_mut or ("PIK3CA" in mut_genes))
        has_smad4 = bool("SMAD4" in mut_genes)
        pgx_backbone_flags = evaluate_crc_pgx_backbone_safety(t1)

        # Stromal-residualized SLFN11 and 3-Gate CEACAM5 TOP1 evaluation from artifact
        raw_slfn11 = t2.z_SLFN11
        fap_z = t2.z_FAP
        slfn11_resid = raw_slfn11
        if raw_slfn11 is not None and fap_z is not None:
            slfn11_resid = round(
                float(raw_slfn11) - (float(ols_crc["intercept"]) + float(ols_crc["beta_FAP"]) * float(fap_z)),
                4,
            )
        eff_top1_score = t2.top1_slfn11_score
        if eff_top1_score is None and (t2.z_TOP1 is not None or slfn11_resid is not None):
            top1_w = adc_emp["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]["epithelial_top1_weights"]
            eff_top1_score = round(
                float(top1_w["w_z_TOP1"]) * float(t2.z_TOP1 or 0.0)
                + float(top1_w["w_z_SLFN11_resid"]) * float(slfn11_resid or 0.0)
                - float(top1_w["w_z_ABCB1_efflux_penalty"]) * max(0.0, float(t2.z_ABCB1 or 0.0)),
                4,
            )
        stromal_obstructed = bool((fap_z is not None and float(fap_z) >= 0.5) or has_smad4)
        is_ceacam5_adc = bool(
            t2.ceacam5_top1_high
            or (
                t2.ceacam5_expr is not None
                and t2.ceacam5_expr >= 1.0
                and (eff_top1_score is None or eff_top1_score >= 0.0)
            )
        )
        is_gate2_hot = bool(
            (t2.hobit_gnly_score is not None and t2.hobit_gnly_score >= 0.5)
            or t1.msi_status == "MSI-H"
            or bool(mut_genes & {"POLE", "POLD1"})
            or (t1.tmb_score is not None and float(t1.tmb_score) >= 25.0)
        )
        is_gate2_cold_measured = bool(
            t2.hobit_gnly_score is not None and not is_gate2_hot
        )
        is_triple_wt_cold = bool(is_gate2_cold_measured and not has_ras and not has_braf and not is_ceacam5_adc)
        is_braf_cold = bool(has_braf and not has_ras and not is_gate2_hot and not is_ceacam5_adc)

        if has_ras or has_braf:
            blacklisted.append(
                {
                    "drug_name": "Panitumumab / Cetuximab Anti-EGFR Monotherapy (PRIME Gate)",
                    "status": "NCCN_PRIME_CONTRAINDICATED_RAS_BRAF_MUT",
                    "gate_multiplier": float(
                        comut_mod["ras_braf_anti_egfr_contraindication"]["gate_multiplier"]
                    ),
                    "reason": str(comut_mod["ras_braf_anti_egfr_contraindication"]["nccn_prime_rule"]),
                }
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
                "pgx_backbone_flags": pgx_backbone_flags,
                "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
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
                "pgx_backbone_flags": pgx_backbone_flags,
                "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
            }
        else:
            crc_arms = [
                {
                    "drug_name": "STC-1010 (Allogeneic ICD Cancer Vaccine + Low-Dose Cyclophosphamide)",
                    "drug_class": "Immunogenic Cell Death (ICD) Vaccine + Treg Depletion",
                    "door": "GATE_2_IO",
                    "fda_approved": False,
                    "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                    "priority": 1 if (is_gate2_hot and not is_ceacam5_adc) else 2,
                    "evidence_summary": (
                        "Gate-2 Hot Effector-Competent CRC (n = 156 two-door / 146 3-arm; HOBIT/GNLY+ effector niche)."
                    ),
                    "receipts": {
                        "cohort_n": 146,
                        "two_door_gate2_hot_n": 156,
                        "gate": "Gate-2 Hot",
                        "signature": "HOBIT_GNLY",
                    },
                },
                {
                    "drug_name": "Daraxonrasib (RMC-6236)",
                    "drug_class": "Pan-RAS(ON) Multi-Selective Tri-Complex Inhibitor",
                    "door": "GATE_2_KRAS",
                    "fda_approved": False,
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "priority": 1 if (has_ras and not is_gate2_hot and not is_ceacam5_adc) else 2,
                    "evidence_summary": (
                        "Gate-2 Cold RAS-Mutant CRC (n = 151 3-arm / 117 two-door; 19/19 Stage IV KRAS G12D/V routed to Pan-RAS(ON))."
                    ),
                    "receipts": {
                        "cohort_n": 151,
                        "two_door_gate2_cold_n": 117,
                        "stage_iv_g12dv_routed": "19/19",
                        "gate": "Gate-2 Cold RAS-mut",
                    },
                },
                {
                    "drug_name": "SGN-CEACAM5C (Precemtabart tocentecan / M9140)",
                    "drug_class": "Anti-CEACAM5 TOP1i Antibody-Drug Conjugate (2L+ 3-Gate Epithelial-TOP1)",
                    "door": "GATE_2_ADC",
                    "fda_approved": False,
                    "moa": {"ADC_SURFACE_TOP1": 1.0},
                    "priority": 1 if is_ceacam5_adc else 3,
                    "evidence_summary": (
                        "CEACAM5-Hi + Stromal-Residualized TOP1/SLFN11+ Payload-Sensitive CRC "
                        "(n = 106 after OLS stromal residualization: 62 Unobstructed vs 44 Stromal-Excluded)."
                    ),
                    "receipts": {
                        "cohort_n": 102,
                        "stromal_residualized_responders_n": 106,
                        "g3_unobstructed_n": 62,
                        "g3_stromal_excluded_n": 44,
                        "patient_g3_stratum": "G3_STROMAL_EXCLUDED_ADD_FAP_TGFB_COMBO" if stromal_obstructed else "G3_UNOBSTRUCTED_MONOTHERAPY",
                        "z_SLFN11_resid": slfn11_resid,
                        "effective_top1_payload_score": eff_top1_score,
                        "gate": "CEACAM5-Hi + TOP1/SLFN11+",
                    },
                },
                {
                    "drug_name": "Encorafenib + Cetuximab + FOLFOX (BEACON / BREAKWATER)",
                    "drug_class": "BRAF V600E + Anti-EGFR + Oxaliplatin Triplet (1L Gate-2 Cold BRAF)",
                    "door": "PAN_CANCER",
                    "fda_approved": True,
                    "moa": {"BRAF_Encorafenib": 1.0},
                    "priority": 1 if is_braf_cold else 4,
                    "evidence_summary": "1L Gate-2 Cold MSS BRAF V600E CRC (n = 4 in 485-patient partition; GDSC2 Dabrafenib delta_ln_IC50 = -2.238, p = 7.45e-14).",
                    "receipts": {
                        "cohort_n": 4,
                        "gdsc2_dabrafenib_delta_ln_ic50": -2.238,
                        "gate": "Gate-2 Cold BRAF V600E",
                        "crc_gate_lane": "GATE_2_BRAF_BEACON",
                    },
                },
                {
                    "drug_name": "FOLFOX + Panitumumab / Cetuximab (PRIME)",
                    "drug_class": "Anti-EGFR + Oxaliplatin Backbone (1L Gate-2 Cold Triple-WT)",
                    "door": "PAN_CANCER",
                    "fda_approved": True,
                    "moa": {"Anti_EGFR": 1.0, "FOLFOX_Oxaliplatin": 0.8},
                    "priority": 1 if is_triple_wt_cold else 5,
                    "evidence_summary": "1L Gate-2 Cold MSS RAS/BRAF Triple-WT CRC (n = 169 in 485-patient partition; CMS2 100% [65/65] Chr 20q12 TOP1 gain).",
                    "receipts": {
                        "cohort_n": 169,
                        "cms2_chr20q12_top1_gain_rate": "65/65 (100%)",
                        "gate": "Gate-2 Cold Triple-WT PRIME",
                        "crc_gate_lane": "GATE_2_TRIPLE_WT_PRIME",
                    },
                },
                {
                    "drug_name": "APR-1051 (Next-Gen WEE1i) + Irinotecan / FOLFIRI (NCT06260514)",
                    "drug_class": "PLK1-Sparing WEE1 Kinase Inhibitor + TOP1 Backbone (2L+ TP53+ Replication Stress)",
                    "door": "DOOR_1",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0, "FOLFIRI_Irinotecan_TOP1": 0.6},
                    "priority": 2 if (has_ras and has_tp53) else 4,
                    "evidence_summary": "2L+ Post-Daraxonrasib / Post-PRIME TP53-Mutant CRC (n = 123 inside Cold RAS; NCT06260514 APR-1051).",
                    "receipts": {
                        "nct_id": "NCT06260514",
                        "cold_ras_tp53_n": 123,
                        "line_of_therapy": "2L+",
                        "crc_gate_lane": "GATE_2L_WEE1_TP53",
                    },
                },
                {
                    "drug_name": "Ceralasertib (AZD6738 ATRi) + FOLFIRI",
                    "drug_class": "ATR Kinase Inhibitor + TOP1 Backbone (2L+ KRAS+PIK3CA Co-Mutant Rescue)",
                    "door": "DOOR_1",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0, "FOLFIRI_Irinotecan_TOP1": 0.5},
                    "priority": 2 if (has_ras and has_pik3ca) else 5,
                    "evidence_summary": (
                        "2L+ KRAS+PIK3CA Co-Mutant CRC (n = 47 inside Cold RAS): PIK3CA co-mutation causes MEKi resistance "
                        "(Selumetinib delta_ln_IC50 = +1.355) while sensitizing to AZD6738 ATRi (delta_ln_IC50 = -0.790, p = 0.0304)."
                    ),
                    "receipts": {**dict(comut_mod["KRAS_plus_PIK3CA"]), "crc_gate_lane": "GATE_2L_ATR_KRAS_PIK3CA"},
                },
            ]
            crc_rna_or_dna_assessable = bool(
                has_ras
                or has_braf
                or is_gate2_hot
                or is_ceacam5_adc
                or t2.hobit_gnly_score is not None
                or t2.ceacam5_expr is not None
            )
            if not crc_rna_or_dna_assessable:
                active_door = "NOT_ASSESSABLE_MISSING_INPUT"
                door_rationale = (
                    "NOT_ASSESSABLE_MISSING_INPUT: MSS non-RAS/non-BER CRC requires measured Tier-2 RNA "
                    "(hobit_gnly_score, ceacam5_expr/top1_slfn11_score, or post_H_clean/post_S_sen) to route 3-arm candidates."
                )
                for idx, item in enumerate(crc_arms, start=1):
                    b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                    ranked_drugs.append(
                        RankedDrugV4(
                            rank=idx,
                            drug_name=item["drug_name"],
                            drug_class=item["drug_class"],
                            door="NOT_ASSESSABLE_MISSING_INPUT",
                            fda_approved=item["fda_approved"],
                            bilinear_8d_score=b_score,
                            composite_score=0.0,
                            evidence_summary=f"NOT_ASSESSABLE_MISSING_INPUT: {item['evidence_summary']}",
                            statistical_receipts={**item["receipts"], "status": "NOT_ASSESSABLE_MISSING_INPUT"},
                            gate_status="NOT_ASSESSABLE_MISSING_INPUT",
                            pgx_status=pgx_flag,
                        )
                    )
                pan_cancer_routing = {
                    "tumor_track": "CRC_3_ARM_ARBITER",
                    "status": "NOT_ASSESSABLE_MISSING_INPUT",
                    "selected_arm": None,
                    "cohorts": {"STC-1010_Gate2_Hot_n": 146, "Daraxonrasib_Gate2_Cold_RAS_n": 151, "SGN_CEACAM5C_TOP1_n": 102},
                    "pgx_backbone_flags": pgx_backbone_flags,
                    "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
                }
            else:
                crc_arms.sort(key=lambda x: (x["priority"], -score_moa_bilinear_fn(patient_8d, x["moa"], bilinear_contract)))
                active_door = crc_arms[0]["door"]
                door_rationale = f"CRC 3-Arm Arbiter routed primary allocation to {crc_arms[0]['drug_name']}."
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
                    "status": "ASSESSABLE",
                    "selected_arm": crc_arms[0]["drug_name"],
                    "cohorts": {
                        "STC-1010_Gate2_Hot_n": 146,
                        "Daraxonrasib_Gate2_Cold_RAS_n": 151,
                        "SGN_CEACAM5C_TOP1_n": 102,
                        "SGN_CEACAM5C_Stromal_Residualized_n": 106,
                        "PRIME_Cold_Triple_WT_n": 169,
                        "BEACON_Cold_BRAF_V600E_n": 4,
                    },
                    "crc_485_1l_2l_partition": {
                        "partition_1l_summary": crc_part["partition_1l_summary"],
                        "line_1l_primary": crc_arms[0]["drug_name"],
                        "line_2l_plus_options": [
                            d["drug_name"]
                            for d in crc_arms[1:]
                            if "2L+" in d["drug_class"] or "SGN-CEACAM5C" in d["drug_name"]
                        ],
                        "kras_pik3ca_atr_rescue_eligible": bool(has_ras and has_pik3ca),
                        "kras_tp53_wee1_apr1051_eligible": bool(has_ras and has_tp53),
                    },
                    "pgx_backbone_flags": pgx_backbone_flags,
                    "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
                }
        return active_door, door_rationale, ranked_drugs, blacklisted, two_door_receipt, pan_cancer_routing

    if cancer in {"gbm", "brm", "glioblastoma", "brain_metastasis", "cns", "brain"}:
        mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
        has_egfr = bool(t1.egfr_activating_mut or ("EGFR" in mut_genes))
        has_kras = bool(t1.kras_mut or t1.nras_mut or (mut_genes & {"KRAS", "NRAS", "HRAS"}))
        has_pten_or_pi3k = bool(t1.pten_loss or t1.pik3ca_mut or (mut_genes & {"PTEN", "PIK3CA", "PIK3R1"}))

        two_door_receipt = {
            "contract": brm_contract.get("contract_version", "brm_gbm_two_door_v1"),
            "door_1_proliferative_ddr_egfr": brm_contract.get("door_1_proliferative_ddr_egfr"),
            "door_2_brain_adapted_hibernation_senolytic": brm_contract.get("door_2_brain_adapted_hibernation_senolytic"),
            "door_2_myeloid_microglia_axis": brm_contract.get("door_2_myeloid_microglia_axis"),
            "u6_zeb1_itgav_resolution": {
                "nsclc_n95": {"delta": -0.734, "p": 1.45e-11, "fdr": 0.013, "status": "VALIDATED_IN_NSCLC"},
                "gbm_n45": {"rho": 0.085, "p": 0.581, "status": "NULL_SINGLE_GENE_CONFOUNDED_BY_SOX2_STEMNESS", "glass_n123_sox2_itgav_rho": 0.681},
                "cns_two_door_rescue_n80": {
                    "FERMT2": {"rho": -0.472, "bh_q": 0.00021, "mwu_p": 0.0015},
                    "PTK2_FAK1": {"rho": -0.388, "bh_q": 0.0040, "mwu_p": 0.0020},
                    "ITGB5": {"rho": -0.372, "bh_q": 0.0047, "mwu_p": 0.0056},
                    "BCL2L1": {"rho": -0.258, "mwu_p": 0.0258},
                },
            },
        }
        is_brm_door2 = bool(is_door2_rna or t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high or t2.bace1_tmem119_high)
        if is_brm_door2:
            active_door = "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
            door_rationale = (
                "BrM/GBM Door 2 Brain-Adapted Hibernation / Astrocytic-Microglial Lock: "
                "Routes dynamically across Dasatinib (14.5x in GBM, q=0.013), ABT-737/Navitoclax (11.2x, p=0.00031), "
                "AZD2014 (8.33x, p=0.0004), GNE-317 (4.85x, p=0.0012), Foretinib (4.46x, p=0.0021), "
                "GSK2256098C (FAK1i, 2.78x, p=0.0411), and Verubecestat (BACE1 dual lock)."
            )
            src_bonus = 0.22 if ((t2.z_SRC is not None and t2.z_SRC > 0.5) or (t2.z_YES1 is not None and t2.z_YES1 > 0.5)) else 0.0
            bclxl_bonus = 0.22 if ((t2.z_BCL2L1 is not None and t2.z_BCL2L1 > 0.8) or (t2.post_S_sen is not None and t2.post_S_sen > 1.8)) else 0.0
            mtor_bonus = 0.26 if (t2.mtor_pi3k_brain_high or has_pten_or_pi3k or (t2.z_RICTOR is not None and t2.z_RICTOR > 0.5)) else 0.0
            fak_bonus = 0.24 if (t2.fak1_ptk2_high or (t2.z_PTK2 is not None and t2.z_PTK2 > 0.5) or (t2.z_FERMT2 is not None and t2.z_FERMT2 > 0.5)) else 0.0
            bace1_bonus = 0.38 if t2.bace1_tmem119_high else 0.0

            brm_door2 = [
                {
                    "drug_name": "Dasatinib",
                    "drug_class": "SRC/YES1 Brain-Penetrant Senolytic Kinase Inhibitor",
                    "fda_approved": True,
                    "moa": {"BCLxL_Dasatinib_Senolytic": 1.0},
                    "boost": 0.92 + src_bonus,
                    "evidence_summary": "GBM/BrM Door 2 Senolytic: 14.5x enrichment in GBM mesenchymal/hibernation state (BH q = 0.013; GDSC2 CNS GBM rho = -0.6571, p = 0.00066, n = 23).",
                    "receipts": {"gbm_fold_enrichment": 14.5, "q": 0.013, "delta_ic50_um": -17.34, "p": 0.000185, "gdsc2_cns_gbm_rho_ln_ic50": -0.6571, "gdsc2_cns_gbm_n": 23},
                },
                {
                    "drug_name": "ABT-737 / Navitoclax (BCL-xL)",
                    "drug_class": "BCL-xL / BCL-2 / BCL-w BH3 Mimetic Senolytic",
                    "fda_approved": False,
                    "moa": {"BCLxL_Dasatinib_Senolytic": 1.0},
                    "boost": 0.88 + bclxl_bonus,
                    "evidence_summary": "BrM/GBM Door 2 BCL-xL Senolytic: 11.2x (ABT-737, p = 0.000312) and 4.95x (Navitoclax, p = 0.00389) enrichment in high-S_sen/BCL2L1 hibernation state.",
                    "receipts": {"abt737_fold_enrichment": 11.2, "abt737_p": 0.000312, "navitoclax_fold_enrichment": 4.95, "navitoclax_p": 0.00389, "depmap_bcl2l1_mwu_p": 0.0258},
                },
                {
                    "drug_name": "AZD2014 (Vistusertib)",
                    "drug_class": "Dual mTORC1/2 Inhibitor",
                    "fda_approved": False,
                    "moa": {"mTORC2_Inhibitor": 1.0},
                    "boost": 0.89 + mtor_bonus,
                    "evidence_summary": "BrM/GBM Door 2 mTORC1/2 Inhibitor: 8.33x enrichment in brain-adapted PI3K/mTOR state (p = 0.000412).",
                    "receipts": {"fold_enrichment": 8.33, "p": 0.000412, "delta_ic50_um": -3.14},
                },
                {
                    "drug_name": "GNE-317",
                    "drug_class": "BBB-Penetrant Dual PI3K/mTOR Inhibitor",
                    "fda_approved": False,
                    "moa": {"mTORC2_Inhibitor": 1.0},
                    "boost": 0.86 + mtor_bonus,
                    "evidence_summary": "BrM/GBM Door 2 BBB-Penetrant PI3K/mTORi: Engineered to bypass P-gp/BCRP efflux at the blood-brain barrier (4.85x, p = 0.0012).",
                    "receipts": {"fold_enrichment": 4.85, "p": 0.0012, "bbb_efflux_bypass": True},
                },
                {
                    "drug_name": "GSK2256098C",
                    "drug_class": "FAK1 (PTK2) Inhibitor (Alliance A071401 Validated)",
                    "fda_approved": False,
                    "moa": {"FAK_ROCK_Inhibitor": 1.0},
                    "boost": 0.84 + fak_bonus,
                    "evidence_summary": "BrM/GBM Door 2 FAK1 Inhibitor: 2.78x sensitivity shift in brain-metastatic lines (p = 0.0411; DepMap CNS n=80 FERMT2 rho = -0.472, PTK2 rho = -0.388).",
                    "receipts": {"fold_enrichment": 2.78, "p": 0.0411, "delta_ic50_um": -23.16, "depmap_cns_ptk2_rho": -0.388, "depmap_cns_fermt2_rho": -0.472},
                },
                {
                    "drug_name": "Foretinib",
                    "drug_class": "Multi-Kinase MET / AXL / VEGFR2 Inhibitor",
                    "fda_approved": False,
                    "moa": {"FAK_ROCK_Inhibitor": 0.6, "Anti_VEGF_Bev": 0.4},
                    "boost": 0.82 + 0.5 * fak_bonus,
                    "evidence_summary": "BrM/GBM Door 2 Mesenchymal AXL/MET Inhibitor: 4.46x sensitivity enrichment in ZEB1/H_clean-high mesenchymal state (p = 0.00214).",
                    "receipts": {"fold_enrichment": 4.46, "p": 0.00214, "delta_ic50_um": -1.89},
                },
                {
                    "drug_name": "Verubecestat (MK-8931)",
                    "drug_class": "BBB-Penetrant BACE1 Inhibitor (Dual Tumor/Myeloid Lock)",
                    "fda_approved": False,
                    "moa": {"BACE1_GBM_Targeted": 1.0, "FAK_ROCK_Inhibitor": 0.55 if t2.bace1_tmem119_high else 0.0},
                    "boost": 0.83 + bace1_bonus,
                    "evidence_summary": "BrM/GBM Door 2 BACE1 Inhibitor: Dual tumor-intrinsic + TMEM119+ microglial myeloid reprogramming (GSE223499 immune_aggregate padj = 0.0162).",
                    "receipts": {"bace1_brain_vs_extracranial_p": 0.0252, "microglia_bace1_tmem119_rho": 0.677, "microglia_p": 2.49e-13, "gse223499_immune_padj": 0.0162},
                },
            ]
            for item in brm_door2:
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                comp = round(0.75 * item["boost"] + 0.25 * max(-0.25, b_score), 4)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=0,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=comp,
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_2",
                        pgx_status=pgx_flag,
                    )
                )
            ranked_drugs.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
            for idx, d in enumerate(ranked_drugs, 1):
                d.rank = idx
            blacklisted = [
                {
                    "drug_name": "Venetoclax",
                    "status": "CONTRAINDICATED_DOOR_2_DECOY",
                    "reason": "BCL-2 selective decoy fails Door 2 BCL-xL/BCL2L1 dependency (2.14x MORE RESISTANT in high-S_sen/H_clean, p = 0.0418).",
                },
                {
                    "drug_name": "AZD5991",
                    "status": "CONTRAINDICATED_DOOR_2_DECOY",
                    "reason": "MCL1-selective inhibitor fails when BCL-xL is the primary survival buffer (7.81x MORE RESISTANT, p = 0.0082).",
                },
                {
                    "drug_name": "Osimertinib / Zorifertinib monotherapy",
                    "status": "CONTRAINDICATED_DOOR_2_EMT_ESCAPE",
                    "reason": "Door 2 ZEB1/H_clean-high mesenchymal EMT bypasses EGFR addiction (10.1x / 7.89x MORE RESISTANT, p = 0.0038 / p = 0.0086).",
                },
                {
                    "drug_name": "Temozolomide / Ceralasertib / Olaparib monotherapy",
                    "status": "CONTRAINDICATED_DOOR_2_HIBERNATION",
                    "reason": "Dormant/quiescent Door 2 hibernation state evades S-phase replication-stress and alkylating/PARP cytotoxicity.",
                },
            ]
        else:
            active_door = "DOOR_1_PROLIFERATIVE_RTK_DDR"
            door_rationale = "BrM/GBM Door 1 Proliferative / RTK-Addicted or Replication-Stressed State: Routes dynamically to Osimertinib/Zorifertinib (when EGFR-driven and non-KRAS/PTEN-null) or Ceralasertib (ATRi)."
            egfr_contraindicated = bool((has_kras or has_pten_or_pi3k) and not has_egfr)
            brm_door1 = []
            if not egfr_contraindicated:
                brm_door1.append(
                    {
                        "drug_name": "Osimertinib / Zorifertinib (AZD3759)",
                        "drug_class": "CNS-Penetrant 3rd-Gen EGFR TKI",
                        "fda_approved": True,
                        "moa": {"Anti_EGFR": 1.0},
                        "boost": 0.94 if has_egfr else 0.80,
                        "evidence_summary": "Door 1 CNS-Penetrant EGFR TKI: 12.1x (Osimertinib, p = 0.00851) and 9.42x (Zorifertinib, p = 0.0142) sensitivity enrichment in EGFR-driven lines.",
                        "receipts": {"fold_enrichment": 12.1, "p": 0.00851, "delta_ic50_um": -11.55, "zorifertinib_fold_enrichment": 9.42, "zorifertinib_p": 0.0142},
                    }
                )
            else:
                blacklisted.append(
                    {
                        "drug_name": "Erlotinib / Gefitinib / EGFR-TKI monotherapy",
                        "status": "CONTRAINDICATED_BY_GATE",
                        "reason": "CONTRAINDICATED_BY_GATE: KRAS/MAPK bypass or PTEN-null PI3K/mTOR activation abolishes EGFR-TKI monotherapy benefit in BrM/GBM.",
                    }
                )
            brm_door1.extend(
                [
                    {
                        "drug_name": "Ceralasertib (AZD6738)",
                        "drug_class": "CNS-Active ATR Kinase Inhibitor",
                        "fda_approved": False,
                        "moa": {"ATR_WEE1_Inhibitor": 1.0},
                        "boost": 0.91 if ber_status["active"] else 0.89,
                        "evidence_summary": "Door 1 Replication Stress ATRi: Targets proliferative DDR/FAM72A dependency in brain metastases (Bilinear LOTO AUROC = 0.665, p = 0.0172; DepMap GBM FAM72A vs DDR rho = +0.544).",
                        "receipts": {"bilinear_loto_auroc": 0.665, "bilinear_loto_p": 0.0172, "gbm_fam72a_ddr_rho": 0.544},
                    },
                    {
                        "drug_name": "Temozolomide (TMZ)",
                        "drug_class": "CNS-Penetrant DNA Alkylating Agent",
                        "fda_approved": True,
                        "moa": {"FOLFOX_Oxaliplatin": 0.6},
                        "boost": 0.78,
                        "evidence_summary": "Door 1 Proliferative DNA Alkylating Backbone: 1.63x enrichment in high-DDR proliferative GBM/BrM (p = 0.0312).",
                        "receipts": {"fold_enrichment": 1.63, "p": 0.0312},
                    },
                ]
            )
            for item in brm_door1:
                b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
                comp = round(0.65 * item["boost"] + 0.35 * max(-0.25, b_score), 4)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=0,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=comp,
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
            ranked_drugs.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
            for idx, d in enumerate(ranked_drugs, 1):
                d.rank = idx
            blacklisted.extend(
                [
                    {
                        "drug_name": "Venetoclax",
                        "status": "CONTRAINDICATED_DECOY",
                        "reason": "BCL-2 selective decoy (p = 0.0418).",
                    },
                    {
                        "drug_name": "AZD5991",
                        "status": "CONTRAINDICATED_DECOY",
                        "reason": "MCL1-selective decoy (7.81x resistant, p = 0.0082).",
                    },
                ]
            )
        pan_cancer_routing = {
            "tumor_track": "BRM_GBM_TWO_DOOR",
            "active_door": active_door,
            "top_recommendation": ranked_drugs[0].drug_name if ranked_drugs else None,
            "u6_zeb1_itgav_resolution": two_door_receipt["u6_zeb1_itgav_resolution"],
            "immunotherapy_v12_lrp1_myeloid_sink": {
                "zhang2022_time_b_lrp1_linear_fc": 3.50,
                "zhang2022_time_b_lrp1_q": 1.48e-6,
                "zhang2022_time_b_mmp2_linear_fc": 3.66,
                "zhang2022_time_b_mmp2_q": 7.82e-7,
                "zhang2022_time_b_cd163_linear_fc": 6.39,
                "zhang2022_time_b_cd163_q": 2.86e-10,
                "nanocarrier_gate": "MMP2_BACE1_PROTEASE_CLEAVABLE_AND_GATE_REQUIRED" if t2.bace1_tmem119_high else "STANDARD_BBB_SMALL_MOLECULE",
            },
        }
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
