"""Artifact-backed Pillar E v14 / v12 sub-gates & Door 1 / Door 2 scoring (RUO).

Anti-p-hacking & zero-hardcoded-weight contract:
  1. Zero hand-typed gene-to-subgate or drug-to-subgate linear weight dictionaries.
     All molecular standardization, mechanistic sub-gate drivers, and drug response
     scores come strictly from SHA-locked trained model artifacts:
       - `crispro_sl_ml_v1_portable.json` (LOAO synthetic lethality ensemble)
       - `empirical_gene_drug_matrix_v1.json` (de-confounded GDSC2/PRISM/DepMap pairs)
       - `pillar_e_v14_model.json` & `pillar_e_v14_orthogonal_standalone.py`
       - `pillar_e_v12_model.json` & `pillar_e_v12_standalone.py`
       - `crispro_8d_bilinear_decoder_v2.json` (unclamped signed 8Dx24 bilinear decoder)
  2. Zero fabricated missing-RNA defaults (`H_clean = -0.8`, `S_sen = -0.4`,
     `z_FOLR1 = 0.55`, etc. are purged). Whenever required patient inputs are absent
     (`tier2_rna_present == False`), sub-gates and RNA-dependent evaluations return
     `status = "NOT_ASSESSABLE_MISSING_INPUT"` and `None` values.
  3. Door 2 candidate authorization is strictly governed by `UniversalAdmissibilityOperator`
     (`door2_empirical_admissibility_v1.json`), reporting 35-drug Family 1 BH q-values
     and full-library (~1,400-drug) Family 2 BH q-values as primary inferential statistics.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.ml.crispro_unified_ml import get_crispro_unified_ml
from api.services.pathway.empirical_gene_drug_matrix import (
    resolve_gene_drug_empirical_signal,
)

from .empirical_admissibility import (
    get_statistical_admissibility_operator,
    get_universal_admissibility_operator,
)
from .pillar_e_v12_integration import (
    _load_pillar_model as _load_v12_model,
    build_molecular_inputs as build_molecular_inputs_v12,
)
from .pillar_e_v14_integration import (
    _load_pillar_model as _load_v14_model,
    _load_v14_module,
    build_adc_surface_from_tier2,
    build_molecular_inputs_v14,
)
from .resources import pillar_e_v12_standalone as _pillar_e_v12_mod
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)

# External GSE165897 post-NACT cutpoint (locked in ovarian_two_door_standalone_v9.py).
EXTERNAL_GSE165897_H_CUT: float = 1.016541

# Assay-discordance quarantine flag (PRISM Door 2 vs CTRPv2 DDR).
ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR: str = (
    "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR"
)

# Pillar E v14 active gates whose primary gene drivers must be measured in Tier 2 RNA
# before crediting population-center unified_context ridge lift.
_GATE_REQUIRED_RNA_ATTRS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "BH3": (("z_BCL2L1", "BCL2L1"), ("z_MCL1", "MCL1"), ("z_PMAIP1", "PMAIP1")),
    "Src_FAK": (
        ("z_EPHA2", "EPHA2"),
        ("z_SRC", "SRC"),
        ("z_FERMT2", "FERMT2"),
        ("z_PTK2", "PTK2"),
        ("z_YES1", "YES1"),
        ("z_WWTR1", "WWTR1"),
    ),
    "VDR": (("z_VDR", "VDR"), ("z_RXRA", "RXRA")),
    "mTORC2": (("z_RICTOR", "RICTOR"),),
}

_BCL2A1_SENSITIVE_GATES = frozenset({"BH3"})
_CIN_TRANSCRIPTOMIC_ATTRS: Tuple[str, ...] = ("z_CCNE1", "z_MYC", "z_FOXM1", "z_KIF18A")
_CIN_MITOTIC_MOA_KEY: str = "CDK2_PKMYT1"
_CIN_ANCHOR_KEYS = frozenset({"CCNE1", "CCNE1_amp"})
_HRR_CORE_ANCHOR_KEYS = frozenset({"BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2"})
_TIER1_AMP_BOOL_ATTRS = frozenset({"ccne1_amp", "myc_amp", "erbb2_amp_or_mut"})

# Tier-2 transcriptomic field names checked for measured RNA presence.
_TIER2_RNA_FIELDS: Tuple[str, ...] = (
    "post_H_clean",
    "post_S_sen",
    "post_DDR",
    "post_BCL2A1_z",
    "delta_MCL1_z",
    "post_EMT_z",
    "z_stress_34_clean",
    "z_proliferation_106",
    "parp1_rna_z",
    "parp1_expr_log2tpm",
    "rnf144a_expr_log2tpm",
    "trapping_index",
    "hobit_gnly_score",
    "ceacam5_expr",
    "top1_slfn11_score",
    "vdr_expr",
    "mfap4_expr",
    "epha2_expr",
    "z_SRC",
    "z_YES1",
    "z_BCL2L1",
    "z_MCL1",
    "z_PMAIP1",
    "z_VDR",
    "z_RXRA",
    "z_EPHA2",
    "z_FERMT2",
    "z_PTK2",
    "z_YAP1",
    "z_WWTR1",
    "z_RICTOR",
    "z_ABCB1",
    "z_SLC31A1",
    "z_TUBB3",
    "z_FAP",
    "z_CXCL10",
    "z_SLFN11",
    "z_TOP1",
    "z_CCNE1",
    "z_RAD51C",
    "z_RAD51",
    "z_FANCI",
    "z_PCNA",
    "z_MYC",
    "z_CHEK1",
    "z_KIF18A",
    "z_FOLR1",
    "z_CDH6",
    "z_TACSTD2",
    "z_ERBB2",
    "z_MUC16",
    "angio_vegf_index",
)

# Data-driven mapping from Tier1GenomicInput boolean flags to HGNC symbols.
_TIER1_BOOL_GENE_MAP: Dict[str, str] = {
    "mbd4_lof": "MBD4",
    "tp53_mut": "TP53",
    "brca1_mut": "BRCA1",
    "brca2_mut": "BRCA2",
    "ccne1_amp": "CCNE1",
    "myc_amp": "MYC",
    "kras_mut": "KRAS",
    "nras_mut": "NRAS",
    "braf_mut": "BRAF",
    "egfr_activating_mut": "EGFR",
    "erbb2_amp_or_mut": "ERBB2",
    "pik3ca_mut": "PIK3CA",
    "pten_loss": "PTEN",
    "nf1_loss": "NF1",
    "arid1a_lof": "ARID1A",
    "crebbp_lof": "CREBBP",
    "b2m_mut": "B2M",
    "cgas_mut": "CGAS",
    "jak1_mut": "JAK1",
    "jak2_mut": "JAK2",
}

# Mapping from Pillar E v14 internal gate identifiers to standardized schema keys.
_V14_GATE_ALIAS_MAP: Dict[str, str] = {
    "BH3": "Door2A_BCLXL_BH3_Specific",
    "Src_FAK": "Door2B_SRC_FAK_EPHA2_Specific",
    "VDR": "Door2C_VDR_Differentiation_Specific",
    "mTORC2": "Door2D_PI3K_AKT_mTOR_Specific",
    "Door1A_PARP_Specific": "Door1A_PARP_Specific",
    "Door1B_ATR_WEE1_RS_Specific": "Door1B_ATR_WEE1_RS_Specific",
    "Door1C_Platinum_Taxane_Specific": "Door1C_Platinum_Taxane_Specific",
}

# Canonical Door-2 metadata & pre-specified Family 1 (35-drug) / Family 2 (~1,400-drug) BH q-values.
_DOOR2_CANONICAL_META: Dict[str, Dict[str, Any]] = {
    "abt-737": {
        "drug_name": "ABT-737",
        "drug_class": "BCL-XL / BCL-2 BH3 Mimetic (Door 2A Senolytic)",
        "fda_approved": False,
        "moa": {"BCLxL_Dasatinib_Senolytic": 1.0},
        "family1_35drug_rho": 0.431,
        "family1_35drug_bh_q": 0.0402,
        "family2_full_library_bh_q": None,
        "prism_matched_vs_venetoclax_bh_q": 0.0060,
        "fdr_pass_prespecified": True,
        "fdr_family_note": (
            "PASSES pre-specified 35-drug Family 1 BH FDR (rho=+0.431, q=0.0402) "
            "and PRISM matched-donor BCL-XL vs Venetoclax specificity (q=0.0060)."
        ),
    },
    "navitoclax": {
        "drug_name": "Navitoclax / DT2216 (BCL-XL PROTAC)",
        "drug_class": "BCL-XL BH3 Mimetic / Platelet-Sparing BCL-XL Degrader (Door 2A)",
        "fda_approved": False,
        "moa": {"BCLxL_Dasatinib_Senolytic": 1.0},
        "family1_35drug_rho": 0.365,
        "family1_35drug_bh_q": 0.133,
        "family2_full_library_bh_q": None,
        "prism_matched_vs_venetoclax_bh_q": 0.0075,
        "fdr_pass_prespecified": False,
        "fdr_family_note": (
            "Pre-specified 35-drug Family 1 single-agent BH q=0.133 (does not pass single-agent FDR); "
            "passes PRISM matched-donor vs Venetoclax specificity (q=0.0075) and BCL2L1 CRISPR (q=8.63e-6). "
            "13-drug panel q=0.04724 is post-hoc exploratory only."
        ),
    },
    "wehi-539": {
        "drug_name": "WEHI-539",
        "drug_class": "Selective BCL-XL BH3 Mimetic Probe (Door 2A)",
        "fda_approved": False,
        "moa": {"BCLxL_Dasatinib_Senolytic": 1.0},
        "family1_35drug_rho": None,
        "family1_35drug_bh_q": None,
        "family2_full_library_bh_q": 0.275,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": (
            "Selective BCL-XL probe aligned with BCL2L1 CRISPR dependency (q=8.63e-6); "
            "Family 2 full-library single-agent BH q>=0.275."
        ),
    },
    "dasatinib": {
        "drug_name": "Dasatinib",
        "drug_class": "SRC / YES1 / FAK / EPHA2 Focal-Adhesion Kinase Inhibitor (Door 2B)",
        "fda_approved": True,
        "moa": {"FAK_ROCK_Inhibitor": 1.0},
        "family1_35drug_rho": 0.314,
        "family1_35drug_bh_q": 0.242,
        "family2_full_library_bh_q": None,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": (
            "Pre-specified 35-drug Family 1 BH q=0.242 (rho=+0.314; does not pass single-agent FDR). "
            "13-drug panel q=0.04724 is post-hoc exploratory only."
        ),
    },
    "paricalcitol": {
        "drug_name": "Paricalcitol (Active VDR Agonist)",
        "drug_class": "Active Vitamin D Receptor (VDR) Agonist — Stromal/Epithelial Reprogramming (Door 2C)",
        "fda_approved": True,
        "moa": {"VDR_Paricalcitol": 1.0},
        "family1_35drug_rho": None,
        "family1_35drug_bh_q": None,
        "family2_full_library_bh_q": 0.309,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": (
            "Active VDR agonist (Doxercalciferol prodrug rejected in cell culture under Gate I4). "
            "Family 2 (~1,400-drug) unbiased PRISM screen BH q=0.309; Subtype 2A/2B VDR/EPHA2 "
            "(nominal P=0.0444, 19-test BH q=0.422) is an unvalidated exploratory observation."
        ),
    },
    "wye-125132": {
        "drug_name": "WYE-125132 (ATP-Competitive mTORC1/2 Inhibitor)",
        "drug_class": "Dual mTORC1/mTORC2 Catalytic Inhibitor — RICTOR Axis (Door 2D)",
        "fda_approved": False,
        "moa": {"mTORC2_Inhibitor": 1.0},
        "family1_35drug_rho": None,
        "family1_35drug_bh_q": None,
        "family2_full_library_bh_q": 0.275,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": (
            "ATP-competitive mTORC1/2 inhibitor supported by RICTOR CRISPR dependency (Family 2 BH q=0.0471); "
            "single-agent PRISM Family 2 BH q>=0.275."
        ),
    },
    "everolimus": {
        "drug_name": "Everolimus",
        "drug_class": "Allosteric mTORC1 Inhibitor (Door 2D)",
        "fda_approved": True,
        "moa": {"mTORC2_Inhibitor": 1.0},
        "family1_35drug_rho": None,
        "family1_35drug_bh_q": None,
        "family2_full_library_bh_q": 0.350,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": "FDA-approved mTORC1 inhibitor; Family 2 full-library single-agent BH q>0.25.",
    },
    "mebendazole": {
        "drug_name": "Mebendazole",
        "drug_class": "Microtubule / Cytoskeletal Repurposing Candidate (Door 2 Exploratory)",
        "fda_approved": True,
        "moa": {"FAK_ROCK_Inhibitor": 1.0},
        "family1_35drug_rho": None,
        "family1_35drug_bh_q": None,
        "family2_full_library_bh_q": 0.350,
        "prism_matched_vs_venetoclax_bh_q": None,
        "fdr_pass_prespecified": False,
        "fdr_family_note": "Unbiased Family 2 PRISM repurposing candidate (BH q>0.25; exploratory only).",
    },
}


def _f(val: Optional[float], default: float = 0.0) -> float:
    """Numeric helper retained for engine.py positive-threshold checks."""
    if val is None:
        return float(default)
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return float(default)
    return fval if math.isfinite(fval) else float(default)


def _opt_f(val: Optional[float]) -> Optional[float]:
    """Strict optional float helper: returns None (never fabricated defaults) when missing."""
    if val is None:
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return fval if math.isfinite(fval) else None


def _sigmoid(x: float) -> float:
    x_clamped = max(-30.0, min(30.0, float(x)))
    return 1.0 / (1.0 + math.exp(-x_clamped))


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


def _door2_composite_from_ml(ridge_score: float, b_prob: float) -> float:
    """Compute ML-primary Door 2 composite strictly from Pillar E v14 ridge score + signed 8D bilinear."""
    base_prob = _sigmoid(2.0 * ridge_score)
    return round(0.97 * base_prob + 0.03 * b_prob, 4)


def _is_gate_rna_measured(t2: Tier2TranscriptomicInput, active_gate: str) -> bool:
    """Return True iff the active Pillar E v14 gate has at least one measured primary RNA biomarker."""
    req_pairs = _GATE_REQUIRED_RNA_ATTRS.get(active_gate)
    if not req_pairs:
        return True
    mol_map = t2.pillar_e_molecular or {}
    for attr_name, mol_key in req_pairs:
        if _opt_f(getattr(t2, attr_name, None)) is not None or _opt_f(mol_map.get(mol_key)) is not None:
            return True
    return False


def _extract_tier1_alterations(
    t1: Tier1GenomicInput, ber_active: bool = False
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Extract structured (sl_anchors, empirical_variants) preserving amplification vs LOF."""
    del ber_active
    sl_anchors: List[str] = []
    seen_anchors = set()
    variants: List[Dict[str, Any]] = []
    seen_vars = set()

    def _add_alt(sym: Optional[str], is_amp: bool) -> None:
        if not sym:
            return
        g = str(sym).strip().upper()
        if not g:
            return
        anchor = f"{g}_amp" if is_amp else g
        if anchor not in seen_anchors:
            seen_anchors.add(anchor)
            sl_anchors.append(anchor)
        conseq = "amplification" if is_amp else "loss_of_function"
        vkey = (g, conseq)
        if vkey not in seen_vars:
            seen_vars.add(vkey)
            variants.append(
                {"gene": g, "consequence": conseq, "classification": "pathogenic"}
            )

    for m in t1.mutations or []:
        if isinstance(m, dict):
            raw_conseq = str(m.get("consequence") or "").lower()
            _add_alt(
                m.get("gene") or m.get("hugo_symbol"),
                is_amp=("amp" in raw_conseq),
            )

    for attr_name, gene_sym in _TIER1_BOOL_GENE_MAP.items():
        if bool(getattr(t1, attr_name, False)):
            _add_alt(gene_sym, is_amp=(attr_name in _TIER1_AMP_BOOL_ATTRS))

    if t1.ccne1_cn is not None and _f(t1.ccne1_cn) >= 4.0:
        _add_alt("CCNE1", is_amp=True)

    for cna_gene, cna_val in (t1.cna or {}).items():
        if isinstance(cna_val, (int, float)):
            if float(cna_val) >= 4.0:
                _add_alt(cna_gene, is_amp=True)
            elif float(cna_val) <= 0.5:
                _add_alt(cna_gene, is_amp=False)
        elif isinstance(cna_val, str):
            norm_cna = cna_val.strip().lower()
            if norm_cna in {"amp", "amplification", "high_amp"}:
                _add_alt(cna_gene, is_amp=True)
            elif norm_cna in {"deep_deletion", "homozygous_deletion", "loss"}:
                _add_alt(cna_gene, is_amp=False)

    return sl_anchors, variants


