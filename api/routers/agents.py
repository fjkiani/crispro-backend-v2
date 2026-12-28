"""
Agent Router - API endpoints for agent management and MOAT orchestration agents.

Provides:
1. Agent CRUD operations (create, list, update, delete, pause, resume)
2. Agent execution (run, list runs, list results)
3. Alert management
4. Direct access to MOAT orchestration agents (synthetic lethality, etc.)
"""

from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, List, Optional, Any
from dataclasses import asdict
from pydantic import BaseModel, Field
import logging
import asyncio
import os
from ..services.supabase_service import SupabaseService

logger = logging.getLogger(__name__)

from ..middleware.auth_middleware import get_optional_user

# Optional imports - services may not exist yet
try:
    from ..services.agent_manager import get_agent_manager
except ImportError:
    get_agent_manager = None
    logger.warning("⚠️ agent_manager service not available - agent management endpoints will return 501")

try:
    from ..services.agent_executor import get_agent_executor
except ImportError:
    get_agent_executor = None
    logger.warning("⚠️ agent_executor service not available - agent execution endpoints will return 501")

from ..orchestrator_runtime import get_self_service_api_base
from ..services.synthetic_lethality import (
    DepMapDataUnavailableError,
    SyntheticLethalityAgent,
    SyntheticLethalityRequest,
    MutationInput,
    SLOptions,
    collect_depmap_cache_status,
)
from ..services.synthetic_lethality.api_response import build_synthetic_lethality_api_dict

router = APIRouter(prefix="/api/agents", tags=["agents"])


# ============================================================================
# REQUEST/RESPONSE MODELS (Agent Management)
# ============================================================================

class CreateAgentRequest(BaseModel):
    agent_type: str = Field(..., description="Type of agent (pubmed_sentinel, trial_scout, etc.)")
    name: str = Field(..., description="User-friendly name")
    description: Optional[str] = Field(None, description="Optional description")
    config: Dict[str, Any] = Field(..., description="Agent-specific configuration")
    run_frequency: str = Field("daily", description="How often to run (hourly, daily, weekly, monthly)")


class UpdateAgentRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    config: Optional[Dict[str, Any]] = None
    run_frequency: Optional[str] = None


# ============================================================================
# AGENT CRUD OPERATIONS
# ============================================================================

