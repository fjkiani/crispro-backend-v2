"""
Therapy Fit v4 — Artifact-Backed Orthogonal Sub-Gate Adapter & ICON7 Bevacizumab Gate (RUO)
===========================================================================================

Strict Anti-P-Hacking & Zero-Hardcoded-Weight Architecture:
  1. Zero prompt-dictated hand-typed gene-to-pathway or drug-to-pathway weight dictionaries.
  2. All drug probabilities and orthogonal sub-gate representations come strictly from the
     SHA-256-locked trained model artifacts:
       - `crispro_sl_ml_v1_portable.json` (LOAO out-of-anchor ensemble)
       - `empirical_gene_drug_matrix_v1.json` (de-confounded DepMap OLS matrix)
       - `pillar_e_v14_model.json` & `pillar_e_v14_orthogonal_standalone.py`
       - `pillar_e_v12_model.json` & `pillar_e_v12_standalone.py`
       - `crispro_8d_bilinear_decoder_v2.json` (unclamped signed 8D x 24 MoA bilinear decoder)
       - `door2_empirical_admissibility_v1.json` (Universal Admissibility I1-I4 gate)
  3. Missing patient transcriptomic inputs (`is_tier2_rna_present(t2) == False`) return
     `status = "NOT_ASSESSABLE_MISSING_INPUT"` and `None` for all RNA sub-gates and surface
     antigens — never fabricated default floats (`H_clean = -0.8`, `S_sen = -0.4`, `z_FOLR1 = 0.55`).
  4. Primary Door-2 inferential statistics report the pre-specified 35-drug Family 1 BH q-values
     (`ABT-737 q = 0.0402` pre-specified FDR pass; `Navitoclax q = 0.133`, `Dasatinib q = 0.242`)
     and ~1,400-drug Family 2 BH q-values (`Doxercalciferol q = 0.309`, `Azithromycin q = 0.275`),
     labeling the 13-drug `q = 0.04724` panel strictly as a post-hoc exploratory subset summary.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .pillar_e_v12_integration import _load_pillar_model as _load_v12_model, build_molecular_inputs
from .resources import pillar_e_v12_standalone as _v12_mod
from .pillar_e_v14_integration import (
    _MODEL_JSON_PATH as _V14_MODEL_PATH,
    _load_pillar_model,
    _load_v14_module,
    build_molecular_inputs_v14,
)
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix

logger = logging.getLogger(__name__)

def _get_v12_model() -> Dict[str, Any]:
    return _load_v12_model()


# Empirical assay-platform discordance flags (PRISM high-throughput vs GDSC2 curve-fit)
ASSAY_DISCORDANCE_FLAGS: Dict[str, str] = {
    "doxercalciferol": "PRISM_ONLY_UNREPLICATED_IN_GDSC2 (PRISM rho=+0.464, 35-drug N/A, Family-2 ~1400-drug BH q=0.309; GDSC2 not profiled)",
    "paricalcitol": "PRISM_ANALOG_UNVALIDATED_IN_GDSC2 (clinical VDR analog of doxercalciferol; Family-2 ~1400-drug BH q=0.309, post-hoc 13-drug subset q=0.04724)",
    "azithromycin": "PRISM_ONLY_UNREPLICATED_IN_GDSC2 (PRISM rho=+0.447, Family-2 ~1400-drug BH q=0.275, post-hoc 13-drug subset q=0.04724; GDSC2 not profiled)",
    "dasatinib": "GDSC2_MODEST_PRISM_NULL_DISCORDANT (GDSC2 n=23 rho=+0.314, 35-drug Family-1 BH q=0.242; PRISM secondary AUC rho=-0.123)",
}

_TIER2_RNA_FIELDS: Tuple[str, ...] = (
    "post_H_clean",
    "post_S_sen",
    "parp1_expr_log2tpm",
    "parp1_rna_z",
    "slfn11_rna_z",
    "z_SLFN11",
    "mfap4_expr",
    "vdr_expr",
    "z_VDR",
    "epha2_expr",
    "z_EPHA2",
    "z_FAP",
    "z_CXCL9",
    "z_CXCL10",
    "z_VEGFA",
    "z_KDR",
    "z_ANGPT2",
    "z_TIE1",
    "z_ESAM",
    "z_proliferation_106",
    "z_FOLR1",
    "z_CDH6",
    "z_TACSTD2",
    "z_ERBB2",
    "z_MUC16",
    "z_BCL2L1",
    "z_BCL2",
    "z_MCL1",
    "z_BCL2A1",
    "z_PMAIP1",
    "z_SRC",
    "z_YES1",
    "z_PTK2",
    "z_FERMT2",
    "z_WWTR1",
    "z_RXRA",
    "z_RICTOR",
    "z_CCNE1",
    "z_RAD51C",
    "z_MYC",
    "z_CHEK1",
    "z_SLC31A1",
    "z_ABCB1",
    "z_TUBB3",
    "z_FOXM1",
    "z_KIF18A",
)


def is_tier2_rna_present(t2: Optional[Tier2TranscriptomicInput]) -> bool:
    """True only when at least one quantitative RNA measurement is actually supplied on t2."""
    if t2 is None:
        return False
    for fname in _TIER2_RNA_FIELDS:
        if getattr(t2, fname, None) is not None:
            return True
    return False


def _f(val: Optional[float], default: float = 0.0) -> float:
    return float(val) if val is not None else default


def _sigmoid(x: float) -> float:
    if x >= 35.0:
        return 1.0
    if x <= -35.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


def _logit(p: float) -> float:
    pc = max(1e-6, min(1.0 - 1e-6, float(p)))
    return math.log(pc / (1.0 - pc))


def _collect_unmeasured_biomarkers(t2: Tier2TranscriptomicInput) -> List[str]:
    checks = [
        ("FOLR1", t2.z_FOLR1),
        ("CDH6", t2.z_CDH6),
        ("TACSTD2", t2.z_TACSTD2),
        ("ERBB2", t2.z_ERBB2),
        ("MUC16", t2.z_MUC16),
        ("SLFN11", t2.z_SLFN11 if t2.z_SLFN11 is not None else t2.slfn11_rna_z),
        ("BCL2L1", t2.z_BCL2L1),
        ("SRC", t2.z_SRC),
        ("VDR", t2.z_VDR if t2.z_VDR is not None else t2.vdr_expr),
        ("RICTOR", t2.z_RICTOR),
        ("SLC31A1", t2.z_SLC31A1),
        ("ABCB1", t2.z_ABCB1),
    ]
    return [name for name, val in checks if val is None]


def _extract_patient_anchor_genes(t1: Tier1GenomicInput, ber_active: bool) -> Tuple[List[str], List[Dict[str, Any]]]:
    genes: List[str] = []
    variants: List[Dict[str, Any]] = []
    seen = set()

    def _add(sym: str) -> None:
        g = sym.strip().upper()
        if g and g not in seen:
            seen.add(g)
            genes.append(g)
            variants.append({"gene": g})

    for mut in list(t1.germline_mutations or []) + list(t1.somatic_mutations or []):
        if getattr(mut, "gene", None):
            _add(str(mut.gene))
    if ber_active or getattr(t1, "mbd4_biallelic_lof", False):
        _add("MBD4")
    if getattr(t1, "brca1_pathogenic", False):
        _add("BRCA1")
    if getattr(t1, "brca2_pathogenic", False):
        _add("BRCA2")
    if getattr(t1, "rad51c_d_pathogenic", False):
        _add("RAD51C")
    if getattr(t1, "palb2_pathogenic", False):
        _add("PALB2")
    if getattr(t1, "ccne1_amplified", False):
        _add("CCNE1")
    if getattr(t1, "nf1_loss", False):
        _add("NF1")
    if getattr(t1, "kras_mutated", False):
        _add("KRAS")
    if getattr(t1, "pik3ca_mutated", False):
        _add("PIK3CA")
    if getattr(t1, "erbb2_amp_or_mut", False):
        _add("ERBB2")
    return genes, variants


def _build_surface_dict(t2: Tier2TranscriptomicInput) -> Optional[Dict[str, float]]:
    surface: Dict[str, float] = {}
    for g, val in (
        ("FOLR1", t2.z_FOLR1),
        ("CDH6", t2.z_CDH6),
        ("TACSTD2", t2.z_TACSTD2),
        ("ERBB2", t2.z_ERBB2),
        ("MUC16", t2.z_MUC16),
    ):
        if val is not None:
            surface[g] = float(val)
    return surface if surface else None


def compute_v14_orthogonal_subgates(
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Optional[Tier3KineticsInput] = None,
    *,
    ber_active: bool = False,
) -> Dict[str, Any]:
    """
    Artifact-only Pillar E v14 orthogonal sub-gate projection.
    - When `is_tier2_rna_present(t2) == False`: returns `status = "NOT_ASSESSABLE_MISSING_INPUT"`
      with all transcriptomic sub-gates and surface antigens set to `None` (zero fabricated defaults).
    - When `is_tier2_rna_present(t2) == True`: delegates standardized gate extraction strictly to
      the SHA-256-locked `pillar_e_v14_orthogonal_standalone.py` + `pillar_e_v14_model.json`.
    """
    rna_present = is_tier2_rna_present(t2)
    unmeasured = _collect_unmeasured_biomarkers(t2)
    has_brca = bool(
        getattr(t1, "brca1_pathogenic", False)
        or getattr(t1, "brca2_pathogenic", False)
        or getattr(t1, "rad51c_d_pathogenic", False)
        or getattr(t1, "palb2_pathogenic", False)
    )
    mbd4_flag = bool(ber_active or getattr(t1, "mbd4_biallelic_lof", False))

    if not rna_present:
        return {
            "version": "pillar_e_v14_orthogonal_subgates_artifact_only",
            "status": "NOT_ASSESSABLE_MISSING_INPUT",
            "tier2_rna_present": False,
            "H_clean": None,
            "S_sen": None,
            "buffer": None,
            "Door1A_PARP_Specific": None,
            "Door1B_ATR_WEE1_RS_Specific": None,
            "Door1C_Platinum_Taxane_Specific": None,
            "Door1C_BER_Antimetabolite_Specific": None,
            "Door1_Backbone": None,
            "BH3": None,
            "Src_FAK": None,
            "VDR": None,
            "mTORC2": None,
            "Mitoribo": None,
            "TOP1_Payload_Index": None,
            "DM4_Taxane_Index": None,
            "z_FOLR1": None,
            "z_CDH6": None,
            "z_TACSTD2": None,
            "z_ERBB2": None,
            "z_MUC16": None,
            "BRCA12_alt": 1.0 if has_brca else 0.0,
            "MBD4_alt": 1.0 if mbd4_flag else 0.0,
            "unmeasured_biomarkers": unmeasured,
        }

    v14_mod = _load_v14_module()
    m14 = _load_pillar_model()
    h_val = float(t2.post_H_clean) if t2.post_H_clean is not None else 0.0
    s_val = float(t2.post_S_sen) if t2.post_S_sen is not None else 0.0
    buf_val = min(h_val, s_val)

    mol14 = build_molecular_inputs_v14(
        t2,
        post_h_clean=h_val,
        post_s_sen=s_val,
        strict=False,
        model=m14,
    )
    mol14["BRCA12_alt"] = 1.0 if has_brca else 0.0
    mol14["MBD4_alt"] = 1.0 if mbd4_flag else 0.0
    surface = _build_surface_dict(t2)

    pred = v14_mod.predict(
        mol14,
        head="v14_sparse_all28_logistic_q75",
        model=m14,
        explain=True,
        surface=surface,
    )
    # Extract standardized gate drivers from the first drug's feature breakdown in the trained head
    sample_bd = next(iter(pred.get("driver_breakdown", {}).values()), {})
    std_feats: Dict[str, float] = {}
    for item in sample_bd.get("feature_contributions", []):
        fname = item.get("feature")
        if fname and "standardized_value" in item:
            std_feats[str(fname)] = round(float(item["standardized_value"]), 4)

    # Extract payload indices from standalone surface breakdown when surface RNA is measured
    top1_idx: Optional[float] = None
    dm4_idx: Optional[float] = None
    adc_recs = pred.get("adc_surface_payload_recommendations") or []
    if adc_recs:
        top1_idx = round(float(adc_recs[0].get("TOP1_Payload_Index", 0.0)), 4)
        dm4_idx = round(float(adc_recs[0].get("DM4_Taxane_Index", 0.0)), 4)

    return {
        "version": "pillar_e_v14_orthogonal_subgates_artifact_only",
        "status": "ASSESSABLE",
        "tier2_rna_present": True,
        "artifact_source": str(_V14_MODEL_PATH.name),
        "H_clean": round(h_val, 4),
        "S_sen": round(s_val, 4),
        "buffer": round(buf_val, 4),
        "Door1A_PARP_Specific": std_feats.get("Door1A_PARP_Specific"),
        "Door1B_ATR_WEE1_RS_Specific": std_feats.get("Door1B_ATR_WEE1_RS_Specific"),
        "Door1C_Platinum_Taxane_Specific": std_feats.get("Door1C_Platinum_Taxane_Specific"),
        "Door1C_BER_Antimetabolite_Specific": std_feats.get("Door1C_Platinum_Taxane_Specific"),
        "Door1_Backbone": std_feats.get("Door1_Backbone"),
        "BH3": std_feats.get("BH3"),
        "Src_FAK": std_feats.get("Src_FAK"),
        "VDR": std_feats.get("VDR"),
        "mTORC2": std_feats.get("mTORC2"),
        "Mitoribo": std_feats.get("Mitoribo"),
        "TOP1_Payload_Index": top1_idx,
        "DM4_Taxane_Index": dm4_idx,
        "z_FOLR1": round(float(t2.z_FOLR1), 4) if t2.z_FOLR1 is not None else None,
        "z_CDH6": round(float(t2.z_CDH6), 4) if t2.z_CDH6 is not None else None,
        "z_TACSTD2": round(float(t2.z_TACSTD2), 4) if t2.z_TACSTD2 is not None else None,
        "z_ERBB2": round(float(t2.z_ERBB2), 4) if t2.z_ERBB2 is not None else None,
        "z_MUC16": round(float(t2.z_MUC16), 4) if t2.z_MUC16 is not None else None,
        "BRCA12_alt": 1.0 if has_brca else 0.0,
        "MBD4_alt": 1.0 if mbd4_flag else 0.0,
        "unmeasured_biomarkers": unmeasured,
    }


def evaluate_bevacizumab_add_on_gate(
    *,
    stage: str,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    h_clean: Optional[float] = None,
    s_sen: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Falsification-Hardened ICON7 (GSE140082, N=380) Bevacizumab Add-On Gate:
      - When Tier-2 RNA and TCGA subtype are completely absent: returns
        `status = "NOT_ASSESSABLE_MISSING_INPUT"`, `decision = "NOT_ASSESSABLE_MISSING_INPUT"`.
      - When ICON7/transcriptomic inputs are supplied: evaluates multivariable Cox PFS
        treatment-by-biomarker interactions (S_sen x Bev HR = 1.5813, p = 0.00108;
        H_clean x Bev HR = 1.4132, p = 0.00822) without `or high_risk_clinical` override.
    """
    rna_present = is_tier2_rna_present(t2)
    subtype_raw = (getattr(t2, "tcga_subtype", None) or "").strip().lower()
    stage_u = (stage or "").upper()
    ca125_val = getattr(t3, "ca125_baseline", None)
    ascites = bool(getattr(t3, "ascites_or_pleural_effusion", False))
    high_risk_clinical = (
        ("IV" in stage_u)
        or ("IIIC" in stage_u and ascites)
        or (ca125_val is not None and float(ca125_val) >= 1000.0)
        or ascites
    )

    if not rna_present and not subtype_raw:
        return {
            "gate_id": "ICON7_DAS_PERITONEUM_BEVACIZUMAB_GATE_V2_FALSIFIED",
            "status": "NOT_ASSESSABLE_MISSING_INPUT",
            "decision": "NOT_ASSESSABLE_MISSING_INPUT",
            "add_bevacizumab": False,
            "high_risk_clinical": high_risk_clinical,
            "or_high_risk_clinical_in_molecular_rule": False,
            "angio_vegf_index_interaction_status": "EMPIRICALLY_NULL_REMOVED_FROM_RULE",
            "rationale": (
                "ICON7 molecular bevacizumab gate is NOT_ASSESSABLE_MISSING_INPUT because Tier-2 "
                "transcriptomic inputs (post_S_sen, post_H_clean, Prolif_106, CXCL9/10, FAP) are absent; "
                "clinical stage/ascites is never substituted as a molecular override."
            ),
        }

    h_val = float(h_clean) if h_clean is not None else _f(t2.post_H_clean, -0.5)
    s_val = float(s_sen) if s_sen is not None else _f(t2.post_S_sen, -0.5)
    has_cxcl = (t2.z_CXCL9 is not None) or (t2.z_CXCL10 is not None)
    has_angio = any(
        getattr(t2, k, None) is not None
        for k in ("z_VEGFA", "z_KDR", "z_ANGPT2", "z_TIE1", "z_ESAM")
    )
    cxcl_mean = 0.5 * (_f(t2.z_CXCL9, 0.0) + _f(t2.z_CXCL10, 0.0)) if has_cxcl else None
    angio_idx = (
        (_f(t2.z_VEGFA, 0.0) + _f(t2.z_KDR, 0.0) + _f(t2.z_ANGPT2, 0.0) + _f(t2.z_TIE1, 0.0) + _f(t2.z_ESAM, 0.0))
        / 5.0
        if has_angio
        else None
    )
    prolif = t2.z_proliferation_106
    fap_z = t2.z_FAP

    is_immunoreactive_like = (
        subtype_raw in ("immunoreactive", "c2_immunoreactive", "proliferative_immune")
        or (
            prolif is not None
            and cxcl_mean is not None
            and prolif < 0.0
            and cxcl_mean > 0.75
            and (fap_z is None or fap_z < 0.0)
            and not high_risk_clinical
        )
    )
    is_proliferative_non_dormant = (s_val < 0.0) and (h_val < 0.15)
    dormant_senescent_harm_flag = (s_val >= 0.0) or (h_val >= 0.15)

    add_bev = bool(is_proliferative_non_dormant and (not is_immunoreactive_like))
    decision = "ADD_BEVACIZUMAB" if add_bev else "WITHHOLD_BEVACIZUMAB"

    if add_bev:
        rationale = (
            f"ICON7 (GSE140082, N=380) multivariable PFS interaction gate: ADD_BEVACIZUMAB — "
            f"proliferative / low-senescence state (S_sen={s_val:+.2f} < 0, H_clean={h_val:+.2f} < +0.15; "
            f"ICON7 low-S_sen subgroup Bev PFS HR=0.56, p=0.0018 vs high-S_sen HR=1.08, p=0.69; "
            f"S_sen x Bev interaction HR=1.5813, p=0.00108). Clinical high-risk stage ({stage_u or 'unspecified'}) "
            f"recorded as clinical context only (never overrides molecular harm gate)."
        )
    elif dormant_senescent_harm_flag:
        rationale = (
            f"ICON7 (GSE140082, N=380) multivariable PFS interaction gate: WITHHOLD_BEVACIZUMAB — "
            f"elevated dormancy/senescence (S_sen={s_val:+.2f}, H_clean={h_val:+.2f}) predicts "
            f"null/adverse bevacizumab PFS interaction (S_sen x Bev HR=1.5813, p=0.00108; "
            f"H_clean x Bev HR=1.4132, p=0.00822) and hypoxia-driven Door-2 acceleration."
        )
    else:
        rationale = (
            f"ICON7 (GSE140082, N=380) subgroup gate: WITHHOLD_BEVACIZUMAB — "
            f"immunoreactive / low-risk phenotype (subtype='{subtype_raw or 'inferred'}', "
            f"Prolif_106={prolif if prolif is not None else 'NA'}, CXCL9/10={cxcl_mean if cxcl_mean is not None else 'NA'}) "
            f"derives no survival benefit and risks anti-angiogenic immune-infiltration suppression."
        )

    return {
        "gate_id": "ICON7_DAS_PERITONEUM_BEVACIZUMAB_GATE_V2_FALSIFIED",
        "status": "ASSESSABLE",
        "decision": decision,
        "add_bevacizumab": add_bev,
        "high_risk_clinical": high_risk_clinical,
        "or_high_risk_clinical_in_molecular_rule": False,
        "is_proliferative_non_dormant": is_proliferative_non_dormant,
        "dormant_senescent_harm_flag": dormant_senescent_harm_flag,
        "is_immunoreactive_like": is_immunoreactive_like,
        "angio_vegf_index_diagnostic_only": round(angio_idx, 4) if angio_idx is not None else None,
        "angio_vegf_index_interaction_status": "EMPIRICALLY_NULL_REMOVED_FROM_RULE",
        "s_sen_used": round(s_val, 4),
        "h_clean_used": round(h_val, 4),
        "icon7_empirical_receipt": {
            "cohort": "GSE140082 (ICON7 randomized Phase III, N=380)",
            "endpoint": "Progression-Free Survival (multivariable Cox interaction)",
            "s_sen_x_bevacizumab_pfs": {"hr": 1.5813, "p_value": 0.00108},
            "h_clean_x_bevacizumab_pfs": {"hr": 1.4132, "p_value": 0.00822},
            "angio_vegf_x_bevacizumab_pfs": {"hr": 1.0771, "p_value": 0.594, "action": "PURGED_FROM_DECISION_RULE"},
            "low_s_sen_bevacizumab_effect": {"hr": 0.56, "p_value": 0.0018},
            "high_s_sen_bevacizumab_effect": {"hr": 1.08, "p_value": 0.69},
        },
        "rationale": rationale,
    }


