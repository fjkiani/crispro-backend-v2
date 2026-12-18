"""Locked artifact paths, SHA pins, and load_cached_artifacts for Therapy Fit v4."""
from __future__ import annotations

import functools
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Tuple

from .resources import ovarian_two_door_standalone_v9 as v9_ledger
from .pillar_e_v14_integration import verify_pillar_e_v14_artifact_locks
from .empirical_admissibility import get_universal_admissibility_operator
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix

S_SEN_CUT = 1.50
TRAPPING_INDEX_CUT = 7.0
PARP1_EXPR_MIN_FOR_TRAP = 7.0
PARP1_GDSC2_MU = 6.89551030311988
PARP1_GDSC2_SD = 0.8655009609162778
RNF144A_GDSC2_MU = 2.0445250886886943
RNF144A_GDSC2_SD = 1.4280615104856431

_RESOURCES_DIR = Path(__file__).resolve().parent / "resources"
_BILINEAR_JSON_PATH = _RESOURCES_DIR / "crispro_8d_bilinear_decoder_v2.json"
_BRM_GBM_JSON_PATH = _RESOURCES_DIR / "brm_gbm_two_door_contract_v1.json"
_V9_PY_PATH = Path(v9_ledger.__file__).resolve()
_PILLAR_E_MODEL_JSON_PATH = _RESOURCES_DIR / "pillar_e_v12_model.json"
_PILLAR_E_STANDALONE_PATH = _RESOURCES_DIR / "pillar_e_v12_standalone.py"

EXPECTED_BILINEAR_SHA256 = "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"
EXPECTED_V9_SHA256 = "de2f87346654a834cc542f31632a52eda430e8de32f3cfebaca1f68ee6bdbe92"
EXPECTED_BRM_GBM_SHA256 = "0e9ae5a65939ab4921d5965c769517389d17fca7e49f5522f3a13b588e4c9ffd"
EXPECTED_PILLAR_E_V12_MODEL_SHA256 = "5f0a08ac501215582b446ff373978f5e4619cb638eac80a725ad99d86c9dc9c2"
EXPECTED_PILLAR_E_V12_STANDALONE_SHA256 = "e0116296d7ed3b92cc322e2b569ad5b03b1389b3e1839c2570f4bd3f645bc3c7"

_MOA_ALIAS_MAP: Dict[str, str] = {
    "SRC_FAK_SENOLYTIC": "FAK_ROCK_Inhibitor",
    "BCL_XL_SENOLYTIC": "BCLxL_Dasatinib_Senolytic",
    "VDR_DIFFERENTIATION": "VDR_Paricalcitol",
    "SENOLYTIC_MACROLIDE": "MCL1_BCLxL_TW37",
    "MCL1_BCLXL_DUAL": "MCL1_BCLxL_TW37",
    "FAK_ROCK_ADHESION": "FAK_ROCK_Inhibitor",
    "MTORC1_2_RICTOR": "mTORC2_Inhibitor",
    "CDK2_PKMYT1_KIF18A": "CDK2_PKMYT1",
    "FOLR1_SURFACE_ADC": "FOLR1_ADC",
    "CDH6_B7H4_SURFACE_ADC": "CDH6_ADC",
    "PRMT5_SL": "PRMT5_MAT2A_MTAP",
    "MAT2A_SL": "PRMT5_MAT2A_MTAP",
    "EP300_DEGRADER_SL": "EP300_CREBBP",
    "CHROMATIN_DDR": "EP300_CREBBP",
    "HEDGEHOG_SMO_INHIBITOR": "BACE1_GBM_Targeted",
    "NUCLEOSIDE_BER_SL": "FOLFOX_Oxaliplatin",
    "ANTI_VEGF_ANGIO": "Anti_VEGF_Bev",
    "ATR_WEE1_DDR": "ATR_WEE1_Inhibitor",
    "PARP_TRAPPING_SL": "PARP_Inhibitor",
    "ICD_VACCINE_CHECKPOINT": "Vaccine_STC1010",
    "PAN_RAS_RAF_MAPK": "Pan_RAS_Daraxonrasib",
    "ADC_SURFACE_TOP1": "CEACAM5_TOP1_ADC",
    "PI3K_AKT_MTOR": "mTORC2_Inhibitor",
    "BACE1_MYELOID_REPROGRAM": "BACE1_GBM_Targeted",
    "EGFR_HER2_RTK": "Anti_EGFR",
}