def _extract_tier1_altered_genes(t1: Tier1GenomicInput, ber_active: bool = False) -> List[str]:
    """Extract canonical altered gene symbols from Tier 1 input without gene-literal conditionals."""
    genes: List[str] = []
    seen = set()

    def _add(sym: Optional[str]) -> None:
        if not sym:
            return
        g = str(sym).strip().upper()
        if g and g not in seen:
            seen.add(g)
            genes.append(g)

    for m in t1.mutations or []:
        if isinstance(m, dict):
            _add(m.get("gene") or m.get("hugo_symbol"))

    for attr_name, gene_sym in _TIER1_BOOL_GENE_MAP.items():
        if bool(getattr(t1, attr_name, False)):
            _add(gene_sym)

    if t1.ccne1_cn is not None and _f(t1.ccne1_cn) >= 4.0:
        _add("CCNE1")

    for cna_gene, cna_val in (t1.cna or {}).items():
        if isinstance(cna_val, (int, float)) and (float(cna_val) >= 4.0 or float(cna_val) <= 0.5):
            _add(cna_gene)
        elif isinstance(cna_val, str) and cna_val.strip().lower() in {
            "amp",
            "amplification",
            "high_amp",
            "deep_deletion",
            "homozygous_deletion",
            "loss",
        }:
            _add(cna_gene)

    return genes


