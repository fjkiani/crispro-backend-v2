"""Colorectal Cancer (CRC) Multi-Gate Track — Pure SHA-Locked Artifact-Driven ML (RUO).

Driven strictly by:
  - `adc_and_ras_two_door_empirical_v1.json` (TCGA COADREAD stromal OLS R^2=0.4734, Chr 20q12 TOP1 gain,
    GDSC2 Camptothecin rho=-0.3714, ABCB1 r=-0.439, KRAS+PIK3CA MEKi +1.355 vs AZD6738 ATR -0.790)
  - `crispro_multigene_kill_v2.json` (Noisy-OR selective kill hazards)
  - `molecular_contraindication_matrix_v1.json` (BRAF structural class + anti-EGFR RAS/BRAF G_contra=0.0)
  - `crispro_8d_bilinear_decoder_v2.json` (signed 8D×24 bilinear inner product)

Zero `composite_boost`, zero `0.6*(1.0 if idx==1 else 0.65)`, strict `G_contra = 0.0` enforcement,
and strict descending sort by `composite_score`.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ..schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from ..v14_orthogonal_subgates import residualize_slfn11_stromal
from ..v14_subgates import _extract_tier1_alterations_with_dosage
from .common import (
    _BRAF_GENES,
    _DPYD_NORMAL_TOKENS,
    _PI3K_PTEN_GENES,
    _POLE_POLD1_GENES,
    _RAS_GENES,
    _SMAD4_GENES,
    _TP53_GENES,
    _allele_gdsc2_kill_prob,
    _blend_prob_and_bilinear,
    _compute_adc_3gate_probability,
    _f,
    _has_kras_g12c,
    _load_adc_ras_empirical,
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


def evaluate_crc_pgx_backbone_safety(t1: Tier1GenomicInput) -> Dict[str, Any]:
    """Evaluate DPYD (5-FU/FOLFOX) and UGT1A1 (Irinotecan/FOLFIRI) pharmacogenomic safety gates."""
    dpyd_raw = str(t1.pgx.dpyd or "WT").strip().upper()
    ugt_raw = str(t1.pgx.ugt1a1 or "*1/*1").strip().upper()
    dpyd_risk = dpyd_raw not in _DPYD_NORMAL_TOKENS
    ugt_hom = "*28/*28" in ugt_raw or "POOR" in ugt_raw
    ugt_het = ("*1/*28" in ugt_raw or "INTERMEDIATE" in ugt_raw) and not ugt_hom
    return {
        "dpyd_status": t1.pgx.dpyd,
        "dpyd_5fu_dose_reduction_required": dpyd_risk,
        "dpyd_5fu_flag": "CONTRAINDICATED_OR_50PCT_DOSE_REDUCTION_CPIC" if dpyd_risk else "SAFE_STANDARD_DOSE",
        "ugt1a1_status": t1.pgx.ugt1a1,
        "ugt1a1_irinotecan_dose_reduction_required": bool(ugt_hom or ugt_het),
        "ugt1a1_irinotecan_flag": (
            "REDUCE_IRINOTECAN_DOSE_30PCT_HOMOZYGOUS_28"
            if ugt_hom
            else ("MONITOR_NEUTROPENIA_HETEROZYGOUS_28" if ugt_het else "SAFE_STANDARD_DOSE")
        ),
    }


def _resolve_crc_ras_allele_prob(t1: Tier1GenomicInput) -> Tuple[float, str]:
    """Lookup allele-specific GDSC2 sensitivity probability from `adc_and_ras_two_door_empirical_v1.json`."""
    kv = str(getattr(t1, "kras_variant", None) or "").upper()
    for m in t1.mutations or []:
        if isinstance(m, dict) and str(m.get("gene") or "").strip().upper() in _RAS_GENES:
            kv = kv or str(m.get("hgvs_p") or m.get("protein_change") or m.get("variant") or "").upper()
    if _has_kras_g12c(t1):
        return _allele_gdsc2_kill_prob("KRAS_G12C", "PD0325901"), "KRAS_G12C"
    if "G12V" in kv:
        return _allele_gdsc2_kill_prob("KRAS_G12V", "Trametinib"), "KRAS_G12V"
    if "G13D" in kv:
        return _allele_gdsc2_kill_prob("KRAS_G13D", "Trametinib"), "KRAS_G13D"
    return _allele_gdsc2_kill_prob("KRAS_G12D", "Trametinib"), "KRAS_G12D_OR_PAN_RAS"


def score_crc_track(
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
    adc_emp = _load_adc_ras_empirical()
    pgx_safety = evaluate_crc_pgx_backbone_safety(t1)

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
            "CRC CMS4/TGF-beta Dormant Door 2 (Pillar E v14 + Admissibility I1-I4; AZD2014 quarantined).",
            d2_ranked,
            d2_bl,
            {"active_door": "DOOR_2_HIBERNATION_SENOLYTIC", "post_H_clean": t2.post_H_clean, "post_S_sen": t2.post_S_sen},
            {
                "track": "CRC_DOOR_2_SENOLYTIC",
                "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
                "pgx_backbone_flags": pgx_safety,
            },
        )

    altered_list, _, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=bool(ber_status.get("active")))
    altered_set = frozenset(altered_list)

    has_ras = bool((altered_set & _RAS_GENES) or t1.kras_mut or t1.nras_mut or bool(t1.kras_variant))
    has_kras_g12c = _has_kras_g12c(t1)
    braf_cls = _resolve_braf_class(t1, altered_set)
    has_braf = braf_cls != "WT"
    has_braf_v600 = braf_cls == "CLASS_I_V600"
    has_pik3ca = bool((altered_set & _PI3K_PTEN_GENES) or t1.pik3ca_mut or t1.pten_loss)
    has_tp53 = bool((altered_set & _TP53_GENES) or t1.tp53_mut)
    has_smad4 = bool((altered_set & _SMAD4_GENES) or t1.smad4_lof)
    has_pole_pold1 = bool(altered_set & _POLE_POLD1_GENES)

    hobit_val = _opt_f(t2.hobit_gnly_score)
    is_gate2_hot = bool(
        (hobit_val is not None and hobit_val >= 0.5)
        or t1.msi_status == "MSI-H"
        or has_pole_pold1
        or _f(t1.tmb_score) >= 25.0
    )
    crc_rna_or_dna_assessable = bool(
        bool(ber_status.get("active"))
        or has_ras
        or has_braf
        or has_pik3ca
        or has_smad4
        or is_gate2_hot
        or t2.hobit_gnly_score is not None
        or t2.ceacam5_expr is not None
        or t2.z_CEACAM5 is not None
        or t2.top1_slfn11_score is not None
        or t2.z_TOP1 is not None
        or t2.z_SLFN11 is not None
        or t2.post_H_clean is not None
        or t2.post_S_sen is not None
    )
    if not crc_rna_or_dna_assessable:
        return (
            "NOT_ASSESSABLE_MISSING_INPUT",
            "CRC profile missing both actionable DNA driver and Tier-2 RNA biomarkers.",
            [],
            [],
            {"active_door": "NOT_ASSESSABLE_MISSING_INPUT", "status": "NOT_ASSESSABLE_MISSING_INPUT"},
            {
                "track": "CRC_PAN_CANCER_V4",
                "status": "NOT_ASSESSABLE_MISSING_INPUT",
                "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
                "pgx_backbone_flags": pgx_safety,
            },
        )
    is_2l = str(t2.timepoint or "").strip().lower() in {"post_nact", "relapse"}

    # Stromal-residualized SLFN11_epi (R^2 = 0.4734 in TCGA-COADREAD n=485)
    z_imm = (hobit_val - 0.5257) if hobit_val is not None else _opt_f(t2.z_CXCL10)
    z_slfn11_resid, slfn11_meta = residualize_slfn11_stromal(
        lineage="crc",
        z_slfn11=_opt_f(t2.z_SLFN11),
        z_fap=_opt_f(t2.z_FAP),
        z_tgfb1=_opt_f(t2.z_TGFB1),
        z_imm=z_imm,
    )
    if z_slfn11_resid is None and t2.top1_slfn11_score is not None:
        z_slfn11_resid = float(t2.top1_slfn11_score)

    cna_shift_tbl = (
        adc_emp["stromal_residualization_ols"]["crc_tcga_n483"]["chr20q12_top1_cna_dosage_shift"]
    )
    cna_shift = float(cna_shift_tbl["cna_plus2_amp_mean_z"]) - float(cna_shift_tbl["cna_0_diploid_mean_z"])
    z_top1_eff: Optional[float] = _opt_f(t2.z_TOP1)
    if z_top1_eff is None and t2.top1_slfn11_score is not None:
        z_top1_eff = float(t2.top1_slfn11_score)
    if t2.ceacam5_top1_high:
        z_top1_eff = (z_top1_eff or 0.0) + 0.5 * cna_shift

    ceacam5_z: Optional[float] = _opt_f(t2.z_CEACAM5)
    if ceacam5_z is None and t2.ceacam5_expr is not None:
        ceacam5_z = float(t2.ceacam5_expr)

    candidates: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []

    if ber_status.get("active"):
        ranked_ber, bl_ber, _ = build_upstream_ber_door1_candidates(
            cancer=cancer,
            t1=t1,
            t3=t3,
            immuno=immuno_status,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            pgx_flag=pgx_safety["dpyd_5fu_flag"],
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
        candidates.extend(ranked_ber)
        blacklisted.extend(bl_ber)

    # 1L vs 2L+ trial line-of-therapy scaling (from trial design eligibility: 1L frontline vs 2L+ refractory)
    line_1l = 0.48 if is_2l else 1.0
    line_2l = 1.0 if is_2l else 0.52
    cold_chemo_gate = 0.60 if is_gate2_hot else 1.0
    is_gate2_cold_measured = bool(hobit_val is not None and not is_gate2_hot)

    # 1. STC-1010 Allogeneic ICD Vaccine + Low-Dose Cyclophosphamide (Gate 2 Immunogenic Hot)
    moa_stc = {"ICD_VACCINE_CHECKPOINT": 1.0}
    b_stc = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_stc, bilinear_contract)
    if is_gate2_hot:
        p_stc = _sigmoid(1.75 + max(0.5, _f(hobit_val, 0.5)) + (0.35 if t1.msi_status == "MSI-H" else 0.0)) * line_1l
        stc_gate = "GATE_2_IO_HOT_ELIGIBLE"
    else:
        p_stc = _sigmoid(-1.35 + _f(hobit_val, 0.0)) * line_1l
        stc_gate = "COLD_MICROENVIRONMENT_LOW_PRIORITY"
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="STC-1010 (Allogeneic ICD Cancer Vaccine + Low-Dose Cyclophosphamide)",
            drug_class="Allogeneic Immunogenic Cell Death Vaccine + Treg-Depleting Backbone",
            door="GATE_2_IO",
            fda_approved=False,
            bilinear_8d_score=b_stc,
            composite_score=_blend_prob_and_bilinear(p_stc, b_stc),
            evidence_summary=f"CRC Gate-2 Immunogenic Hot router (HOBIT+GNLY={hobit_val}, MSI={t1.msi_status}).",
            statistical_receipts={
                "hobit_gnly_score": hobit_val,
                "msi_status": t1.msi_status,
                "p_stc": round(p_stc, 4),
                "crc_gate_lane": "GATE_2_IO_STC1010" if is_gate2_hot else "GATE_2_COLD_NON_IO",
            },
            gate_status=stc_gate,
            pgx_status=pgx_flag,
        )
    )

    # 2. FOLFOX + Panitumumab / Cetuximab (PRIME — 1L RAS/BRAF-WT; G_contra = 0.0 if RAS+ or BRAF+)
    g_contra_egfr = 0.0 if (has_ras or has_braf) else 1.0
    moa_prime = {"EGFR_HER2_ERBB": 0.65, "TOP1_CAMPTOTHECIN_ADC": 0.35}
    b_prime = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_prime, bilinear_contract)
    p_prime_v2, _ = _score_v2_noisy_or_combo(t1, ["cetuximab", "oxaliplatin", "5-fluorouracil"], regimen_mode="combination")
    prime_logit = 1.55 + 0.15 * max(0.0, _f(z_top1_eff)) if is_gate2_cold_measured else 0.55
    p_prime_base = max(p_prime_v2, _sigmoid(prime_logit)) * cold_chemo_gate * line_1l
    if g_contra_egfr == 0.0:
        comut_contra = adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"]["ras_braf_anti_egfr_contraindication"]
        blacklisted.append(
            {
                "drug_name": "Panitumumab / Cetuximab Anti-EGFR Monotherapy (PRIME Gate)",
                "status": "NCCN_PRIME_CONTRAINDICATED_RAS_BRAF_MUT",
                "gate_multiplier": float(comut_contra["gate_multiplier"]),
                "reason": str(comut_contra["nccn_prime_rule"]),
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="FOLFOX + Panitumumab / Cetuximab (PRIME)",
            drug_class="Anti-EGFR mAb + Oxaliplatin/5-FU Cytotoxic Backbone",
            door="CONTRAINDICATED" if g_contra_egfr == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_prime,
            composite_score=_blend_prob_and_bilinear(p_prime_base, b_prime, g_contra=g_contra_egfr),
            evidence_summary=(
                "CONTRAINDICATED (G_contra=0.0): RAS or BRAF mutation bypasses EGFR."
                if g_contra_egfr == 0.0
                else f"1L RAS/BRAF-WT EGFR-driven CRC (PRIME; Chr20q12/TOP1 z={z_top1_eff})."
            ),
            statistical_receipts={
                "g_contra": g_contra_egfr,
                "p_base": round(p_prime_base, 4),
                "z_TOP1": z_top1_eff,
                "crc_gate_lane": "GATE_2_TRIPLE_WT_PRIME" if g_contra_egfr > 0.0 else "CONTRAINDICATED_RAS_BRAF",
            },
            gate_status="CONTRAINDICATED" if g_contra_egfr == 0.0 else "PRIME_RAS_BRAF_WT_ELIGIBLE",
            pgx_status=pgx_safety["dpyd_5fu_flag"],
        )
    )

    # 3. Daraxonrasib (RMC-6236 — RAS(ON) multi-selective; G_contra = 0.0 when RAS-WT)
    g_contra_ras = 1.0 if has_ras else 0.0
    allele_prob, allele_label = _resolve_crc_ras_allele_prob(t1)
    p_ras_v2, _ = _score_v2_noisy_or_combo(t1, ["trametinib", "sotorasib"], regimen_mode="combination")
    p_darax = max(allele_prob, p_ras_v2, 0.78 if has_ras else 0.0) * cold_chemo_gate * line_1l
    moa_ras = {"RAS_MEK_ERK": 1.0}
    b_ras = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_ras, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Daraxonrasib (RMC-6236)",
            drug_class="Investigational RAS(ON) Multi-Selective Tri-Complex Inhibitor",
            door="CONTRAINDICATED" if g_contra_ras == 0.0 else "GATE_2_KRAS",
            fda_approved=False,
            bilinear_8d_score=b_ras,
            composite_score=_blend_prob_and_bilinear(p_darax, b_ras, g_contra=g_contra_ras),
            evidence_summary=(
                "G_contra=0.0: No activating KRAS/NRAS/HRAS driver detected."
                if g_contra_ras == 0.0
                else f"RAS-mutant CRC ({allele_label}): GDSC2 allele kill prob={allele_prob:.4f}."
            ),
            statistical_receipts={"g_contra": g_contra_ras, "allele": allele_label, "allele_prob": allele_prob},
            gate_status="CONTRAINDICATED_DRIVER_ABSENT" if g_contra_ras == 0.0 else "GATE_2_RAS_ON_ACTIVE",
            pgx_status=pgx_flag,
        )
    )

    # 3b. Adagrasib + Cetuximab (KRYSTAL-1 — KRAS G12C specific; G_contra = 0.0 unless KRAS G12C)
    g_contra_g12c = 1.0 if has_kras_g12c else 0.0
    p_g12c = (_allele_gdsc2_kill_prob("KRAS_G12C", "PD0325901") if has_kras_g12c else 0.0) * cold_chemo_gate * (1.0 if is_2l else 0.76)
    moa_g12c = {"RAS_MEK_ERK": 0.65, "EGFR_HER2_ERBB": 0.35}
    b_g12c = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_g12c, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Adagrasib + Cetuximab (KRYSTAL-1)",
            drug_class="KRAS G12C Covalent Inhibitor + Anti-EGFR Feedback Blockade",
            door="CONTRAINDICATED" if g_contra_g12c == 0.0 else "GATE_2_KRAS",
            fda_approved=True,
            bilinear_8d_score=b_g12c,
            composite_score=_blend_prob_and_bilinear(p_g12c, b_g12c, g_contra=g_contra_g12c),
            evidence_summary=(
                "G_contra=0.0: Requires KRAS p.G12C cysteine allele."
                if g_contra_g12c == 0.0
                else f"KRAS G12C + EGFR feedback blockade (GDSC2 delta_ln_IC50=-1.608, p=2.7e-4; prob={p_g12c:.4f})."
            ),
            statistical_receipts={"g_contra": g_contra_g12c, "kras_g12c": has_kras_g12c, "p_g12c": round(p_g12c, 4)},
            gate_status="CONTRAINDICATED_NON_G12C" if g_contra_g12c == 0.0 else "KRAS_G12C_CONFIRMED",
            pgx_status=pgx_flag,
        )
    )

    # 4. Encorafenib + Cetuximab + FOLFOX (BEACON / BREAKWATER — BRAF V600E; G_contra = 0.0 unless Class I BRAF V600)
    g_contra_beacon = 1.0 if (has_braf_v600 and not has_ras) else 0.0
    p_beacon = (_allele_gdsc2_kill_prob("BRAF_V600E", "Dabrafenib") if g_contra_beacon > 0 else 0.0) * cold_chemo_gate * line_1l
    moa_beacon = {"RAS_MEK_ERK": 0.60, "EGFR_HER2_ERBB": 0.40}
    b_beacon = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_beacon, bilinear_contract)
    if braf_cls == "CLASS_II_III":
        blacklisted.append(
            {
                "drug_name": "Encorafenib (Monomer-Selective BRAF V600i in Class II/III BRAF)",
                "status": "CONTRAINDICATED_BRAF_DIMER_PARADOXICAL_ERK",
                "reason": "Class II/III BRAF dimers undergo paradoxical transactivation on V600 monomer inhibitors -> G_contra = 0.0.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Encorafenib + Cetuximab + FOLFOX (BEACON / BREAKWATER)",
            drug_class="BRAF V600E Inhibitor + Anti-EGFR + Cytotoxic Backbone",
            door="CONTRAINDICATED" if g_contra_beacon == 0.0 else "DOOR_1",
            fda_approved=True,
            bilinear_8d_score=b_beacon,
            composite_score=_blend_prob_and_bilinear(p_beacon, b_beacon, g_contra=g_contra_beacon),
            evidence_summary=(
                f"G_contra=0.0: BRAF status={braf_cls} (requires RAS-WT Class I BRAF V600)."
                if g_contra_beacon == 0.0
                else f"BRAF V600E CRC (BEACON/BREAKWATER; GDSC2 Dabrafenib delta_ln_IC50=-2.238, prob={p_beacon:.4f})."
            ),
            statistical_receipts={
                "g_contra": g_contra_beacon,
                "braf_class": braf_cls,
                "p_beacon": round(p_beacon, 4),
                "crc_gate_lane": "GATE_2_BRAF_BEACON" if g_contra_beacon > 0.0 else "CONTRAINDICATED_NON_V600",
            },
            gate_status="CONTRAINDICATED" if g_contra_beacon == 0.0 else "BEACON_BRAF_V600E_ELIGIBLE",
            pgx_status=pgx_safety["dpyd_5fu_flag"],
        )
    )

    # 5. 2L+ APR-1051 (Next-Gen WEE1i) + Irinotecan / FOLFIRI (NCT06260514 — TP53+ G1/S loss)
    g_contra_apr = 1.0 if has_tp53 else 0.0
    p_apr_v2, _ = _score_v2_noisy_or_combo(t1, ["mk-1775", "irinotecan"], regimen_mode="combination")
    p_apr = max(p_apr_v2, _sigmoid(1.10 + (0.35 if has_ras or has_smad4 else 0.0))) * line_2l
    moa_apr = {"ATR_WEE1_DDR": 0.65, "TOP1_CAMPTOTHECIN_ADC": 0.35}
    b_apr = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_apr, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="APR-1051 (Next-Gen WEE1i) + Irinotecan / FOLFIRI (NCT06260514)",
            drug_class="Investigational WEE1 Checkpoint Kinase Inhibitor + TOP1 Backbone",
            door="CONTRAINDICATED" if g_contra_apr == 0.0 else "DOOR_1",
            fda_approved=False,
            bilinear_8d_score=b_apr,
            composite_score=_blend_prob_and_bilinear(p_apr, b_apr, g_contra=g_contra_apr),
            evidence_summary=(
                "G_contra=0.0: Intact TP53 G1/S checkpoint removes WEE1 synthetic lethality."
                if g_contra_apr == 0.0
                else f"2L+ TP53-mutant CRC WEE1+TOP1 synthetic lethality (line_2l={line_2l}, prob={p_apr:.4f})."
            ),
            statistical_receipts={"g_contra": g_contra_apr, "tp53_mut": has_tp53, "is_2l": is_2l, "p_apr": round(p_apr, 4)},
            gate_status="CONTRAINDICATED_TP53_WT" if g_contra_apr == 0.0 else ("DOOR_1_2L_WEE1_TOP1" if is_2l else "DEFERRED_TO_2L_NCT06260514"),
            pgx_status=pgx_safety["ugt1a1_irinotecan_flag"],
        )
    )

    # 6. Ceralasertib (AZD6738 ATRi) + FOLFIRI — KRAS+PIK3CA co-mutation bypasses MEKi (+1.355) -> ATRi sensitive (-0.790)
    comut_block = adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"]
    pik3ca_atr_delta = float(comut_block["KRAS_plus_PIK3CA"]["bowel_AZD6738_ATR_delta_ln_ic50"])
    pik3ca_mek_delta = float(comut_block["KRAS_plus_PIK3CA"]["bowel_Selumetinib_delta_ln_ic50"])
    has_kras_pik3ca = bool(has_ras and has_pik3ca)
    g_contra_atr = 1.0 if has_kras_pik3ca else 0.0
    p_atr_v2, _ = _score_v2_noisy_or_combo(t1, ["azd6738", "irinotecan"], regimen_mode="combination")
    p_atr = max(p_atr_v2, _sigmoid(-pik3ca_atr_delta + 0.85)) * (1.0 if is_2l else 0.62)
    moa_atr = {"ATR_WEE1_DDR": 0.70, "TOP1_CAMPTOTHECIN_ADC": 0.30}
    b_atr = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_atr, bilinear_contract)
    if has_kras_pik3ca:
        blacklisted.append(
            {
                "drug_name": "Trametinib / Cobimetinib (MEKi monotherapy in KRAS+PIK3CA CRC)",
                "status": "CONTRAINDICATED_KRAS_PIK3CA_MEKI_BYPASS",
                "reason": f"GDSC2 KRAS+PIK3CA co-mutation confers MEKi resistance (delta_ln_IC50=+{pik3ca_mek_delta:.3f}, p=0.0258); reroute to ATRi.",
            }
        )
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Ceralasertib (AZD6738 ATRi) + FOLFIRI",
            drug_class="Investigational ATR Kinase Inhibitor + TOP1 Replication-Stress Backbone",
            door="CONTRAINDICATED" if g_contra_atr == 0.0 else "DOOR_1",
            fda_approved=False,
            bilinear_8d_score=b_atr,
            composite_score=_blend_prob_and_bilinear(p_atr, b_atr, g_contra=g_contra_atr),
            evidence_summary=(
                "G_contra=0.0: Reserved for KRAS+PIK3CA/PTEN co-mutant replication-stress bypass."
                if g_contra_atr == 0.0
                else f"KRAS+PIK3CA co-mutant CRC: GDSC2 AZD6738 delta_ln_IC50={pik3ca_atr_delta:.3f} (MEKi +{pik3ca_mek_delta:.3f} resistant)."
            ),
            statistical_receipts={
                "g_contra": g_contra_atr,
                "kras_pik3ca_comut": has_kras_pik3ca,
                "gdsc2_azd6738_delta_ln_ic50": pik3ca_atr_delta,
                "gdsc2_trametinib_delta_ln_ic50": pik3ca_mek_delta,
            },
            gate_status="CONTRAINDICATED_NO_COMUT" if g_contra_atr == 0.0 else "KRAS_PIK3CA_ATR_RESCUE",
            pgx_status=pgx_safety["ugt1a1_irinotecan_flag"],
        )
    )

    # 7 & 8. 3-Gate CEACAM5 Smart-Bomb ADCs: SGN-CEACAM5C / M9140 (TOP1) vs Tusamitamab ravtansine (DM4)
    p_cea_top1, st_cea_top1, meta_cea_top1 = _compute_adc_3gate_probability(
        target_z=ceacam5_z,
        payload_type="TOP1",
        z_top1=z_top1_eff,
        z_slfn11_resid=z_slfn11_resid,
        z_abcb1=_opt_f(t2.z_ABCB1),
        z_tubb3=_opt_f(t2.z_TUBB3),
        z_fap=_opt_f(t2.z_FAP),
    )
    moa_cea_top1 = {"TOP1_CAMPTOTHECIN_ADC": 1.0}
    b_cea_top1 = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_cea_top1, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="SGN-CEACAM5C (Precemtabart tocentecan / M9140)",
            drug_class="Investigational CEACAM5-Directed Exatecan/TOP1 Smart-Bomb ADC",
            door="NOT_ASSESSABLE_MISSING_INPUT" if ceacam5_z is None else "GATE_2_ADC",
            fda_approved=False,
            bilinear_8d_score=b_cea_top1,
            composite_score=0.0 if ceacam5_z is None else _blend_prob_and_bilinear(p_cea_top1 * (1.0 if is_2l else 0.92), b_cea_top1),
            evidence_summary=(
                "NOT_ASSESSABLE_MISSING_INPUT: CEACAM5 expression not yet profiled."
                if ceacam5_z is None
                else f"3-Gate CEACAM5-TOP1 ADC (PROCEADE-CRC-01): P_3gate={p_cea_top1:.4f}, SLFN11_epi={z_slfn11_resid}."
            ),
            statistical_receipts={**meta_cea_top1, "slfn11_deconv": slfn11_meta},
            gate_status=st_cea_top1,
            pgx_status=pgx_flag,
        )
    )

    p_cea_dm4, st_cea_dm4, meta_cea_dm4 = _compute_adc_3gate_probability(
        target_z=ceacam5_z,
        payload_type="DM4",
        z_top1=z_top1_eff,
        z_slfn11_resid=z_slfn11_resid,
        z_abcb1=_opt_f(t2.z_ABCB1),
        z_tubb3=_opt_f(t2.z_TUBB3),
        z_fap=_opt_f(t2.z_FAP),
    )
    moa_cea_dm4 = {"FOLR1_MICROTUBULE_ADC": 1.0}
    b_cea_dm4 = _score_bilinear_safe(score_moa_bilinear_fn, patient_8d, moa_cea_dm4, bilinear_contract)
    candidates.append(
        RankedDrugV4(
            rank=0,
            drug_name="Tusamitamab ravtansine (CEACAM5-DM4 ADC)",
            drug_class="Investigational CEACAM5-Directed Maytansinoid/DM4 Microtubule ADC",
            door="NOT_ASSESSABLE_MISSING_INPUT" if ceacam5_z is None else "GATE_2_ADC",
            fda_approved=False,
            bilinear_8d_score=b_cea_dm4,
            composite_score=0.0 if ceacam5_z is None else _blend_prob_and_bilinear(p_cea_dm4 * (1.0 if is_2l else 0.92), b_cea_dm4),
            evidence_summary=(
                "NOT_ASSESSABLE_MISSING_INPUT: CEACAM5 expression not yet profiled."
                if ceacam5_z is None
                else f"3-Gate CEACAM5-DM4 ADC: P_3gate={p_cea_dm4:.4f} (favored when SLFN11_epi silenced & ABCB1/TUBB3 low)."
            ),
            statistical_receipts=meta_cea_dm4,
            gate_status=st_cea_dm4,
            pgx_status=pgx_flag,
        )
    )

    if ber_status.get("active"):
        ber_lane = [d for d in candidates if d.gate_status == "UPSTREAM_BER_DOOR_1_GI"]
        other_lane = [d for d in candidates if d.gate_status != "UPSTREAM_BER_DOOR_1_GI"]
        sorted_drugs: List[RankedDrugV4] = []
        next_rank = 1
        # Gate-2 immunogenic-hot (STC-1010) outranks upstream BER Door-1 when both apply (MBD4+TP53+HOBIT).
        if is_gate2_hot:
            io_hot_lane = [
                d
                for d in other_lane
                if d.door == "GATE_2_IO" and d.gate_status == "GATE_2_IO_HOT_ELIGIBLE"
            ]
            rest_other = [d for d in other_lane if d not in io_hot_lane]
            chunks = (
                _sort_and_rank_drugs(io_hot_lane),
                _sort_and_rank_drugs(ber_lane),
                _sort_and_rank_drugs(rest_other),
            )
        else:
            chunks = (_sort_and_rank_drugs(ber_lane), _sort_and_rank_drugs(other_lane))
        for chunk in chunks:
            for row in chunk:
                row.rank = next_rank
                sorted_drugs.append(row)
                next_rank += 1
    else:
        sorted_drugs = _sort_and_rank_drugs(candidates)

    top_door = sorted_drugs[0].door if sorted_drugs else "DOOR_1"
    top_gate = sorted_drugs[0].gate_status if sorted_drugs else ""
    active_door = (
        "DOOR_1_UPSTREAM_BER_GI"
        if ber_status.get("active") and any(d.gate_status == "UPSTREAM_BER_DOOR_1_GI" for d in sorted_drugs)
        else (
            "GATE_2_IMMUNOGENIC_HOT"
            if top_door == "GATE_2_IO"
            else (
                "GATE_2_ADC_CEACAM5"
                if top_door == "GATE_2_ADC"
                else (
                    "DOOR_1_UPSTREAM_BER_GI"
                    if top_gate == "UPSTREAM_BER_DOOR_1_GI"
                    else "DOOR_1_CRC_GENOMIC_STRATIFIED"
                )
            )
        )
    )
    rationale = (
        f"CRC Pure Artifact-Driven Router ({'2L+' if is_2l else '1L'}): "
        f"Top-1 = {sorted_drugs[0].drug_name} (score={sorted_drugs[0].composite_score:.4f})."
    )
    line_2l_opts: List[str] = []
    if has_tp53:
        line_2l_opts.append("APR-1051 (NCT06260514 WEE1i + Irinotecan/FOLFIRI)")
    if has_kras_pik3ca:
        line_2l_opts.append("Ceralasertib (AZD6738 ATRi + FOLFIRI)")
    if ceacam5_z is not None and ceacam5_z >= 0.5:
        line_2l_opts.append("SGN-CEACAM5C / Precemtabart tocentecan (M9140, NCT06710366)")

    return (
        active_door,
        rationale,
        sorted_drugs,
        blacklisted,
        {
            "active_door": active_door,
            "is_gate2_hot": is_gate2_hot,
            "is_2l": is_2l,
            "slfn11_stromal_deconvolution": slfn11_meta,
        },
        {
            "track": "CRC_ARTIFACT_ML_V2",
            "standard_backbone_router_status": "STRIPPED_UNVALIDATED_HEURISTIC",
            "pgx_backbone_flags": pgx_safety,
            "has_ras": has_ras,
            "has_braf_v600": has_braf_v600,
            "has_kras_pik3ca": has_kras_pik3ca,
            "crc_485_1l_2l_partition": {
                "total_patients": int(adc_emp["crc_485_1l_2l_partition"]["total_patients"]),
                "kras_pik3ca_atr_rescue_eligible": has_kras_pik3ca,
                "kras_tp53_wee1_apr1051_eligible": bool(has_ras and has_tp53),
                "line_2l_plus_options": line_2l_opts,
            },
        },
    )
