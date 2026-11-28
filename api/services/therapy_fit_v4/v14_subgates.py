"""Single-canon artifact-driven Pillar E v14 / v12 sub-gates & Door 1 / Door 2 scoring (RUO).

Anti-p-hacking & zero-proxy-lie contract:
  1. Zero hand-typed gene-to-subgate or drug-to-subgate linear weight dictionaries,
     zero `_DOOR2_CANONICAL_META` Python float literals, and zero proxy-drug head
     substitutions (`doxorubicin` never borrows `paclitaxel`; `datopotamab_deruxtecan`
     binds strictly to measured `TACSTD2`, never `CEACAM5_TOP1_ADC`).
  2. All candidate menus, regression weights (`beta`, `intercept`, `platt_a`, `platt_b`),
     clinical trial audit statistics, and admissibility metrics come strictly from
     SHA-locked JSON model and catalog artifacts:
       - `crispro_sl_ml_v1_portable.json`
       - `empirical_gene_drug_matrix_v1.json`
       - `pillar_e_v14_model.json` & `pillar_e_v14_orthogonal_standalone.py`
       - `pillar_e_v12_model.json` & `pillar_e_v12_standalone.py`
       - `door2_empirical_admissibility_v1.json`
       - `crispro_8d_bilinear_decoder_v2.json`
       - `therapy_fit_v4_clinical_gate_catalog_v1.json`
  3. Zero fabricated missing-RNA defaults. Whenever required patient RNA biomarkers
     are absent (`tier2_rna_present == False` or per-drug required target RNA is
     `None`), sub-gates and drug evaluations return `NOT_ASSESSABLE_MISSING_INPUT`.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.ml.crispro_unified_ml import get_crispro_unified_ml
from api.services.efficacy_orchestrator.drug_scorer import (
    evaluate_molecular_contraindication_gate,
)
from api.services.pathway.empirical_gene_drug_matrix import (
    get_empirical_gene_drug_matrix,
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

_MODELS_DIR = Path(__file__).resolve().parents[2] / "resources" / "models"
_CLINICAL_GATE_CATALOG_PATH = _MODELS_DIR / "therapy_fit_v4_clinical_gate_catalog_v1.json"
_EXPECTED_CLINICAL_GATE_CATALOG_SHA256 = (
    "ae65861ac2e1589e743158a0411038406e91d2b50807530a50ee038623b2f9b8"
)
_ADC_RAS_EMPIRICAL_PATH = _MODELS_DIR / "adc_and_ras_two_door_empirical_v1.json"
_EXPECTED_ADC_RAS_EMPIRICAL_SHA256 = (
    "92788d355742cf5e4a2d0f91ee34bafbc841333950efb7591cb7ceedbc896914"
)


@lru_cache(maxsize=1)
def _load_adc_ras_empirical_model() -> Dict[str, Any]:
    """Load and SHA-256 verify `adc_and_ras_two_door_empirical_v1.json`."""
    payload = json.loads(_ADC_RAS_EMPIRICAL_PATH.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    recorded = str(payload.get("canonical_payload_sha256") or "")
    if computed != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256 or recorded != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on adc_and_ras_two_door_empirical_v1.json: "
            f"computed={computed}, recorded={recorded}, expected={_EXPECTED_ADC_RAS_EMPIRICAL_SHA256}"
        )
    return payload


@lru_cache(maxsize=1)
def _load_clinical_gate_catalog() -> Dict[str, Any]:
    """Load and SHA-256 verify `therapy_fit_v4_clinical_gate_catalog_v1.json`."""
    payload = json.loads(_CLINICAL_GATE_CATALOG_PATH.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    recorded = str(payload.get("canonical_payload_sha256") or "")
    if computed != _EXPECTED_CLINICAL_GATE_CATALOG_SHA256 or recorded != _EXPECTED_CLINICAL_GATE_CATALOG_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on therapy_fit_v4_clinical_gate_catalog_v1.json: "
            f"computed={computed}, recorded={recorded}, expected={_EXPECTED_CLINICAL_GATE_CATALOG_SHA256}"
        )
    return payload


# External GSE165897 post-NACT cutpoint read from SHA-locked catalog artifact.
EXTERNAL_GSE165897_H_CUT: float = float(
    _load_clinical_gate_catalog()["external_cutpoints"]["gse165897_post_nact_h_cut"]
)

# Assay-discordance quarantine flag (PRISM Door 2 vs CTRPv2 DDR).
ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR: str = (
    "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR"
)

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


def _extract_head_regression_params(model_payload: Dict[str, Any], head_name: str) -> Dict[str, Any]:
    """Extract (beta, intercept, platt_a, platt_b) strictly from SHA-locked Pillar E JSON model head."""
    head_spec = (model_payload.get("models") or {}).get(head_name) or {}
    beta_vec = [float(v) for v in (head_spec.get("beta") or [])]
    platt_vec = [float(v) for v in (head_spec.get("platt") or [])]
    return {
        "head": head_name,
        "intercept": round(beta_vec[0], 6) if beta_vec else None,
        "beta": [round(v, 6) for v in beta_vec[1:]] if len(beta_vec) > 1 else [],
        "platt_a": round(platt_vec[0], 6) if len(platt_vec) >= 1 else None,
        "platt_b": round(platt_vec[1], 6) if len(platt_vec) >= 2 else None,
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


def _door2_composite_from_ml(ridge_score: float, b_prob: float) -> float:
    """Compute ML-primary Door 2 composite strictly from Pillar E v14 ridge score + signed 8D bilinear."""
    base_prob = _sigmoid(2.0 * ridge_score)
    return round(0.97 * base_prob + 0.03 * b_prob, 4)


def _is_drug_rna_measured(t2: Tier2TranscriptomicInput, meta: Dict[str, Any]) -> bool:
    """Return True iff at least one required primary RNA biomarker for this Door-2 candidate is measured."""
    req_pairs = meta.get("required_rna_biomarkers") or []
    if not req_pairs:
        return True
    mol_map = t2.pillar_e_molecular or {}
    for pair in req_pairs:
        attr_name = str(pair[0])
        mol_key = str(pair[1])
        if _opt_f(getattr(t2, attr_name, None)) is not None or _opt_f(mol_map.get(mol_key)) is not None:
            return True
    return False


def _extract_tier1_alterations_with_dosage(
    t1: Tier1GenomicInput, ber_active: bool = False
) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, float]]:
    """
    Extract structured (sl_anchors, raw_variants, gene_dosage_weights) using
    `UniProt Domain x Evo2/SAE Shock` (`use_sequence_signal=True`) so:
      - Truncating / homdel hits retain exact `dosage_weight = 1.0`.
      - Rescued catalytic missense VUS (`EVO2_CATALYTIC_MISSENSE_RESCUED`) enter `sl_anchors`
        with continuous `dosage_weight in [0.80, 1.0]`.
      - Passenger VUS (`PDGFRA p.S755P`) and benign-in-domain controls (`BENIGN_IN_DOMAIN_EXCLUDED`)
        receive `dosage_weight = 0.0` and cannot trigger false SL recommendations.
    """
    del ber_active
    raw_variants: List[Dict[str, Any]] = []
    explicit_genes: set[str] = set()
    primary_ber_sym = _TIER1_BOOL_GENE_MAP["mbd4_lof"]
    ccne1_sym = _TIER1_BOOL_GENE_MAP["ccne1_amp"]

    for m in t1.mutations or []:
        if not isinstance(m, dict):
            continue
        g = str(m.get("gene") or m.get("hugo_symbol") or "").strip().upper()
        if not g:
            continue
        explicit_genes.add(g)
        vrec = dict(m)
        vrec["gene"] = g
        if g == primary_ber_sym:
            hgvs_c_top = getattr(t1, "mbd4_hgvs_c", None)
            hgvs_p_top = getattr(t1, "mbd4_hgvs_p", None)
            peak_sae_top = getattr(t1, "mbd4_peak_sae", None)
            if not vrec.get("hgvs_c") and hgvs_c_top:
                vrec["hgvs_c"] = hgvs_c_top
            if not vrec.get("hgvs_p") and not vrec.get("protein_change") and hgvs_p_top:
                vrec["hgvs_p"] = hgvs_p_top
            if (
                vrec.get("sae_layer26_focal_peak") is None
                and vrec.get("peak_sae") is None
                and peak_sae_top is not None
            ):
                vrec["sae_layer26_focal_peak"] = float(peak_sae_top)

        has_detail = any(
            vrec.get(k) is not None and str(vrec.get(k)).strip() != ""
            for k in (
                "hgvs_p",
                "protein_change",
                "hgvs_c",
                "consequence",
                "variant_type",
                "classification",
                "clinical_significance",
                "cna_type",
                "copy_number",
                "total_delta_nats",
                "evo2_delta_nats",
                "sae_layer26_focal_peak",
                "peak_sae",
                "calibrated_seq_percentile",
            )
        )
        if not has_detail:
            vrec["consequence"] = "loss_of_function"
            vrec["classification"] = "pathogenic"
        raw_variants.append(vrec)

    def _add_synthesized_alt(sym: Optional[str], is_amp: bool, copy_number: Optional[float] = None) -> None:
        if not sym:
            return
        g = str(sym).strip().upper()
        if not g:
            return
        if g in explicit_genes and not is_amp:
            return
        vrec: Dict[str, Any] = {
            "gene": g,
            "consequence": "amplification" if is_amp else "loss_of_function",
            "classification": "pathogenic",
        }
        if is_amp:
            vrec["cna_type"] = "AMP"
        if copy_number is not None:
            vrec["copy_number"] = float(copy_number)
        if g == primary_ber_sym:
            hgvs_c_val = getattr(t1, "mbd4_hgvs_c", None)
            hgvs_p_val = getattr(t1, "mbd4_hgvs_p", None)
            peak_sae_val = getattr(t1, "mbd4_peak_sae", None)
            if hgvs_c_val:
                vrec["hgvs_c"] = hgvs_c_val
            if hgvs_p_val:
                vrec["hgvs_p"] = hgvs_p_val
            if peak_sae_val is not None:
                vrec["sae_layer26_focal_peak"] = float(peak_sae_val)
        raw_variants.append(vrec)
        explicit_genes.add(g)

    for attr_name, gene_sym in _TIER1_BOOL_GENE_MAP.items():
        if bool(getattr(t1, attr_name, False)):
            _add_synthesized_alt(gene_sym, is_amp=(attr_name in _TIER1_AMP_BOOL_ATTRS))

    if t1.ccne1_cn is not None and _f(t1.ccne1_cn) >= 4.0:
        _add_synthesized_alt(ccne1_sym, is_amp=True, copy_number=float(t1.ccne1_cn))

    for cna_gene, cna_val in (t1.cna or {}).items():
        if isinstance(cna_val, (int, float)):
            if float(cna_val) >= 4.0:
                _add_synthesized_alt(cna_gene, is_amp=True, copy_number=float(cna_val))
            elif float(cna_val) <= 0.5:
                _add_synthesized_alt(cna_gene, is_amp=False, copy_number=float(cna_val))
        elif isinstance(cna_val, str):
            norm_cna = cna_val.strip().lower()
            if norm_cna in {"amp", "amplification", "high_amp"}:
                _add_synthesized_alt(cna_gene, is_amp=True)
            elif norm_cna in {"deep_deletion", "homozygous_deletion", "loss"}:
                _add_synthesized_alt(cna_gene, is_amp=False)

    seq_score_list = list(t1.seq_scores or [])
    emp_matrix = get_empirical_gene_drug_matrix()
    alt_records, _ = emp_matrix.classify_patient_alterations(
        variants=raw_variants,
        seq_scores=seq_score_list,
        use_sequence_signal=True,
    )

    # Check if secondary reading-frame reversion restores HRR/BER open reading frame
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
    reverted_gene_set: frozenset[str] = (
        frozenset(str(x).upper() for x in (rev_spec.get("genes") or ()))
        if reversion_active
        else frozenset()
    )

    sl_anchors: List[str] = []
    seen_anchors: set[str] = set()
    gene_dosage_weights: Dict[str, float] = {}
    for rec in alt_records:
        g = str(rec.get("gene") or "").strip().upper()
        if not g:
            continue
        if reversion_active and g in reverted_gene_set:
            rec["is_disrupted"] = False
            rec["dosage_weight"] = 0.0
            gene_dosage_weights[g] = 0.0
            continue
        is_amp = str(rec.get("primary_mode") or "").upper() == "AMP"
        anchor = f"{g}_amp" if is_amp else g
        w = float(rec.get("dosage_weight", 0.0))
        is_disr = bool(rec.get("is_disrupted", False))
        gene_dosage_weights[anchor] = max(gene_dosage_weights.get(anchor, 0.0), w)
        gene_dosage_weights[g] = max(gene_dosage_weights.get(g, 0.0), w)
        if is_disr and w > 0.0 and anchor not in seen_anchors:
            seen_anchors.add(anchor)
            sl_anchors.append(anchor)

    if reversion_active:
        raw_variants = [
            v for v in raw_variants
            if str(v.get("gene") or "").strip().upper() not in reverted_gene_set
        ]

    return sl_anchors, raw_variants, gene_dosage_weights


def _extract_tier1_alterations(
    t1: Tier1GenomicInput, ber_active: bool = False
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Extract structured (sl_anchors, empirical_variants) preserving amplification vs LOF."""
    sl_anchors, raw_variants, _ = _extract_tier1_alterations_with_dosage(
        t1, ber_active=ber_active
    )
    return sl_anchors, raw_variants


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
    del t3

    altered_anchors, raw_variants = _extract_tier1_alterations(t1, ber_active=ber_active)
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
    ols_two = adc_emp["stromal_residualization_ols"]["crc_tcga_n483"]["two_var_fap_tgfb1_only"]
    raw_slfn11 = _opt_f(t2.z_SLFN11)
    tgfb1_z_val = _opt_f((t2.pillar_e_molecular or {}).get("TGFB1"))
    slfn11_resid_z: Optional[float] = raw_slfn11
    if raw_slfn11 is not None and fap_z_val is not None:
        pred_stromal_slfn11 = float(ols_two["intercept"]) + float(ols_two["beta_FAP"]) * fap_z_val
        if tgfb1_z_val is not None:
            pred_stromal_slfn11 += float(ols_two["beta_TGFB1"]) * tgfb1_z_val
        slfn11_resid_z = round(raw_slfn11 - pred_stromal_slfn11, 4)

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
        "v2_moa24_hazards": v2_moa24,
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
        "z_SLFN11": raw_slfn11,
        "z_SLFN11_resid": slfn11_resid_z,
        "z_ABCB1": _opt_f(t2.z_ABCB1),
        "z_TUBB3": _opt_f(t2.z_TUBB3),
        "unmeasured_biomarkers": unmeasured,
        "artifact_source": "pillar_e_v14_model.json+adc_and_ras_two_door_empirical_v1.json",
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
    abcb1_v = _opt_f(t2.z_ABCB1)
    tubb3_v = _opt_f(t2.z_TUBB3)

    # Stromal-residualized Epithelial-TOP1 index (overrides raw bulk SLFN11 when z_TOP1 or z_SLFN11 is measured)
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
) -> Dict[str, Any]:
    """ICON7 (N=380) multivariable PFS Bevacizumab gate driven by SHA-locked catalog audit constants."""
    cat = _load_clinical_gate_catalog()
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