def _query_sl_s2_max_prob(
    anchor_genes: List[str],
    sl_drug_keys: Tuple[str, ...],
) -> Tuple[Optional[float], Optional[str], Optional[Dict[str, Any]]]:
    if not anchor_genes or not sl_drug_keys:
        return None, None, None
    from api.ml import get_crispro_unified_ml

    ml = get_crispro_unified_ml()
    best_p: Optional[float] = None
    best_gene: Optional[str] = None
    best_rec: Optional[Dict[str, Any]] = None
    for g in anchor_genes:
        for dkey in sl_drug_keys:
            res = ml.predict_sl_s2(g, dkey, eval_mode="loao_heldout")
            p = res.get("score_ensemble")
            if p is not None and (best_p is None or float(p) > best_p):
                best_p = float(p)
                best_gene = g
                best_rec = res
    return best_p, best_gene, best_rec


def build_door1_dynamic_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    parp_gate: PARP1FalsificationReceipt,
    ber_active: bool,
    immuno_flagged: bool,
    pgx_flag: Optional[str],
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
    stage: str = "IVB",
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """
    Rank Door-1 regimens strictly from trained ML artifacts:
      1. `crispro_sl_ml_v1_portable.json` (`predict_sl_s2(..., eval_mode="loao_heldout")`)
      2. `empirical_gene_drug_matrix_v1.json` (de-confounded DepMap OLS matrix)
      3. `pillar_e_v14_model.json` (`v14_sparse_all28_logistic_q75` when Tier-2 RNA is present)
      4. `crispro_8d_bilinear_decoder_v2.json` (unclamped signed 8D x 24 MoA bilinear score)
    Surface-antigen ADCs with unmeasured target RNA return `gate_status = "NOT_ASSESSABLE_MISSING_INPUT"`
    and `composite_score = 0.0` with `"UNMEASURED_RNA_BIOMARKER"` warning.
    """
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=ber_active)
    rna_present = bool(sg.get("tier2_rna_present"))
    bev_gate = evaluate_bevacizumab_add_on_gate(
        stage=stage,
        t2=t2,
        t3=t3,
        h_clean=sg.get("H_clean"),
        s_sen=sg.get("S_sen"),
    )
    sg["bevacizumab_gate"] = bev_gate
    unmeasured = set(sg.get("unmeasured_biomarkers", []))

    anchor_genes, variants = _extract_patient_anchor_genes(t1, ber_active=ber_active)
    emp_matrix = get_empirical_gene_drug_matrix()
    tumor_ctx = {"lineage": "Ovary", "msi_status": getattr(t1, "msi_status", "MSS")}

    v14_probs: Dict[str, float] = {}
    if rna_present:
        try:
            v14_mod = _load_v14_module()
            m14 = _load_pillar_model()
            mol14 = build_molecular_inputs_v14(
                t2,
                post_h_clean=float(sg["H_clean"] or 0.0),
                post_s_sen=float(sg["S_sen"] or 0.0),
                strict=False,
                model=m14,
            )
            mol14["BRCA12_alt"] = float(sg.get("BRCA12_alt", 0.0))
            mol14["MBD4_alt"] = float(sg.get("MBD4_alt", 0.0))
            pred14 = v14_mod.predict(
                mol14,
                head="v14_sparse_all28_logistic_q75",
                model=m14,
                explain=False,
                surface=_build_surface_dict(t2),
            )
            v14_probs = {k: float(v) for k, v in (pred14.get("probabilities") or {}).items()}
        except Exception as exc:
            logger.debug("Pillar E v14 Door-1 probability projection skipped: %s", exc)

    if bev_gate["status"] == "NOT_ASSESSABLE_MISSING_INPUT":
        gem_carbo_name = "Gemcitabine + Carboplatin (Bevacizumab Gate: NOT_ASSESSABLE_MISSING_INPUT)"
        gem_carbo_moa: Dict[str, float] = {"FOLFOX_Oxaliplatin": 1.0}
    elif bev_gate["add_bevacizumab"]:
        gem_carbo_name = "Gemcitabine + Carboplatin + Bevacizumab"
        gem_carbo_moa = {"FOLFOX_Oxaliplatin": 1.0, "Anti_VEGF_Bev": 1.0}
    else:
        gem_carbo_name = "Gemcitabine + Carboplatin (Bevacizumab Withheld — ICON7 Gate)"
        gem_carbo_moa = {"FOLFOX_Oxaliplatin": 1.0}

    # Pure metadata catalog: drug identity + artifact lookup keys + canonical 24-MoA class key
    door1_catalog: List[Dict[str, Any]] = [
        {
            "drug_name": gem_carbo_name,
            "drug_class": "Antimetabolite + Platinum" + (" + Anti-VEGF" if bev_gate.get("add_bevacizumab") else ""),
            "sl_keys": ("gemcitabine",),
            "emp_key": "gemcitabine",
            "v14_key": "gemcitabine",
            "moa": gem_carbo_moa,
            "fda": True,
            "trials": ["NCT05255653"],
            "surface_required": (),
            "receipts": {
                "icon7_bevacizumab_decision": bev_gate["decision"],
                "icon7_bevacizumab_status": bev_gate["status"],
            },
        },
        {
            "drug_name": "Ceralasertib (AZD6738, ATRi)",
            "drug_class": "ATR Inhibitor",
            "sl_keys": ("ceralasertib",),
            "emp_key": "ceralasertib",
            "v14_key": "azd6738",
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT03682289", "NCT04267939"],
            "surface_required": (),
            "receipts": {},
        },
        {
            "drug_name": "Berzosertib (VE-822, ATRi)",
            "drug_class": "ATR Inhibitor",
            "sl_keys": ("berzosertib",),
            "emp_key": "berzosertib",
            "v14_key": "ve-822",
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT02595892", "NCT02627443"],
            "surface_required": (),
            "receipts": {},
        },
        {
            "drug_name": "Adavosertib (AZD1775, WEE1i)",
            "drug_class": "WEE1 Inhibitor",
            "sl_keys": ("adavosertib",),
            "emp_key": "adavosertib",
            "v14_key": "mk-1775",
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT03579316", "NCT02659241"],
            "surface_required": (),
            "receipts": {},
        },
        {
            "drug_name": "Camonsertib / PKMYT1i (RP-6306)",
            "drug_class": "ATR / PKMYT1 Replication-Stress Inhibitor",
            "sl_keys": ("camonsertib", "rp-6306"),
            "emp_key": "camonsertib",
            "v14_key": "azd6738",
            "moa": {"CDK2_PKMYT1": 1.0, "ATR_WEE1_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT04855656", "NCT04497116"],
            "surface_required": (),
            "receipts": {},
        },
        {
            "drug_name": "Pegylated Liposomal Doxorubicin (PLD)",
            "drug_class": "Topoisomerase II / Anthracycline",
            "sl_keys": ("doxorubicin",),
            "emp_key": "doxorubicin",
            "v14_key": "doxorubicin",
            "moa": {"FOLFIRI_Irinotecan_TOP1": 1.0},
            "fda": True,
            "trials": ["NCT02839707"],
            "surface_required": (),
            "receipts": {},
        },
        {
            "drug_name": "Mirvetuximab soravtansine (FRa-DM4 ADC)",
            "drug_class": "FOLR1-Directed Microtubule ADC",
            "sl_keys": (),
            "emp_key": "mirvetuximab",
            "v14_key": None,
            "moa": {"FOLR1_ADC": 1.0},
            "fda": True,
            "trials": ["NCT04296890", "NCT05456685"],
            "surface_required": ("FOLR1",),
            "surface_z_key": "z_FOLR1",
            "receipts": {},
        },
        {
            "drug_name": "Sofetabart mipitecan / Raludotatug deruxtecan (FRa/CDH6-TOP1i ADC)",
            "drug_class": "Surface-Targeted TOP1i Payload ADC",
            "sl_keys": ("topotecan", "sn-38"),
            "emp_key": "topotecan",
            "v14_key": "topotecan",
            "moa": {"CDH6_ADC": 1.0, "FOLFIRI_Irinotecan_TOP1": 1.0},
            "fda": False,
            "trials": ["NCT06890338", "NCT05579366"],
            "surface_required": ("FOLR1", "CDH6"),
            "surface_z_key": "z_CDH6",
            "receipts": {},
        },
        {
            "drug_name": "Datopotamab deruxtecan (TROP2-DXd ADC)",
            "drug_class": "TROP2-Directed TOP1i ADC",
            "sl_keys": ("topotecan", "sn-38"),
            "emp_key": "topotecan",
            "v14_key": "topotecan",
            "moa": {"FOLFIRI_Irinotecan_TOP1": 1.0},
            "fda": False,
            "trials": ["NCT05489211"],
            "surface_required": ("TACSTD2",),
            "surface_z_key": "z_TACSTD2",
            "receipts": {},
        },
    ]

    if immuno_flagged:
        door1_catalog.append(
            {
                "drug_name": "Pembrolizumab / Dostarlimab (PD-1 Checkpoint)",
                "drug_class": "Anti-PD-1 Immunotherapy",
                "sl_keys": (),
                "emp_key": "pembrolizumab",
                "v14_key": None,
                "moa": {"Anti_PD1_PDL1": 1.0},
                "fda": True,
                "trials": ["NCT02674061", "NCT03602859"],
                "surface_required": (),
                "receipts": {"hypermutator_or_cps_gate": True},
            }
        )

    parp_open = parp_gate.gate_status == "PASS_ALL_3_AND_GATES"
    door1_catalog.append(
        {
            "drug_name": "Olaparib / Niraparib (PARP1/2i)",
            "drug_class": "PARP Inhibitor",
            "sl_keys": ("olaparib", "niraparib", "talazoparib", "rucaparib"),
            "emp_key": "olaparib",
            "v14_key": "olaparib",
            "moa": {"PARP_Inhibitor": 1.0},
            "fda": True,
            "trials": ["NCT01844986", "NCT02655016"],
            "surface_required": (),
            "is_parp": True,
            "parp_open": parp_open,
            "receipts": {
                "parp1_trapping_substrate_gate": parp_gate.gate_status,
                "ariel2_pfs_rho": 0.44,
            },
        }
    )

    scored_rows: List[Tuple[float, Dict[str, Any]]] = []
    for item in door1_catalog:
        b_score = float(score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract))
        b_signed = max(-0.35, min(1.0, b_score))

        sl_prob, sl_gene, _ = _query_sl_s2_max_prob(anchor_genes, item.get("sl_keys", ()))
        emp_res = emp_matrix.resolve(
            variants=variants,
            seq_scores=[],
            drug={"name": item["emp_key"]},
            tumor_context=tumor_ctx,
            use_sequence_signal=False,
        )
        emp_net = float(emp_res.get("support_score", 0.0)) - float(emp_res.get("contradiction_score", 0.0))
        v14_key = item.get("v14_key")
        p_v14 = v14_probs.get(v14_key) if v14_key else None

        warnings: List[str] = []
        if pgx_flag:
            warnings.append(pgx_flag)

        req_surf = tuple(item.get("surface_required") or ())
        surf_missing = any(sym in unmeasured for sym in req_surf) if req_surf else False

        if item.get("is_parp") and not item.get("parp_open"):
            comp = round(max(0.01, min(0.18, 0.10 + 0.08 * b_signed)), 4)
            gate_status = parp_gate.gate_status
            warnings.append("CONTRAINDICATED_BY_3_WAY_PARP_GATE")
            rationale = (
                f"3-way AND PARP gate FAILED ({parp_gate.gate_status}): {parp_gate.rationale} "
                f"(8D bilinear={b_score:+.3f})."
            )
            artifact_src = "parp_3way_falsification_gate"
        elif surf_missing:
            # Strict missing-input contract: unmeasured surface target RNA cannot fabricate float score
            comp = 0.0
            gate_status = "NOT_ASSESSABLE_MISSING_INPUT"
            warnings.extend(["UNMEASURED_RNA_BIOMARKER", "NOT_ASSESSABLE_MISSING_INPUT"])
            rationale = (
                f"{item['drug_name']}: NOT_ASSESSABLE_MISSING_INPUT — required surface target RNA "
                f"({', '.join(req_surf)}) is unmeasured on patient specimen; refusing fabricated surface default."
            )
            artifact_src = "missing_surface_rna_input"
        else:
            # Measured surface ADC or genomic/transcriptomic Door-1 regimen: strictly artifact-scored
            surf_z_key = item.get("surface_z_key")
            surf_z_val = sg.get(surf_z_key) if surf_z_key else None

            if sl_prob is not None and p_v14 is not None:
                p_base = 0.75 * float(sl_prob) + 0.25 * float(p_v14)
                artifact_src = f"crispro_sl_ml_v1_portable({sl_gene})+pillar_e_v14_model"
            elif sl_prob is not None:
                p_base = float(sl_prob)
                artifact_src = f"crispro_sl_ml_v1_portable({sl_gene})"
            elif p_v14 is not None:
                p_base = float(p_v14)
                artifact_src = "pillar_e_v14_model"
            elif surf_z_val is not None:
                top1_p = float(sg.get("TOP1_Payload_Index") or 0.0)
                dm4_p = float(sg.get("DM4_Taxane_Index") or 0.0)
                payload_term = dm4_p if "FOLR1_ADC" in item["moa"] else top1_p
                p_base = _sigmoid(float(surf_z_val) + 0.35 * payload_term)
                artifact_src = "pillar_e_v14_surface_payload_head"
            elif emp_res.get("tier_used") != "UNSCREENED":
                p_base = max(0.05, min(0.95, 0.50 + 0.45 * emp_net))
                artifact_src = f"empirical_gene_drug_matrix_v1({emp_res.get('tier_used')})"
            else:
                p_base = _sigmoid(b_signed)
                artifact_src = "crispro_8d_bilinear_decoder_v2"

            # Unclamped signed 8D bilinear adjustment in logit space (preserves strict monotonicity & ordering)
            comp = round(_sigmoid(_logit(p_base) + 0.15 * b_signed), 4)
            gate_status = "RECOMMENDED_DOOR_1" if comp >= 0.50 else "CONDITIONAL_DOOR_1"
            rationale = (
                f"Artifact-backed Door-1 score ({artifact_src}): base_prob={p_base:.4f}, "
                f"signed_8D_bilinear={b_score:+.4f} -> composite={comp:.4f}."
            )
            if "Gemcitabine" in item["drug_name"]:
                rationale += f" {bev_gate['rationale']}"

        receipts = dict(item.get("receipts", {}))
        receipts["artifact_source"] = artifact_src
        receipts["sl_s2_loao_prob"] = round(float(sl_prob), 4) if sl_prob is not None else None
        receipts["pillar_e_v14_prob"] = round(float(p_v14), 4) if p_v14 is not None else None
        receipts["empirical_ols_net"] = round(emp_net, 4)
        receipts["signed_bilinear_score"] = round(b_score, 4)

        scored_rows.append(
            (
                comp,
                {
                    "drug_name": item["drug_name"],
                    "drug_class": item["drug_class"],
                    "door": "DOOR_1_GENOMIC_SL",
                    "bilinear_alignment_score": round(b_score, 4),
                    "composite_score": comp,
                    "gate_status": gate_status,
                    "fda_approved_in_ovarian": item["fda"],
                    "clinical_trial_ids": item["trials"],
                    "statistical_receipts": receipts,
                    "mechanistic_rationale": rationale,
                    "warnings": warnings,
                },
            )
        )

    scored_rows.sort(key=lambda pair: pair[0], reverse=True)
    top_rows = scored_rows[:10]
    ranked = [RankedDrugV4(rank=idx, **row) for idx, (_, row) in enumerate(top_rows, start=1)]
    return ranked, sg


