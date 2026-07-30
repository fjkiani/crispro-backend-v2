"""
Health and basic status endpoints.

Legacy demo routes return explicit NOT_IMPLEMENTED stubs pointing callers at live routers.
No fabricated oracle scores, guides, trials, or dossiers.

Seed/soil workflow lives only on api.main (single registration).
"""
from typing import Any, Dict, List

from fastapi import APIRouter

from ..models.requests import DossierRequest, TherapeuticRequest, VariantRequest

router = APIRouter(prefix="", tags=["health"])

_STUB_PROVENANCE = {"source": "legacy_demo_mock_removed", "ruo": True}


def _legacy_stub(endpoint: str, message: str, use_instead: List[str]) -> Dict[str, Any]:
    return {
        "status": "not_implemented",
        "endpoint": endpoint,
        "message": message,
        "use_instead": use_instead,
        "data": None,
        "provenance": _STUB_PROVENANCE,
    }


@router.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "CrisPRO Oncology Backend v2 - Live!",
        "status": "operational",
        "version": "2.0.0",
    }


@router.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "services": "operational"}


@router.post("/api/oracle/assess_variant_threat")
async def assess_variant_threat(request: VariantRequest):
    """Legacy path — use clinical genomics / insights / Evo2 instead."""
    _ = request
    return _legacy_stub(
        "/api/oracle/assess_variant_threat",
        "Hardcoded oracle demo removed. Use structured variant analysis endpoints.",
        [
            "POST /api/clinical_genomics/analyze_variant",
            "POST /api/insights/predict_protein_functionality_change",
            "POST /api/evo/score_variant_multi",
        ],
    )


@router.post("/api/forge/generate_therapeutics")
async def generate_therapeutics(request: TherapeuticRequest):
    """Legacy path — use design router for guide generation."""
    _ = request
    return _legacy_stub(
        "/api/forge/generate_therapeutics",
        "Hardcoded forge demo removed. Use CRISPR design endpoints.",
        ["POST /api/design/generate_guide_rna"],
    )


@router.post("/api/gauntlet/run_trials")
async def run_trials(request: Dict[str, Any]):
    """Legacy path — use efficacy / metastasis / trials APIs."""
    _ = request
    return _legacy_stub(
        "/api/gauntlet/run_trials",
        "Hardcoded gauntlet demo removed. Use drug efficacy and cohort-aligned endpoints.",
        [
            "POST /api/efficacy/predict",
            "POST /api/metastasis/assess",
            "POST /api/clinical_trials/search",
        ],
    )


@router.post("/api/dossier/generate")
async def generate_dossier(request: DossierRequest):
    """Legacy path — use dossiers intelligence pipeline."""
    _ = request
    return _legacy_stub(
        "/api/dossier/generate",
        "Hardcoded dossier demo removed. Use dossier generation routers.",
        [
            "POST /api/dossiers/generate",
            "POST /api/dossiers/intelligence/filter",
        ],
    )
