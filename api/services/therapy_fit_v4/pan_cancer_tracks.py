"""Backward-compatible re-export shim for modular Pan-Cancer Therapy Fit v4 tracks.

Seam 2 policy: artifact registry + upstream BER routing guardrails (CRC never BER-short-circuits).
Production scoring lives under `api.services.therapy_fit_v4.tracks.*` and is driven from SHA-locked JSON
artifacts (no composite_boost / rank-idx bonuses / src_bonus / false FDA flags on investigational drugs).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping

from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.therapy_fit_v4.empirical_admissibility import get_universal_admissibility_operator
from api.services.therapy_fit_v4.pillar_e_v14_integration import (
    _MODEL_JSON_PATH as _PILLAR_E_V14_MODEL_PATH,
    verify_pillar_e_v14_artifact_locks,
)

from .tracks import (
    PAN_CANCER_DOOR2_BLACKLIST,
    build_pan_cancer_door2_senolytic_candidates,
    build_upstream_ber_door1_candidates,
    evaluate_crc_pgx_backbone_safety,
    score_brm_gbm_track,
    score_breast_track,
    score_crc_track,
    score_melanoma_track,
    score_non_ovarian_pan_cancer_track,
    score_nsclc_track,
)
from .tracks.common import _CRC_ALIASES
from .v14_artifact_loaders import (
    _ADC_RAS_EMPIRICAL_PATH,
    _EXPECTED_ADC_RAS_EMPIRICAL_SHA256,
    _MODELS_DIR,
)
from api.services.efficacy_orchestrator.drug_scorer import (  # noqa: E402 — lock fingerprints only
    _EXPECTED_CONTRAINDICATION_MATRIX_CANONICAL_SHA256,
)

PAN_CANCER_ARTIFACT_REGISTRY: Dict[str, Path] = {
    "crispro_multigene_kill_v2.json": _MODELS_DIR / "crispro_multigene_kill_v2.json",
    "empirical_gene_drug_matrix_v2.json": _MODELS_DIR / "empirical_gene_drug_matrix_v2.json",
    "pillar_e_v14_model.json": _PILLAR_E_V14_MODEL_PATH,
    "door2_empirical_admissibility_v1.json": _MODELS_DIR / "door2_empirical_admissibility_v1.json",
    "molecular_contraindication_matrix_v1.json": _MODELS_DIR / "molecular_contraindication_matrix_v1.json",
    "adc_and_ras_two_door_empirical_v1.json": _ADC_RAS_EMPIRICAL_PATH,
}


def is_upstream_ber(ber_status: Mapping[str, Any] | None) -> bool:
    """True when upstream glycosylase (MBD4/MUTYH/TDG) Door-1 BER is active."""
    if not ber_status:
        return False
    return bool(ber_status.get("active"))


def pan_cancer_ber_early_return_allowed(cancer: str) -> bool:
    """CRC must continue CEACAM5 / Gate-2 Hot arms when BER is active (never BER-only early return)."""
    c_norm = str(cancer or "").strip().lower()
    if c_norm in _CRC_ALIASES:
        return False
    return True


def must_continue_crc_arms_on_ber(cancer: str) -> bool:
    """Alias for explicit CRC BER additive routing (SGN-CEACAM5C, STC-1010)."""
    return not pan_cancer_ber_early_return_allowed(cancer)


def pan_cancer_artifact_lock_fingerprints() -> Dict[str, str]:
    """Resolve live SHA-256 locks for pan-cancer artifact drivers (RUO provenance)."""
    emp = get_empirical_gene_drug_matrix()
    adm = get_universal_admissibility_operator()
    locks: Dict[str, str] = {
        "crispro_multigene_kill_v2.json": emp.multigene_v2_canonical_sha256,
        "empirical_gene_drug_matrix_v2.json": emp.matrix_v2_canonical_sha256,
        "door2_empirical_admissibility_v1.json": adm.canonical_payload_sha256,
        "molecular_contraindication_matrix_v1.json": _EXPECTED_CONTRAINDICATION_MATRIX_CANONICAL_SHA256,
        "adc_and_ras_two_door_empirical_v1.json": _EXPECTED_ADC_RAS_EMPIRICAL_SHA256,
    }
    locks.update(verify_pillar_e_v14_artifact_locks())
    return locks


__all__ = [
    "PAN_CANCER_ARTIFACT_REGISTRY",
    "PAN_CANCER_DOOR2_BLACKLIST",
    "build_pan_cancer_door2_senolytic_candidates",
    "build_upstream_ber_door1_candidates",
    "evaluate_crc_pgx_backbone_safety",
    "is_upstream_ber",
    "must_continue_crc_arms_on_ber",
    "pan_cancer_artifact_lock_fingerprints",
    "pan_cancer_ber_early_return_allowed",
    "score_brm_gbm_track",
    "score_breast_track",
    "score_crc_track",
    "score_melanoma_track",
    "score_non_ovarian_pan_cancer_track",
    "score_nsclc_track",
]