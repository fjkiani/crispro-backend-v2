"""Shared fixtures for Therapy Fit v4 contract tests."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.ayesha_therapy_fit import router as ayesha_router, v1_therapy_fit_router
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)


@pytest.fixture(autouse=True)
def _therapy_fit_v4_disable_evo2(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep bundle/score tests deterministic offline without polluting other test suites."""
    monkeypatch.setenv("DISABLE_EVO2", "true")
    monkeypatch.setenv("AYESHA_BUNDLE_THERAPY_FIT_TIMEOUT_SECONDS", "90")


@pytest.fixture(scope="module")
def therapy_fit_test_client() -> TestClient:
    app = FastAPI()
    app.include_router(ayesha_router)
    app.include_router(v1_therapy_fit_router)
    return TestClient(app)


@pytest.fixture(scope="module")
def bundle_test_client() -> TestClient:
    app = FastAPI()
    app.include_router(ayesha_router)
    return TestClient(app)


def make_synth_hgsoc_pretx_req() -> TherapyFitV4Request:
    return TherapyFitV4Request(
        patient_id="SYNTH_HGSOC_PRETX",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            tp53_variant="p.R273H",
            brca_wt=True,
            hrd_score=22.0,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            z_FAP=-0.6,
            z_CXCL10=0.9,
            mfap4_expr=0.2,
        ),
        tier3_kinetics=Tier3KineticsInput(
            ca125_baseline=2842.0,
            kelim_k=0.87,
            kelim_category="unfavorable",
        ),
    )