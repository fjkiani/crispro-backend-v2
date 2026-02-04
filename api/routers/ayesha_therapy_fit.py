"""
Ayesha Therapy Fit Router - Multi-Level Analysis
Modularized Jan 2026.
"""
from fastapi import APIRouter, HTTPException, Query
from typing import Dict, List, Any, Optional
from datetime import datetime
import logging
import time

from api.services.ayesha_fit.builder import build_profile_for_level, determine_required_tests
from api.services.ayesha_fit.service import run_therapy_fit_analysis, _run_sl_bundle
from api.services.ayesha_fit.scenarios import L2_SCENARIOS, L3_SCENARIOS, BASELINE_EXPR
from api.services.ayesha_fit.validation import validate_demo_scenarios, validate_scenario
from api.services.ayesha_fit.utils import _infer_effective_assembly
from api.services.ayesha_fit.precompute import compute_all_previews_async
from api.services.therapy_fit.service import TargetedTherapyService
from api.schemas.ayesha_target import TargetedBriefV1, CandidateQuery

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha/therapy-fit", tags=["ayesha"])

@router.post("/targeted-brief", response_model=TargetedBriefV1)
async def generate_targeted_brief(query: CandidateQuery):
    """
    Generate a hardened V1 Targeted Therapy Brief.
    Uses: WIWFM (Impact), SafetyService (Tox), MoA Trials (Access), ResearchIntel (Evidence).
    Strict Doctrine Compliance.
    """
    service = TargetedTherapyService()
    brief = await service.generate_brief(query)
    return brief

@router.post("/bundle")
async def ayesha_analysis_bundle(
    level: Optional[str] = Query("all", description="Level to analyze: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    include_synthetic_lethality: bool = Query(True, description="Include SL panel"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
):
    """Canonical end-to-end bundle for Ayesha Therapy Fit."""
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")

    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]
    out = {}

    for lk in levels:
        try:
            profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
            
            # Validation Hook: Override ctDNA status if requested
            if ctdna_status_override and profile.get("tumor_context"):
                profile["tumor_context"]["ctdna_status"] = ctdna_status_override
                
            efficacy = await run_therapy_fit_analysis(profile, lk.upper(), is_preview=(lk != "l1"))
            
            sl_payload = None
            if include_synthetic_lethality:
                try:
                    sl_payload = await _run_sl_bundle(profile, include_explanations=False)
                except Exception as e:
                    sl_payload = {"error": str(e), "provenance": {"status": "failed"}}

            mutations_used = efficacy.get("mutations_used") or []
            tumor_context_used = efficacy.get("tumor_context_used") or {}
            
            out[lk.upper()] = {
                "is_preview": bool(lk != "l1"),
                "effective_assembly": _infer_effective_assembly(profile, mutations_used, tumor_context_used),
                "inputs_used": {"mutations": mutations_used, "tumor_context": tumor_context_used},
                "efficacy": {
                    "drugs": efficacy.get("drugs", []),
                    "pathway_scores": efficacy.get("pathway_scores", {}),
                    "provenance": efficacy.get("provenance", {}),
                },
                "synthetic_lethality": sl_payload,
                "completeness": efficacy.get("completeness"),
            }
        except Exception as e:
            logger.error(f"Bundle level {lk} failed: {e}")
            continue

    # Adapter: Expose L1 context at top level for legacy frontend compatibility
    l1_data = out.get("L1", {})
    patient_context = l1_data.get("inputs_used", {}).get("tumor_context", {})
    # Ensure completeness is in patient_context if missing (it should be there from builder)
    if "completeness_score" not in patient_context:
         comp_obj = l1_data.get("completeness")
         if comp_obj:
             patient_context["completeness_score"] = comp_obj.get("completeness_score")

    return {
        "contract_version": "v2.0",
        "patient_id": "AK",
        "requested_levels": [k.upper() for k in levels],
        "generated_at": datetime.now().isoformat(),
        "levels": out,
        "tests_needed": determine_required_tests(build_profile_for_level("l1")),
        # Legacy/Top-Level Fields
        "patient_context": patient_context,
        "synthetic_lethality": l1_data.get("synthetic_lethality")
    }


