"""
MOAT Orchestration Backend - Main FastAPI Application

The core backend for the oncology-focused agentic orchestration system.

Features:
- Modular agent architecture
- Full patient pipeline orchestration
- Validated resistance prediction (DIS3 RR=2.08, TP53 RR=1.90)
- Disease-agnostic design (Ovarian, Myeloma, more to come)

Run with:
    uvicorn main:app --reload --port 8000
    # Reload trigger
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title="MOAT Orchestration API",
    description="""
    🏆 Ultimate MOAT Orchestration System
    
    Vision: "Upload once. Track forever. Never miss a signal."
    
    ## Features
    
    - **Full Pipeline Orchestration**: Coordinate all agents in optimal order
    - **Resistance Prediction**: Validated markers (DIS3 RR=2.08, TP53 RR=1.90)
    - **Drug Efficacy Ranking**: S/P/E framework
    - **Clinical Trial Matching**: 7D mechanism vector
    - **Care Plan Generation**: Unified patient care documents
    - **Continuous Monitoring**: Early resistance detection
    
    ## Supported Diseases
    
    - **Ovarian Cancer**: MAPK/PI3K pathway resistance, platinum sensitivity
    - **Multiple Myeloma**: PI/IMiD resistance, cytogenetics risk
    
    ## Validated Capabilities
    
    | Marker | RR | p-value | Status |
    |--------|-----|---------|--------|
    | DIS3 (MM) | 2.08 | 0.0145 | ✅ VALIDATED |
    | TP53 (MM) | 1.90 | 0.11 | ⚠️ TREND |
    | NF1 (OV) | 2.10 | <0.05 | ✅ VALIDATED |
    | KRAS (OV) | 1.97 | <0.05 | ✅ VALIDATED |
    """,
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS middleware
# allow_origins must be explicit (not "*") when allow_credentials=True.
# ALLOWED_ORIGINS env var can extend this list (comma-separated), but the
# production frontend is always included regardless of env var state.
import os as _os
_ALWAYS_ALLOWED = [
    "https://crispro-front-end.onrender.com",        # production frontend
    "https://crispro-front-end-lubq.onrender.com",   # active Render deploy slug (added 2026-06-05)
    "https://crispro-frontend-demo.vercel.app",       # Vercel demo frontend (added 2026-06-04)
    "http://localhost:5173",                          # Vite dev server
    "http://localhost:3000",                          # alternate dev
    "http://127.0.0.1:5173",
]
_raw_origins = _os.getenv("ALLOWED_ORIGINS", "").strip()
_extra_origins = [o.strip() for o in _raw_origins.split(",") if o.strip()] if _raw_origins else []
_allowed_origins = list(dict.fromkeys(_ALWAYS_ALLOWED + _extra_origins))  # deduplicated, order preserved

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["Content-Type", "Authorization"],
)

# Import and register routers
from api.routers.orchestrate import router as orchestrate_router
from api.routers.resistance import router as resistance_router
from api.routers.guidance import router as guidance_router
from api.routers.vus import router as vus_router
from api.routers.evo import router as evo_router
from api.routers.insights import router as insights_router
from api.routers.fusion import router as fusion_router
from api.routers.evidence import router as evidence_router
from api.routers.health import router as health_router
from api.routers.efficacy.router import router as efficacy_router

app.include_router(orchestrate_router)
app.include_router(resistance_router)
app.include_router(guidance_router)
app.include_router(vus_router)
app.include_router(evo_router)
app.include_router(insights_router)
app.include_router(efficacy_router)
app.include_router(fusion_router)
app.include_router(evidence_router)
app.include_router(health_router)

# Try to include trials router if available
try:
    from api.routers.trials_agent import router as trials_router
    app.include_router(trials_router)
except ImportError:
    logger.warning("Trials router not available")

# Include agents router (Zeta Agent system)
try:
    from api.routers import agents as agents_router
    app.include_router(agents_router.router)
    logger.info("✅ Agents router registered")
except ImportError as e:
    logger.warning(f"⚠️ Agents router not available: {e}")

# Include research intelligence router
try:
    from api.routers import research_intelligence as research_intelligence_router
    app.include_router(research_intelligence_router.router)
    logger.info("✅ Research intelligence router registered")
except ImportError as e:
    logger.warning(f"⚠️ Research intelligence router not available: {e}")

# Include Ayesha orchestrator v2 router (complete_care_v2 endpoint)
try:
    from api.routers import ayesha_orchestrator_v2 as ayesha_orchestrator_v2_router
    app.include_router(ayesha_orchestrator_v2_router.router)
    logger.info("✅ Ayesha orchestrator v2 router registered")
except ImportError as e:
    logger.warning(f"⚠️ Ayesha orchestrator v2 router not available: {e}")

# Include Ayesha trials router (Modular)
try:
    from api.routers import ayesha_trials
    app.include_router(ayesha_trials.router)
    logger.info("✅ Ayesha trials router registered")
except ImportError as e:
    logger.warning(f"⚠️ Ayesha trials router not available: {e}")

# Include Ayesha Therapy Fit router (Service-based modular architecture)
try:
    from api.routers import ayesha_therapy_fit
    app.include_router(ayesha_therapy_fit.router)
    logger.info("✅ Ayesha therapy fit router registered")
except ImportError as e:
    logger.warning(f"⚠️ Ayesha therapy fit router not available: {e}")

# Include SPE Repurposing Arsenal router
try:
    from api.routers.therapy_fit_router import router as spe_arsenal_router
    app.include_router(spe_arsenal_router)
    logger.info("✅ SPE Repurposing Arsenal router registered")
except ImportError as e:
    logger.warning(f"⚠️ SPE Repurposing Arsenal router not available: {e}")




# Include IO selection router
try:
    from api.routers import io_selection as io_selection_router
    app.include_router(io_selection_router.router)
    logger.info("✅ IO selection router registered")
except ImportError as e:
    logger.warning(f"⚠️ IO selection router not available: {e}")

# Include auth router
try:
    from api.routers import auth as auth_router
    app.include_router(auth_router.router)
    logger.info("✅ Auth router registered")
except ImportError as e:
    logger.warning(f"⚠️ Auth router not available: {e}")


# Include LLM router
try:
    from api.routers import llm as llm_router
    app.include_router(llm_router.router)
    logger.info("✅ LLM router registered")
except ImportError as e:
    logger.warning(f"⚠️ LLM router not available: {e}")

# Include population analytics router
try:
    from api.routers import population as population_router
    app.include_router(population_router.router)
    logger.info("✅ Population router registered")
except ImportError as e:
    logger.warning(f"⚠️ Population router not available: {e}")

# Include hypothesis validator router
try:
    from api.routers import hypothesis_validator as hypothesis_router
    app.include_router(hypothesis_router.router)
    logger.info("✅ Hypothesis validator router registered")
except ImportError as e:
    logger.warning(f"⚠️ Hypothesis validator router not available: {e}")

@app.get("/ping")
async def ping():
    """Instant health check — used by Render health check and keep-alive pings."""
    return {"ok": True}


@app.on_event("startup")
async def startup_event():
    """Initialize services on startup."""
    import asyncio
    import os as _os

    logger.info("🚀 Starting MOAT Orchestration Backend")
    logger.info("📊 Validated markers loaded: DIS3, TP53, NF1, KRAS")
    logger.info("🏥 Supported diseases: Ovarian, Myeloma")

    # Keep-alive: self-ping every 10 minutes to prevent Render free-tier hibernation.
    # Only runs when KEEP_ALIVE_ENABLED=true (set in Render env vars).
    if _os.getenv("KEEP_ALIVE_ENABLED", "").lower() in ("1", "true", "yes"):
        import httpx

        async def _keep_alive_loop():
            await asyncio.sleep(60)  # Wait 60s after startup before first ping
            while True:
                try:
                    async with httpx.AsyncClient(timeout=10) as client:
                        r = await client.get("http://localhost:" + str(_os.getenv("PORT", "8000")) + "/ping")
                        logger.debug(f"Keep-alive ping: {r.status_code}")
                except Exception as _ka_err:
                    logger.debug(f"Keep-alive ping failed (non-fatal): {_ka_err}")
                await asyncio.sleep(600)  # 10 minutes

        asyncio.create_task(_keep_alive_loop())
        logger.info("🏓 Keep-alive loop started (10-min interval)")


@app.on_event("shutdown")
async def shutdown_event():
    """Cleanup on shutdown."""
    logger.info("👋 Shutting down MOAT Orchestration Backend")


@app.get("/")
async def root():
    """Root endpoint with API overview."""
    return {
        "service": "MOAT Orchestration API",
        "version": "1.0.0",
        "vision": "Upload once. Track forever. Never miss a signal.",
        "endpoints": {
            "orchestration": "/api/orchestrate/full",
            "resistance": "/api/resistance/predict",
            "patients": "/api/patients",
            "health": "/api/health",
            "docs": "/docs"
        },
        "validated_markers": {
            "myeloma": {
                "DIS3": {"RR": 2.08, "p_value": 0.0145, "status": "VALIDATED"},
                "TP53": {"RR": 1.90, "p_value": 0.11, "status": "TREND"}
            },
            "ovarian": {
                "NF1": {"RR": 2.10, "status": "VALIDATED"},
                "KRAS": {"RR": 1.97, "status": "VALIDATED"}
            }
        }
    }


@app.get("/api/debug/trials")
async def debug_trials():
    """Diagnostic endpoint to debug trial pipeline on Render."""
    import traceback
    from pathlib import Path
    diag = {}
    
    # 1. Check DB file
    try:
        project_root = Path(__file__).resolve().parent
        db_path = project_root / "data" / "clinical_trials.db"
        diag["db_path"] = str(db_path)
        diag["db_exists"] = db_path.exists()
        if db_path.exists():
            diag["db_size_mb"] = round(db_path.stat().st_size / 1024 / 1024, 1)
    except Exception as e:
        diag["db_check_error"] = str(e)
    
    # 2. Check SQLite connection
    try:
        from api.services.database_connections import get_db_connections
        db_conn = get_db_connections()
        conn = db_conn.get_sqlite_connection()
        diag["sqlite_connected"] = conn is not None
        if conn:
            cur = conn.cursor()
            cur.execute("SELECT count(*) FROM trials")
            diag["trials_table_count"] = cur.fetchone()[0]
            try:
                cur.execute("SELECT count(*) FROM v_discovery_all_active")
                diag["view_count"] = cur.fetchone()[0]
            except Exception as ve:
                diag["view_error"] = str(ve)
    except Exception as e:
        diag["sqlite_error"] = f"{type(e).__name__}: {e}"
    
    # 3. Check discovery import
    try:
        from api.routers.ayesha_trials.discovery import discover_ayesha_candidates
        diag["discovery_import"] = "OK"
    except Exception as e:
        diag["discovery_import_error"] = f"{type(e).__name__}: {e}"
    
    # 4. Check enrichment import
    try:
        from api.routers.ayesha_trials.enrichment import enrich_trial_with_moa
        diag["enrichment_import"] = "OK"
    except Exception as e:
        diag["enrichment_import_error"] = f"{type(e).__name__}: {e}"
        diag["enrichment_traceback"] = traceback.format_exc()
    
    # 5. Check ranker import
    try:
        from api.services.ayesha_trial_ranker import get_ayesha_trial_ranker
        diag["ranker_import"] = "OK"
    except Exception as e:
        diag["ranker_import_error"] = f"{type(e).__name__}: {e}"
    
    # 6. Run discovery
    try:
        result = discover_ayesha_candidates(location_state="NY", max_candidates=10)
        diag["discovery_count"] = len(result.get("candidate_trial_ids", []))
        diag["discovery_provenance"] = result.get("provenance", {})
    except Exception as e:
        diag["discovery_run_error"] = f"{type(e).__name__}: {e}"
    
    # 7. Run ranker
    try:
        ranker = get_ayesha_trial_ranker()
        trials = ranker.rank_trials_for_ayesha_with_details(max_results=3)
        diag["ranker_count"] = len(trials)
        if trials:
            diag["ranker_sample"] = [t.get("nct_id") for t in trials[:3]]
    except Exception as e:
        diag["ranker_run_error"] = f"{type(e).__name__}: {e}"
        diag["ranker_traceback"] = traceback.format_exc()
    
    return diag


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

