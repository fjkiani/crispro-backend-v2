"""Orthogonal Mechanistic Sub-Gates & ICON7 Bevacizumab Gate (RUO).

Computes standardized Pillar E v14 sub-gates, 3-Gate ADC (`Mailbox × Epithelial-Bomb × Stromal-Wall`),
Evo2 reading-frame reversion status, and Evo2-weighted v2 24-MoA hazards (`v2_moa24_hazards`).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from api.ml.crispro_unified_ml import get_crispro_unified_ml

from .empirical_admissibility import get_universal_admissibility_operator
from .pillar_e_v14_integration import (
    _load_pillar_model as _load_v14_model,
    _load_v14_module,
    build_adc_surface_from_tier2,
    build_molecular_inputs_v14,
)
from .schemas import (
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .v14_artifact_loaders import (
    EXTERNAL_GSE165897_H_CUT,
    _CIN_ANCHOR_KEYS,
    _CIN_TRANSCRIPTOMIC_ATTRS,
    _HRR_CORE_ANCHOR_KEYS,
    _TIER1_VARIANT_ATTR_MAP,
    _TIER2_RNA_FIELDS,
    _V14_GATE_ALIAS_MAP,
    _load_adc_ras_empirical_model,
    _load_clinical_gate_catalog,
    _opt_f,
    patient_folr1_antigen_ineligible,
    resolve_patient_negative_antigens,
    resolve_patient_organ_toxicity_holds,
)
from .v14_evo2_tier1_dosage import (
    _extract_tier1_alterations_with_dosage,
)

_TOP1_CNA_KEYS = frozenset({"TOP1", "20Q12"})
_LUAD_LINEAGE_ALIASES = frozenset({"luad", "lung", "nsclc", "lusc", "lung_cancer"})


def residualize_slfn11_stromal(
    *,
    lineage: str,
    z_slfn11: Optional[float],
    z_fap: Optional[float],
    z_tgfb1: Optional[float] = None,
    z_imm: Optional[float] = None,
) -> tuple[Optional[float], Dict[str, Any]]:
    """Compute TCGA OLS stromal-residualized `SLFN11_epi` from `adc_and_ras_two_door_empirical_v1.json`."""
    if z_slfn11 is None:
        return None, {"ols_model_used": "none", "status": "UNMEASURED_SLFN11"}
    if z_fap is None:
        return round(float(z_slfn11), 4), {"ols_model_used": "unadjusted_no_fap", "z_SLFN11_raw": round(float(z_slfn11), 4)}

    adc_emp = _load_adc_ras_empirical_model()
    is_luad = str(lineage or "").strip().lower() in _LUAD_LINEAGE_ALIASES
    if is_luad:
        ols_luad = adc_emp["stromal_residualization_ols"]["luad_tcga_n510"]["two_var_fap_tgfb1_only"]
        pred_stromal = float(ols_luad["intercept"]) + float(ols_luad["beta_FAP"]) * float(z_fap)
        if z_tgfb1 is not None:
            pred_stromal += float(ols_luad["beta_TGFB1"]) * float(z_tgfb1)
        model_id = "luad_tcga_n510.two_var_fap_tgfb1_only"
        r2 = float(ols_luad["r_squared"])
    elif z_imm is not None:
        ols_full = adc_emp["stromal_residualization_ols"]["crc_tcga_n483"]["full_model_fap_tgfb1_imm"]
        pred_stromal = (
            float(ols_full["intercept"])
            + float(ols_full["beta_FAP"]) * float(z_fap)
            + float(ols_full["beta_TGFB1"]) * float(z_tgfb1 or 0.0)
            + float(ols_full["beta_imm"]) * float(z_imm)
        )
        model_id = "crc_tcga_n483.full_model_fap_tgfb1_imm"
        r2 = float(ols_full["r_squared"])
    else:
        ols_two = adc_emp["stromal_residualization_ols"]["crc_tcga_n483"]["two_var_fap_tgfb1_only"]
        pred_stromal = float(ols_two["intercept"]) + float(ols_two["beta_FAP"]) * float(z_fap)
        if z_tgfb1 is not None:
            pred_stromal += float(ols_two["beta_TGFB1"]) * float(z_tgfb1)
        model_id = "crc_tcga_n483.two_var_fap_tgfb1_only"
        r2 = float(ols_two["r_squared"])

    resid = round(float(z_slfn11) - pred_stromal, 4)
    return resid, {
        "ols_model_used": model_id,
        "r_squared": r2,
        "z_SLFN11_raw": round(float(z_slfn11), 4),
        "predicted_stromal_slfn11": round(pred_stromal, 4),
        "z_SLFN11_resid": resid,
    }


def is_tier2_rna_present(t2: Optional[Tier2TranscriptomicInput]) -> bool:
    """Return True iff at least one measured Tier-2 RNA biomarker or molecular override is present."""
    if t2 is None:
        return False
    if t2.pillar_e_molecular:
        for v in t2.pillar_e_molecular.values():
            if _opt_f(v) is not None:
                return True
    if t2.tcga_subtype is not None and str(t2.tcga_subtype).strip():
        return True
    for fname in _TIER2_RNA_FIELDS:
        if _opt_f(getattr(t2, fname, None)) is not None:
            return True
    return False


def assay_discordance_flag_for_drug_key(drug_key: str) -> Optional[str]:
    """Delegate assay discordance check to UniversalAdmissibilityOperator."""
    op = get_universal_admissibility_operator()
    ev = op.evaluate_compound(drug_key)
    if ev.verdict == "QUARANTINE_ASSAY_DISCORDANT":
        return str(ev.metrics.get("assay_flag") or "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR")
    return None


def compute_v14_orthogonal_subgates(
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    *,
    ber_active: bool = False,
    cancer_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract standardized mechanistic sub-gates from SHA-locked Pillar E v14 + measured Tier-1/Tier-2 biomarkers."""

    altered_anchors, raw_variants, gene_dosage_weights = _extract_tier1_alterations_with_dosage(
        t1, ber_active=ber_active
    )
    anchor_set = set(altered_anchors)
    has_ccne1 = float(bool(anchor_set & _CIN_ANCHOR_KEYS))
    brca12_alt = float(bool(anchor_set & _HRR_CORE_ANCHOR_KEYS))

    from api.services.efficacy_orchestrator.drug_scorer import (
        _load_molecular_contraindication_matrix,
        detect_evo2_reading_frame_reversion,
    )
    contra_mat = _load_molecular_contraindication_matrix()
    rev_spec = (contra_mat.get("structural_classifier_bindings") or {}).get("EVO2_READING_FRAME_REVERSION") or {}
    reversion_active = detect_evo2_reading_frame_reversion(
        variants=list(t1.mutations or []),
        tc={},
        rev_spec=rev_spec,
    )

    cin_vals = [
        float(v)
        for v in (_opt_f(getattr(t2, attr, None)) for attr in _CIN_TRANSCRIPTOMIC_ATTRS)
        if v is not None
    ]
    cin_stouffer_z: Optional[float] = (sum(cin_vals) / math.sqrt(float(len(cin_vals)))) if cin_vals else None

    rna_present = is_tier2_rna_present(t2)
    unmeasured: List[str] = []
    for antigen_field, gene_name in (
        ("z_FOLR1", "FOLR1"),
        ("z_TACSTD2", "TACSTD2"),
        ("z_CDH6", "CDH6"),
        ("z_ERBB2", "ERBB2"),
        ("z_MUC16", "MUC16"),
        ("z_SLFN11", "SLFN11"),
        ("z_TOP1", "TOP1"),
        ("z_ABCB1", "ABCB1"),
        ("z_TUBB3", "TUBB3"),
    ):
        if _opt_f(getattr(t2, antigen_field, None)) is None and gene_name not in (t2.pillar_e_molecular or {}):
            unmeasured.append(gene_name)

    h_clean = _opt_f(t2.post_H_clean)
    s_sen = _opt_f(t2.post_S_sen)
    buffer_val = (s_sen - h_clean) if (h_clean is not None and s_sen is not None) else None
    fap_z_val = _opt_f(t2.z_FAP)
    stromal_wall_pen = round(max(0.0, fap_z_val), 4) if fap_z_val is not None else None

    adc_emp = _load_adc_ras_empirical_model()
    mol_over = t2.pillar_e_molecular or {}
    cat_lineage = _load_clinical_gate_catalog()
    crc_lineages = {str(x).strip().lower() for x in (cat_lineage.get("crc_lineages") or [])}
    mol_lineage = str(
        mol_over.get("CANCER_LINEAGE")
        or mol_over.get("lineage")
        or cancer_type
        or ""
    ).strip().lower()
    is_luad_ols = bool(_opt_f(mol_over.get("LUAD_LINEAGE"))) or mol_lineage in _LUAD_LINEAGE_ALIASES
    is_crc_ols = bool(_opt_f(mol_over.get("CRC_LINEAGE"))) or mol_lineage in crc_lineages
    imm_z_val = _opt_f(mol_over.get("IMM_Z"))
    tgfb1_z_val = _opt_f(mol_over.get("TGFB1"))
    raw_slfn11 = _opt_f(t2.z_SLFN11)
    if is_luad_ols:
        slfn11_resid_z, slfn11_ols_meta = residualize_slfn11_stromal(
            lineage="luad",
            z_slfn11=raw_slfn11,
            z_fap=fap_z_val,
            z_tgfb1=tgfb1_z_val,
            z_imm=imm_z_val,
        )
    elif is_crc_ols:
        slfn11_resid_z, slfn11_ols_meta = residualize_slfn11_stromal(
            lineage="crc",
            z_slfn11=raw_slfn11,
            z_fap=fap_z_val,
            z_tgfb1=tgfb1_z_val,
            z_imm=imm_z_val,
        )
    else:
        slfn11_resid_z = round(float(raw_slfn11), 4) if raw_slfn11 is not None else None
        slfn11_ols_meta = {"ols_model_used": "lineage_ols_unavailable", "status": "UNADJUSTED_NON_CRC_LUAD"}
    ols_model_used = str(slfn11_ols_meta.get("ols_model_used") or "none")

    # Chr 20q12 TOP1 CNA dosage shift (`adc_and_ras_two_door_empirical_v1.json`)
    top1_cna_raw = _opt_f(mol_over.get("TOP1_CNA"))
    if top1_cna_raw is None and t1.cna:
        for ck, cv in t1.cna.items():
            if str(ck).strip().upper() in _TOP1_CNA_KEYS and isinstance(cv, (int, float)):
                fcv = float(cv)
                top1_cna_raw = 2.0 if fcv >= 4.0 else (1.0 if fcv >= 3.0 else fcv)
                break
    top1_20q12_cna_z: Optional[float] = None
    if top1_cna_raw is not None and (is_luad_ols or is_crc_ols):
        cna_lineage_key = "luad_tcga_n510" if is_luad_ols else "crc_tcga_n483"
        cna_table = adc_emp["stromal_residualization_ols"][cna_lineage_key]["chr20q12_top1_cna_dosage_shift"]
        cna_int = int(round(top1_cna_raw))
        if cna_int >= 2:
            top1_20q12_cna_z = float(cna_table["cna_plus2_amp_mean_z"])
        elif cna_int == 1:
            top1_20q12_cna_z = float(cna_table["cna_plus1_gain_mean_z"])
        else:
            top1_20q12_cna_z = float(cna_table["cna_0_diploid_mean_z"])

    contra_genes_ras = set(
        adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"][
            "ras_braf_anti_egfr_contraindication"
        ]["contraindicated_genes"]
    )
    ras_anti_egfr_contraindicated = bool(anchor_set & contra_genes_ras)

    ml_engine = get_crispro_unified_ml()
    v2_moa24 = ml_engine.compute_patient_v2_moa24_hazards(
        variants=raw_variants,
        seq_scores=list(t1.seq_scores or []),
        tumor_purity=_opt_f(getattr(t1, "tumor_purity", None)),
    )
    if reversion_active:
        for rev_moa_k in ("PARP_Inhibitor", "Platinum_Carbo_Cis", "FOLFOX_Oxaliplatin"):
            v2_moa24[rev_moa_k] = -1.0

    neg_antigens = resolve_patient_negative_antigens(t1, t3)
    organ_holds = resolve_patient_organ_toxicity_holds(t1, t3)
    exact_alleles: set[str] = set()
    active_altered_genes: set[str] = {
        str(g).strip().upper()
        for g, w in (gene_dosage_weights or {}).items()
        if float(w or 0.0) > 0.0
    }
    for v_item in raw_variants:
        g_u = str(v_item.get("gene") or "").strip().upper()
        if not g_u:
            continue
        if float((gene_dosage_weights or {}).get(g_u, 1.0)) <= 0.0:
            continue
        active_altered_genes.add(g_u)
        hgvs_raw = str(v_item.get("hgvs_p") or v_item.get("variant") or "").strip()
        if hgvs_raw:
            aa = hgvs_raw[2:] if hgvs_raw.lower().startswith("p.") else hgvs_raw
            aa_clean = aa.strip().upper()
            if aa_clean:
                exact_alleles.add(f"{g_u}:{aa_clean}")
    for g_sym, attr_name in _TIER1_VARIANT_ATTR_MAP.items():
        v_raw = getattr(t1, attr_name, None)
        if v_raw and str(v_raw).strip():
            aa = str(v_raw).strip()
            if aa.lower().startswith("p."):
                aa = aa[2:]
            exact_alleles.add(f"{g_sym}:{aa.upper()}")
            active_altered_genes.add(g_sym)

    ber_genes_cfg = set(cat_lineage.get("ber_core_genes") or ["MBD4", "MUTYH", "OGG1"])
    ber_eff_active = bool(
        ber_active
        and any(float((gene_dosage_weights or {}).get(g, 0.0)) > 0.0 for g in ber_genes_cfg)
    )

    subgates: Dict[str, Any] = {
        "status": "ASSESSABLE" if (rna_present and h_clean is not None and s_sen is not None) else "NOT_ASSESSABLE_MISSING_INPUT",
        "tier2_rna_present": rna_present,
        "H_clean": h_clean,
        "S_sen": s_sen,
        "buffer": buffer_val,
        "has_ccne1": has_ccne1,
        "brca12_alt": brca12_alt,
        "reading_frame_reversion": bool(reversion_active),
        "ras_anti_egfr_contraindicated": ras_anti_egfr_contraindicated,
        "evo2_gene_dosage_weights": gene_dosage_weights,
        "v2_moa24_hazards": v2_moa24,
        "negative_surface_antigens": neg_antigens,
        "organ_toxicity_holds": organ_holds,
        "patient_exact_alleles": sorted(exact_alleles),
        "patient_altered_genes": sorted(active_altered_genes),
        "patient_hrd_score": _opt_f(getattr(t1, "hrd_score", None)),
        "ber_effective_dosage_active": ber_eff_active,
        "Door1_Backbone": None,
        "Door1A_PARP_Specific": _opt_f(t2.parp1_rna_z),
        "Door1B_ATR_WEE1_RS_Specific": _opt_f(t2.z_CHEK1),
        "Door1B_CDK2_PKMYT1_CIN_Specific": round(cin_stouffer_z, 4) if cin_stouffer_z is not None else None,
        "Door1C_Platinum_Taxane_Specific": None,
        "Door2A_BCLXL_BH3_Specific": None,
        "Door2B_SRC_FAK_EPHA2_Specific": None,
        "Door2C_VDR_Differentiation_Specific": None,
        "Door2D_PI3K_AKT_mTOR_Specific": None,
        "TOP1_Payload_Index": None,
        "DM4_Taxane_Index": None,
        "Stromal_Wall_Penalty": stromal_wall_pen,
        "z_FOLR1": _opt_f(t2.z_FOLR1),
        "z_TACSTD2": _opt_f(t2.z_TACSTD2),
        "z_CDH6": _opt_f(t2.z_CDH6),
        "z_CEACAM5": _opt_f(getattr(t2, "ceacam5_expr", None)),
        "z_ERBB2": _opt_f(t2.z_ERBB2),
        "z_MUC16": _opt_f(t2.z_MUC16),
        "z_KIF18A": _opt_f(t2.z_KIF18A),
        "z_TOP1": _opt_f(t2.z_TOP1),
        "z_TOP1_20q12_cna_expected": top1_20q12_cna_z,
        "z_SLFN11": raw_slfn11,
        "z_SLFN11_resid": slfn11_resid_z,
        "slfn11_ols_model": ols_model_used,
        "z_ABCB1": _opt_f(t2.z_ABCB1),
        "z_TUBB3": _opt_f(t2.z_TUBB3),
        "unmeasured_biomarkers": unmeasured,
        "folr1_antigen_ineligible": patient_folr1_antigen_ineligible(t1, t3),
        "artifact_source": "pillar_e_v14_model.json+adc_and_ras_two_door_empirical_v1.json+evo2_sae_variant_dosage_v1.json",
    }

    surface = build_adc_surface_from_tier2(t2) if rna_present else {}
    pe14 = _load_v14_module()
    m14 = _load_v14_model()

    if surface and hasattr(pe14, "_surface_report"):
        surf_rep = pe14._surface_report(surface, m14)
        if isinstance(surf_rep, dict):
            subgates["TOP1_Payload_Index"] = _opt_f(surf_rep.get("TOP1_Payload_Index"))
            subgates["DM4_Taxane_Index"] = _opt_f(surf_rep.get("DM4_Taxane_Index"))

    top1_w_cfg = adc_emp["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]["epithelial_top1_weights"]
    dm4_w_cfg = adc_emp["gdsc2_payload_and_allele_matrix"]["dm4_microtubule_efflux_resistance"]
    z_top1_v = _opt_f(t2.z_TOP1)
    if z_top1_v is None and top1_20q12_cna_z is not None:
        z_top1_v = top1_20q12_cna_z
    elif z_top1_v is not None and top1_20q12_cna_z is not None and top1_cna_raw is not None and round(top1_cna_raw) != 0:
        z_top1_v = round(0.75 * z_top1_v + 0.25 * top1_20q12_cna_z, 4)
    abcb1_v = _opt_f(t2.z_ABCB1)
    tubb3_v = _opt_f(t2.z_TUBB3)

    if z_top1_v is not None and slfn11_resid_z is not None:
        efflux_pen = float(top1_w_cfg["w_z_ABCB1_efflux_penalty"]) * max(0.0, float(abcb1_v or 0.0))
        subgates["TOP1_Payload_Index"] = round(
            float(top1_w_cfg["w_z_TOP1"]) * z_top1_v
            + float(top1_w_cfg["w_z_SLFN11_resid"]) * slfn11_resid_z
            - efflux_pen,
            4,
        )
    elif subgates["TOP1_Payload_Index"] is None:
        top1_parts = [
            float(x)
            for x in (z_top1_v, slfn11_resid_z, _opt_f(getattr(t2, "top1_slfn11_score", None)))
            if x is not None
        ]
        if top1_parts:
            subgates["TOP1_Payload_Index"] = round(sum(top1_parts) / float(len(top1_parts)), 4)

    if abcb1_v is not None or tubb3_v is not None:
        subgates["DM4_Taxane_Index"] = round(
            float(dm4_w_cfg["abcb1_penalty_weight"]) * float(abcb1_v or 0.0)
            + float(dm4_w_cfg["tubb3_penalty_weight"]) * float(tubb3_v or 0.0),
            4,
        )

    if h_clean is None or s_sen is None:
        return subgates

    mol14 = build_molecular_inputs_v14(
        t2,
        post_h_clean=h_clean,
        post_s_sen=s_sen,
        strict=False,
        menu="all28",
    )
    rows = pe14.predict(
        mol14,
        drugs=m14["training_menus"]["all28"],
        head="v14_unified_all28_ridge_positive",
        model=m14,
        explain=True,
        surface=surface if surface else None,
    )
    for row in rows:
        db = row.get("driver_breakdown") or {}
        if subgates["Door1_Backbone"] is None and db.get("door1_backbone") is not None:
            subgates["Door1_Backbone"] = _opt_f(db.get("door1_backbone"))
        raw_gate = str(db.get("active_gate") or "")
        mapped_gate = _V14_GATE_ALIAS_MAP.get(raw_gate)
        if mapped_gate and subgates.get(mapped_gate) is None and db.get("active_driver_standardized") is not None:
            subgates[mapped_gate] = _opt_f(db.get("active_driver_standardized"))
        adc_rec = row.get("adc_surface_payload_recommendations")
        if isinstance(adc_rec, dict):
            if subgates["TOP1_Payload_Index"] is None:
                subgates["TOP1_Payload_Index"] = _opt_f(adc_rec.get("TOP1_Payload_Index"))
            if subgates["DM4_Taxane_Index"] is None:
                subgates["DM4_Taxane_Index"] = _opt_f(adc_rec.get("DM4_Taxane_Index"))

    return subgates


def evaluate_bevacizumab_add_on_gate(
    *,
    stage: str,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    h_clean: Optional[float] = None,
    s_sen: Optional[float] = None,
    t1: Optional[Tier1GenomicInput] = None,
) -> Dict[str, Any]:
    """ICON7 (N=380) multivariable PFS Bevacizumab gate driven by SHA-locked catalog audit constants."""
    cat = _load_clinical_gate_catalog()
    bev_rules = cat.get("bevacizumab_gate_rules") or {}
    withhold_tokens = {str(x).strip().upper() for x in (bev_rules.get("withhold_reason_tokens") or [])}
    proteinuria_reason = None
    if t1 is not None:
        proteinuria_reason = getattr(t1, "bevacizumab_contraindicated_reason", None)
    if proteinuria_reason is None:
        proteinuria_reason = getattr(t3, "bevacizumab_contraindicated_reason", None)
    if proteinuria_reason and any(
        tok in str(proteinuria_reason).strip().upper() for tok in withhold_tokens
    ):
        decision = str(bev_rules.get("withhold_decision"))
        emt_min = float(cat["icon7_bevacizumab_gate_audit"]["mesenchymal_rebound_emt_min_z"])
        return {
            "decision": decision,
            "status": decision,
            "reason": "Clinical hold: Bevacizumab withheld for on-treatment proteinuria.",
            "door2_hibernation_high": None,
            "is_immunoreactive": False,
            "immunoreactive_branch_source": None,
            "high_risk_clinical": False,
            "mesenchymal_rebound_watch": bool(
                _opt_f(t2.post_EMT_z) is not None and float(t2.post_EMT_z) >= emt_min
            ),
        }
    icon7 = cat["icon7_bevacizumab_gate_audit"]
    ca125_cut = float(icon7["high_risk_ca125_threshold"])
    kelim_cut = float(icon7["high_risk_kelim_k_threshold"])
    cxcl10_min = float(icon7["immunoreactive_cxcl10_min_z"])
    fap_max = float(icon7["immunoreactive_fap_max_z"])
    emt_min = float(icon7["mesenchymal_rebound_emt_min_z"])
    s_med = float(icon7["s_sen_median_cutpoint"])
    h_med = float(icon7["h_clean_median_cutpoint"])

    st = (stage or "").strip().upper()
    high_risk_clinical = bool(
        st in {"IV", "IVA", "IVB", "IIIC_SUBOPTIMAL"}
        or (
            st.startswith("III")
            and t3.ca125_baseline is not None
            and float(t3.ca125_baseline) >= ca125_cut
            and t3.kelim_k is not None
            and float(t3.kelim_k) < kelim_cut
        )
    )

    subtype_norm = (t2.tcga_subtype or "").strip().lower()
    fap_z = _opt_f(t2.z_FAP)
    cxcl10_z = _opt_f(t2.z_CXCL10)
    is_immunoreactive = False
    immuno_source: Optional[str] = None
    if subtype_norm in {"immunoreactive", "c2", "c2_immunoreactive", "tothill_c2"}:
        is_immunoreactive = True
        immuno_source = "tcga_tothill_cluster"
    elif (not high_risk_clinical) and cxcl10_z is not None and fap_z is not None and cxcl10_z >= cxcl10_min and fap_z <= fap_max:
        is_immunoreactive = True
        immuno_source = "cxcl10_fap_surrogate"

    h_val = h_clean if h_clean is not None else _opt_f(t2.post_H_clean)
    s_val = s_sen if s_sen is not None else _opt_f(t2.post_S_sen)

    base_receipt: Dict[str, Any] = {
        "derivation_status": icon7["derivation_status"],
        "angio_vegf_index_interaction_status": icon7["angio_vegf_index_interaction_status"],
        "molecular_threshold_policy": {
            "s_sen_median_cutpoint": s_med,
            "h_clean_median_cutpoint": h_med,
            "external_gse165897_cutpoint": round(EXTERNAL_GSE165897_H_CUT, 4),
            "or_high_risk_clinical_in_molecular_rule": False,
        },
        "prespecified_continuous_interactions": dict(icon7["prespecified_continuous_interactions"]),
        "stratified_clinical_risk_pfs_os": dict(icon7["stratified_clinical_risk_pfs_os"]),
        "multivariable_confounder_audit": dict(icon7["multivariable_confounder_audit"]),
        "is_immunoreactive": is_immunoreactive,
        "immunoreactive_branch_source": immuno_source,
        "high_risk_clinical": high_risk_clinical,
        "s_sen": s_val,
        "h_clean": h_val,
        "mesenchymal_rebound_watch": bool(
            _opt_f(t2.post_EMT_z) is not None and float(t2.post_EMT_z) >= emt_min
        ),
    }

    if is_immunoreactive:
        base_receipt["status"] = "ASSESSABLE"
        base_receipt["door2_hibernation_high"] = bool(
            (s_val is not None and s_val > s_med)
            or (h_val is not None and h_val > EXTERNAL_GSE165897_H_CUT)
        )
        base_receipt["decision"] = "WITHHOLD_BEVACIZUMAB"
        base_receipt["reason"] = "Immunoreactive subtype shows no PFS benefit from Bevacizumab in ICON7."
        return base_receipt

    if s_val is None and h_val is None:
        base_receipt["status"] = "NOT_ASSESSABLE_MISSING_INPUT"
        base_receipt["door2_hibernation_high"] = None
        base_receipt["decision"] = "NOT_ASSESSABLE_MISSING_INPUT"
        base_receipt["reason"] = (
            "NOT_ASSESSABLE_MISSING_INPUT: Measured S_sen / H_clean transcriptomics required "
            "for ICON7 multivariable PFS Bevacizumab gate (fabricated defaults purged)."
        )
        return base_receipt

    door2_hibernation_high = bool(
        (s_val is not None and s_val > s_med)
        or (h_val is not None and h_val > h_med)
        or (h_val is not None and h_val > EXTERNAL_GSE165897_H_CUT)
    )
    base_receipt["status"] = "ASSESSABLE"
    base_receipt["door2_hibernation_high"] = door2_hibernation_high
    if door2_hibernation_high:
        base_receipt["decision"] = "WITHHOLD_BEVACIZUMAB"
        base_receipt["reason"] = (
            "ICON7 multivariable PFS interaction: high S_sen / H_clean (> median or > external GSE165897 cutpoint) "
            "attenuates Bevacizumab benefit."
        )
    else:
        base_receipt["decision"] = "ADD_BEVACIZUMAB"
        base_receipt["reason"] = (
            "ICON7 multivariable PFS interaction: low S_sen <= median and low H_clean <= median "
            "predict significant Bevacizumab PFS benefit."
        )
    return base_receipt
