"""
Modular FastAPI application for oncology-backend-v2
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from typing import Dict, Any
import httpx
import time
import asyncio
import logging
import os

logger = logging.getLogger(__name__)

from .config import EVO_TIMEOUT, MODEL_TO_BASE, USE_CASES, SUPABASE_URL, SUPABASE_KEY, get_api_flags
from .constants.cors import CORS_ALLOW_ORIGINS
from .services.supabase_service import _supabase_select, _supabase_event
from .routers import health, myeloma, evo, evidence, efficacy
from api.routers import personalized_outreach
from .routers import fusion as fusion_router
from .routers import guidance as guidance_router
from .routers import datasets as datasets_router
from .routers import insights as insights_router
from .routers import design as design_router
from .routers import command_center as command_router
from .routers import sessions as sessions_router
from .routers import auth as auth_router
from .routers import admin as admin_router
from .routers import patient as patient_router
from .routers import doctor as doctor_router
from .routers import dsr as dsr_router  # NEW: Data Subject Requests (GDPR compliance) (Jan 2025)
from .routers import toxicity as toxicity_router
from .routers import safety as safety_router
from .routers import metastasis as metastasis_router
from .routers import metastasis_interception as metastasis_interception_router
from .routers.kb.router import router as kb_router
from .routers import trials_match_patient as trials_match_patient_router
from .routers import acmg as acmg_router
from .routers import pharmgkb as pharmgkb_router
from .routers import pgx_health as pgx_health_router
from .routers import dosing as dosing_router
from .routers import supplements as supplements_router
from .routers import clinical_trials as clinical_trials_router
from .routers import trials as trials_router  # NEW: Search and refresh endpoints
from .routers import trials_graph as trials_graph_router  # NEW: Graph-optimized search
from .routers import trials_agent as trials_agent_router  # NEW: Autonomous trial agent
from .routers import advanced_trial_queries as advanced_trial_queries_router  # NEW: Advanced multi-criteria query endpoint
from .routers import trials_simulator as trials_simulator_router  # NEW: Autonomous Trial Simulator socket
from .routers import resistance as resistance_router
from .routers import resistance_predict as resistance_predict_router
from .routers import s3_resistance_ruo as s3_resistance_ruo_router
from .routers import resistance_metadata as resistance_metadata_router  # Sprint 3: Kill Chain metadata endpoint
from .routers.resistance import ayesha_router as resistance_ayesha_router  # /api/ayesha/resistance/simulate
from .routers import nccn as nccn_router
from .routers import clinical_genomics as clinical_genomics_router
from .routers import llm as llm_router
from .routers import copilot as copilot_router  # NEW: CoPilot OCR & Analysis (Phase 7)
# from .routers import offtarget as offtarget_router  # TODO: Not created yet
from .routers import kg as kg_router
from .routers import hypothesis_validator as hypothesis_validator_router
from .routers import ayesha_twin_demo as ayesha_twin_demo_router
from .routers import ayesha as ayesha_router
from .routers import tumor as tumor_router  # NEW: Sporadic Cancer Strategy (Day 1)
from .routers import care as care_router  # NEW: Resistance Playbook (Section 17)
from .routers import mans_preparedness as mans_preparedness_router
from .routers import canine as canine_router  # NEW: Canine TCC VetOnco module (May 2026)
from .routers import ceacam5_demo as ceacam5_demo_router  # NEW: CEACAM5 Intelligence Demo — Brenus/STC-1010 (Jun 2026)
from .routers import onboarding as onboarding_router  # NEW: 3-persona onboarding (Clerk migration, Jul 2026)
from .routers import rag as rag_router  # NEW: Brenus RAG pipeline + WebSocket (Jul 2026)
try:
    from .routers import ayesha_trials as ayesha_trials_router  # NEW: Ayesha clinical trials (Jan 13, 2025)
except ImportError:
    ayesha_trials_router = None
    logger.warning("⚠️ ayesha_trials router not available - skipping")
try:
    from .routers import ayesha_therapy_fit as ayesha_therapy_fit_router  # NEW: Ayesha Therapy Fit analysis (Jan 25, 2026)
except ImportError:
    ayesha_therapy_fit_router = None
    logger.warning("⚠️ ayesha_therapy_fit router not available - skipping")
from .routers import sl_therapy_bridge as sl_therapy_bridge_router
try:
    from .routers import therapy_fit_router as spe_arsenal_router  # SPE Repurposing Arsenal (Mar 2026)
except ImportError:
    spe_arsenal_router = None
    logger.warning("⚠️ therapy_fit_router (SPE Arsenal) not available - skipping")
try:
    from .routers import ayesha_l1 as ayesha_l1_router  # NEW: Ayesha L1 simplified endpoint (Jan 27, 2026)
except ImportError:
    ayesha_l1_router = None
    logger.warning("⚠️ ayesha_l1 router not available - skipping")
from .routers import ayesha_orchestrator_v2 as ayesha_orchestrator_v2_router  # NEW: Complete care v2 orchestrator (Jan 13, 2025)
try:
    from .routers import ayesha_soc_spe as ayesha_soc_spe_router  # NEW: SOC L1 S/P/E analysis (Jan 26, 2025)
except ImportError:
    ayesha_soc_spe_router = None
    logger.warning("⚠️ ayesha_soc_spe router not available - skipping")
from .routers import complete_care_universal as complete_care_universal_router  # NEW: Universal complete care orchestrator (Jan 2025)
from .routers import biomarker_intelligence as biomarker_intelligence_router  # NEW: Universal biomarker intelligence (Jan 2025)
from .routers import dossiers as dossiers_router  # NEW: JR2 dossier generation pipeline (Jan 13, 2025)
from .routers import ayesha_dossiers as ayesha_dossiers_router  # NEW: Ayesha dossier browser API (Nov 17, 2025)
from .routers import dossiers_intelligence as dossiers_intelligence_router  # NEW: Universal dossier intelligence API (Nov 2025)
from .routers import agents as agents_router  # NEW: Zeta Agent system (Jan 13, 2025)
from .routers import sae as sae_router  # NEW: SAE (Sparse Autoencoder) feature extraction (Jan 14, 2025)
from .routers import expression as expression_router  # NEW: Expression ingest (RUO) (Dec 2025)
from .routers.immunotherapy_arbiter import (
    cart_router as immunotherapy_cart_router,
    immunotherapy_router as immunotherapy_arbiter_router,
)
from .routers import orchestrator as orchestrator_router  # NEW: MOAT Orchestration - State Management & Pipeline (Jan 2025)
# GPT router is optional; some deployments don't include it.
try:
    from .routers import gpt as gpt_router  # type: ignore
except Exception as _gpt_import_err:
    gpt_router = None  # type: ignore
    logger.warning(f"⚠️ GPT router unavailable - skipping: {_gpt_import_err}")

from .routers import research_intelligence as research_intelligence_router
from .routers import patient_kb as patient_kb_router  # NEW: Patient Knowledge Base Agent (Jan 2026)
from .routers import holistic_score as holistic_score_router  # NEW: Holistic Score Router (Jan 2026)

# Optional imports - these routers may not exist yet
try:
    from .routers import surrogate_validator as surrogate_validator_router
except ImportError:
    surrogate_validator_router = None
    logger.warning("⚠️ surrogate_validator router not available - skipping")

try:
    from .routers import vus as vus_router
except ImportError:
    vus_router = None
    logger.warning("⚠️ vus router not available - skipping")

try:
    from .routers import population as population_router
except ImportError:
    population_router = None
    logger.warning("⚠️ population router not available - skipping")

try:
    from .routers import doctor_portal as doctor_portal_router
except ImportError:
    doctor_portal_router = None
    logger.warning("⚠️ doctor_portal router not available - skipping")

try:
    from .routers.patient import emr_router
except ImportError:
    emr_router = None
    logger.warning("⚠️ emr_router (patient EMR) not available - skipping")
# Copilot orchestrator removed - RAG integration is via evidence.router (evidence/rag.py)

app = FastAPI(
    title="Oncology Backend API",
    description="Modular FastAPI backend for CRISPR-based precision oncology",
    version="2.0.0"
)

# CORS middleware — allow_origins from api/constants/cors.py (single source of truth).
# If allow_credentials=True, Starlette will NOT emit Access-Control-Allow-Origin: *.
# Do not switch this block to api.config.ALLOWED_ORIGINS only: env on Render has
# historically omitted production frontends → silent CORS failures.
_allowed_origins = list(CORS_ALLOW_ORIGINS)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)


@app.get("/ping")
async def ping():
    """Instant health check — Railway healthcheck path."""
    return {"ok": True}


@app.get("/debug/cors")
async def debug_cors():
    """Effective Starlette CORS allow_origins (literal list; not env-driven)."""
    return {"allowed_origins": list(CORS_ALLOW_ORIGINS)}


# Timing middleware — emits X-Run-Id and X-Process-Time-Ms on every response (A-Z Guide §N)
from .middleware.timing import TimingMiddleware
app.add_middleware(TimingMiddleware)

# Security headers middleware
from .middleware.security_headers import SecurityHeadersMiddleware
app.add_middleware(SecurityHeadersMiddleware)

# HIPAA/PII detection middleware (only when HIPAA_MODE=true)
HIPAA_MODE = os.getenv("HIPAA_MODE", "false").lower() == "true"
if HIPAA_MODE:
    from .middleware.hipaa_pii import HIPAAPIIMiddleware
    app.add_middleware(HIPAAPIIMiddleware)
    logger.info("✅ HIPAA/PII protection middleware enabled")

# Include routers
app.include_router(health.router)
app.include_router(myeloma.router)
app.include_router(evo.router)
app.include_router(evidence.router)
app.include_router(personalized_outreach.router)
app.include_router(efficacy.router)
app.include_router(guidance_router.router)
app.include_router(fusion_router.router)
app.include_router(sessions_router.router)
app.include_router(auth_router.router)  # NEW: Authentication endpoints
app.include_router(admin_router.router)  # NEW: Admin dashboard endpoints
# Toxicity hint (germline-aware caution)
# app.include_router(toxicity_router.router)  # Temporarily disabled - pre-existing issue
# Safety endpoints (toxicity risk + off-target preview) - P1 LIVE
app.include_router(safety_router.router)
# Metastasis cascade risk assessment (8-step cascade v1.0.1)
app.include_router(metastasis_router.router)
# Metastasis interception (weapon design)
app.include_router(metastasis_interception_router.router)
# Knowledge Base router
app.include_router(kb_router)
# Patient-Trial 8D + SL cross-reference matcher
app.include_router(trials_match_patient_router.router)

# Conditionally include new routers based on API flags
_api_flags = get_api_flags()
if _api_flags.get("insights"):
    app.include_router(insights_router.router)
if _api_flags.get("design"):
    app.include_router(design_router.router)
if _api_flags.get("command_center"):
    app.include_router(command_router.router)
app.include_router(datasets_router.router)
app.include_router(acmg_router.router)
app.include_router(pharmgkb_router.router)
app.include_router(pgx_health_router.router)
app.include_router(dosing_router.router)
app.include_router(supplements_router.router)  # NEW: Supplement recommendations based on drugs + treatment line (Jan 2026)
app.include_router(clinical_trials_router.router)
app.include_router(trials_router.router)  # NEW: /api/search-trials and /api/trials/refresh_status
app.include_router(trials_graph_router.router)  # NEW: /api/trials/search-optimized (hybrid graph search)
app.include_router(trials_agent_router.router)  # NEW: /api/trials/agent/search (autonomous agent)
app.include_router(advanced_trial_queries_router.router)  # NEW: /api/trials/advanced-query (complex multi-criteria queries)
app.include_router(trials_simulator_router.router)  # NEW: /api/trials/simulator
app.include_router(resistance_router.router)
app.include_router(resistance_predict_router.router)  # NEW: /api/resistance/predict (disease-agnostic)
app.include_router(s3_resistance_ruo_router.router)  # /v1/resistance/predict — native S3 internal RUO
app.include_router(resistance_metadata_router.router)  # Sprint 3: /api/resistance/metadata (static Kill Chain constants)
app.include_router(resistance_ayesha_router)  # /api/ayesha/resistance/simulate — Evo2+Gates wired
app.include_router(nccn_router.router)
app.include_router(clinical_genomics_router.router)
app.include_router(llm_router.router)  # LLM endpoints for AI explanations
app.include_router(copilot_router.router)  # NEW: CoPilot Analysis Endpoints
# app.include_router(offtarget_router.router)  # TODO: Not created yet
app.include_router(kg_router.router)
app.include_router(hypothesis_validator_router.router)
app.include_router(ayesha_twin_demo_router.router)
app.include_router(ayesha_router.router)
app.include_router(tumor_router.router)  # NEW: Sporadic Cancer Strategy (Day 1-7)
app.include_router(canine_router.router)  # NEW: Canine TCC — VetOnco SaaS (May 2026)
app.include_router(care_router.router)  # NEW: Resistance Playbook (Section 17)
app.include_router(mans_preparedness_router.router)
app.include_router(ceacam5_demo_router.router)  # NEW: CEACAM5 Intelligence Demo — Brenus/STC-1010 (Jun 2026)
app.include_router(onboarding_router.router)  # NEW: Onboarding for patient/hospital/pharma (Jul 2026)
app.include_router(rag_router.router)  # NEW: Brenus RAG endpoints (Jul 2026)
app.include_router(rag_router.ws_router)  # NEW: Brenus RAG WebSocket (Jul 2026)
if ayesha_trials_router and hasattr(ayesha_trials_router, 'router'):
    app.include_router(ayesha_trials_router.router)  # NEW: Ayesha clinical trials - FOR AYESHA'S LIFE (Jan 13, 2025)
if ayesha_therapy_fit_router and hasattr(ayesha_therapy_fit_router, 'router'):
    app.include_router(ayesha_therapy_fit_router.router)
    if hasattr(ayesha_therapy_fit_router, 'v1_therapy_fit_router'):
        app.include_router(ayesha_therapy_fit_router.v1_therapy_fit_router)  # NEW: Ayesha Therapy Fit - Drug recommendations & completeness (Jan 25, 2026)
app.include_router(sl_therapy_bridge_router.router)
if spe_arsenal_router and hasattr(spe_arsenal_router, 'router'):
    app.include_router(spe_arsenal_router.router)  # SPE Repurposing Arsenal - Mars verdicts & PK gating (Mar 2026)
if ayesha_l1_router and hasattr(ayesha_l1_router, 'router'):
    app.include_router(ayesha_l1_router.router)  # NEW: Ayesha L1 simplified - Validated S/P/E scores (Jan 27, 2026)
app.include_router(patient_router.router)  # NEW: Patient session & context management - FOR AYESHA (Jan 13, 2025)
if emr_router is not None:
    app.include_router(emr_router)  # EMR roster: /api/patients (tumor board, regimen hazard)
if population_router is not None:
    app.include_router(population_router.router)  # Population triage_list for doctor dashboard
if doctor_portal_router is not None:
    app.include_router(doctor_portal_router.router)  # Phase-2 case-resolution bridge
app.include_router(doctor_router.router)  # NEW: Doctor/Oncologist profile management (Jan 2025)
app.include_router(dsr_router.router)  # NEW: Data Subject Requests (GDPR compliance) (Jan 2025)
app.include_router(ayesha_orchestrator_v2_router.router)  # NEW: Complete care v2 orchestrator - UNIFIED FOR CO-PILOT (Jan 13, 2025)
from .routers import workflow_router
app.include_router(workflow_router.router) # NEW: Kanban Workflow Store (Jan 31, 2026)
if ayesha_soc_spe_router and hasattr(ayesha_soc_spe_router, 'router'):
    app.include_router(ayesha_soc_spe_router.router)  # NEW: SOC L1 S/P/E analysis - Show treatment benefits (Jan 26, 2025)
app.include_router(complete_care_universal_router.router)  # NEW: Universal complete care orchestrator - ANY PATIENT (Jan 2025)
app.include_router(biomarker_intelligence_router.router)  # NEW: Universal biomarker intelligence - ANY BIOMARKER (Jan 2025)
app.include_router(ayesha_dossiers_router.router)  # NEW: Ayesha dossier browser API - DISPLAY ALL 60 TRIALS (Nov 17, 2025)
app.include_router(dossiers_intelligence_router.router)  # NEW: Universal dossier intelligence API - ANY PATIENT (Nov 2025)
app.include_router(dossiers_router.router)  # NEW: JR2 dossier generation pipeline (Jan 13, 2025)
app.include_router(agents_router.router)  # NEW: Zeta Agent system - AUTONOMOUS INTELLIGENCE (Jan 13, 2025)
app.include_router(sae_router.router)  # NEW: SAE (Sparse Autoencoder) for mechanistic interpretability - PHASE 1 (Jan 14, 2025)
app.include_router(expression_router.router)  # NEW: Expression ingest endpoints (RUO) (Dec 2025)
app.include_router(immunotherapy_arbiter_router)  # CAR-T/ICI contract v3 compartment scoring (RUO)
app.include_router(immunotherapy_cart_router)
app.include_router(orchestrator_router.router)  # NEW: MOAT Orchestration - State Management & Pipeline Coordination (Jan 2025)
if gpt_router is not None:
    app.include_router(gpt_router.router)  # optional
app.include_router(research_intelligence_router.router)
app.include_router(patient_kb_router.router)  # NEW: Patient Knowledge Base Agent - Autonomous KB building (Jan 2026)
app.include_router(holistic_score_router.router)  # NEW: Holistic Score Router - Unified Patient-Trial-Dose Feasibility Score (Jan 2026)
if surrogate_validator_router is not None:
    app.include_router(surrogate_validator_router.router)  # NEW: Surrogate Validation Platform  # NEW: Research Intelligence - Full LLM-based research framework (Jan 2025)
if vus_router is not None:
    app.include_router(vus_router.router)  # NEW: VUS (Variant of Uncertain Significance) identification and resolution (Jan 2025)
# Co-Pilot conversational endpoint is via evidence.router → evidence/rag.py → /api/evidence/rag-query

@app.on_event("startup")
async def _on_startup():
    """Initialize background services (calibration preload, refresh, agent scheduler)."""
    try:
        from .startup import startup_tasks
        await startup_tasks()
    except Exception:
        # Do not block app startup on background init failures
        pass

    # Validate Ayesha Therapy Fit demo scenarios (cheap; no orchestrator calls)
    try:
        if ayesha_therapy_fit_router is not None:
            from .routers.ayesha_therapy_fit import validate_demo_scenarios
            # Strict in development by default, overridable via ENVIRONMENT
            report = validate_demo_scenarios()
            logger.info(
                f"✅ Ayesha therapy-fit demo scenarios validated: "
                f"L2 ok={len(report.get('l2', {}).get('ok', []))}, "
                f"L3 ok={len(report.get('l3', {}).get('ok', []))}"
            )
    except Exception as e:
        # Log but do not block startup — Railway has no ENVIRONMENT set so defaults
        # to strict/dev mode; a validation failure must not prevent the app from serving.
        logger.warning(f"⚠️ Ayesha therapy-fit scenario validation failed (non-blocking): {e}")
    
    # Start agent scheduler
    try:
        from .services.agent_scheduler import get_scheduler
        scheduler = get_scheduler()
        await scheduler.start()
        logger.info("✅ Agent scheduler started")
    except Exception as e:
        logger.warning(f"⚠️ Agent scheduler failed to start: {e}")
        # Do not block app startup

    # ─── Cache Pre-Warm (background, non-blocking) ────────────────────────────
    # Seeds the SQLite cache.db 5s after startup so the first user request is
    # instant instead of waiting 60-90s for the orchestrator to run cold.
    # Ayesha's canonical 8D mechanism vector — activates live ranking in both prewarms
    # Prevents "offline ranking fallback" from being seeded into cache.db on startup.
    _AYESHA_SAE_VECTOR = {
        "ddr": 0.88, "mapk": 0.12, "pi3k": 0.15, "vegf": 0.10,
        "her2": 0.05, "io": 0.30, "efflux": 0.05, "rss": 0.00,
    }

    async def _prewarm_cache():
        await asyncio.sleep(5)  # Let uvicorn finish starting up
        try:
            logger.info("🔥 Pre-warming complete_care_v2 cache (stage IVB, with mechanism vector)...")
            from .services.ayesha_care_plan.schemas import CompleteCareV2Request
            from .services.ayesha_care_plan.orchestrator import get_ayesha_care_plan_orchestrator
            from .services.persistent_cache import persistent_cache
            req = CompleteCareV2Request(
                stage="IVB",
                scenario_key="control",
                max_trials=5,
            )
            cache_key = f"care_plan_{hash(str(req.dict()))}"
            # Always flush stale entries (offline-ranked) before seeding fresh ones
            try:
                persistent_cache.delete(cache_key)
            except Exception:
                pass
            orchestrator = get_ayesha_care_plan_orchestrator()
            result = await orchestrator.get_complete_care_plan(req)
            persistent_cache.set(cache_key, result.dict(), ttl_seconds=900)
            logger.info("✅ Cache pre-warm complete — stage IVB/mechanism-vector seeded in cache.db")
        except Exception as e:
            logger.warning(f"⚠️ Cache pre-warm failed (non-critical): {e}")

    def _startup_prewarm_disabled() -> bool:
        flag = os.getenv("DISABLE_STARTUP_PREWARM", "").strip().lower()
        return flag in ("1", "true", "yes", "on")

    if not _startup_prewarm_disabled():
        asyncio.create_task(_prewarm_cache())
    else:
        logger.info("Startup cache pre-warm disabled (DISABLE_STARTUP_PREWARM)")

    async def _prewarm_trials_cache():
        await asyncio.sleep(10)  # After complete_care_v2 pre-warm (5s)
        try:
            logger.info("🔥 Pre-warming trials/search cache (stage IVB, NY, with mechanism vector)...")
            from .routers.ayesha_trials.routes import search_ayesha_trials
            from .routers.ayesha_trials.schemas import AyeshaTrialSearchRequest
            req = AyeshaTrialSearchRequest(
                stage="IVB",
                germline_status="positive",
                location_state="NY",
                treatment_line="either",
                max_results=20,
                sae_mechanism_vector=_AYESHA_SAE_VECTOR,
            )
            await search_ayesha_trials(req)
            logger.info("✅ Trials cache pre-warm complete — IVB/NY/mechanism-vector seeded in cache.db")
        except Exception as e:
            logger.warning(f"⚠️ Trials cache pre-warm failed (non-critical): {e}")

    if not _startup_prewarm_disabled():
        asyncio.create_task(_prewarm_trials_cache())

@app.on_event("shutdown")
async def _on_shutdown():
    """Gracefully stop background services."""
    try:
        from .startup import shutdown_tasks
        await shutdown_tasks()
    except Exception:
        pass
    
    # Stop agent scheduler
    try:
        from .services.agent_scheduler import get_scheduler
        scheduler = get_scheduler()
        await scheduler.stop()
        logger.info("🛑 Agent scheduler stopped")
    except Exception:
        pass

def _choose_base(model_id: str) -> str:
    """Choose the appropriate base URL for the model"""
    model_key = model_id.lower()
    url_func = MODEL_TO_BASE.get(model_key, MODEL_TO_BASE["evo2_7b"])
    if callable(url_func):
        return url_func()
    return url_func

# Additional endpoints that don't fit in specific routers yet

@app.post("/api/workflow/run_seed_soil_analysis")
async def run_seed_soil_analysis(request: Dict[str, Any]):
    """Seed & Soil — placeholder removed (was hardcoded). Use metastasis router for real assessment."""
    return {
        "analysis": "NOT_IMPLEMENTED",
        "metastatic_risk": None,
        "recommendations": [],
        "message": "Hardcoded seed/soil response removed. Use POST /api/metastasis/assess with a structured request.",
        "provenance": {"source": "stub_removed"},
        "request_echo": request or {},
    }

@app.post("/api/twin/run")
async def twin_run(request: Dict[str, Any]):
    """Orchestrator: warm model, run scoring (chunked inside predict), emit Supabase events, return full results."""
    if not isinstance(request, dict):
        raise HTTPException(status_code=400, detail="invalid payload")
    model_id = request.get("model_id", "evo2_7b")
    base_url = _choose_base(model_id)
    
    # Warm up the model first
    try:
        async with httpx.AsyncClient(timeout=EVO_TIMEOUT, follow_redirects=True) as client:
            warmup_payload = {"ref_sequence": "AAAAAA", "alt_sequence": "AAACAA", "model_id": model_id}
            r = await client.post(f"{base_url}/score_delta", json=warmup_payload)
            r.raise_for_status()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Model warmup failed: {e}")
    
    # Route to myeloma prediction
    from .routers.myeloma import predict_myeloma_response
    result = await predict_myeloma_response(request)
    
    # Emit completion event
    try:
        if SUPABASE_URL and SUPABASE_KEY:
            await _supabase_event("twin_run_complete", {
                "model_id": model_id,
                "num_variants": len(result.get("detailed_analysis", [])),
                "prediction": result.get("prediction")
            })
    except Exception:
        pass
    
    return result

@app.post("/api/twin/submit")
async def twin_submit(request: Dict[str, Any]):
    """Submit a Digital Twin analysis job (async processing)"""
    if not isinstance(request, dict):
        raise HTTPException(status_code=400, detail="invalid payload")
    
    import uuid
    job_id = str(uuid.uuid4())

    # Frontend expects run_signature + state (async queue not deployed).
    return {
        "run_signature": job_id,
        "job_id": job_id,
        "status": "submitted",
        "state": "submitted",
        "estimated_completion": None,
        "message": "No background twin queue is deployed; use POST /api/twin/run for synchronous scoring.",
    }

@app.post("/api/twin/status")
async def twin_status(request: Dict[str, Any]):
    """Poll twin job — async backend not deployed; returns explicit error state (no fake completed)."""
    run_sig = request.get("run_signature") or request.get("job_id")
    if not run_sig:
        raise HTTPException(status_code=400, detail="run_signature or job_id required")

    return {
        "run_signature": run_sig,
        "job_id": run_sig,
        "state": "error",
        "status": "error",
        "progress": 0,
        "result_available": False,
        "events": [],
        "summary": {
            "error": (
                "Async digital twin jobs are not available on this deployment. "
                "Use POST /api/twin/run for synchronous myeloma twin scoring."
            ),
            "hint_endpoint": "/api/twin/run",
        },
    }

@app.get("/api/analytics/dashboard")
async def analytics_dashboard():
    """Analytics dashboard data aggregation"""
    try:
        data = {"summary": {"total_runs": 0, "total_variants": 0, "avg_confidence": 0.0}}
        
        if SUPABASE_URL and SUPABASE_KEY:
            try:
                # Get basic run statistics
                runs_data = await _supabase_select("mdt_runs", ["count(*) as total"])
                if runs_data and len(runs_data) > 0:
                    data["summary"]["total_runs"] = runs_data[0].get("total", 0)
                
                # Get variant statistics  
                variants_data = await _supabase_select("mdt_run_variants", ["count(*) as total", "avg(confidence) as avg_conf"])
                if variants_data and len(variants_data) > 0:
                    data["summary"]["total_variants"] = variants_data[0].get("total", 0)
                    data["summary"]["avg_confidence"] = round(float(variants_data[0].get("avg_conf", 0.0)), 3)
            except Exception:
                pass
        
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"analytics failed: {e}")

@app.post("/api/safety/ensembl_context")
async def ensembl_context(request: Dict[str, Any]):
    """Return Ensembl context for a locus: refcheck, exon overlap, VEP consequence, transcript hints.
    Input: { assembly:"GRCh38|GRCh37", chrom:"7", pos:140753336, ref:"A", alt?:"T" }
    """
    try:
        asm_in = (request or {}).get("assembly", "GRCh38")
        chrom = str((request or {}).get("chrom"))
        pos = int((request or {}).get("pos"))
        ref = str((request or {}).get("ref", "")).upper()
        alt = str((request or {}).get("alt", "")).upper()
        asm = "GRCh38" if str(asm_in).lower() in ("grch38","hg38") else "GRCh37"
        region = f"{chrom}:{pos}-{pos}:1"
        urls = {
            "sequence": f"https://rest.ensembl.org/sequence/region/human/{region}?content-type=text/plain;coord_system_version={asm}",
            "overlap": f"https://rest.ensembl.org/overlap/region/human/{chrom}:{pos}-{pos}?content-type=application/json;feature=exon",
        }
        fetched_base = None
        exon_overlap = False
        transcripts = []
        with httpx.Client(timeout=20) as client:
            # sequence
            try:
                r = client.get(urls["sequence"]) ; r.raise_for_status(); fetched_base = r.text.strip().upper()
            except Exception:
                fetched_base = None
            # overlap
            try:
                ro = client.get(urls["overlap"]) ; ro.raise_for_status(); data = ro.json()
                exon_overlap = bool(isinstance(data, list) and len(data) > 0)
                # pull transcript ids if available
                for it in (data or [])[:10]:
                    tid = it.get("Parent") or it.get("transcript_id") or it.get("id")
                    if tid: transcripts.append(tid)
            except Exception:
                exon_overlap = False
        # VEP consequence (best-effort)
        vep_url = None
        vep = None
        if ref and alt:
            vep_url = f"https://rest.ensembl.org/vep/human/region/{chrom}:{pos}{ref}/{alt}?content-type=application/json"
            try:
                with httpx.Client(timeout=20) as client:
                    rv = client.get(vep_url)
                    if rv.status_code == 200:
                        v = rv.json()
                        if isinstance(v, list) and v:
                            vep = v[0]
            except Exception:
                vep = None
        ok = bool(fetched_base) and (fetched_base == ref or fetched_base == "N" or not ref)
        return {
            "refcheck": {"ok": ok, "fetched": fetched_base, "expected": ref, "assembly": asm, "chrom": chrom, "pos": pos},
            "exon_overlap": exon_overlap,
            "transcripts": transcripts,
            "vep": vep,
            "urls": {k: v for k, v in urls.items() if v} | ({"vep": vep_url} if vep_url else {}),
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"ensembl_context failed: {e}")

@app.post("/api/safety/clinvar_context")
async def clinvar_context(request: Dict[str, Any]):
    """Return ClinVar context for a variant via Variation ID or URL fallback."""
    try:
        # Import from evidence router
        from .routers.evidence import clinvar_context as _clinvar_context
        return await _clinvar_context(request)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"clinvar_context failed: {e}")

@app.get("/api/patients/{patient_id}")
async def get_patient(patient_id: str):
    """Mutation Explorer: mutations from in-memory patient profile (POST /api/patient/profile/{id}), not demo fixtures."""
    from .routers.patient import legacy_patient_mutations_payload

    data = legacy_patient_mutations_payload(patient_id)
    if data is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Patient ID {patient_id} not found. "
                "Create/update a profile via POST /api/patient/profile/{user_id}, "
                "or use Mutation Explorer patient AK / local profile."
            ),
        )
    return {"success": True, "data": data}


@app.post("/api/research/mutation-analysis")
async def mutation_analysis(request: Dict[str, Any]):
    """Legacy Mutation Explorer hook — demo VEP payload removed (RUO: use clinical_genomics / insights)."""
    patient_id = request.get("patient_id", "")
    prompt = request.get("prompt", "")
    return {
        "status": "not_implemented",
        "patient_id": patient_id,
        "query": prompt,
        "summary": (
            "Demo mutation-analysis payload was removed. "
            "Use POST /api/clinical_genomics/analyze_variant or POST /api/insights/predict_* "
            "with structured variants."
        ),
        "simulated_vep_details": [],
        "evidence": {},
        "provenance": {"mode": "removed_demo_mock", "hint": "/api/clinical_genomics/analyze_variant"},
    }