_UPSTREAM_BER_GLYCOSYLASES = {"MBD4", "MUTYH", "TDG", "UNG", "OGG1"}
_SAE_BENIGN_PEAK = 0.50
_SAE_CATALYTIC_PEAK = 1.20
_SAE_CATALYTIC_NATURE = 1.40
_MBD4_GLYCOSYLASE = (425, 580)
_MBD4_MBD = (82, 147)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def _load_locked_artifacts() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    return _load_locked_artifacts_impl()


@functools.lru_cache(maxsize=1)
def _load_locked_artifacts_impl() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    bilinear_sha = _sha256_file(_BILINEAR_JSON_PATH)
    v9_sha = _sha256_file(_V9_PY_PATH)
    brm_sha = _sha256_file(_BRM_GBM_JSON_PATH)
    pillar_model_sha = _sha256_file(_PILLAR_E_MODEL_JSON_PATH)
    pillar_standalone_sha = _sha256_file(_PILLAR_E_STANDALONE_PATH)
    if bilinear_sha != EXPECTED_BILINEAR_SHA256:
        raise RuntimeError(f"Bilinear decoder SHA mismatch: {bilinear_sha}")
    if v9_sha != EXPECTED_V9_SHA256:
        raise RuntimeError(f"ovarian_two_door_standalone_v9.py SHA mismatch: {v9_sha}")
    if brm_sha != EXPECTED_BRM_GBM_SHA256:
        raise RuntimeError(f"brm_gbm_two_door_contract_v1.json SHA mismatch: {brm_sha}")
    if pillar_model_sha != EXPECTED_PILLAR_E_V12_MODEL_SHA256:
        raise RuntimeError(f"pillar_e_v12_model.json SHA mismatch: {pillar_model_sha}")
    if pillar_standalone_sha != EXPECTED_PILLAR_E_V12_STANDALONE_SHA256:
        raise RuntimeError(f"pillar_e_v12_standalone.py SHA mismatch: {pillar_standalone_sha}")

    bilinear_data = json.loads(_BILINEAR_JSON_PATH.read_text(encoding="utf-8"))
    brm_data = json.loads(_BRM_GBM_JSON_PATH.read_text(encoding="utf-8"))
    emp_store = get_empirical_gene_drug_matrix()
    sl_v2_portable_path = _RESOURCES_DIR / "crispro_sl_ml_v2_portable.json"
    sl_v2_portable_sha = _sha256_file(sl_v2_portable_path) if sl_v2_portable_path.is_file() else ""
    locks = {
        "crispro_8d_bilinear_decoder_v2.json": bilinear_sha,
        "ovarian_two_door_standalone_v9.py": v9_sha,
        "brm_gbm_two_door_contract_v1.json": brm_sha,
        "pillar_e_v12_model.json": pillar_model_sha,
        "pillar_e_v12_standalone.py": pillar_standalone_sha,
        "door2_empirical_admissibility_v1.json": get_universal_admissibility_operator().canonical_payload_sha256,
        "empirical_gene_drug_matrix_v1.json": emp_store.canonical_payload_sha256,
        "evo2_sae_variant_dosage_v1.json": emp_store.dosage_v1_canonical_sha256,
        "crispro_multigene_kill_v2.json": emp_store.multigene_v2_canonical_sha256,
        "empirical_gene_drug_matrix_v2.json": emp_store.matrix_v2_canonical_sha256,
        "crispro_sl_ml_v2_portable.json": sl_v2_portable_sha,
        "adc_and_ras_two_door_empirical_v1.json": "1d1ccd8368fd03bbd8526df4d35d8e3bab8f6cb115767f4257be57e7b8ff1d6a",
    }
    locks.update(verify_pillar_e_v14_artifact_locks())
    return bilinear_data, brm_data, locks

