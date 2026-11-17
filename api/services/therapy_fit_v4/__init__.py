"""Therapy Fit v4 Dual-Engine Arbiter (Two-Door + Signed 8D Bilinear Decoder)."""
from .engine import (
    EXPECTED_BILINEAR_SHA256,
    EXPECTED_BRM_GBM_SHA256,
    EXPECTED_PILLAR_E_V12_MODEL_SHA256,
    EXPECTED_PILLAR_E_V12_STANDALONE_SHA256,
    EXPECTED_V9_SHA256,
    build_patient_8d_vector,
    evaluate_parp_falsification_gate,
    score_moa_bilinear,
    score_therapy_fit_v4,
)
from .pillar_e_v14_integration import (
    EXPECTED_PILLAR_E_V14_MODEL_SHA256,
    EXPECTED_PILLAR_E_V14_STANDALONE_SHA256,
    EXPECTED_PILLAR_E_V14_TRANSFORMS_SHA256,
)

EXPECTED_V14_TRANSFORMS_SHA256 = EXPECTED_PILLAR_E_V14_TRANSFORMS_SHA256
from .schemas import (
    PARP1FalsificationReceipt,
    PGxProfile,
    RankedDrugV4,
    TherapyFitV4Request,
    TherapyFitV4Response,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)

__all__ = [
    "EXPECTED_BILINEAR_SHA256",
    "EXPECTED_BRM_GBM_SHA256",
    "EXPECTED_PILLAR_E_V12_MODEL_SHA256",
    "EXPECTED_PILLAR_E_V12_STANDALONE_SHA256",
    "EXPECTED_PILLAR_E_V14_MODEL_SHA256",
    "EXPECTED_PILLAR_E_V14_STANDALONE_SHA256",
    "EXPECTED_PILLAR_E_V14_TRANSFORMS_SHA256",
    "EXPECTED_V14_TRANSFORMS_SHA256",
    "EXPECTED_V9_SHA256",
    "PARP1FalsificationReceipt",
    "PGxProfile",
    "RankedDrugV4",
    "TherapyFitV4Request",
    "TherapyFitV4Response",
    "Tier1GenomicInput",
    "Tier2TranscriptomicInput",
    "Tier3KineticsInput",
    "build_patient_8d_vector",
    "evaluate_parp_falsification_gate",
    "score_moa_bilinear",
    "score_therapy_fit_v4",
]