@router.post("/analyze")
async def ayesha_therapy_fit_analyze(
    level: Optional[str] = Query("all", description="Level to analyze: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
):
    """
    Ayesha MVP contract endpoint.

    Definition of Done contract:
    - POST /api/ayesha/therapy-fit/analyze?level=all returns L1/L2/L3
    - Each level has drugs length >= 3
    - Top-3 is deterministic ordering: first 3 in `drugs`
    """
    bundle = await ayesha_analysis_bundle(
        level=level,
        scenario_id=scenario_id,
        l3_scenario_id=l3_scenario_id,
        include_synthetic_lethality=False,
        ctdna_status_override=ctdna_status_override,
    )

    levels_obj = bundle.get("levels") or {}
    requested = bundle.get("requested_levels") or []
    out: Dict[str, Any] = {}

    for lk in requested:
        level_payload = levels_obj.get(lk) or {}
        efficacy = (level_payload.get("efficacy") or {}) if isinstance(level_payload, dict) else {}
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        # Acceptance criterion: drugs length >= 3 per returned level.
        if len(drugs) < 3:
            raise HTTPException(
                status_code=500,
                detail=f"Therapy-fit analyze contract violated for {lk}: expected >=3 drugs, got {len(drugs)}",
            )

        out[lk] = {
            "drugs": drugs,
            "pathway_scores": efficacy.get("pathway_scores", {}),
            "provenance": efficacy.get("provenance", {}),
        }

    # Return top-level L1/L2/L3 keys (no indirection), per acceptance wording.
    return out


def _norm_drug_name(name: str) -> str:
    return "".join(ch.lower() for ch in (name or "").strip() if ch.isalnum())


@router.get("/drug/{drugname}")
async def ayesha_therapy_fit_drug_query(
    drugname: str,
    level: Optional[str] = Query("all", description="Level to evaluate against: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
):
    """
    Strict "is drug X a fit?" endpoint.

    Contract:
    - GET /api/ayesha/therapy-fit/drug/{drugname}?level=all returns per-level objects with `found` boolean
    - If found=false, UI must say: "not evaluated / not in panel" (and never speculate)
    """
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")

    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]
    query_norm = _norm_drug_name(drugname)
    out: Dict[str, Any] = {"drug_query": drugname}

    for lk in levels:
        profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
        if ctdna_status_override and profile.get("tumor_context"):
            profile["tumor_context"]["ctdna_status"] = ctdna_status_override

        efficacy = await run_therapy_fit_analysis(profile, lk.upper(), is_preview=(lk != "l1"))
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        match = None
        for d in drugs:
            if not isinstance(d, dict):
                continue
            cand_name = d.get("name") or d.get("drug") or ""
            if _norm_drug_name(cand_name) == query_norm:
                match = d
                break

        if match is None:
            out[lk.upper()] = {
                "found": False,
                "message": "not evaluated / not in panel",
            }
        else:
            out[lk.upper()] = {
                "found": True,
                "drug": match,
            }

    return out


@router.get("/panel_catalog")
async def ayesha_therapy_fit_panel_catalog(
    level: Optional[str] = Query("all", description="Level to dump: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
):
    """
    Panel visibility endpoint.

    Dumps the current panel catalog from one canonical run per level, because the panel
    is whatever `response.drugs` returns.

    Output per level: unique drugs[].name + evidence_tier/badges/citations_count.
    """
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")
    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]

    out: Dict[str, Any] = {"generated_at": datetime.now().isoformat()}
    for lk in levels:
        profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
        efficacy = await run_therapy_fit_analysis(profile, lk.upper(), is_preview=(lk != "l1"))
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        seen = set()
        catalog: List[Dict[str, Any]] = []
        for d in drugs:
            if not isinstance(d, dict):
                continue
            name = d.get("name") or d.get("drug") or "unknown"
            key = _norm_drug_name(name)
            if key in seen:
                continue
            seen.add(key)
            catalog.append(
                {
                    "name": name,
                    "evidence_tier": d.get("evidence_tier", "unknown"),
                    "badges": d.get("badges", []),
                    "citations_count": d.get("citations_count", 0),
                    "label_status": d.get("label_status", "UNKNOWN"),
                }
            )

        out[lk.upper()] = {"drugs": catalog}

    return out

@router.get("/scenarios")
async def list_scenarios():
    """Catalog of L2/L3 scenarios for UI."""
    cache = await compute_all_previews_async(force=False)

    l2_cards = []
    for sid, scn in L2_SCENARIOS.items():
        preview_entry = (cache.get("l2") or {}).get(sid)
        l2_cards.append({
            "id": sid,
            "name": scn.get("description", sid),
            "locked": True,
            "requires": ["NGS somatic mutations", "HRD score", "TMB score"],
            "meta": scn,
            "preview": (preview_entry or {}).get("preview"),
            "mechanism_panel": (preview_entry or {}).get("mechanism_panel"),
            "preview_status": (preview_entry or {}).get("status", cache.get("status")),
        })
    
    l3_cards = []
    for sid, scn in L3_SCENARIOS.items():
        # For L3 cards, surface a matrix preview under each L2 (locked preview grid)
        matrix_by_l2 = {}
        l2xl3 = cache.get("l2xl3") or {}
        for l2_id in list(L2_SCENARIOS.keys()):
            matrix_by_l2[l2_id] = (l2xl3.get(l2_id) or {}).get(sid)
        l3_cards.append({
            "id": sid,
            "name": scn.get("description", sid),
            "locked": True,
            "requires": ["RNA expression data", "CA-125 lab values"],
            "meta": scn,
            "preview_matrix": {"by_l2": matrix_by_l2},
        })
        
    return {
        "l2_scenarios": l2_cards,
        "l3_scenarios": l3_cards,
        "preview_cache": {
            "status": cache.get("status"),
            "generated_at": cache.get("generated_at"),
            "ttl_seconds": cache.get("ttl_seconds"),
            "scenario_version_hash": cache.get("scenario_version_hash"),
            "pipeline_version_hash": cache.get("pipeline_version_hash"),
            "errors": cache.get("errors", []),
        },
    }

@router.get("/completeness")
async def get_completeness():
    """Mock completeness for Ayesha."""
    from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE
    from api.services.ayesha_fit.builder import calculate_completeness_level
    return calculate_completeness_level(AYESHA_BASE_PROFILE)
