"""Therapy Fit v4 contract tests split out of the old monolith."""
from __future__ import annotations

import pytest

from api.services.therapy_fit_v4 import (
    EXPECTED_BILINEAR_SHA256,
    EXPECTED_BRM_GBM_SHA256,
    EXPECTED_PILLAR_E_V12_MODEL_SHA256,
    EXPECTED_PILLAR_E_V12_STANDALONE_SHA256,
    EXPECTED_V9_SHA256,
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.schemas import PGxProfile

def test_cryptographic_artifact_locks() -> None:
    """Assert SHA-256 locks for all Therapy Fit v4 locked artifacts (incl. Pillar E v12)."""
    resp = score_therapy_fit_v4(TherapyFitV4Request())
    locks = resp.artifact_locks
    assert locks["crispro_8d_bilinear_decoder_v2.json"] == EXPECTED_BILINEAR_SHA256
    assert locks["ovarian_two_door_standalone_v9.py"] == EXPECTED_V9_SHA256
    assert locks["brm_gbm_two_door_contract_v1.json"] == EXPECTED_BRM_GBM_SHA256
    assert locks["pillar_e_v12_model.json"] == EXPECTED_PILLAR_E_V12_MODEL_SHA256
    assert locks["pillar_e_v12_standalone.py"] == EXPECTED_PILLAR_E_V12_STANDALONE_SHA256


def test_pillar_e_v12_enabled_with_h_s() -> None:
    """Ovarian post-NACT RNA enables Pillar E v12 core4/core8 heads + GSE165897 shifts."""
    req = TherapyFitV4Request(
        patient_id="AK_PILLAR_E",
        cancer_type="hgsoc",
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=3.3602410192058887,
            post_S_sen=4.1663709675362295,
        ),
    )
    resp = score_therapy_fit_v4(req)
    pe = resp.pillar_e_v12
    assert pe is not None
    assert pe.enabled is True
    assert pe.skip_reason is None
    aliases = {h.head_alias for h in pe.heads}
    assert aliases == {"v12_sparse_core4_q75", "v12_sparse_core8_q75"}
    assert len(pe.gse165897_compartment_shifts) == 2
    assert {s.gene for s in pe.gse165897_compartment_shifts} == {"LEPR", "PI16"}
    assert all(h.menu == "Door2_panel3" for h in pe.heads)
    assert all(len(h.predictions) >= 1 for h in pe.heads)

