"""
Minimal FastAPI deployment for oncology-backend-v2
Legacy demo paths return explicit not-implemented stubs (no fabricated scores or dossiers)
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
import json
from api.routers import evidence
from api.routers import ayesha_orchestrator_v2
from api.routers import ayesha_trials
from api.routers import efficacy
from api.routers import care
from api.routers import io_selection
from api.routers import resistance as resistance_router
from api.routers import demo as demo_router
from api.routers.resistance import ayesha_router as resistance_ayesha_router  # /api/ayesha/resistance/simulate

app = FastAPI(
    title="CrisPRO Oncology Backend v2",
    description="AI-Powered R&D De-risking Platform",
    version="2.0.0"
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Timing middleware — emits X-Run-Id and X-Process-Time-Ms on every response
from api.middleware.timing import TimingMiddleware
app.add_middleware(TimingMiddleware)

# Pydantic models
class VariantRequest(BaseModel):
    mutation: str
    gene: Optional[str] = None
    
class TherapeuticRequest(BaseModel):
    target: str
    mutation: str

class DossierRequest(BaseModel):
    target: str
    mutation: str
    analysis_type: str = "comprehensive"


_LEGACY_STUB_PROV = {"source": "legacy_demo_mock_removed", "ruo": True}


def _legacy_demo_stub(endpoint: str, message: str, use_instead: List[str]) -> Dict[str, Any]:
    return {
        "status": "not_implemented",
        "endpoint": endpoint,
        "message": message,
        "use_instead": use_instead,
        "data": None,
        "provenance": _LEGACY_STUB_PROV,
    }


# API Endpoints
@app.get("/")
async def root():
    return {
        "message": "CrisPRO Oncology Backend v2 - Live!",
        "status": "operational",
        "version": "2.0.0"
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy", "services": "operational"}

@app.post("/api/oracle/assess_variant_threat")
async def assess_variant_threat(request: VariantRequest):
    _ = request
    return _legacy_demo_stub(
        "/api/oracle/assess_variant_threat",
        "Hardcoded oracle demo removed. Use structured variant analysis endpoints.",
        [
            "POST /api/clinical_genomics/analyze_variant",
            "POST /api/insights/predict_protein_functionality_change",
            "POST /api/evo/score_variant_multi",
        ],
    )

@app.post("/api/forge/generate_therapeutics")
async def generate_therapeutics(request: TherapeuticRequest):
    _ = request
    return _legacy_demo_stub(
        "/api/forge/generate_therapeutics",
        "Hardcoded forge demo removed. Use CRISPR design endpoints.",
        ["POST /api/design/generate_guide_rna"],
    )

@app.post("/api/gauntlet/run_trials")
async def run_trials(request: Dict[str, Any]):
    _ = request
    return _legacy_demo_stub(
        "/api/gauntlet/run_trials",
        "Hardcoded gauntlet demo removed. Use drug efficacy and cohort-aligned endpoints.",
        [
            "POST /api/efficacy/predict",
            "POST /api/metastasis/assess",
            "POST /api/clinical_trials/search",
        ],
    )

@app.post("/api/dossier/generate")
async def generate_dossier(request: DossierRequest):
    _ = request
    return _legacy_demo_stub(
        "/api/dossier/generate",
        "Hardcoded dossier demo removed. Use dossier generation routers.",
        [
            "POST /api/dossiers/generate",
            "POST /api/dossiers/intelligence/filter",
        ],
    )

# Tool Runner compatibility endpoints
@app.post("/api/predict/myeloma_drug_response")
async def predict_myeloma_response(request: Dict[str, Any]):
    """Legacy stub — use live WIWFM / efficacy router (full app includes myeloma scoring)."""
    _ = request
    return _legacy_demo_stub(
        "/api/predict/myeloma_drug_response",
        "Hardcoded myeloma predictions removed.",
        ["POST /api/efficacy/predict"],
    )

@app.post("/api/workflow/run_seed_soil_analysis")
async def run_seed_soil_analysis(request: Dict[str, Any]):
    """Placeholder — use metastasis assess on full deployment."""
    return {
        "analysis": "NOT_IMPLEMENTED",
        "metastatic_risk": None,
        "recommendations": [],
        "message": "Hardcoded seed/soil response removed. Use POST /api/metastasis/assess with a structured request.",
        "provenance": {"source": "stub_removed"},
        "request_echo": request or {},
    }

# Include evidence router with RAG capabilities
try:
    app.include_router(evidence.router)
    print("✅ Evidence router included successfully")
except Exception as e:
    print(f"❌ Error including evidence router: {e}")
    import traceback
    traceback.print_exc()

# Include Ayesha Complete Care v2 orchestrator
try:
    app.include_router(ayesha_orchestrator_v2.router)
    print("✅ Ayesha Complete Care v2 router included successfully")
except Exception as e:
    print(f"❌ Error including Ayesha router: {e}")
    import traceback
    traceback.print_exc()

# Include Ayesha Trials router (for SOC, CA-125, trials)
try:
    app.include_router(ayesha_trials.router)
    print("✅ Ayesha Trials router included successfully")
except Exception as e:
    print(f"❌ Error including Ayesha Trials router: {e}")
    import traceback
    traceback.print_exc()

# Include Efficacy router (for WIWFM)
try:
    app.include_router(efficacy.router)
    print("✅ Efficacy router included successfully")
except Exception as e:
    print(f"❌ Error including Efficacy router: {e}")
    import traceback
    traceback.print_exc()

# Include Care router (for resistance playbook)
try:
    app.include_router(care.router)
    print("✅ Care router included successfully")
except Exception as e:
    print(f"❌ Error including Care router: {e}")
    import traceback
    traceback.print_exc()

# Include IO selouter (safest IO regimen selection)
try:
    app.include_router(io_selection.router)
    print("✅ IO selection router included successfully")
except Exception as e:
    print(f"❌ Error including IO selection router: {e}")
    import traceback
    traceback.print_exc()

# Include Resistance router (timing-chemo features, DDR status)
try:
    app.include_router(resistance_router.router)
    print("✅ Resistance router included successfully")
except Exception as e:
    print(f"❌ Error including Resistance router: {e}")
    import traceback
    traceback.print_exc()

# Include Ayesha Resistance Simulate (Evo2+Gates PARP scoring)
try:
    app.include_router(resistance_ayesha_router)
    print("✅ Ayesha resistance simulate router included — /api/ayesha/resistance/simulate LIVE")
except Exception as e:
    print(f"❌ Error including Ayesha resistance router: {e}")
    import traceback
    traceback.print_exc()

# Include 8D Trial Simulator Demo router (YC demo)
try:
    app.include_router(demo_router.router)
    print("✅ Demo router included — /api/demo/scenarios, /api/demo/simulate, /api/demo/health LIVE")
except Exception as e:
    print(f"❌ Error including demo router: {e}")
    import traceback
    traceback.print_exc()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000) 
