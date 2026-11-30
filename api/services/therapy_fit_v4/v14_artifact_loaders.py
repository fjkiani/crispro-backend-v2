"""Artifact loaders & numeric helpers for Pillar E v14 / v12 sub-gates (RUO).

All candidate menus, regression weights (`beta`, `intercept`, `platt_a`, `platt_b`),
clinical trial audit statistics, and admissibility metrics come strictly from
SHA-locked JSON model and catalog artifacts.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

_MODELS_DIR = Path(__file__).resolve().parents[2] / "resources" / "models"
_CLINICAL_GATE_CATALOG_PATH = _MODELS_DIR / "therapy_fit_v4_clinical_gate_catalog_v1.json"
_EXPECTED_CLINICAL_GATE_CATALOG_SHA256 = (
    "ae65861ac2e1589e743158a0411038406e91d2b50807530a50ee038623b2f9b8"
)
_ADC_RAS_EMPIRICAL_PATH = _MODELS_DIR / "adc_and_ras_two_door_empirical_v1.json"
_EXPECTED_ADC_RAS_EMPIRICAL_SHA256 = (
    "92788d355742cf5e4a2d0f91ee34bafbc841333950efb7591cb7ceedbc896914"
)
_EVO2_DOSAGE_PATH = _MODELS_DIR / "evo2_sae_variant_dosage_v1.json"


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


@lru_cache(maxsize=1)
def _load_evo2_sae_dosage_catalog() -> Dict[str, Any]:
    """Load `evo2_sae_variant_dosage_v1.json`."""
    return json.loads(_EVO2_DOSAGE_PATH.read_text(encoding="utf-8"))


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
_TIER1_AMP_BOOL_ATTRS = frozenset({"ccne1_amp", "myc_amp", "erbb2_amp_or_mut", "met_amp_or_ex14"})
_TIER1_DEL_BOOL_ATTRS = frozenset({"pten_loss", "mtap_9p21_codel"})
_TIER1_CODEL_MAP: Dict[str, Tuple[str, ...]] = {
    "mtap_9p21_codel": ("MTAP", "CDKN2A"),
}
_TIER1_VARIANT_ATTR_MAP: Dict[str, str] = {
    "BRAF": "braf_variant",
    "KRAS": "kras_variant",
    "EGFR": "egfr_variant",
    "TP53": "tp53_variant",
}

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
    "alk_fusion": "ALK",
    "ros1_fusion": "ROS1",
    "met_amp_or_ex14": "MET",
    "erbb2_amp_or_mut": "ERBB2",
    "pik3ca_mut": "PIK3CA",
    "pten_loss": "PTEN",
    "nf1_loss": "NF1",
    "arid1a_lof": "ARID1A",
    "crebbp_lof": "CREBBP",
    "mtap_9p21_codel": "MTAP",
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