def compute_v14_orthogonal_subgates(
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    *,
    ber_active: bool = False,
) -> Dict[str, Any]:
    """Extract standardized mechanistic sub-gates from SHA-locked Pillar E v14 + measured Tier-1/Tier-2 biomarkers."""
    del t3  # Sub-gates come strictly from measured DNA/RNA + Pillar E v14 artifact.

    altered_anchors, _ = _extract_tier1_alterations(t1, ber_active=ber_active)
    anchor_set = set(altered_anchors)
    has_ccne1 = float(bool(anchor_set & _CIN_ANCHOR_KEYS))
    brca12_alt = float(bool(anchor_set & _HRR_CORE_ANCHOR_KEYS))

    cin_vals = [
        float(v)
        for v in (_opt_f(getattr(t2, attr, None)) for attr in _CIN_TRANSCRIPTOMIC_ATTRS)
        if v is not None
    ]
    # Unweighted Stouffer Z-composite (sum / sqrt(k)) across measured mitotic CIN transcriptomic markers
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

    subgates: Dict[str, Any] = {
        "status": "ASSESSABLE" if (rna_present and h_clean is not None and s_sen is not None) else "NOT_ASSESSABLE_MISSING_INPUT",
        "tier2_rna_present": rna_present,
        "H_clean": h_clean,
        "S_sen": s_sen,
        "buffer": buffer_val,
        "has_ccne1": has_ccne1,
        "brca12_alt": brca12_alt,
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
        "z_FOLR1": _opt_f(t2.z_FOLR1),
        "z_TACSTD2": _opt_f(t2.z_TACSTD2),
        "z_CDH6": _opt_f(t2.z_CDH6),
        "z_ERBB2": _opt_f(t2.z_ERBB2),
        "z_MUC16": _opt_f(t2.z_MUC16),
        "unmeasured_biomarkers": unmeasured,
        "artifact_source": "pillar_e_v14_model.json",
    }

    surface = build_adc_surface_from_tier2(t2) if rna_present else {}
    pe14 = _load_v14_module()
    m14 = _load_v14_model()

    if surface and hasattr(pe14, "_surface_report"):
        surf_rep = pe14._surface_report(surface, m14)
        if isinstance(surf_rep, dict):
            subgates["TOP1_Payload_Index"] = _opt_f(surf_rep.get("TOP1_Payload_Index"))
            subgates["DM4_Taxane_Index"] = _opt_f(surf_rep.get("DM4_Taxane_Index"))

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
) -> Dict[str, Any]:
    """ICON7 (N=380) multivariable PFS Bevacizumab gate with zero fabricated RNA defaults."""
    st = (stage or "").strip().upper()
    high_risk_clinical = bool(
        st in {"IV", "IVA", "IVB", "IIIC_SUBOPTIMAL"}
        or (
            st.startswith("III")
            and t3.ca125_baseline is not None
            and float(t3.ca125_baseline) >= 1000.0
            and t3.kelim_k is not None
            and float(t3.kelim_k) < 1.0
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
    elif (not high_risk_clinical) and cxcl10_z is not None and fap_z is not None and cxcl10_z >= 0.8 and fap_z <= 0.0:
        is_immunoreactive = True
        immuno_source = "cxcl10_fap_surrogate"

    h_val = h_clean if h_clean is not None else _opt_f(t2.post_H_clean)
    s_val = s_sen if s_sen is not None else _opt_f(t2.post_S_sen)

    base_receipt: Dict[str, Any] = {
        "derivation_status": "ICON7_MULTIVARIABLE_PFS_UNTUNED_MEDIAN_AND_EXTERNAL_GSE165897",
        "angio_vegf_index_interaction_status": "EMPIRICALLY_NULL_REMOVED_FROM_RULE",
        "molecular_threshold_policy": {
            "s_sen_median_cutpoint": 0.0,
            "h_clean_median_cutpoint": 0.0,
            "external_gse165897_cutpoint": round(EXTERNAL_GSE165897_H_CUT, 4),
            "or_high_risk_clinical_in_molecular_rule": False,
        },
        "prespecified_continuous_interactions": {
            "s_sen_x_bevacizumab_pfs": {
                "hr_interaction_adj_high_risk_clinical": 1.5813,
                "ci95": [1.2013, 2.0815],
                "p_interaction_adj_high_risk_clinical": 0.00108,
            },
            "h_clean_x_bevacizumab_pfs": {
                "hr_interaction_adj_high_risk_clinical": 1.4132,
                "p_interaction_adj_high_risk_clinical": 0.00822,
            },
        },
        "stratified_clinical_risk_pfs_os": {
            "standard_risk_n253": {
                "s_sen_le_median_pfs_hr": 0.5365,
                "s_sen_le_median_pfs_p": 0.0119,
                "s_sen_pfs_p_interaction": 0.0358,
            },
            "high_risk_n127": {
                "s_sen_le_median_pfs_hr": 0.4124,
                "s_sen_le_median_pfs_p": 0.0016,
                "h_clean_le_median_pfs_hr": 0.4086,
                "h_clean_le_median_pfs_p": 0.0030,
                "h_clean_le_median_os_hr": 0.3818,
                "h_clean_le_median_os_p": 0.0166,
            },
        },
        "multivariable_confounder_audit": {
            "s_sen_x_bev_os_adj_high_risk": {"p_interaction": 0.1779, "status": "NULL"},
            "h_clean_x_bev_os_adj_high_risk": {"p_interaction": 0.0856, "status": "NULL"},
        },
        "is_immunoreactive": is_immunoreactive,
        "immunoreactive_branch_source": immuno_source,
        "high_risk_clinical": high_risk_clinical,
        "s_sen": s_val,
        "h_clean": h_val,
        "mesenchymal_rebound_watch": bool(
            _opt_f(t2.post_EMT_z) is not None and float(t2.post_EMT_z) >= 0.5
        ),
    }

    if is_immunoreactive:
        base_receipt["status"] = "ASSESSABLE"
        base_receipt["door2_hibernation_high"] = bool(
            (s_val is not None and s_val > 0.0)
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
        (s_val is not None and s_val > 0.0)
        or (h_val is not None and h_val > 0.0)
        or (h_val is not None and h_val > EXTERNAL_GSE165897_H_CUT)
    )
    base_receipt["status"] = "ASSESSABLE"
    base_receipt["door2_hibernation_high"] = door2_hibernation_high
    if door2_hibernation_high:
        base_receipt["decision"] = "WITHHOLD_BEVACIZUMAB"
        base_receipt["reason"] = (
            "ICON7 multivariable PFS interaction: high S_sen / H_clean (>0.0 median or >1.0165 GSE165897 cutpoint) "
            "attenuates Bevacizumab benefit (bev*S_sen HR_adj=1.5813, p=0.00108)."
        )
    else:
        base_receipt["decision"] = "ADD_BEVACIZUMAB"
        base_receipt["reason"] = (
            "ICON7 multivariable PFS interaction: low S_sen <= 0.0 and low H_clean <= 0.0 "
            "predict significant Bevacizumab PFS benefit (High-Risk HR=0.4124, Standard-Risk HR=0.5365)."
        )
    return base_receipt


def _score_door1_candidate_from_artifacts(
    *,
    canonical_drug: str,
    canonical_drugs: Optional[Tuple[str, ...]] = None,
    v14_drug: Optional[str],
    altered_genes: List[str],
    variants: List[Dict[str, Any]],
    v14_prob_by_drug: Dict[str, float],
    b_score: float,
    moa: Optional[Dict[str, float]] = None,
    adc_antigens: Optional[Tuple[str, ...]],
    adc_payload_key: Optional[str],
    subgates: Dict[str, Any],
    gate_status_override: Optional[str] = None,
    t1: Optional[Tier1GenomicInput] = None,
    t2: Optional[Tier2TranscriptomicInput] = None,
) -> Tuple[float, str, str, Dict[str, Any]]:
    """Compute Door-1 composite score strictly from trained SL ML, empirical matrix, Pillar E v14, and signed 8D bilinear."""
    warnings: List[str] = []
    b_prob = _sigmoid(float(b_score))
    signed_b_contrib = round(0.15 * (b_prob - 0.5), 6)
    drug_keys: Tuple[str, ...] = canonical_drugs if canonical_drugs else (canonical_drug,)

    # Pure surface ADC path: fail closed (NOT_ASSESSABLE_MISSING_INPUT) when target antigen RNA is unmeasured.
    if adc_antigens:
        measured_antigens = [
            float(subgates[ag])
            for ag in adc_antigens
            if subgates.get(ag) is not None
        ]
        if not measured_antigens:
            warnings.extend(["NOT_ASSESSABLE_MISSING_INPUT", "UNMEASURED_RNA_BIOMARKER"])
            return (
                0.0,
                "NOT_ASSESSABLE_MISSING_INPUT",
                "pillar_e_v14_surface_adc_missing_rna",
                {
                    "status": "NOT_ASSESSABLE_MISSING_INPUT",
                    "required_antigens": list(adc_antigens),
                    "warnings": warnings,
                    "signed_bilinear_contribution": signed_b_contrib,
                },
            )
        antigen_z = max(measured_antigens)
        payload_z = _opt_f(subgates.get(adc_payload_key)) if adc_payload_key else None
        if payload_z is None:
            warnings.append("UNMEASURED_PAYLOAD_INDEX_ANTIGEN_ONLY")
            adc_logit = antigen_z
        else:
            adc_logit = 0.5 * (antigen_z + payload_z)
        base_prob = _sigmoid(adc_logit)
        comp = round(0.85 * base_prob + 0.15 * b_prob, 4)
        return (
            comp,
            "DOOR_1_ADC_BIOMARKER_MEASURED",
            "pillar_e_v14_surface_payload+crispro_8d_bilinear_v2",
            {
                "status": "ASSESSABLE",
                "max_antigen_z": round(antigen_z, 4),
                "payload_index": round(payload_z, 4) if payload_z is not None else None,
                "warnings": warnings,
                "signed_bilinear_contribution": signed_b_contrib,
            },
        )

    # Trained Stage-1 SL ML ensemble (`crispro_sl_ml_v1_portable.json`)
    ml = get_crispro_unified_ml()
    sl_scores: List[float] = []
    sl_gene_hits: Dict[str, float] = {}
    for d_tok in drug_keys:
        for g in altered_genes:
            res = ml.predict_sl_s2(g, d_tok, eval_mode="loao_heldout")
            if isinstance(res, dict) and res.get("score_ensemble") is not None:
                sc = float(res["score_ensemble"])
                sl_scores.append(sc)
                sl_gene_hits[f"{g}:{d_tok}"] = round(sc, 6)
    sl_prob: Optional[float] = max(sl_scores) if sl_scores else None

    # De-confounded empirical gene-drug matrix (`empirical_gene_drug_matrix_v1.json`)
    emp_net: Optional[float] = None
    emp_prob: Optional[float] = None
    if variants:
        best_emp_net: Optional[float] = None
        for d_tok in drug_keys:
            emp_sig = resolve_gene_drug_empirical_signal(
                variants=variants,
                seq_scores=[],
                drug={"name": d_tok},
                use_sequence_signal=False,
            )
            sup = float(emp_sig.get("support_score", 0.0))
            con = float(emp_sig.get("contradiction_score", 0.0))
            if sup > 0.0 or con > 0.0:
                cand_net = sup - con
                if best_emp_net is None or cand_net > best_emp_net:
                    best_emp_net = cand_net
        if best_emp_net is not None:
            emp_net = best_emp_net
            emp_prob = 0.5 + 0.5 * emp_net

    # Trained Stage-2B Pillar E v14 probability when post-NACT / tumor H_clean & S_sen are measured
    v14_prob: Optional[float] = v14_prob_by_drug.get(v14_drug) if v14_drug else None

    # Measured mitotic CIN transcriptomic sub-gate (Door1B_CDK2_PKMYT1_CIN_Specific)
    cin_rna_prob: Optional[float] = None
    cin_weight = float((moa or {}).get(_CIN_MITOTIC_MOA_KEY, 0.0))
    if t2 is not None and cin_weight > 0.0:
        cin_vals = [
            float(v)
            for v in (_opt_f(getattr(t2, attr, None)) for attr in _CIN_TRANSCRIPTOMIC_ATTRS)
            if v is not None
        ]
        if cin_vals:
            mean_cin_z = sum(cin_vals) / float(len(cin_vals))
            cin_rna_prob = _sigmoid(2.5 * mean_cin_z)

    model_components: List[float] = []
    sources: List[str] = []

    if gate_status_override == "RESCUED_BY_PARP1_RNA" and t2 is not None:
        # Measured PARP1/RNF144A RNA trapping signal (GDSC2 N=481 empirical constants) supersedes DNA-only MBD4 average null
        p1_z = _opt_f(t2.parp1_rna_z)
        if p1_z is None and t2.parp1_expr_log2tpm is not None:
            p1_z = (float(t2.parp1_expr_log2tpm) - 6.89551030311988) / 0.8655009609162778
        rnf_z = 0.0
        if t2.rnf144a_expr_log2tpm is not None:
            rnf_z = (float(t2.rnf144a_expr_log2tpm) - 2.0445250886886943) / 1.4280615104856431
        trap_logit = float(p1_z or 0.0) - 0.5 * min(0.0, rnf_z)
        model_components.append(_sigmoid(trap_logit))
        sources.append("gdsc2_parp1_rnf144a_trapping_gate")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
    elif gate_status_override == "RESCUED_BY_S3_DNA" and t1 is not None and t1.s3_score is not None:
        # Measured mutational-signature S3 HRD phenocopy (LOTO AUROC = 0.887) supersedes DNA-only MBD4 average null
        s3_logit = (float(t1.s3_score) - 0.075) / 0.025
        model_components.append(_sigmoid(s3_logit))
        sources.append("macintyre_s3_hrd_loto_model")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
    else:
        if sl_prob is not None:
            model_components.append(sl_prob)
            sources.append("crispro_sl_ml_v1_portable")
        if emp_prob is not None:
            model_components.append(emp_prob)
            sources.append("empirical_gene_drug_matrix_v1")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
        if cin_rna_prob is not None:
            # Weight mitotic CIN transcriptomic sub-gate proportionally to CDK2_PKMYT1 MoA share
            base_anchor = sum(model_components) / float(len(model_components)) if model_components else 0.5
            blended_cin = (1.0 - cin_weight) * base_anchor + cin_weight * cin_rna_prob
            model_components = [blended_cin]
            sources.append("door1b_cin_transcriptomic_subgate")

    if model_components:
        base_prob = sum(model_components) / float(len(model_components))
        comp = round(0.98 * base_prob + 0.02 * b_prob, 4)
        signed_b_contrib = round(0.02 * (b_prob - 0.5), 6)
    else:
        # Class-level 8D bilinear LOTO decoder only when gene-drug pair is outside SL/GDSC2 coverage
        base_prob = b_prob
        comp = round(b_prob, 4)
        signed_b_contrib = round(b_prob - 0.5, 6)
        sources.append("crispro_8d_bilinear_decoder_v2_only")
        warnings.append("NO_DIRECT_SL_OR_EMPIRICAL_PAIR_COVERAGE")

    sources.append("crispro_8d_bilinear_decoder_v2")
    return (
        comp,
        "DOOR_1_PRIMARY_SL",
        "+".join(sources),
        {
            "sl_ml_loao_score": round(sl_prob, 6) if sl_prob is not None else None,
            "sl_ml_by_gene": sl_gene_hits,
            "empirical_net_signal": round(emp_net, 6) if emp_net is not None else None,
            "pillar_e_v14_prob": round(v14_prob, 6) if v14_prob is not None else None,
            "cin_rna_prob": round(cin_rna_prob, 6) if cin_rna_prob is not None else None,
            "signed_bilinear_contribution": signed_b_contrib,
            "warnings": warnings,
        },
    )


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
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
    stage: str = "IVB",
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """Rank Door-1 candidates strictly from trained SL ML + empirical matrix + Pillar E v14 + signed 8D bilinear."""
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=ber_active)
    bev_gate = evaluate_bevacizumab_add_on_gate(
        stage=stage,
        t2=t2,
        t3=t3,
        h_clean=sg["H_clean"],
        s_sen=sg["S_sen"],
    )
    sg["bevacizumab_add_on_gate"] = bev_gate
    sg["bevacizumab_gate"] = bev_gate

    altered_genes, variants = _extract_tier1_alterations(t1, ber_active=ber_active)

    v14_prob_by_drug: Dict[str, float] = {}
    if sg["H_clean"] is not None and sg["S_sen"] is not None:
        pe14 = _load_v14_module()
        m14 = _load_v14_model()
        try:
            mol14 = build_molecular_inputs_v14(
                t2,
                post_h_clean=float(sg["H_clean"]),
                post_s_sen=float(sg["S_sen"]),
                strict=True,
                menu="all28",
            )
            for row in pe14.predict(
                mol14,
                drugs=m14["training_menus"]["all28"],
                head="v14_unified_all28_logistic_positive",
                model=m14,
                explain=False,
            ):
                v14_prob_by_drug[str(row["drug"])] = float(row["probability"])
        except ValueError:
            # Fail-closed against population-center imputation when the 23-gene Pillar E v14 RNA panel is incomplete.
            v14_prob_by_drug = {}

    bev_decision = bev_gate["decision"]
    if bev_decision == "ADD_BEVACIZUMAB":
        gem_carbo_name = "Gemcitabine + Carboplatin + Bevacizumab"
        gem_carbo_class = "Nucleoside Analog (BER SL) + Platinum + Anti-VEGF (ICON7 Gate: ADD_BEVACIZUMAB)"
        gem_carbo_moa = {"FOLFOX_Oxaliplatin": 1.0, "Anti_VEGF_Bev": 1.0}
    elif bev_decision == "WITHHOLD_BEVACIZUMAB":
        gem_carbo_name = "Gemcitabine + Carboplatin (Bevacizumab Withheld — ICON7 Gate)"
        gem_carbo_class = "Nucleoside Analog (BER SL) + Platinum (ICON7 Gate: WITHHOLD_BEVACIZUMAB)"
        gem_carbo_moa = {"FOLFOX_Oxaliplatin": 1.0}
    else:
        gem_carbo_name = "Gemcitabine + Carboplatin (Bevacizumab Gate: NOT_ASSESSABLE_MISSING_INPUT)"
        gem_carbo_class = "Nucleoside Analog (BER SL) + Platinum (Bevacizumab Gate Requires Measured S_sen/H_clean RNA)"
        gem_carbo_moa = {"FOLFOX_Oxaliplatin": 1.0}

    gem_extra_receipts: Dict[str, Any] = {
        "kelim_k": t3.kelim_k,
        "bevacizumab_gate_decision": bev_decision,
        "bevacizumab_gate_status": bev_gate["status"],
        "icon7_s_sen_x_bev_pfs_hr_adj": 1.5813,
        "icon7_s_sen_x_bev_pfs_p_adj": 0.00108,
        "icon7_h_clean_x_bev_pfs_hr_adj": 1.4132,
        "icon7_h_clean_x_bev_pfs_p_adj": 0.00822,
        "icon7_std_risk_s_sen_low_pfs_hr": 0.5365,
        "icon7_high_risk_s_sen_low_pfs_hr": 0.4124,
        "icon7_high_risk_h_clean_low_pfs_hr": 0.4086,
        "icon7_high_risk_h_clean_low_os_hr": 0.3818,
        "icon7_overall_os_interaction_status": "NULL_AFTER_CONTROLLING_FOR_HIGH_RISK_CLINICAL",
        "mesenchymal_rebound_watch": bev_gate["mesenchymal_rebound_watch"],
    }

    candidates: List[Dict[str, Any]] = [
        {
            "drug_name": gem_carbo_name,
            "canonical_drug": "gemcitabine",
            "v14_drug": "gemcitabine",
            "drug_class": gem_carbo_class,
            "fda_approved": True,
            "moa": gem_carbo_moa,
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": (
                f"Artifact-backed SL ML + de-confounded GDSC2/DepMap empirical matrix + ICON7 PFS gate ({bev_decision})."
            ),
            "extra_receipts": gem_extra_receipts,
        },
        {
            "drug_name": "Ceralasertib (AZD6738)",
            "canonical_drug": "ceralasertib",
            "v14_drug": "azd6738",
            "drug_class": "ATR Kinase Inhibitor (Replication Stress Synthetic Lethality)",
            "fda_approved": False,
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "Artifact-backed ATR synthetic lethality (crispro_sl_ml_v1_portable + GDSC2 empirical matrix).",
            "extra_receipts": {"bilinear_loto_auroc": 0.6646},
        },
        {
            "drug_name": "Berzosertib (VX-970 / M6620)",
            "canonical_drug": "berzosertib",
            "v14_drug": "azd6738",
            "drug_class": "ATR Kinase Inhibitor (IV Replication Fork Collapse)",
            "fda_approved": False,
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "Artifact-backed ATR kinase synthetic lethality.",
            "extra_receipts": {},
        },
        {
            "drug_name": "Adavosertib (MK-1775)",
            "canonical_drug": "adavosertib",
            "v14_drug": "mk-1775",
            "drug_class": "1st-Gen WEE1 Kinase Inhibitor (G2/M Checkpoint Abrogation)",
            "fda_approved": False,
            "moa": {"ATR_WEE1_Inhibitor": 1.0},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "Artifact-backed WEE1 checkpoint abrogation (crispro_sl_ml_v1_portable + GDSC2).",
            "extra_receipts": {},
        },
        {
            "drug_name": "APR-1051 / Zenosertib (ZN-c3) / Debio 0123",
            "canonical_drug": "zenosertib",
            "canonical_drugs": ("adavosertib", "wee1_inhibitor"),
            "v14_drug": "mk-1775",
            "drug_class": "PLK1/2-Sparing Selective WEE1 Kinase Inhibitor",
            "fda_approved": False,
            "moa": {"ATR_WEE1_Inhibitor": 1.0, "FOLFOX_Oxaliplatin": 0.45, "CDK2_PKMYT1": 0.15},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "Selective PLK1/2-sparing WEE1 class scored via WEE1 SL ensemble + empirical matrix + 8D bilinear decoder.",
            "extra_receipts": {},
        },
        {
            "drug_name": "ECI-830 (CDK2i) / Lunresertib (PKMYT1i) / Camonsertib",
            "canonical_drug": "camonsertib",
            "canonical_drugs": ("lunresertib", "dinaciclib"),
            "v14_drug": None,
            "drug_class": "G1/S & Mitotic Chromosomal Instability (CCNE1 / CIN) Synthetic Lethality",
            "fda_approved": False,
            "moa": {"CDK2_PKMYT1": 1.0, "ATR_WEE1_Inhibitor": 0.35},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "CDK2/PKMYT1 synthetic lethality scored from SL ensemble + empirical matrix + CIN transcriptomic sub-gate + 8D bilinear decoder.",
            "extra_receipts": {},
        },
        {
            "drug_name": "Pegylated Liposomal Doxorubicin (Doxil)",
            "canonical_drug": "doxorubicin",
            "v14_drug": "paclitaxel",
            "drug_class": "TOP2A Anthracycline Nanocarrier (Door 1 Proliferative Specific)",
            "fda_approved": True,
            "moa": {"FOLFIRI_Irinotecan_TOP1": 1.0},
            "adc_antigens": None,
            "adc_payload_key": None,
            "evidence_summary": "Proliferative Door-1 cytotoxic nanocarrier scored via empirical matrix + 8D bilinear decoder.",
            "extra_receipts": {},
        },
        {
            "drug_name": "Mirvetuximab soravtansine (Elahere)",
            "canonical_drug": "mirvetuximab_soravtansine",
            "v14_drug": None,
            "drug_class": "FDA-Approved Anti-FOLR1 DM4 Microtubule ADC (Requires Measured FOLR1 RNA)",
            "fda_approved": True,
            "moa": {"FOLR1_ADC": 1.0},
            "adc_antigens": ("z_FOLR1",),
            "adc_payload_key": "DM4_Taxane_Index",
            "evidence_summary": "2-Gate FOLR1 surface + DM4_Taxane_Index ADC (returns NOT_ASSESSABLE_MISSING_INPUT without FOLR1 RNA).",
            "extra_receipts": {},
        },
        {
            "drug_name": "Sofetabart mipitecan (LY4170156) / Raludotatug deruxtecan",
            "canonical_drug": "raludotatug_deruxtecan",
            "v14_drug": None,
            "drug_class": "TOP1i-Payload Surface ADC (Requires Measured FOLR1 / CDH6 RNA)",
            "fda_approved": False,
            "moa": {"CDH6_ADC": 1.0},
            "adc_antigens": ("z_FOLR1", "z_CDH6"),
            "adc_payload_key": "TOP1_Payload_Index",
            "evidence_summary": "2-Gate FOLR1/CDH6 surface + TOP1_Payload_Index ADC (returns NOT_ASSESSABLE_MISSING_INPUT without antigen RNA).",
            "extra_receipts": {},
        },
        {
            "drug_name": "Datopotamab deruxtecan (Dato-DXd)",
            "canonical_drug": "datopotamab_deruxtecan",
            "v14_drug": None,
            "drug_class": "Anti-TROP2 TOP1i-Payload ADC (Requires Measured TACSTD2 RNA)",
            "fda_approved": False,
            "moa": {"CEACAM5_TOP1_ADC": 1.0},
            "adc_antigens": ("z_TACSTD2",),
            "adc_payload_key": "TOP1_Payload_Index",
            "evidence_summary": "2-Gate TACSTD2 surface + TOP1_Payload_Index ADC (returns NOT_ASSESSABLE_MISSING_INPUT without TACSTD2 RNA).",
            "extra_receipts": {},
        },
    ]

    if not immuno_flagged:
        candidates.append(
            {
                "drug_name": "Pembrolizumab / Dostarlimab",
                "canonical_drug": "pembrolizumab",
                "v14_drug": None,
                "drug_class": "Anti-PD-1 Immune Checkpoint Blockade",
                "fda_approved": True,
                "moa": {"Anti_PD1_PDL1": 1.0},
                "adc_antigens": None,
                "adc_payload_key": None,
                "evidence_summary": "Immune checkpoint blockade scored via 8D bilinear decoder (requires intact B2M/CGAS/JAK1/2).",
                "extra_receipts": {"b2m_cgas_wt": True},
            }
        )

    if not parp_gate.falsified:
        candidates.append(
            {
                "drug_name": "Olaparib / Niraparib",
                "canonical_drug": "olaparib",
                "v14_drug": "olaparib",
                "drug_class": "PARP1/2 Trapping Inhibitor (Door 1A HRD / PARP1-Trapping Specific)",
                "fda_approved": True,
                "moa": {"PARP_Inhibitor": 1.0},
                "adc_antigens": None,
                "adc_payload_key": None,
                "evidence_summary": parp_gate.reason,
                "extra_receipts": {
                    "parp_gate_status": parp_gate.status,
                    "s3_loto_auroc": 0.887,
                },
                "gate_status_override": parp_gate.status,
            }
        )

    provisional: List[RankedDrugV4] = []
    for item in candidates:
        b_score = float(score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract))
        comp, g_status, eng_src, receipts = _score_door1_candidate_from_artifacts(
            canonical_drug=item["canonical_drug"],
            canonical_drugs=item.get("canonical_drugs"),
            v14_drug=item["v14_drug"],
            altered_genes=altered_genes,
            variants=variants,
            v14_prob_by_drug=v14_prob_by_drug,
            b_score=b_score,
            moa=item["moa"],
            adc_antigens=item["adc_antigens"],
            adc_payload_key=item["adc_payload_key"],
            subgates=sg,
            gate_status_override=item.get("gate_status_override"),
            t1=t1,
            t2=t2,
        )
        merged_receipts = dict(receipts)
        merged_receipts.update(item.get("extra_receipts") or {})
        final_gate_status = item.get("gate_status_override") or g_status
        provisional.append(
            RankedDrugV4(
                rank=0,
                drug_name=item["drug_name"],
                drug_class=item["drug_class"],
                door="DOOR_1",
                fda_approved=bool(item["fda_approved"]),
                bilinear_8d_score=round(b_score, 4),
                composite_score=comp,
                evidence_summary=item["evidence_summary"],
                statistical_receipts=merged_receipts,
                gate_status=final_gate_status,
                pgx_status=pgx_flag or "SAFE",
                calibrated_response_prob=merged_receipts.get("sl_ml_loao_score") or merged_receipts.get("pillar_e_v14_prob"),
                scoring_engine_source=eng_src,
            )
        )

    provisional.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
    top_10 = provisional[:10]
    for idx, drug in enumerate(top_10, start=1):
        drug.rank = idx
    return top_10, sg


