"""Modularized Pillar E v14 / v12 sub-gates & Door 1 / Door 2 scoring facade (RUO).

Replaces the 1,509-line monolith with 5 focused, AST-verified modules:
  - `v14_artifact_loaders.py`    : SHA-256 verified JSON model & catalog loaders + numeric helpers
  - `v14_evo2_tier1_dosage.py`   : Tier-1 alteration extraction + live/catalog Evo2 dosage enrichment
  - `v14_orthogonal_subgates.py` : Orthogonal v14 sub-gates, 3-Gate ADC indices, ICON7 Bevacizumab gate
  - `v14_door1_scorer.py`        : Door-1 dynamic scorer (SL ML × Evo2 dosage + v2 Noisy-OR + 3-Gate ADC + v14 + 8D bilinear)
  - `v14_door2_scorer.py`        : Door-2 dynamic scorer (Pillar E v14 + v12 + 8D bilinear + Evo2 v2 MoA hazards)

Contract anchors preserved across the modular facade:
  - ICON7 molecular threshold policy: {"or_high_risk_clinical_in_molecular_rule": False}
  - Door-2 ML-primary composite (`_door2_composite_from_ml`, `get_statistical_admissibility_operator`, `calibrated_response_prob`)
  - Missing-RNA fail-closed tags (`UNMEASURED_RNA_BIOMARKER`, `BH3_ESCAPE_BCL2A1_HIGH`, `ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR`)
"""
from __future__ import annotations

from typing import Optional

from .empirical_admissibility import (
    get_statistical_admissibility_operator,
    get_universal_admissibility_operator,
)
from .v14_artifact_loaders import (
    ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR,
    EXTERNAL_GSE165897_H_CUT,
    _ADC_RAS_EMPIRICAL_PATH,
    _BCL2A1_SENSITIVE_GATES,
    _CIN_ANCHOR_KEYS,
    _CIN_MITOTIC_MOA_KEY,
    _CIN_TRANSCRIPTOMIC_ATTRS,
    _CLINICAL_GATE_CATALOG_PATH,
    _EVO2_DOSAGE_PATH,
    _EXPECTED_ADC_RAS_EMPIRICAL_SHA256,
    _EXPECTED_CLINICAL_GATE_CATALOG_SHA256,
    _HRR_CORE_ANCHOR_KEYS,
    _MODELS_DIR,
    _TIER1_AMP_BOOL_ATTRS,
    _TIER1_BOOL_GENE_MAP,
    _TIER2_RNA_FIELDS,
    _V14_GATE_ALIAS_MAP,
    _extract_head_regression_params,
    _f,
    _load_adc_ras_empirical_model,
    _load_clinical_gate_catalog,
    _load_evo2_sae_dosage_catalog,
    _opt_f,
    _sigmoid,
)
from .v14_door1_scorer import (
    _score_door1_candidate_from_artifacts,
    build_door1_dynamic_ranked_drugs,
)
from .v14_door2_scorer import (
    _door2_composite_from_ml,
    _is_drug_rna_measured,
    build_door2_dynamic_ranked_drugs,
)
from .v14_evo2_tier1_dosage import (
    _enrich_variant_from_dosage_catalog,
    _extract_tier1_alterations,
    _extract_tier1_alterations_with_dosage,
    _extract_tier1_altered_genes,
    _score_variant_via_live_evo2_if_enabled,
)
from .v14_orthogonal_subgates import (
    assay_discordance_flag_for_drug_key,
    compute_v14_orthogonal_subgates,
    evaluate_bevacizumab_add_on_gate,
    is_tier2_rna_present,
)
from .schemas import Tier2TranscriptomicInput


def compute_d7_surface_adc_payload(
    tier2: Tier2TranscriptomicInput,
    t1: Optional[Any] = None,
    t3: Optional[Any] = None,
) -> float:
    """Fail-closed d7 for signed 8D vector: DNA-only / proxy CEACAM5 cannot inflate ADC payload axis,
    and any surface antigen measured IHC-negative (e.g. FOLR1 < 1% on real pathology) is strictly
    excluded before taking the peak surface signal.
    """
    from .v14_artifact_loaders import resolve_patient_negative_antigens

    neg_antigens = resolve_patient_negative_antigens(t1, t3) if (t1 is not None or t3 is not None) else {}
    pairs = (
        ("FOLR1", tier2.z_FOLR1),
        ("TACSTD2", tier2.z_TACSTD2),
        ("CDH6", tier2.z_CDH6),
        ("CEACAM5", tier2.z_CEACAM5),
    )
    eligible_vals = [
        float(val)
        for ag, val in pairs
        if val is not None and ag not in neg_antigens
    ]
    if not eligible_vals:
        return 0.0

    peak = max(eligible_vals)
    if peak <= 0.5:
        return max(0.0, min(1.0, 0.25 + 0.08 * max(0.0, peak)))
    return 0.65


__all__ = [
    "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR",
    "EXTERNAL_GSE165897_H_CUT",
    "_ADC_RAS_EMPIRICAL_PATH",
    "_BCL2A1_SENSITIVE_GATES",
    "_CIN_ANCHOR_KEYS",
    "_CIN_MITOTIC_MOA_KEY",
    "_CIN_TRANSCRIPTOMIC_ATTRS",
    "_CLINICAL_GATE_CATALOG_PATH",
    "_EVO2_DOSAGE_PATH",
    "_EXPECTED_ADC_RAS_EMPIRICAL_SHA256",
    "_EXPECTED_CLINICAL_GATE_CATALOG_SHA256",
    "_HRR_CORE_ANCHOR_KEYS",
    "_MODELS_DIR",
    "_TIER1_AMP_BOOL_ATTRS",
    "_TIER1_BOOL_GENE_MAP",
    "_TIER2_RNA_FIELDS",
    "_V14_GATE_ALIAS_MAP",
    "_door2_composite_from_ml",
    "_enrich_variant_from_dosage_catalog",
    "_extract_head_regression_params",
    "_extract_tier1_alterations",
    "_extract_tier1_alterations_with_dosage",
    "_extract_tier1_altered_genes",
    "_f",
    "_is_drug_rna_measured",
    "_load_adc_ras_empirical_model",
    "_load_clinical_gate_catalog",
    "_load_evo2_sae_dosage_catalog",
    "_opt_f",
    "_score_door1_candidate_from_artifacts",
    "_score_variant_via_live_evo2_if_enabled",
    "_sigmoid",
    "assay_discordance_flag_for_drug_key",
    "build_door1_dynamic_ranked_drugs",
    "build_door2_dynamic_ranked_drugs",
    "compute_d7_surface_adc_payload",
    "compute_v14_orthogonal_subgates",
    "evaluate_bevacizumab_add_on_gate",
    "get_statistical_admissibility_operator",
    "get_universal_admissibility_operator",
    "is_tier2_rna_present",
]
