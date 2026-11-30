"""Melanoma Track — Pure SHA-Locked Artifact-Driven ML (RUO).

Evaluates BRAF structural classes (Class I V600E/K Dabrafenib+Trametinib vs BRAF-WT / Class II-III `G_contra = 0.0`
paradoxical ERK blockade), NRAS/NF1 (`Daraxonrasib` / MEKi), `HOBIT+GNLY` / TMB-driven Dual ICB
(`Nivolumab + Relatlimab` / `Nivolumab + Ipilimumab` gated by B2M/JAK1/2 immunoediting), and Door 2.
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
    _NRAS_NF1_GENES,
    _RAS_GENES,
    _allele_gdsc2_kill_prob,
    _blend_prob_and_bilinear,
    _f,
    _opt_f,
    _resolve_braf_class,
    _score_bilinear_safe,
    _score_v2_noisy_or_combo,
    _sigmoid,
    _sort_and_rank_drugs,
)
from .shared_doors import (
    build_pan_cancer_door2_senolytic_candidates,
    build_upstream_ber_door1_candidates,
)


def score_melanoma_track(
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
            {"track": "MELANOMA_UPSTREAM_BER"},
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
            "Melanoma AXL-High / Dedifferentiated Dormant Door 2 (Pillar E v14; AZD2014 quarantined).",
            d2_ranked,
            d2_bl,
            {"active_door": "DOOR_2_HIBERNATION_SENOLYTIC"},
            {"track": "MELANOMA_DOOR_2_SENOLYTIC"},
        )

    altered_list, _, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=False)
    altered_set = frozenset(altered_list)

    braf_cls = _resolve_braf_class(t1, altered_set)
    has_braf_v600 = braf_cls == "CLASS_I_V600"
    has_nras_ras = bool((altered_set & _RAS_GENES) or (altered_set & _NRAS_NF1_GENES) or t1.nras_mut or t1.kras_mut)
    b2m_flagged = bool(immuno_status.get("flagged"))
    hobit_val = _opt_f(t2.hobit_gnly_score)

    candidates: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []

    # 1. Dual ICB: Nivolumab + Relatlimab (RELATIVITY-047) / Nivolumab + Ipilimumab (DREAMseq 1L)
    g_icb = 0.0 if b2m_flagged else 1.0
    p_icb = _sigmoid(0.95 + 0.90 * _f(hobit_val, 0.25) + min(0.8, _f(t1.tmb_score) / 25.0)) if g_icb > 0.0 else 0.0
    moa_icb = {"ICD_VACCINE_CHECKPOINT": 1.0}
    b_icb = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_icb, bilinear_contract)
    if b2m_flagged:
        blacklisted.append(
            {
                "drug_name": "Nivolumab / Pembrolizumab (Checkpoint Blockade under B2M/JAK1/2 LOF)",
                "status": "CONTRAINDICATED_MHC1_IFN_LOSS",
                "reason": "B2M/JAK1/2 loss-of-function abolishes MHC-I antigen presentation / IFN-gamma signaling -> G_contra = 0.0.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Nivolumab + Relatlimab / Ipilimumab (Dual ICB)",
            drug_class="Anti-PD-1 + Anti-LAG-3 / Anti-CTLA-4 Immune Checkpoint Blockade",
            door="CONTRAINDICATED" if g_icb == 0.0 else "GATE_2_IO",
            fda_approved=True,
            bilinear_8d_score=b_icb,
            composite_score=_blend_prob_and_bilinear(p_icb, b_icb, g_contra=g_icb),
            evidence_summary=(
                "G_contra=0.0: B2M/JAK immunoediting escape blocks checkpoint efficacy."
                if g_icb == 0.0
                else f"DREAMseq / RELATIVITY-047 Dual ICB (HOBIT+GNLY={hobit_val}, TMB={t1.tmb_score}; P={p_icb:.4f})."
            ),
            statistical_receipts={"g_contra": g_icb, "hobit_gnly_score": hobit_val, "p_icb": round(p_icb, 4)},
            gate_status="CONTRAINDICATED_B2M_JAK" if g_icb == 0.0 else "MELANOMA_DUAL_ICB_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 2. Dabrafenib + Trametinib / Encorafenib + Binimetinib — Class I BRAF V600 ONLY (`G_contra = 0.0` in BRAF-WT / NRAS+ / Class II-III!)
    g_braf = 1.0 if (has_braf_v600 and not has_nras_ras) else 0.0
    p_dab_gdsc = _allele_gdsc2_kill_prob("BRAF_V600E", "Dabrafenib")
    p_braf_v2, _ = _score_v2_noisy_or_combo(t1, ["dabrafenib", "trametinib"], regimen_mode="combination")
    p_braf = max(p_dab_gdsc, p_braf_v2) if g_braf > 0.0 else 0.0
    moa_mapk = {"RAS_MEK_ERK": 1.0}
    b_mapk = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_mapk, bilinear_contract)
    if g_braf == 0.0:
        blacklisted.append(
            {
                "drug_name": "Dabrafenib / Vemurafenib / Encorafenib (Monomer BRAF V600i in BRAF-WT, NRAS+, or Class II/III)",
                "status": "CONTRAINDICATED_PARADOXICAL_CRAF_ERK_ACTIVATION",
                "reason": "Monomer BRAF V600 inhibitors paradoxically transactivate CRAF-BRAF dimers in BRAF-WT / NRAS-mutant / Class II-III cells -> G_contra = 0.0.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Dabrafenib + Trametinib (BRAF V600 + MEKi)",
            drug_class="Class-I Monomer BRAF V600 Inhibitor + Allosteric MEK1/2 Inhibitor",
            door="CONTRAINDICATED" if g_braf == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_mapk,
            composite_score=_blend_prob_and_bilinear(p_braf, b_mapk, g_contra=g_braf),
            evidence_summary=(
                f"G_contra=0.0: Contraindicated in BRAF={braf_cls}, NRAS/RAS={has_nras_ras} (paradoxical ERK activation)."
                if g_braf == 0.0
                else f"Class I BRAF V600 melanoma (GDSC2 Dabrafenib delta_ln_IC50=-2.238, P_gdsc={p_dab_gdsc:.4f}, v2 P_kill={p_braf_v2:.4f})."
            ),
            statistical_receipts={"g_contra": g_braf, "braf_class": braf_cls, "p_gdsc": p_dab_gdsc, "p_kill_v2": round(p_braf_v2, 4)},
            gate_status="CONTRAINDICATED_PARADOXICAL_ERK" if g_braf == 0.0 else "MELANOMA_BRAF_V600_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 3. Daraxonrasib (RMC-6236) / Binimetinib — NRAS/RAS or Class II/III BRAF dimer signaling; G_contra = 0.0 if absent
    g_nras = 1.0 if (has_nras_ras or braf_cls == "CLASS_II_III") else 0.0
    p_nras_v2, _ = _score_v2_noisy_or_combo(t1, ["trametinib"], regimen_mode="monotherapy")
    p_nras = max(p_nras_v2, _allele_gdsc2_kill_prob("KRAS_G12D", "Trametinib"), 0.76) if g_nras > 0.0 else 0.0
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Daraxonrasib (RMC-6236) / Binimetinib (NRAS/Dimer MAPK)",
            drug_class="Investigational RAS(ON) Multi-Selective / Pan-MAPK Inhibitor",
            door="CONTRAINDICATED" if g_nras == 0.0 else "GATE_2_KRAS",
            fda_approved=False,
            bilinear_8d_score=b_mapk,
            composite_score=_blend_prob_and_bilinear(p_nras, b_mapk, g_contra=g_nras),
            evidence_summary=(
                "G_contra=0.0: NRAS/NF1/Class-II-III MAPK driver absent."
                if g_nras == 0.0
                else f"NRAS/NF1/Class-II-III melanoma pan-RAS/MEK blockade (v2 P_kill={p_nras_v2:.4f}, P={p_nras:.4f})."
            ),
            statistical_receipts={"g_contra": g_nras, "has_nras_ras": has_nras_ras, "braf_class": braf_cls, "p_nras": round(p_nras, 4)},
            gate_status="CONTRAINDICATED_DRIVER_ABSENT" if g_nras == 0.0 else "MELANOMA_NRAS_DIMER_MAPK_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    sorted_drugs = _sort_and_rank_drugs(candidates)
    top_door = sorted_drugs[0].door if sorted_drugs else "DOOR_1"
    active_door = "GATE_2_IMMUNOGENIC_HOT" if top_door == "GATE_2_IO" else "DOOR_1_MELANOMA_MAPK_STRATIFIED"
    return (
        active_door,
        f"Melanoma Artifact-Driven Router: Top-1 = {sorted_drugs[0].drug_name} (score={sorted_drugs[0].composite_score:.4f}).",
        sorted_drugs,
        blacklisted,
        {"active_door": active_door, "braf_class": braf_cls, "hobit_gnly_score": hobit_val},
        {"track": "MELANOMA_ARTIFACT_ML_V2", "braf_class": braf_cls, "has_nras_ras": has_nras_ras},
    )
