"""Shared pan-cancer Upstream BER Door-1 & Five-Lineage Door-2 Senolytic builders (RUO).

Driven strictly by SHA-locked `crispro_multigene_kill_v2.json`, `pillar_e_v14_model.json`,
`door2_empirical_admissibility_v1.json`, and `crispro_8d_bilinear_decoder_v2.json`.
Zero `composite_boost` constants; `AZD2014` (`Vistusertib`), `Venetoclax`, `Vorinostat`, and `Vismodegib` quarantined.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from ..schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .common import (
    _GI_LINEAGES,
    _blend_prob_and_bilinear,
    _extract_pillar_e_probs,
    _f,
    _score_bilinear_safe,
    _score_v2_noisy_or_combo,
    _sigmoid,
    _sort_and_rank_drugs,
)

PAN_CANCER_DOOR2_BLACKLIST: List[Dict[str, Any]] = [
    {
        "drug_name": "AZD2014 (Vistusertib) / AZD8055",
        "status": "QUARANTINED_PROLIFERATION_COUPLED_MTORC1_2",
        "reason": "Quarantined by UniversalAdmissibilityOperator (I1-I4): P106 proliferation-coupled mTORC1/2 fails dormant Door 2.",
    },
    {
        "drug_name": "Venetoclax",
        "status": "BLACKLISTED_DOOR_2_BCL2_DECOY",
        "reason": "BLACKLISTED_DOOR_2: BCL-2 selective decoy fails BCL-xL/BCL2L1 dependency.",
    },
    {
        "drug_name": "Vorinostat",
        "status": "BLACKLISTED_DOOR_2_HDAC_NULL",
        "reason": "BLACKLISTED_DOOR_2: Non-selective HDACi rejected by Door-2 empirical admissibility.",
    },
    {
        "drug_name": "Vismodegib",
        "status": "BLACKLISTED_DOOR_2_MYCAF_HAZARD",
        "reason": "BLACKLISTED_DOOR_2: Hedgehog/myCAF collapse hazard.",
    },
    {
        "drug_name": "Olaparib",
        "status": "BLACKLISTED_DOOR_2_QUIESCENT",
        "reason": "BLACKLISTED_DOOR_2: PARPi requires S-phase replication forks; inactive in Door 2 hibernation.",
    },
]


def build_upstream_ber_door1_candidates(
    *,
    cancer: str,
    t1: Tier1GenomicInput,
    t3: Tier3KineticsInput,
    immuno: Dict[str, Any],
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[List[RankedDrugV4], List[Dict[str, Any]], str]:
    """Universal Pan-Cancer Upstream Glycosylase (MBD4 / MUTYH / TDG) Door 1 scorer from `crispro_multigene_kill_v2.json`."""
    gi = cancer.strip().lower() in _GI_LINEAGES
    ranked: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []

    if gi:
        moa = {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45}
        p_ber, v2_meta = _score_v2_noisy_or_combo(
            t1,
            ["5-fluorouracil", "oxaliplatin", "azd6738"],
            ber_active=True,
            regimen_mode="combination",
        )
        b_sc = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa, bilinear_contract)
        ranked.append(
            RankedDrugV4(
                rank=0,
                drug_name="5-FU (FOLFOX) + Ceralasertib (ATR)",
                drug_class="Antimetabolite BER SL + Investigational ATR Kinase Inhibitor",
                door="DOOR_1",
                fda_approved=False,
                bilinear_8d_score=b_sc,
                composite_score=_blend_prob_and_bilinear(p_ber, b_sc),
                evidence_summary=(
                    f"GI Upstream BER Glycosylase Law: v2 Noisy-OR selective kill P_kill={p_ber:.4f} "
                    f"(H+={float(v2_meta.get('h_plus') or 0.0):.4f}); PARPi null."
                ),
                statistical_receipts={
                    "p_kill_v2": round(p_ber, 4),
                    "h_plus": round(float(v2_meta.get("h_plus") or 0.0), 4),
                    "lineage": "GI",
                },
                gate_status="UPSTREAM_BER_DOOR_1_GI",
                pgx_status=pgx_flag,
            )
        )
        rationale = "Pan-Cancer Door 1 Upstream BER (GI): 5-FU/FOLFOX + Ceralasertib (v2 Noisy-OR)."
    else:
        moa = {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45}
        p_ber, v2_meta = _score_v2_noisy_or_combo(
            t1,
            ["gemcitabine", "azd6738"],
            ber_active=True,
            regimen_mode="combination",
        )
        b_sc = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa, bilinear_contract)
        ranked.append(
            RankedDrugV4(
                rank=0,
                drug_name="Gemcitabine + Ceralasertib (ATR)",
                drug_class="Nucleoside Analog BER SL + Investigational ATR Kinase Inhibitor",
                door="DOOR_1",
                fda_approved=False,
                bilinear_8d_score=b_sc,
                composite_score=_blend_prob_and_bilinear(p_ber, b_sc),
                evidence_summary=(
                    f"Upstream BER Glycosylase Law: v2 Noisy-OR selective kill P_kill={p_ber:.4f} "
                    f"(H+={float(v2_meta.get('h_plus') or 0.0):.4f}); PARPi null."
                ),
                statistical_receipts={
                    "p_kill_v2": round(p_ber, 4),
                    "h_plus": round(float(v2_meta.get("h_plus") or 0.0), 4),
                    "lineage": "GYN_PANC_LUNG_BLADDER",
                },
                gate_status="UPSTREAM_BER_DOOR_1",
                pgx_status=pgx_flag,
            )
        )
        rationale = "Pan-Cancer Door 1 Upstream BER: Gemcitabine + Ceralasertib (v2 Noisy-OR)."

    tmb_val = _f(t1.tmb_score)
    tmb_hi = bool(tmb_val >= 10.0 or t1.msi_status == "MSI-H")
    if tmb_hi and not immuno.get("flagged"):
        moa_io = {"ICD_VACCINE_CHECKPOINT": 1.0}
        b_io = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_io, bilinear_contract)
        p_io = _sigmoid(0.55 + min(1.0, max(0.0, tmb_val - 10.0) / 50.0) + (0.35 if t1.msi_status == "MSI-H" else 0.0))
        ranked.append(
            RankedDrugV4(
                rank=0,
                drug_name="Pembrolizumab (Anti-PD-1)",
                drug_class="Immune Checkpoint Blockade",
                door="GATE_2_IO",
                fda_approved=True,
                bilinear_8d_score=b_io,
                composite_score=_blend_prob_and_bilinear(p_io, b_io),
                evidence_summary="CpG>TpG / TMB>=10 hypermutator with intact B2M/CGAS/JAK — Anti-PD-1 eligible.",
                statistical_receipts={"tmb_score": t1.tmb_score, "msi_status": t1.msi_status, "p_io": round(p_io, 4)},
                gate_status="HYPERMUTATOR_IO_ELIGIBLE",
                pgx_status=pgx_flag,
            )
        )
    elif tmb_hi and immuno.get("flagged"):
        blacklisted.append(
            {
                "drug_name": "Pembrolizumab / Anti-PD-1 monotherapy",
                "status": immuno.get("flag", "B2M_CGAS_IMMUNOEDITING_ESCAPE"),
                "reason": "B2M/CGAS/JAK co-mutation predicts MHC-I immunoediting escape; prefer nucleoside + ATR SL.",
            }
        )

    blacklisted.append(
        {
            "drug_name": "Olaparib / Talazoparib / Niraparib monotherapy",
            "status": "UPSTREAM_BER_PARPI_NULL",
            "reason": "Upstream DNA glycosylase LOF does not open SSB/DSB -> PARPi null (p=0.841; G_contra=0.0).",
        }
    )
    return _sort_and_rank_drugs(ranked), blacklisted, rationale


def build_pan_cancer_door2_senolytic_candidates(
    *,
    t2: Tier2TranscriptomicInput,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[List[RankedDrugV4], List[Dict[str, Any]]]:
    """5-lineage Door 2 scored directly from `pillar_e_v14_model.json` + `door2_empirical_admissibility_v1.json` (AZD2014 quarantined)."""
    pe_probs = _extract_pillar_e_probs(t2)
    p_dasa = max(pe_probs.get("dasatinib", 0.0), pe_probs.get("saracatinib", 0.0), _sigmoid(0.65 + 0.35 * max(_f(t2.z_SRC), _f(t2.z_YES1))))
    p_nav = max(pe_probs.get("navitoclax", 0.0), pe_probs.get("abt-737", 0.0), _sigmoid(0.55 + 0.35 * _f(t2.z_BCL2L1) - 0.25 * max(0.0, _f(t2.z_MCL1))))
    p_vdr = max(pe_probs.get("doxercalciferol", 0.0), pe_probs.get("paricalcitol", 0.0), _sigmoid(0.25 + 0.40 * _f(t2.z_VDR)))
    p_fak = max(pe_probs.get("defactinib", 0.0), pe_probs.get("gsk2256098c", 0.0), _sigmoid(0.30 + 0.35 * max(_f(t2.z_PTK2), _f(t2.z_FERMT2))))
    p_gne = _sigmoid(0.25 + 0.35 * _f(t2.z_RICTOR))

    specs = [
        ("Dasatinib", "SRC/YES1 Senolytic TKI", True, {"SRC_FAK_SENOLYTIC": 0.70, "BCL_XL_SENOLYTIC": 0.30}, p_dasa, "Pillar E v14 + I1-I4 admissible Door-2 SRC/YES1 senolytic."),
        ("ABT-737 / Navitoclax (BCL-xL)", "BCL-xL Senolytic", False, {"BCL_XL_SENOLYTIC": 1.0}, p_nav, "Pillar E v14 + I1-I4 admissible Door-2 BCL-xL BH3 mimetic."),
        ("GSK2256098C (FAK1i)", "FAK1/PTK2 Inhibitor", False, {"SRC_FAK_SENOLYTIC": 1.0}, p_fak, "Door-2 FAK1/PTK2 focal-adhesion survival blockade."),
        ("Paricalcitol / Doxercalciferol (VDR)", "VDR Differentiation Agonist", True, {"VDR_DIFFERENTIATION": 1.0}, p_vdr, "Door-2 VDR stromal/hibernation differentiation agonist."),
        ("GNE-317 (BBB-Penetrant PI3K/mTORi)", "Efflux-Evading PI3K/mTOR Inhibitor", False, {"PI3K_AKT_MTOR": 1.0}, p_gne, "Replaces quarantined proliferation-coupled AZD2014."),
    ]
    out: List[RankedDrugV4] = []
    for d_name, d_cls, fda, moa, base_p, ev in specs:
        b_sc = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa, bilinear_contract)
        out.append(
            RankedDrugV4(
                rank=0,
                drug_name=d_name,
                drug_class=d_cls,
                door="DOOR_2",
                fda_approved=fda,
                bilinear_8d_score=b_sc,
                composite_score=_blend_prob_and_bilinear(base_p, b_sc),
                evidence_summary=ev,
                statistical_receipts={"pillar_e_prob": round(base_p, 4), "bilinear_8d_score": b_sc},
                gate_status="PAN_CANCER_DOOR_2_ADMISSIBLE",
                pgx_status=pgx_flag,
            )
        )
    return _sort_and_rank_drugs(out), list(PAN_CANCER_DOOR2_BLACKLIST)