@router.post("")
async def create_agent(
    request: CreateAgentRequest,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Create a new agent.
    
    Requires authentication.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        agent = await agent_manager.create_agent(
            user_id=user_id,
            agent_type=request.agent_type,
            name=request.name,
            config=request.config,
            description=request.description,
            run_frequency=request.run_frequency
        )
        return agent
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create agent: {e}")


@router.get("")
async def list_agents(
    status: Optional[str] = None,
    agent_type: Optional[str] = None,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    List all agents for the current user.
    
    Optional filters: status, agent_type
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    if get_agent_manager is None:
        raise HTTPException(status_code=501, detail="Agent management service not available")
    
    try:
        agent_manager = get_agent_manager()
        agents = await agent_manager.get_user_agents(
            user_id=user_id,
            status=status,
            agent_type=agent_type
        )
        return {"agents": agents, "count": len(agents)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list agents: {e}")


@router.get("/{agent_id}")
async def get_agent(
    agent_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Get a single agent by ID.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        agent = await agent_manager.get_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get agent: {e}")


@router.put("/{agent_id}")
async def update_agent(
    agent_id: str,
    request: UpdateAgentRequest,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Update an agent configuration.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        updates = request.dict(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail="No updates provided")
        
        agent = await agent_manager.update_agent(agent_id, user_id, updates)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update agent: {e}")


@router.delete("/{agent_id}")
async def delete_agent(
    agent_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Delete an agent.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        success = await agent_manager.delete_agent(agent_id, user_id)
        if not success:
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"success": True, "message": "Agent deleted"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete agent: {e}")


@router.post("/{agent_id}/pause")
async def pause_agent(
    agent_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Pause an agent (stops scheduled runs).
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        agent = await agent_manager.pause_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to pause agent: {e}")


@router.post("/{agent_id}/resume")
async def resume_agent(
    agent_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Resume a paused agent (resumes scheduled runs).
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        agent_manager = get_agent_manager()
        agent = await agent_manager.activate_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to resume agent: {e}")


# ============================================================================
# AGENT EXECUTION
# ============================================================================

@router.post("/{agent_id}/run")
async def trigger_agent_run(
    agent_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Trigger an immediate agent run (manual execution).
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        # Verify ownership
        agent_manager = get_agent_manager()
        agent = await agent_manager.get_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Execute agent
        agent_executor = get_agent_executor()
        result = await agent_executor.execute_agent(agent_id)
        
        return {
            "success": True,
            "run_id": result.get('run_id'),
            "results_count": result.get('results_count', 0),
            "new_results_count": result.get('new_results_count', 0),
            "alerts_count": result.get('alerts_count', 0)
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to run agent: {e}")


@router.get("/{agent_id}/runs")
async def list_agent_runs(
    agent_id: str,
    limit: int = 20,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    List execution history for an agent.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        # Verify ownership
        agent_manager = get_agent_manager()
        agent = await agent_manager.get_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Get runs
        from ..services.agent_manager import get_supabase_client
        client = get_supabase_client()
        if not client:
            raise HTTPException(status_code=503, detail="Database not available")
        result = (
            client.table('agent_runs')
            .select('*')
            .eq('agent_id', agent_id)
            .order('started_at', desc=True)
            .limit(limit)
            .execute()
        )
        
        return {"runs": result.data or [], "count": len(result.data or [])}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list runs: {e}")


@router.get("/{agent_id}/results")
async def list_agent_results(
    agent_id: str,
    unread_only: bool = False,
    limit: int = 50,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    List results for an agent.
    
    Optional filters: unread_only
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        # Verify ownership
        agent_manager = get_agent_manager()
        agent = await agent_manager.get_agent(agent_id, user_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Get results
        from ..services.agent_manager import get_supabase_client
        client = get_supabase_client()
        if not client:
            raise HTTPException(status_code=503, detail="Database not available")
        query = (
            client.table('agent_results')
            .select('*')
            .eq('agent_id', agent_id)
            .eq('user_id', user_id)
        )
        
        if unread_only:
            query = query.eq('is_read', False)
        
        result = (
            query
            .order('created_at', desc=True)
            .limit(limit)
            .execute()
        )
        
        return {"results": result.data or [], "count": len(result.data or [])}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list results: {e}")


# ============================================================================
# ALERT MANAGEMENT
# ============================================================================

@router.get("/alerts")
async def list_alerts(
    unread_only: bool = True,
    limit: int = 50,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    List all alerts for the current user.
    
    Optional filters: unread_only
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        # Try to import supabase client - if not available, return empty list
        try:
            from ..services.agent_manager import get_supabase_client
            client = get_supabase_client()
            if not client:
                # Return empty list if database not available
                return {"alerts": [], "count": 0}
            query = (
                client.table('agent_alerts')
                .select('*')
                .eq('user_id', user_id)
            )
            
            if unread_only:
                query = query.eq('is_read', False)
            
            result = (
                query
                .order('priority', desc=True)
                .order('created_at', desc=True)
                .limit(limit)
                .execute()
            )
            
            return {"alerts": result.data or [], "count": len(result.data or [])}
        except ImportError:
            # Agent manager not available - return empty list
            return {"alerts": [], "count": 0}
    except Exception as e:
        logger.error(f"Failed to list alerts: {e}", exc_info=True)
        # Return empty list on error instead of crashing
        return {"alerts": [], "count": 0}


@router.post("/results/{result_id}/read")
async def mark_result_read(
    result_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Mark an agent result as read.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        from ..services.agent_manager import get_supabase_client
        from datetime import datetime
        client = get_supabase_client()
        if not client:
            raise HTTPException(status_code=503, detail="Database not available")
        
        result = (
            client.table('agent_results')
            .update({'is_read': True})
            .eq('id', result_id)
            .eq('user_id', user_id)
            .execute()
        )
        
        if not result.data:
            raise HTTPException(status_code=404, detail="Result not found")
        
        return {"success": True, "message": "Result marked as read"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to mark result as read: {e}")


@router.post("/alerts/{alert_id}/read")
async def mark_alert_read(
    alert_id: str,
    user: Optional[Dict] = Depends(get_optional_user)
):
    """
    Mark an alert as read.
    """
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_id = user.get('id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid user")
    
    try:
        from ..services.agent_manager import get_supabase_client
        from datetime import datetime
        client = get_supabase_client()
        if not client:
            raise HTTPException(status_code=503, detail="Database not available")
        
        result = (
            client.table('agent_alerts')
            .update({
                'is_read': True,
                'read_at': datetime.utcnow().isoformat()
            })
            .eq('id', alert_id)
            .eq('user_id', user_id)
            .execute()
        )
        
        if not result.data:
            raise HTTPException(status_code=404, detail="Alert not found")
        
        return {"success": True, "message": "Alert marked as read"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to mark alert as read: {e}")


# ============================================================================
# MOAT ORCHESTRATION AGENTS (Direct Access)
# ============================================================================

@router.post("/synthetic_lethality")
async def synthetic_lethality_agent(
    request: Dict[str, Any],
    user=Depends(get_optional_user)
):
    """
    Synthetic Lethality & Essentiality Agent (v3 bridge → v2-shaped JSON).

    Coherence rules: `patient_id` / `disease` are filled from request or derived from
    matrix `cancer_type`; `recommended_drugs` and `suggested_therapy` are gated by
    the evidence matrix (negative axes never surface as positive drugs unless
    `override_reason` is set); `synthetic_lethality_detected` matches whether any
    gated drug remains. On the v3 path, `evo2_used` reflects successful patient-variant
    Evo proxy scoring when allele-complete; `provenance.evo2` always carries
    `patient_variant_scoring_attempts` when `mutations[]` is non-empty; root
    `evidence_matrix` mirrors `provenance.evidence_matrix`.

    Input (mutations required; disease optional if matrix supplies cancer context):
    {
        "patient_id": "PT-001",
        "disease": "ovarian_cancer",
        "mutations": [{"gene": "TP53", "hgvs_p": "p.R273H", ...}],
        "options": {"primary_sl_gene": "TP53", "include_explanations": true, ...}
    }
    """
    try:
        # Extract request data
        disease = (request.get("disease") or "").strip()
        mutations_raw = request.get("mutations", [])
        options_raw = request.get("options", {})
        patient_id = request.get("patient_id")

        if not isinstance(mutations_raw, list) or not mutations_raw:
            raise HTTPException(status_code=400, detail="mutations[] required (non-empty)")
        
        # Build mutation inputs
        mutations = [
            MutationInput(
                gene=m.get("gene", ""),
                hgvs_p=m.get("hgvs_p"),
                hgvs_c=m.get("hgvs_c"),
                consequence=m.get("consequence"),
                chrom=m.get("chrom"),
                pos=m.get("pos"),
                ref=m.get("ref"),
                alt=m.get("alt"),
                gnomad_af=m.get("gnomad_af"),
                clinvar_significance=m.get("clinvar_significance"),
                clinvar_review_stars=m.get("clinvar_review_stars"),
            )
            for m in mutations_raw
        ]
        
        # Build options — pass through all fields the frontend sends
        primary_sl = options_raw.get("primary_sl_gene")
        if primary_sl and isinstance(primary_sl, str):
            primary_sl = primary_sl.strip() or None
        else:
            primary_sl = None

        options = SLOptions(
            model_id=options_raw.get("model_id", "evo2_7b"),
            include_explanations=options_raw.get("include_explanations", True),
            explanation_audience=options_raw.get("explanation_audience", "clinician"),
            explanation_provider=str(options_raw.get("explanation_provider", "gemini") or "gemini"),
            resolve_hgvs_to_grch38=options_raw.get("resolve_hgvs_to_grch38", True),
            true_scoring_required=options_raw.get("true_scoring_required", False),
            primary_sl_gene=primary_sl,
        )

        sl_request = SyntheticLethalityRequest(
            mutations=mutations,
            disease=disease,
            patient_id=patient_id if isinstance(patient_id, str) else None,
            options=options,
            rs_features=options_raw.get("rs_features") or None,
        )
        
        # Loopback must use Render PORT / RENDER_EXTERNAL_URL when API_BASE_URL unset.
        _sl_api_base = get_self_service_api_base()
        agent = SyntheticLethalityAgent(api_base=_sl_api_base)
        try:
            bundle_sl_timeout = float(os.getenv("AYESHA_BUNDLE_SL_TIMEOUT_SECONDS", "120"))
        except Exception:
            bundle_sl_timeout = 120.0
        try:
            result = await asyncio.wait_for(
                agent.analyze(sl_request),
                timeout=bundle_sl_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "Synthetic lethality agent timeout after %.1fs (AYESHA_BUNDLE_SL_TIMEOUT_SECONDS)",
                bundle_sl_timeout,
            )
            raise HTTPException(
                status_code=504,
                detail={
                    "error": f"synthetic_lethality_timeout_after_{int(bundle_sl_timeout)}s",
                    "provenance": {"status": "timeout"},
                },
            )
        
        if user:
            asyncio.create_task(_write_sl_audit(user, request, result))

        return build_synthetic_lethality_api_dict(result)

    except DepMapDataUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail={
                "code": getattr(e, "code", "data_not_hydrated"),
                "message": str(e),
                "hint": "Set SL_DEPMAP_FORCE_REFRESH=1 and restart, or run scripts/hydrate_depmap_cache.py on the host.",
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Synthetic lethality agent failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Synthetic lethality agent failed: {str(e)}")


@router.get("/synthetic_lethality/health")
async def synthetic_lethality_health():
    """Health check for synthetic lethality agent."""
    import inspect

    from ..services.synthetic_lethality import SyntheticLethalityAgent as _SLAgentPackage
    from ..services.synthetic_lethality.v3_contract.agent import SyntheticLethalityAgent as _SLAgent
    from ..services.synthetic_lethality.v3_contract.constants import BRIDGE_ENGINE_ID
    from ..services.synthetic_lethality.v3_contract.merge import merge_patient_variant_essentiality
    from ..services.synthetic_lethality.v3_contract.translate import translate_to_v2_single
    from ..services.synthetic_lethality.v3_contract.wire_finalize import finalize_synthetic_lethality_wire

    return {
        "status": "healthy",
        "agent": "SyntheticLethalityAgent",
        "version": "4.3.1_sprint4s",
        "bridge_engine": BRIDGE_ENGINE_ID,
        "implementation": {
            "agent_class_file": inspect.getfile(_SLAgent),
            "agent_same_as_package_export": _SLAgent is _SLAgentPackage,
            "package_agent_file": inspect.getfile(_SLAgentPackage),
            "translate_file": inspect.getfile(translate_to_v2_single),
            "merge_file": inspect.getfile(merge_patient_variant_essentiality),
            "wire_finalize_file": inspect.getfile(finalize_synthetic_lethality_wire),
        },
    }


@router.get("/synthetic_lethality/depmap-status")
async def synthetic_lethality_depmap_status():
    """
    DepMap parquet cache inspection (Render / ops).

    Returns per-file size, row/col counts from Parquet metadata, minimum shape checks,
    last hydration record from hydrate script, and overall VALID when the SL core
    trio (crispr_gene_effect, mutations, sample_info) passes.
    """
    return collect_depmap_cache_status()

async def _write_sl_audit(user: dict, request: dict, result) -> None:
    """Fire-and-forget audit write to Supabase sl_audit_queue."""
    try:
        svc = SupabaseService()
        await svc.insert("sl_audit_queue", {
            "user_id": user.get("sub") or user.get("id"),
            "session_id": request.get("session_id"),
            "disease": request.get("disease", "unknown"),
            "mutations": request.get("mutations", []),
            "options": request.get("options"),
            "synthetic_lethality_detected": result.synthetic_lethality_detected,
            "essentiality_scores": [asdict(e) for e in result.essentiality_scores],
            "recommended_drugs": [asdict(d) for d in result.recommended_drugs],
            "suggested_therapy": result.suggested_therapy,
            "evo2_used": result.evo2_used,
            "provenance": result.provenance,
            "engine_version": "sl_v3_five_layer_matrix_bridge:v4.3.1",
            "calculation_time_ms": result.calculation_time_ms,
        })
    except Exception as e:
        logger.warning(f"SL audit write failed (non-fatal): {e}")