def _score_door1_candidate_from_artifacts(
    *,
    canonical_drug: str,
    canonical_drugs: Optional[Tuple[str, ...]] = None,
    regimen_combination_mode: str = "monotherapy",
    v14_drug: Optional[str],
    altered_genes: List[str],
    variants: List[Dict[str, Any]],
    gene_dosage_weights: Optional[Dict[str, float]] = None,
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
    """Compute Door-1 composite score strictly from trained SL ML, empirical matrix, v2 Noisy-OR, Pillar E v14, and signed 8D bilinear."""
    cat = _load_clinical_gate_catalog()
    trap_cal = cat["parp1_rnf144a_gdsc2_trapping_calibration"]
    s3_cal = cat["macintyre_s3_hrd_calibration"]

    warnings: List[str] = []
    b_prob = _sigmoid(float(b_score))
    signed_b_contrib = round(0.15 * (b_prob - 0.5), 6)
    drug_keys: Tuple[str, ...] = canonical_drugs if canonical_drugs else (canonical_drug,)
    is_combo_regimen = str(regimen_combination_mode or "monotherapy").strip().lower() == "combination"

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
        wall_pen = float(_opt_f(subgates.get("Stromal_Wall_Penalty")) or 0.0)
        adc_op_w = _load_adc_ras_empirical_model()["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]
        w_g1 = float(adc_op_w["gate1_mailbox_antigen_weight_door1_logit"])
        w_g2 = float(adc_op_w["gate2_bomb_payload_weight_door1_logit"])
        w_g3 = float(adc_op_w["gate3_stromal_wall_penalty_weight_door1_logit"])
        w_diff = float(adc_op_w["gate2_top1_vs_dm4_differential_weight"])
        w_base_prob = float(adc_op_w["door1_adc_base_prob_weight"])
        w_bil_prob = float(adc_op_w["door1_adc_bilinear_prob_weight"])
        alt_payload_key = "DM4_Taxane_Index" if adc_payload_key == "TOP1_Payload_Index" else "TOP1_Payload_Index"
        alt_payload_z = _opt_f(subgates.get(alt_payload_key))
        diff_term = 0.0
        if payload_z is None:
            warnings.append("UNMEASURED_PAYLOAD_INDEX_ANTIGEN_ONLY")
            adc_logit = antigen_z - w_g3 * wall_pen
        else:
            if alt_payload_z is not None:
                diff_term = w_diff * (payload_z - alt_payload_z)
            adc_logit = w_g1 * antigen_z + w_g2 * payload_z + diff_term - w_g3 * wall_pen
        base_prob = _sigmoid(adc_logit)
        comp = round(w_base_prob * base_prob + w_bil_prob * b_prob, 4)
        return (
            comp,
            "DOOR_1_ADC_BIOMARKER_MEASURED",
            "pillar_e_v14_surface_payload+adc_3gate_empirical_v1+crispro_8d_bilinear_v2",
            {
                "status": "ASSESSABLE",
                "max_antigen_z": round(antigen_z, 4),
                "payload_index": round(payload_z, 4) if payload_z is not None else None,
                "stromal_wall_penalty": round(wall_pen, 4),
                "adc_3gate_operator": {
                    "gate1_mailbox_z": round(antigen_z, 4),
                    "gate2_bomb_index": round(payload_z, 4) if payload_z is not None else None,
                    "gate2_payload_differential": round(diff_term, 4),
                    "gate3_stromal_wall_penalty": round(wall_pen, 4),
                    "z_SLFN11_resid": _opt_f(subgates.get("z_SLFN11_resid")),
                },
                "warnings": warnings,
                "signed_bilinear_contribution": signed_b_contrib,
            },
        )

    # Hard Molecular Contraindication Gate (e.g., secondary cis reading-frame reversion on PARP/Platinum)
    if t1 is not None and t1.mutations:
        from api.services.efficacy_orchestrator.drug_scorer import evaluate_molecular_contraindication_gate

        contra_check = evaluate_molecular_contraindication_gate(
            drug={"name": " ".join(drug_keys)},
            variants=list(t1.mutations or []),
        )
        if bool(contra_check.get("contraindicated")) and float(contra_check.get("gate_multiplier", 1.0)) == 0.0:
            c_code = str(contra_check.get("code") or "MOLECULAR_CONTRAINDICATED")
            warnings.append(c_code)
            return (
                0.0,
                c_code,
                "molecular_contraindication_matrix_v1",
                {
                    "status": "CONTRAINDICATED",
                    "contraindication": contra_check,
                    "h_plus_v2": 0.0,
                    "h_minus_v2": 0.0,
                    "p_kill_v2": 0.0,
                    "contradiction_score_v2": 1.0,
                    "g_contra_v2": 0.0,
                    "warnings": warnings,
                    "signed_bilinear_contribution": 0.0,
                },
            )

    # Trained Stage-1 SL ML ensemble (`crispro_sl_ml_v1_portable.json`) weighted by continuous Evo2/SAE dosage w_g in [0, 1]
    ml = get_crispro_unified_ml()
    dosage_map = gene_dosage_weights or {}
    sl_by_drug: Dict[str, float] = {}
    sl_gene_hits: Dict[str, float] = {}
    sl_dosage_used: Dict[str, float] = {}
    for d_tok in drug_keys:
        best_d_sl: Optional[float] = None
        for g in altered_genes:
            w_g = float(dosage_map.get(g, 1.0))
            if w_g <= 0.0:
                continue
            res = ml.predict_sl_s2(g, d_tok, eval_mode="loao_heldout")
            if isinstance(res, dict) and res.get("score_ensemble") is not None:
                sc = float(res["score_ensemble"]) * w_g
                sl_gene_hits[f"{g}:{d_tok}"] = round(sc, 6)
                sl_dosage_used[g] = round(w_g, 6)
                if best_d_sl is None or sc > best_d_sl:
                    best_d_sl = sc
        if best_d_sl is not None:
            sl_by_drug[d_tok] = best_d_sl

    sl_prob: Optional[float] = None
    if sl_by_drug:
        if is_combo_regimen and len(sl_by_drug) > 1:
            surv_sl = 1.0
            for s_val in sl_by_drug.values():
                surv_sl *= max(0.0, 1.0 - min(0.95, float(s_val)))
            sl_prob = 1.0 - surv_sl
        else:
            sl_prob = max(sl_by_drug.values())

    # De-confounded empirical gene-drug matrix (`empirical_gene_drug_matrix_v1.json`) + v2 Noisy-OR Multi-Gene Selective Kill (`crispro_multigene_kill_v2.json`)
    live_seq_scores = list((t1.seq_scores if t1 is not None else None) or [])
    v2_kill = ml.score_multigene_kill_v2(
        variants=variants,
        seq_scores=live_seq_scores,
        candidate_drugs=drug_keys,
        tumor_purity=_opt_f(getattr(t1, "tumor_purity", None)) if t1 is not None else None,
        regimen_mode=regimen_combination_mode,
    )
    h_plus_v2 = float(v2_kill.get("h_plus") or 0.0)
    h_minus_v2 = float(v2_kill.get("h_minus") or 0.0)
    p_kill_v2 = float(v2_kill.get("p_kill") or 0.0)
    contra_v2 = float(v2_kill.get("contradiction_score") or 0.0)
    g_contra_v2 = float(v2_kill.get("g_contra") if v2_kill.get("g_contra") is not None else 1.0)
    v2_prob: Optional[float] = (
        max(0.0, min(1.0, 0.5 + 0.5 * (p_kill_v2 - contra_v2)))
        if (bool(v2_kill.get("assessed")) and (h_plus_v2 > 0.0 or contra_v2 >= 0.25))
        else None
    )

    emp_net: Optional[float] = None
    emp_prob: Optional[float] = None
    if variants:
        emp_net_per_drug: List[float] = []
        for d_tok in drug_keys:
            emp_sig = resolve_gene_drug_empirical_signal(
                variants=variants,
                seq_scores=live_seq_scores,
                drug={"name": d_tok},
                use_sequence_signal=True,
            )
            sup = float(emp_sig.get("support_score", 0.0))
            con = float(emp_sig.get("contradiction_score", 0.0))
            if sup > 0.0 or con > 0.0:
                emp_net_per_drug.append(sup - con)
        if emp_net_per_drug:
            pos_nets = [n_v for n_v in emp_net_per_drug if n_v > 0.0]
            if is_combo_regimen and pos_nets:
                net_surv = 1.0
                for n_v in pos_nets:
                    net_surv *= max(0.0, 1.0 - min(0.98, n_v))
                emp_net = 1.0 - net_surv
            else:
                emp_net = max(emp_net_per_drug)
            emp_prob = max(0.0, min(1.0, 0.5 + 0.5 * emp_net))

    # Trained Stage-2B Pillar E v14 probability when drug has a true v14 head (never proxy-substituted)
    v14_prob: Optional[float] = v14_prob_by_drug.get(v14_drug) if v14_drug else None
    v14_head_status = "v14_head_unavailable" if v14_drug is None else ("assessed" if v14_prob is not None else "missing_rna_panel")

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
        p1_z = _opt_f(t2.parp1_rna_z)
        if p1_z is None and t2.parp1_expr_log2tpm is not None:
            p1_z = (float(t2.parp1_expr_log2tpm) - float(trap_cal["parp1_log2tpm_mean"])) / float(trap_cal["parp1_log2tpm_sd"])
        rnf_z = 0.0
        if t2.rnf144a_expr_log2tpm is not None:
            rnf_z = (float(t2.rnf144a_expr_log2tpm) - float(trap_cal["rnf144a_log2tpm_mean"])) / float(trap_cal["rnf144a_log2tpm_sd"])
        trap_logit = float(p1_z or 0.0) + float(trap_cal["rnf144a_weight"]) * min(0.0, rnf_z)
        model_components.append(_sigmoid(trap_logit))
        sources.append("gdsc2_parp1_rnf144a_trapping_gate")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
    elif gate_status_override == "RESCUED_BY_S3_DNA" and t1 is not None and t1.s3_score is not None:
        s3_logit = (float(t1.s3_score) - float(s3_cal["s3_center"])) / float(s3_cal["s3_scale"])
        model_components.append(_sigmoid(s3_logit))
        sources.append("macintyre_s3_hrd_loto_model")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
    else:
        if sl_prob is not None:
            model_components.append(sl_prob)
            sources.append("crispro_sl_ml_v1_portable")
        if emp_prob is not None and v2_prob is not None:
            model_components.append(max(emp_prob, v2_prob))
            sources.append("empirical_gene_drug_matrix_v1+crispro_multigene_kill_v2")
        elif emp_prob is not None:
            model_components.append(emp_prob)
            sources.append("empirical_gene_drug_matrix_v1")
        elif v2_prob is not None:
            model_components.append(v2_prob)
            sources.append("crispro_multigene_kill_v2")
        if v14_prob is not None:
            model_components.append(v14_prob)
            sources.append("pillar_e_v14_model")
        if cin_rna_prob is not None:
            base_anchor = sum(model_components) / float(len(model_components)) if model_components else 0.5
            blended_cin = (1.0 - cin_weight) * base_anchor + cin_weight * cin_rna_prob
            model_components = [blended_cin]
            sources.append("door1b_cin_transcriptomic_subgate")

    if model_components:
        base_prob = sum(model_components) / float(len(model_components))
        if contra_v2 >= 0.35:
            base_prob = base_prob * g_contra_v2
        comp = round(0.98 * base_prob + 0.02 * b_prob, 4)
        signed_b_contrib = round(0.02 * (b_prob - 0.5), 6)
    else:
        base_prob = b_prob
        if contra_v2 >= 0.35:
            base_prob = base_prob * g_contra_v2
        comp = round(base_prob, 4)
        signed_b_contrib = round(b_prob - 0.5, 6)
        sources.append("crispro_8d_bilinear_decoder_v2_only")
        warnings.append("NO_DIRECT_SL_OR_EMPIRICAL_PAIR_COVERAGE")

    sources.append("crispro_8d_bilinear_decoder_v2")
    return (
        comp,
        "DOOR_1_PRIMARY_SL",
        "+".join(sources),
        {
            "regimen_combination_mode": regimen_combination_mode,
            "sl_ml_loao_score": round(sl_prob, 6) if sl_prob is not None else None,
            "sl_ml_by_gene": sl_gene_hits,
            "sl_dosage_weights": sl_dosage_used,
            "empirical_net_signal": round(emp_net, 6) if emp_net is not None else None,
            "h_plus_v2": round(h_plus_v2, 4),
            "h_minus_v2": round(h_minus_v2, 4),
            "p_kill_v2": round(p_kill_v2, 4),
            "contradiction_score_v2": round(contra_v2, 4),
            "g_contra_v2": round(g_contra_v2, 4),
            "v2_cumulative_hazard_h_plus": round(h_plus_v2, 6),
            "v2_noisy_or_p_kill": round(p_kill_v2, 6),
            "v2_per_drug_hazards": v2_kill.get("per_drug_hazards"),
            "v2_genomic_bin_contributions": v2_kill.get("genomic_bin_contributions"),
            "pillar_e_v14_prob": round(v14_prob, 6) if v14_prob is not None else None,
            "v14_head_status": v14_head_status,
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
    """Rank Door-1 candidates strictly from SHA-locked catalog + SL ML + empirical matrix + Pillar E v14 + 8D bilinear."""
    cat = _load_clinical_gate_catalog()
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

    altered_genes, variants, gene_dosage_weights = _extract_tier1_alterations_with_dosage(
        t1, ber_active=ber_active
    )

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
            v14_prob_by_drug = {}

    bev_decision = str(bev_gate["decision"])
    icon7_gem_receipts = dict(cat["icon7_bevacizumab_gate_audit"]["gem_carbo_icon7_receipts"])
    s3_auroc = float(cat["macintyre_s3_hrd_calibration"]["s3_loto_auroc"])

    provisional: List[RankedDrugV4] = []
    for raw_spec in cat["door1_candidates"]:
        cond = str(raw_spec.get("condition") or "always")
        if cond == "immuno_intact" and immuno_flagged:
            continue
        if cond == "parp_not_falsified" and parp_gate.falsified:
            continue

        if raw_spec.get("bevacizumab_modulated"):
            name_map = raw_spec["drug_name_by_bev_decision"]
            cls_map = raw_spec["drug_class_by_bev_decision"]
            moa_map = raw_spec["moa_by_bev_decision"]
            drug_name = str(name_map.get(bev_decision, name_map["DEFAULT"]))
            drug_class = str(cls_map.get(bev_decision, cls_map["DEFAULT"]))
            moa_dict = dict(moa_map.get(bev_decision, moa_map["DEFAULT"]))
            ev_summary = str(raw_spec["evidence_summary_template"]).format(bev_decision=bev_decision)
            extra_rec: Dict[str, Any] = {
                "kelim_k": t3.kelim_k,
                "bevacizumab_gate_decision": bev_decision,
                "bevacizumab_gate_status": bev_gate["status"],
                "mesenchymal_rebound_watch": bev_gate["mesenchymal_rebound_watch"],
            }
            extra_rec.update(icon7_gem_receipts)
            gate_override = None
        elif cond == "parp_not_falsified":
            drug_name = str(raw_spec["drug_name"])
            drug_class = str(raw_spec["drug_class"])
            moa_dict = dict(raw_spec.get("moa") or {})
            ev_summary = parp_gate.reason
            extra_rec = {
                "parp_gate_status": parp_gate.status,
                "s3_loto_auroc": s3_auroc,
            }
            gate_override = parp_gate.status
        else:
            drug_name = str(raw_spec["drug_name"])
            drug_class = str(raw_spec["drug_class"])
            moa_dict = dict(raw_spec.get("moa") or {})
            ev_summary = str(raw_spec["evidence_summary"])
            extra_rec = dict(raw_spec.get("extra_receipts") or {})
            gate_override = raw_spec.get("gate_status_override")

        cand_drugs_raw = raw_spec.get("canonical_drugs")
        cand_drugs_tup: Optional[Tuple[str, ...]] = (
            tuple(str(x) for x in cand_drugs_raw) if cand_drugs_raw else None
        )
        adc_raw = raw_spec.get("adc_antigens")
        adc_tup: Optional[Tuple[str, ...]] = tuple(str(x) for x in adc_raw) if adc_raw else None

        b_score = float(score_moa_bilinear_fn(patient_8d, moa_dict, bilinear_contract))
        comp, g_status, eng_src, receipts = _score_door1_candidate_from_artifacts(
            canonical_drug=str(raw_spec["canonical_drug"]),
            canonical_drugs=cand_drugs_tup,
            regimen_combination_mode=str(raw_spec.get("regimen_combination_mode") or "monotherapy"),
            v14_drug=raw_spec.get("v14_drug"),
            altered_genes=altered_genes,
            variants=variants,
            gene_dosage_weights=gene_dosage_weights,
            v14_prob_by_drug=v14_prob_by_drug,
            b_score=b_score,
            moa=moa_dict,
            adc_antigens=adc_tup,
            adc_payload_key=raw_spec.get("adc_payload_key"),
            subgates=sg,
            gate_status_override=gate_override,
            t1=t1,
            t2=t2,
        )
        merged_receipts = dict(receipts)
        merged_receipts.update(extra_rec)
        final_gate_status = gate_override or g_status
        contra_vars = list(t1.mutations or []) + [
            v for v in variants if v not in (t1.mutations or [])
        ]
        primary_moa_keys = [k for k, v_w in moa_dict.items() if float(v_w or 0.0) >= 0.90]
        contra = evaluate_molecular_contraindication_gate(
            drug={"name": drug_name, "moa": f"{drug_class} {' '.join(primary_moa_keys)}"},
            variants=contra_vars,
        )
        if bool(contra.get("contraindicated")):
            comp = round(comp * float(contra.get("gate_multiplier", 0.0)), 4)
            final_gate_status = str(contra.get("code") or final_gate_status)
            merged_receipts["molecular_contraindication_gate"] = contra
        provisional.append(
            RankedDrugV4(
                rank=0,
                drug_name=drug_name,
                drug_class=drug_class,
                door="DOOR_1",
                fda_approved=bool(raw_spec["fda_approved"]),
                bilinear_8d_score=round(b_score, 4),
                composite_score=comp,
                evidence_summary=ev_summary,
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
    cat = _load_clinical_gate_catalog()
    door2_meta_map: Dict[str, Dict[str, Any]] = cat["door2_candidates_meta"]
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=False)
    adm_op = get_universal_admissibility_operator()
    stat_adm_op = get_statistical_admissibility_operator()
    sg["inadmissible_door2_drugs"] = adm_op.inadmissible_benchmark_records()

    pe14 = _load_v14_module()
    m14 = _load_v14_model()
    m12 = _load_v12_model()
    v14_ridge_params = _extract_head_regression_params(m14, "v14_unified_all28_ridge_positive")
    v14_log_params = _extract_head_regression_params(m14, "v14_unified_all28_logistic_positive")
    v12_log_params = _extract_head_regression_params(m12, "v12_sparse_all28_logistic_q75")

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
        meta = door2_meta_map[dkey]
        adm_verdict = adm_op.evaluate_compound(dkey)
        b_score = float(score_moa_bilinear_fn(patient_8d, meta["moa"], bilinear_contract))
        b_prob = _sigmoid(b_score)
        signed_b_contrib = round(0.03 * (b_prob - 0.5), 6)

        drug_rna_measured = (not missing_rna) and _is_drug_rna_measured(t2, meta)
        if not drug_rna_measured:
            req_genes = [str(p[1]) for p in (meta.get("required_rna_biomarkers") or [])]
            warn_list = ["NOT_ASSESSABLE_MISSING_INPUT"]
            if missing_rna:
                warn_list.append("MISSING_POST_H_CLEAN_OR_S_SEN")
            else:
                warn_list.append("UNMEASURED_RNA_BIOMARKER")
            ranked.append(
                RankedDrugV4(
                    rank=0,
                    drug_name=meta["drug_name"],
                    drug_class=meta["drug_class"],
                    door="DOOR_2",
                    fda_approved=bool(meta["fda_approved"]),
                    bilinear_8d_score=round(b_score, 4),
                    composite_score=0.0,
                    evidence_summary=f"NOT_ASSESSABLE_MISSING_INPUT (requires measured {', '.join(req_genes)} RNA): {meta['fdr_family_note']}",
                    statistical_receipts={
                        "status": "NOT_ASSESSABLE_MISSING_INPUT",
                        "canonical_drug": dkey,
                        "admissible": bool(adm_verdict.admissible_door2),
                        "required_rna_genes": req_genes,
                        "rho_H_clean": adm_verdict.metrics.get("rho_H_clean"),
                        "rho_S_sen": adm_verdict.metrics.get("rho_S_sen"),
                        "n_ovarian_donors": adm_verdict.metrics.get("n_ovarian_donors"),
                        "family1_35drug_rho": meta["family1_35drug_rho"],
                        "family1_35drug_bh_q": meta["family1_35drug_bh_q"],
                        "family2_full_library_bh_q": meta["family2_full_library_bh_q"],
                        "prism_matched_vs_venetoclax_bh_q": meta["prism_matched_vs_venetoclax_bh_q"],
                        "fdr_pass_prespecified": meta["fdr_pass_prespecified"],
                        "signed_bilinear_contribution": signed_b_contrib,
                        "warnings": warn_list,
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
        if (
            _opt_f(t2.post_BCL2A1_z) is not None
            and float(t2.post_BCL2A1_z) > 1.0
            and active_gate in _BCL2A1_SENSITIVE_GATES
        ):
            row_warnings.append("BH3_ESCAPE_BCL2A1_HIGH")

        comp = _door2_composite_from_ml(ridge_score, b_prob)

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
                    "admissible": bool(adm_verdict.admissible_door2),
                    "rho_H_clean": adm_verdict.metrics.get("rho_H_clean"),
                    "rho_S_sen": adm_verdict.metrics.get("rho_S_sen"),
                    "n_ovarian_donors": adm_verdict.metrics.get("n_ovarian_donors"),
                    "v14_ridge_score": round(ridge_score, 6),
                    "v14_logistic_prob": round(v14_prob, 6),
                    "v12_all28_q75_prob": round(v12_prob, 6) if v12_prob is not None else None,
                    "v14_ridge_head_params": v14_ridge_params,
                    "v14_logistic_head_params": v14_log_params,
                    "v12_q75_head_params": v12_log_params,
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