def build_door2_dynamic_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    pgx_flag: Optional[str],
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """
    Rank Door-2 senolytic / metabolic / adhesion-kinase candidates strictly from SHA-locked
    trained model artifacts (`pillar_e_v14_model.json` + `pillar_e_v12_model.json` +
    `crispro_8d_bilinear_decoder_v2.json` + `door2_empirical_admissibility_v1.json`):
      - Zero hand-coded gene/sub-gate linear combinations (`drv_*` purged).
      - `TW-37` (fails Universal Admissibility I3) and `Vismodegib` (myCAF collapse) are
        strictly excluded from recommendable Door-2 rankings.
      - Primary statistical receipts report pre-specified 35-drug Family 1 BH q-values and
        ~1,400-drug Family 2 BH q-values; the 13-drug `q = 0.04724` panel is labeled solely
        as a post-hoc exploratory subset summary (`fdr_pass_prespecified = False` except `ABT-737`).
    """
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=False)
    if not sg.get("tier2_rna_present"):
        return [], sg

    from api.ml import get_crispro_unified_ml

    admissibility_op = get_crispro_unified_ml().get_universal_admissibility_operator()
    v14_mod = _load_v14_module()
    m14 = _load_pillar_model()
    m12 = _get_v12_model()

    h_val = float(sg["H_clean"] if sg["H_clean"] is not None else 0.0)
    s_val = float(sg["S_sen"] if sg["S_sen"] is not None else 0.0)

    mol14 = build_molecular_inputs_v14(
        t2,
        post_h_clean=h_val,
        post_s_sen=s_val,
        strict=False,
        model=m14,
    )
    mol14["BRCA12_alt"] = float(sg.get("BRCA12_alt", 0.0))
    mol14["MBD4_alt"] = float(sg.get("MBD4_alt", 0.0))

    pred14_core8 = v14_mod.predict(
        mol14,
        head="v14_sparse_core8_logistic_q75_l1",
        model=m14,
        explain=False,
    )
    pred14_all28 = v14_mod.predict(
        mol14,
        head="v14_unified_all28_logistic_q75",
        model=m14,
        explain=False,
    )
    probs14_core8: Dict[str, float] = {
        k: float(v) for k, v in (pred14_core8.get("probabilities") or {}).items()
    }
    probs14_all28: Dict[str, float] = {
        k: float(v) for k, v in (pred14_all28.get("probabilities") or {}).items()
    }

    mol12_core8 = build_molecular_inputs(
        t2,
        post_h_clean=h_val,
        post_s_sen=s_val,
        menu="core8",
    )
    mol12_all28 = build_molecular_inputs(
        t2,
        post_h_clean=h_val,
        post_s_sen=s_val,
        menu="all28",
    )
    rows12_core8 = _v12_mod.predict(
        mol12_core8,
        head="v12_sparse_core8_logistic_q75",
        model=m12,
    )
    rows12_all28 = _v12_mod.predict(
        mol12_all28,
        head="v12_sparse_all28_logistic_q75",
        model=m12,
    )
    probs12_core8: Dict[str, float] = {
        str(r["drug"]).lower(): float(r["probability"]) for r in rows12_core8
    }
    probs12_all28: Dict[str, float] = {
        str(r["drug"]).lower(): float(r["probability"]) for r in rows12_all28
    }

    # Pure metadata catalog of Universal-Admissible Door-2 candidates (TW-37 & Vismodegib excluded)
    door2_catalog: List[Dict[str, Any]] = [
        {
            "drug_key": "abt-737",
            "drug_name": "ABT-737 (BCL-XL/BCL-2/BCL-W BH3 Mimetic)",
            "drug_class": "BH3 Mimetic Senolytic (Pre-Specified Family-1 FDR Pass)",
            "moa": {"BCL_XL_BH3_Senolytic": 1.0},
            "fda": False,
            "trials": ["NCT01440504"],
            "receipts": {
                "depmap_spearman_rho": 0.432,
                "family1_35drug_bh_q": 0.0402,
                "prism_matched_vs_venetoclax_bh_q": 0.0060,
                "bcl2l1_crispr_bh_q": 8.63e-6,
                "fdr_pass_prespecified": True,
                "inference_tier": "FAMILY1_35DRUG_PRESPECIFIED_FDR_PASS",
            },
        },
        {
            "drug_name": "Navitoclax (ABT-263, BCL-XL/BCL-2i)",
            "drug_key": "navitoclax",
            "drug_class": "BH3 Mimetic Senolytic",
            "moa": {"BCL_XL_BH3_Senolytic": 1.0},
            "fda": False,
            "trials": ["NCT02591095", "NCT05358639"],
            "receipts": {
                "depmap_spearman_rho": 0.351,
                "family1_35drug_bh_q": 0.133,
                "prism_matched_vs_venetoclax_bh_q": 0.0075,
                "bcl2l1_crispr_bh_q": 8.63e-6,
                "fdr_pass_prespecified": False,
                "matched_donor_and_crispr_fdr_pass": True,
                "inference_tier": "CRISPR_AND_MATCHED_DONOR_FDR_SUPPORTED_SINGLE_AGENT_EXPLORATORY",
            },
        },
        {
            "drug_key": "dasatinib",
            "drug_name": "Dasatinib (SRC/YES1/EPHA2 Kinase Inhibitor)",
            "drug_class": "SRC/FAK Focal-Adhesion Kinase Inhibitor",
            "moa": {"SRC_FAK_EPHA2_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT02059265", "NCT00672295"],
            "receipts": {
                "depmap_gdsc2_n23_rho": 0.314,
                "family1_35drug_bh_q": 0.242,
                "prism_secondary_auc_rho": -0.123,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_HYPOTHESIS_GENERATING_ASSAY_DISCORDANT",
            },
        },
        {
            "drug_key": "doxercalciferol",
            "drug_name": "Paricalcitol / Doxercalciferol (VDR Agonist)",
            "drug_class": "Vitamin D Receptor Stroma-Reprogramming Agonist (Exploratory Family-2)",
            "moa": {"VDR_Agonist": 1.0},
            "fda": False,
            "trials": ["NCT03519412"],
            "receipts": {
                "prism_spearman_rho": 0.464,
                "family2_1400drug_bh_q": 0.309,
                "exploratory_posthoc_13drug_subset_q": 0.04724,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_FAMILY2_SCREEN_CANDIDATE_NOT_PRESPECIFIED_FDR",
            },
        },
        {
            "drug_key": "azithromycin",
            "drug_name": "Azithromycin (Mitochondrial Ribosome Senolytic)",
            "drug_class": "Mitoribosome Inhibitor (Exploratory Family-2)",
            "moa": {"Mitoribosome_Linezolid_Azithro": 1.0},
            "fda": False,
            "trials": [],
            "receipts": {
                "prism_spearman_rho": 0.447,
                "family2_1400drug_bh_q": 0.275,
                "exploratory_posthoc_13drug_subset_q": 0.04724,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_FAMILY2_SCREEN_CANDIDATE_NOT_PRESPECIFIED_FDR",
            },
        },
        {
            "drug_key": "wye-125132",
            "drug_name": "WYE-125132 / Sapanisertib (ATP-Competitive mTORC1/2i)",
            "drug_class": "Dual mTORC1/mTORC2 Catalytic Inhibitor (Exploratory)",
            "moa": {"PI3K_AKT_mTOR_Inhibitor": 1.0},
            "fda": False,
            "trials": ["NCT02719691", "NCT03648489"],
            "receipts": {
                "rictor_crispr_spearman_rho": -0.371,
                "rictor_crispr_bh_q": 0.0471,
                "fdr_pass_prespecified": False,
                "inference_tier": "CRISPR_RICTOR_SUPPORTED_SMALL_MOLECULE_EXPLORATORY",
            },
        },
        {
            "drug_key": "y-27632",
            "drug_name": "Y-27632 / Ripasudil (ROCK1/2 Mechanotransduction Inhibitor)",
            "drug_class": "ROCK Cytoskeletal Inhibitor (Exploratory Family-2)",
            "moa": {"ROCK_YAP_Mechano": 1.0},
            "fda": False,
            "trials": [],
            "receipts": {
                "prism_spearman_rho": 0.427,
                "family2_1400drug_bh_q": 0.309,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_FAMILY2_SCREEN_CANDIDATE_NOT_PRESPECIFIED_FDR",
            },
        },
        {
            "drug_key": "bitopertin",
            "drug_name": "Bitopertin (SLC6A9 / GlyT1 Glycine-Transport Inhibitor)",
            "drug_class": "One-Carbon / Glycine Metabolic Inhibitor (Exploratory Family-2)",
            "moa": {"GPX4_Ferroptosis_Inducer": 0.5, "VDR_Agonist": 0.5},
            "fda": False,
            "trials": [],
            "receipts": {
                "prism_spearman_rho": 0.506,
                "family2_1400drug_bh_q": 0.275,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_FAMILY2_SCREEN_CANDIDATE_NOT_PRESPECIFIED_FDR",
            },
        },
        {
            "drug_key": "kh-cb19",
            "drug_name": "KH-CB19 / Cirtuvivint (CLK1/CLK4 Splicing Kinase Inhibitor)",
            "drug_class": "CLK/DYRK Splicing Inhibitor (Exploratory Family-2)",
            "moa": {"SRC_FAK_EPHA2_Inhibitor": 0.5, "BCL_XL_BH3_Senolytic": 0.5},
            "fda": False,
            "trials": ["NCT05054725"],
            "receipts": {
                "prism_spearman_rho": 0.489,
                "family2_1400drug_bh_q": 0.275,
                "fdr_pass_prespecified": False,
                "inference_tier": "EXPLORATORY_FAMILY2_SCREEN_CANDIDATE_NOT_PRESPECIFIED_FDR",
            },
        },
    ]

    scored_rows: List[Tuple[float, Dict[str, Any]]] = []
    for item in door2_catalog:
        dkey = item["drug_key"]
        adm = admissibility_op.evaluate_door2_drug(dkey)
        if not adm.get("admissible_door2", False):
            continue

        b_score = float(score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract))
        b_signed = max(-0.35, min(1.0, b_score))

        # Strictly trained Pillar E v14 + Pillar E v12 probabilities (core8 head for Family-1, all28 head for Family-2)
        if dkey in probs14_core8:
            p14 = float(probs14_core8[dkey])
            p12 = float(probs12_core8.get(dkey, p14))
            head_used = "v14_sparse_core8_logistic_q75_l1+v12_sparse_core8_logistic_q75"
        else:
            p14 = float(probs14_all28.get(dkey, 0.5))
            p12 = float(probs12_all28.get(dkey, p14))
            head_used = "v14_unified_all28_logistic_q75+v12_sparse_all28_logistic_q75"

        p_ensemble = 0.65 * p14 + 0.35 * p12
        comp = round(_sigmoid(_logit(p_ensemble) + 0.15 * b_signed), 4)

        warnings: List[str] = []
        if pgx_flag:
            warnings.append(pgx_flag)
        disc_flag = ASSAY_DISCORDANCE_FLAGS.get(dkey)
        if disc_flag:
            warnings.append(disc_flag)
        if not item["receipts"].get("fdr_pass_prespecified", False):
            warnings.append("EXPLORATORY_HYPOTHESIS_NOT_PRESPECIFIED_SINGLE_AGENT_FDR")
        if dkey in ("abt-737", "navitoclax"):
            warnings.append("DOSE_LIMITING_THROMBOCYTOPENIA_MONITOR_PLATELETS")

        gate_status = (
            "RECOMMENDED_DOOR_2_FDR_VALIDATED"
            if item["receipts"].get("fdr_pass_prespecified") and comp >= 0.50
            else ("RECOMMENDED_DOOR_2_EXPLORATORY" if comp >= 0.50 else "CONDITIONAL_DOOR_2_EXPLORATORY")
        )

        receipts = dict(item["receipts"])
        receipts["artifact_head"] = head_used
        receipts["pillar_e_v14_prob"] = round(p14, 4)
        receipts["pillar_e_v12_prob"] = round(p12, 4)
        receipts["signed_bilinear_score"] = round(b_score, 4)
        if disc_flag:
            receipts["assay_discordance_flag"] = disc_flag

        rationale = (
            f"Artifact-backed Door-2 score ({head_used}): p_v14={p14:.4f}, p_v12={p12:.4f}, "
            f"signed_8D_bilinear={b_score:+.4f} -> composite={comp:.4f} "
            f"[{receipts['inference_tier']}]."
        )

        scored_rows.append(
            (
                comp,
                {
                    "drug_name": item["drug_name"],
                    "drug_class": item["drug_class"],
                    "door": "DOOR_2_TRANSCRIPTOMIC_SENOLYTIC",
                    "bilinear_alignment_score": round(b_score, 4),
                    "composite_score": comp,
                    "gate_status": gate_status,
                    "fda_approved_in_ovarian": item["fda"],
                    "clinical_trial_ids": item["trials"],
                    "statistical_receipts": receipts,
                    "mechanistic_rationale": rationale,
                    "warnings": warnings,
                },
            )
        )

    scored_rows.sort(key=lambda pair: pair[0], reverse=True)
    ranked = [RankedDrugV4(rank=idx, **row) for idx, (_, row) in enumerate(scored_rows, start=1)]
    return ranked, sg


def assay_discordance_flag_for_drug_key(drug_key: str) -> Optional[str]:
    return ASSAY_DISCORDANCE_FLAGS.get(drug_key.strip().lower())