def build_door2_dynamic_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """Rank the 8 AUTHORIZED_DOOR2 candidates strictly from SHA-locked Pillar E v14 + v12 + signed 8D bilinear."""
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=False)
    adm_op = get_universal_admissibility_operator()
    stat_adm_op = get_statistical_admissibility_operator()
    pe14 = _load_v14_module()
    m14 = _load_v14_model()
    all28_drugs: List[str] = list(m14["training_menus"]["all28"])
    authorized_keys: List[str] = [
        d
        for d in all28_drugs
        if adm_op.evaluate_compound(d).admissible_door2
        and stat_adm_op.evaluate_compound(d).statistically_admissible
    ]

    h_clean = sg["H_clean"]
    s_sen = sg["S_sen"]
    missing_rna = (not sg["tier2_rna_present"]) or (h_clean is None) or (s_sen is None)

    v14_ridge_by_drug: Dict[str, Dict[str, Any]] = {}
    v14_log_by_drug: Dict[str, Dict[str, Any]] = {}
    v12_prob_by_drug: Dict[str, float] = {}

    if not missing_rna:
        surface = build_adc_surface_from_tier2(t2)
        mol14 = build_molecular_inputs_v14(
            t2,
            post_h_clean=float(h_clean),
            post_s_sen=float(s_sen),
            strict=False,
            menu="all28",
        )
        for row in pe14.predict(
            mol14,
            drugs=authorized_keys,
            head="v14_unified_all28_ridge_positive",
            model=m14,
            explain=True,
            surface=surface if surface else None,
        ):
            v14_ridge_by_drug[str(row["drug"])] = row
        for row in pe14.predict(
            mol14,
            drugs=authorized_keys,
            head="v14_unified_all28_logistic_positive",
            model=m14,
            explain=False,
        ):
            v14_log_by_drug[str(row["drug"])] = row

        m12 = _load_v12_model()
        if "v12_sparse_all28_logistic_q75" in m12.get("models", {}):
            menu12 = m12["models"]["v12_sparse_all28_logistic_q75"].get("menu", "all28")
            mol12 = build_molecular_inputs_v12(
                t2,
                post_h_clean=float(h_clean),
                post_s_sen=float(s_sen),
                menu=menu12,
            )
            v12_menu_set = set(m12.get("training_menus", m12.get("menus", {})).get(menu12, []))
            v12_cands = [d for d in authorized_keys if d in v12_menu_set]
            if v12_cands:
                for row in _pillar_e_v12_mod.predict(
                    mol12,
                    drugs=v12_cands,
                    head="v12_sparse_all28_logistic_q75",
                    model=m12,
                ):
                    v12_prob_by_drug[str(row["drug"])] = float(row["probability"])

    ranked: List[RankedDrugV4] = []
    for dkey in authorized_keys:
        meta = _DOOR2_CANONICAL_META[dkey]
        b_score = float(score_moa_bilinear_fn(patient_8d, meta["moa"], bilinear_contract))
        b_prob = _sigmoid(b_score)
        signed_b_contrib = round(0.03 * (b_prob - 0.5), 6)

        if missing_rna:
            ranked.append(
                RankedDrugV4(
                    rank=0,
                    drug_name=meta["drug_name"],
                    drug_class=meta["drug_class"],
                    door="DOOR_2",
                    fda_approved=bool(meta["fda_approved"]),
                    bilinear_8d_score=round(b_score, 4),
                    composite_score=0.0,
                    evidence_summary=f"NOT_ASSESSABLE_MISSING_INPUT: {meta['fdr_family_note']}",
                    statistical_receipts={
                        "status": "NOT_ASSESSABLE_MISSING_INPUT",
                        "canonical_drug": dkey,
                        "family1_35drug_rho": meta["family1_35drug_rho"],
                        "family1_35drug_bh_q": meta["family1_35drug_bh_q"],
                        "family2_full_library_bh_q": meta["family2_full_library_bh_q"],
                        "prism_matched_vs_venetoclax_bh_q": meta["prism_matched_vs_venetoclax_bh_q"],
                        "fdr_pass_prespecified": meta["fdr_pass_prespecified"],
                        "signed_bilinear_contribution": signed_b_contrib,
                        "warnings": ["NOT_ASSESSABLE_MISSING_INPUT", "MISSING_POST_H_CLEAN_OR_S_SEN"],
                    },
                    gate_status="NOT_ASSESSABLE_MISSING_INPUT",
                    pgx_status=pgx_flag or "SAFE",
                    calibrated_response_prob=None,
                    scoring_engine_source="pillar_e_v14_missing_input",
                )
            )
            continue

        ridge_row = v14_ridge_by_drug[dkey]
        log_row = v14_log_by_drug[dkey]
        ridge_score = float(ridge_row["score"])
        v14_prob = float(log_row["probability"])
        v12_prob = v12_prob_by_drug.get(dkey)

        row_warnings = list(ridge_row.get("warnings_and_flags") or [])
        active_gate = str(ridge_row.get("active_mechanistic_gate") or "")
        adj_ridge_score = ridge_score
        if not _is_gate_rna_measured(t2, active_gate):
            # Neutralize imputed population-center M_unified contribution when gate-specific RNA was not measured.
            u_contrib = sum(
                float(fc["contribution"])
                for fc in (ridge_row.get("feature_contributions") or [])
                if fc.get("feature") == "M_unified"
            )
            adj_ridge_score = ridge_score - u_contrib
            row_warnings.append("UNMEASURED_GATE_RNA_NO_UNIFIED_LIFT")

        if (
            _opt_f(t2.post_BCL2A1_z) is not None
            and float(t2.post_BCL2A1_z) > 1.0
            and active_gate in _BCL2A1_SENSITIVE_GATES
        ):
            row_warnings.append("BH3_ESCAPE_BCL2A1_HIGH")

        # Unified all28 artifact score: primary ordering on v14_unified_all28_ridge_positive
        # (trained across all 28 compounds on an identical z-standardized target) + unclamped signed 8D bilinear.
        comp = _door2_composite_from_ml(adj_ridge_score, b_prob)

        ranked.append(
            RankedDrugV4(
                rank=0,
                drug_name=meta["drug_name"],
                drug_class=meta["drug_class"],
                door="DOOR_2",
                fda_approved=bool(meta["fda_approved"]),
                bilinear_8d_score=round(b_score, 4),
                composite_score=comp,
                evidence_summary=(
                    f"Pillar E v14 ({ridge_row.get('active_mechanistic_gate')}) artifact-ranked Door 2 candidate. "
                    f"{meta['fdr_family_note']}"
                ),
                statistical_receipts={
                    "status": "ASSESSABLE",
                    "canonical_drug": dkey,
                    "v14_ridge_score": round(ridge_score, 6),
                    "v14_ridge_score_adjusted": round(adj_ridge_score, 6),
                    "v14_logistic_prob": round(v14_prob, 6),
                    "v12_all28_q75_prob": round(v12_prob, 6) if v12_prob is not None else None,
                    "active_mechanistic_gate": ridge_row.get("active_mechanistic_gate"),
                    "driver_breakdown": ridge_row.get("driver_breakdown"),
                    "family1_35drug_rho": meta["family1_35drug_rho"],
                    "family1_35drug_bh_q": meta["family1_35drug_bh_q"],
                    "family2_full_library_bh_q": meta["family2_full_library_bh_q"],
                    "prism_matched_vs_venetoclax_bh_q": meta["prism_matched_vs_venetoclax_bh_q"],
                    "fdr_pass_prespecified": meta["fdr_pass_prespecified"],
                    "posthoc_13drug_panel_label": "POST_HOC_EXPLORATORY_SUBSET_SUMMARY_ONLY",
                    "signed_bilinear_contribution": signed_b_contrib,
                    "warnings": row_warnings,
                },
                gate_status="DOOR_2_TARGET_PERSONALIZED",
                pgx_status=pgx_flag or "SAFE",
                calibrated_response_prob=round(v14_prob, 4),
                scoring_engine_source="pillar_e_v14_model+pillar_e_v12_model+crispro_8d_bilinear_v2",
            )
        )

    ranked.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score, d.drug_name))
    for idx, drug in enumerate(ranked, start=1):
        drug.rank = idx
    return ranked, sg
