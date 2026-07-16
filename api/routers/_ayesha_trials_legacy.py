"""
Ayesha Trials Router - Main Router

CLINICAL PURPOSE: Find the RIGHT trials for AK (Stage IVB ovarian cancer)
NOT a demo. Real clinical decision support.

This router provides:
1. Top 10 frontline trials (ranked with transparent reasoning)
2. SOC recommendation (NCCN-aligned carboplatin + paclitaxel + bevacizumab)
3. CA-125 monitoring plan (response forecast + resistance detection)
4. Eligibility checklists (hard/soft criteria with green/yellow/red flags)
5. Confidence gates (deterministic, not black-box)

Author: Zo
Date: January 13, 2025
For: AK
"""

from fastapi import APIRouter, HTTPException
from typing import Dict, List, Any
from datetime import datetime, timezone
import logging

from api.services.hybrid_trial_search import HybridTrialSearchService
from api.services.ca125_intelligence import get_ca125_service
from api.services.ngs_fast_track import get_ngs_fast_track_service
from api.services.mechanism_fit_ranker import rank_trials_by_mechanism
from api.routers.ayesha_trials.schemas import AyeshaTrialSearchRequest, AyeshaTrialSearchResponse
from api.routers.ayesha_trials.filters import apply_ayesha_hard_filters, apply_ayesha_soft_boosts
from api.routers.ayesha_trials.enrichment import (
    enrich_trial_with_moa,
    parse_interventions_for_drug_names,
    compute_holistic_scores_for_trials,
    get_trial_moa_vectors
)
from api.routers.ayesha_trials.reasoning import generate_eligibility_checklist, generate_trial_reasoning
from api.routers.ayesha_trials.recommendations import generate_soc_recommendation
from api.routers.ayesha_trials.refresh import compute_freshness_metadata, refresh_top_trials_bounded
from api.routers.ayesha_trials.candidate_discovery import discover_ayesha_candidates, enrich_sqlite_candidates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha/trials", tags=["ayesha"])

TRIAL_MOA_VECTORS = get_trial_moa_vectors()


# --- CACHING LAYER ---
from api.services.persistent_cache import persistent_cache
# (TrialCache class removed - now using global persistent_cache)

@router.post("/search", response_model=AyeshaTrialSearchResponse)
async def search_ayesha_trials(request: AyeshaTrialSearchRequest):
    """
    Search for clinical trials for AK (Stage IVB ovarian cancer).
    CACHED for performance (15m TTL).
    """
    # 0. Check Cache
    # Create deterministic cache key from request parameters
    cache_key = f"trial_search_{hash(str(request.dict()))}"
    
    cached_data = persistent_cache.get(cache_key)
    if cached_data:
        # Rehydrate into Pydantic model
        logger.info("⚡️ Serving cached trial search response from PersistentCache")
        return AyeshaTrialSearchResponse(**cached_data)

    try:
        logger.info(f"Ayesha trial search: CA-125={request.ca125_value}, stage={request.stage}, germline={request.germline_status}")
        
        # Initialize services
        hybrid_search = HybridTrialSearchService()
        ca125_service = get_ca125_service()
        ngs_service = get_ngs_fast_track_service()
        
        # ⚔️ MANAGER'S PLAN - Concern A: Candidate Discovery (D2 - SQLite first pass)
        candidate_discovery = discover_ayesha_candidates(
            location_state=request.location_state,
            max_candidates=200
        )
        candidate_trial_ids = set(candidate_discovery.get("candidate_trial_ids", []))
        logger.info(f"✅ Candidate discovery: {len(candidate_trial_ids)} trials from SQLite")
        
        # 1. Hybrid search (AstraDB + Neo4j) - ONLY if we have candidates to enrich
        base_terms = ["ovarian cancer", "high grade serous", "mullerian"]
        if request.stage:
            base_terms.append(f"stage {request.stage}")
        if request.treatment_line and request.treatment_line.lower() in {"first-line", "recurrent"}:
            base_terms.append(request.treatment_line.lower())
        
        # Biomarker terms
        tumor_context = request.tumor_context or {}
        pd_l1 = tumor_context.get("pd_l1") or {}
        if (str(pd_l1.get("status") or "").upper() == "POSITIVE") or (pd_l1.get("cps") is not None and float(pd_l1.get("cps")) >= 1):
            base_terms.append("PD-L1")
        p53_status = str(tumor_context.get("p53_status") or tumor_context.get("p53") or "")
        if p53_status:
            base_terms.append("p53")
        er_percent = tumor_context.get("er_percent")
        if er_percent is not None and float(er_percent) >= 1:
            base_terms.append("ER positive")

        query = " ".join(base_terms)
        patient_context = {
            "condition": "ovarian_cancer_high_grade_serous",
            "disease_category": "gynecologic_oncology",
            "location_state": request.location_state
        }
        
        # Try hybrid search
        raw_trials = await hybrid_search.search_optimized(
            query=query,
            patient_context=patient_context,
            germline_status=request.germline_status,
            tumor_context=tumor_context,
            top_k=50
        )
        
        # ⚔️ MANAGER'S PLAN: If hybrid search returns 0, use SQLite candidates + MoA vectors
        if not raw_trials and candidate_trial_ids:
            logger.info(f"⚠️ Hybrid search returned 0 candidates - using SQLite candidate set ({len(candidate_trial_ids)} trials)")
            raw_trials = enrich_sqlite_candidates(list(candidate_trial_ids), max_trials=100)
        
        # 2. Apply hard filters
        hard_filtered = []
        if raw_trials:
            # Attach MoA vectors to trials
            for trial in raw_trials:
                nct_id = trial.get("nct_id")
                if nct_id in TRIAL_MOA_VECTORS:
                    trial["moa_vector"] = TRIAL_MOA_VECTORS[nct_id]["moa_vector"]
                    trial["moa_confidence"] = TRIAL_MOA_VECTORS[nct_id]["confidence"]
                else:
                    trial["moa_vector"] = {"ddr": 0, "mapk": 0, "pi3k": 0, "vegf": 0, "her2": 0, "io": 0, "efflux": 0}
                    trial["moa_confidence"] = 0.0
            
            hard_filtered = apply_ayesha_hard_filters(raw_trials, request)
        
        # 3. Apply soft boosts and rank
        ranked_trials = apply_ayesha_soft_boosts(hard_filtered, request) if hard_filtered else []
        
        # ⚔️ PRODUCTION: Enrich all trials with MoA vectors and drug names
        for trial in ranked_trials:
            enrich_trial_with_moa(trial)
            parse_interventions_for_drug_names(trial)
        
        # 3.5. ⚔️ P0 FIX #4: Apply mechanism fit ranking
        if request.sae_mechanism_vector and ranked_trials:
            logger.info(f"⚔️ P0 Fix #4: Applying mechanism fit ranking (α=0.7, β=0.3)")
            
            trials_for_ranking = []
            for trial in ranked_trials:
                trials_for_ranking.append({
                    "nct_id": trial.get("nct_id"),
                    "title": trial.get("title", ""),
                    "eligibility_score": trial.get("match_score", 0.7),
                    "moa_vector": trial.get("moa_vector", {"ddr": 0, "mapk": 0, "pi3k": 0, "vegf": 0, "her2": 0, "io": 0, "efflux": 0})
                })
            
            try:
                ranked_by_mechanism = rank_trials_by_mechanism(
                    patient_sae_vector=request.sae_mechanism_vector,
                    trials=trials_for_ranking,
                    alpha=0.7,
                    beta=0.3
                )
                
                mechanism_scores = {
                    trial.nct_id: {
                        "mechanism_fit_score": trial.mechanism_fit_score,
                        "combined_score": trial.combined_score,
                        "alignment_breakdown": trial.mechanism_alignment,
                        "boost_applied": trial.boost_applied
                    }
                    for trial in ranked_by_mechanism
                }
                
                for trial in ranked_trials:
                    nct_id = trial.get("nct_id")
                    if nct_id in mechanism_scores:
                        trial["mechanism_alignment"] = mechanism_scores[nct_id]
                        trial["match_score"] = mechanism_scores[nct_id]["combined_score"]
                
                ranked_trials.sort(key=lambda t: t.get("match_score", 0), reverse=True)
                logger.info(f"✅ Mechanism fit ranking complete: {len(ranked_by_mechanism)} trials re-ranked")
            
            except Exception as e:
                logger.warning(f"⚠️ Mechanism fit ranking failed (non-critical): {e}")
        
        # 4. ⚔️ MANAGER'S PLAN - Concern B: R3 — Bounded refresh on login
        top_trial_ids = [t.get("nct_id") for t in ranked_trials[:request.max_results] if t.get("nct_id")]
        refreshed_data = {}
        if top_trial_ids:
            try:
                refreshed_data = await refresh_top_trials_bounded(
                    top_trial_ids,
                    max_trials=min(20, len(top_trial_ids)),
                    timeout_seconds=5.0
                )
                logger.info(f"✅ Bounded refresh completed: {len(refreshed_data)}/{len(top_trial_ids)} trials refreshed")
            except Exception as e:
                logger.warning(f"⚠️ Bounded refresh failed (non-critical): {e}")
        
        # ⚔️ PRODUCTION: Compute holistic scores for top trials
        patient_profile_for_holistic = {
            "mechanism_vector": request.sae_mechanism_vector,
            "disease": "ovarian cancer",
            "age": None,
            "mutations": [],
            "germline_variants": [],
            "location_state": request.location_state,
            "germline_status": request.germline_status
        }
        
        if request.sae_mechanism_vector or patient_profile_for_holistic.get("germline_variants"):
            try:
                ranked_trials = await compute_holistic_scores_for_trials(
                    ranked_trials,
                    patient_profile_for_holistic
                )
                logger.info(f"✅ Holistic scores computed for {len([t for t in ranked_trials if t.get('holistic_score')])} trials")
            except Exception as e:
                logger.warning(f"⚠️ Holistic score computation failed (non-critical): {e}")
        
        # 5. Generate eligibility checklists and reasoning for top trials
        top_trials = ranked_trials[:request.max_results] if ranked_trials else []
        for trial in top_trials:
            nct_id = trial.get("nct_id")
            
            # Merge refreshed data if available
            if nct_id in refreshed_data:
                refreshed = refreshed_data[nct_id]
                trial["status"] = refreshed.get("status", trial.get("status"))
                trial["locations"] = refreshed.get("locations", trial.get("locations", []))
                trial["last_refreshed_at"] = refreshed.get("last_updated")
            
            # ⚔️ MANAGER'S PLAN - Concern B: Add freshness metadata
            freshness = compute_freshness_metadata(trial, refresh_sla_hours=24)
            trial["freshness"] = freshness
            
            # ⚔️ MANAGER'S PLAN - Concern D (M4): Add scoring transparency
            trial["scoring_breakdown"] = {
                "holistic_score": trial.get("holistic_score"),
                "holistic_interpretation": trial.get("holistic_interpretation"),
                "eligibility_score": trial.get("eligibility_score", trial.get("match_score", 0.0)),
                "mechanism_fit_score": trial.get("mechanism_fit_score", trial.get("mechanism_alignment", {}).get("mechanism_fit_score", 0.0) if trial.get("mechanism_alignment") else 0.0),
                "pgx_safety_score": trial.get("pgx_safety_score"),
                "combined_score": trial.get("holistic_score", trial.get("match_score", 0.0)),
                "tag_confidence": trial.get("moa_confidence", 0.0),
                "freshness": freshness,
            }
            
            # Generate eligibility checklists and reasoning
            trial["eligibility_checklist"] = generate_eligibility_checklist(trial, request)
            trial["reasoning"] = generate_trial_reasoning(trial, request)
        
            # Update scoring breakdown with actual reasoning after generation
            if isinstance(trial.get("reasoning"), dict):
                trial["scoring_breakdown"]["why_eligible"] = trial["reasoning"].get("why_eligible", [])
                trial["scoring_breakdown"]["why_good_fit"] = trial["reasoning"].get("why_good_fit", [])
                trial["scoring_breakdown"]["requirements"] = trial["reasoning"].get("conditional_requirements", [])
                trial["scoring_breakdown"]["red_flags"] = trial["reasoning"].get("red_flags", [])
        
        # 6. Generate SOC recommendation
        soc_recommendation = generate_soc_recommendation(request)
        
        # 7. Generate CA-125 intelligence
        if request.ca125_value is None:
            ca125_intelligence = {
                "status": "awaiting_baseline",
                "message": "CA-125 value not provided. Provide baseline CA-125 to enable burden classification, response forecasting, and resistance signals.",
                "required_inputs": ["ca125_value"],
                "monitoring_strategy": {
                    "frequency": "every_cycle",
                    "note": "Set baseline CA-125 prior to next cycle and track serially."
                }
            }
        else:
            ca125_intelligence = ca125_service.analyze_ca125(
                current_value=request.ca125_value,
                baseline_value=None,
                cycle=None,
                treatment_ongoing=False
            )
        
        # 8. Generate NGS fast-track checklist
        ngs_fast_track = ngs_service.generate_ngs_checklist(
            patient_profile={
                "stage": request.stage,
                "treatment_line": request.treatment_line,
                "germline_status": request.germline_status,
                "histology": "high_grade_serous",
                "has_tissue_available": True
            }
        )
        
        # 9. Summary statistics
        freshness_stats = {
            "refreshed_on_login": len(refreshed_data),
            "stale_count": sum(1 for t in top_trials if t.get("freshness", {}).get("stale", False)),
            "fresh_count": sum(1 for t in top_trials if not t.get("freshness", {}).get("stale", True)),
            "avg_refresh_age_hours": None
        }
        
        refresh_ages = []
        for trial in top_trials:
            freshness = trial.get("freshness", {})
            last_refreshed = freshness.get("last_refreshed_at")
            if last_refreshed:
                try:
                    refreshed_dt = datetime.fromisoformat(last_refreshed.replace('Z', '+00:00'))
                    age_hours = (datetime.now(timezone.utc) - refreshed_dt).total_seconds() / 3600
                    refresh_ages.append(age_hours)
                except:
                    pass
        
        if refresh_ages:
            freshness_stats["avg_refresh_age_hours"] = round(sum(refresh_ages) / len(refresh_ages), 1)
        
        summary = {
            "total_candidates": len(raw_trials),
            "hard_filtered": len(hard_filtered),
            "top_results": len(top_trials),
            "avg_match_score": round(sum(t.get("match_score", 0) for t in top_trials) / len(top_trials), 2) if top_trials else 0,
            "avg_confidence_gate": round(sum(t.get("eligibility_checklist", {}).get("confidence_gate", 0) for t in top_trials) / len(top_trials), 2) if top_trials else 0,
            "freshness_metrics": freshness_stats
        }
        
        # 10. Provenance
        provenance = {
            "search_method": "hybrid_astradb_neo4j_with_sqlite_fallback",
            "candidate_discovery": {
                "source": candidate_discovery.get("provenance", {}).get("source", "unknown"),
                "total_candidates": candidate_discovery.get("total_candidates", 0),
                "filters_applied": candidate_discovery.get("provenance", {}).get("filters_applied", [])
            },
            "refresh_applied": {
                "bounded_refresh_on_login": len(refreshed_data) > 0,
                "trials_refreshed": len(refreshed_data),
                "refresh_sla_hours": 24,
                "refresh_timeout_seconds": 5.0
            },
            "filtering_applied": ["hard_eligibility", "soft_boosts", "germline_negative", "tumor_context_if_provided"],
            "scoring_transparency": {
                "eligibility_score": "match_score from soft boosts",
                "mechanism_fit_score": "from mechanism_alignment if SAE vector provided",
                "tag_confidence": "from trial_moa_vectors.json",
                "freshness_flags": "computed from last_refreshed_at with 24h SLA"
            },
            "confidence_gate_formula": "max(soc=0.95, trial_eligibility=0.90) with hard/soft split",
            "ca125_intelligence_version": "v1",
            "generated_at": datetime.utcnow().isoformat(),
            "for_patient": "AK (Stage IVB ovarian cancer)",
            "run_id": f"ayesha_trials_{int(datetime.utcnow().timestamp())}",
            "tumor_context_used": {
                "pd_l1": tumor_context.get("pd_l1"),
                "p53_status": tumor_context.get("p53_status") or tumor_context.get("p53"),
                "er_percent": tumor_context.get("er_percent"),
                "mmr_status": tumor_context.get("mmr_status"),
                "her2_status": tumor_context.get("her2_status"),
                "folr1_status": tumor_context.get("folr1_status"),
                "ntrk_status": tumor_context.get("ntrk_status")
            }
        }
        
        response = AyeshaTrialSearchResponse(
            trials=top_trials,
            soc_recommendation=soc_recommendation,
            ca125_intelligence=ca125_intelligence,
            ngs_fast_track=ngs_fast_track,
            summary=summary,
            provenance=provenance
        )
        
        # Cache the result (convert model to dict for JSON serialization)
        persistent_cache.set(cache_key, response.dict(), ttl_seconds=900)
        
        return response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Ayesha trial search failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Trial search failed: {str(e)}")


@router.get("/health")
async def health_check():
    """Health check for Ayesha trials router"""
    import os
    from api.services.hybrid_trial_search import HybridTrialSearchService
    
    search_service = HybridTrialSearchService()
    collection_name = search_service.astradb_service.collection_name
    env_collection = os.getenv("ASTRA_COLLECTION_NAME", "not set")
    
    return {
        "status": "operational",
        "service": "ayesha_trials",
        "for_patient": "AK (Stage IVB ovarian cancer)",
        "collection_in_use": collection_name,
        "collection_from_env": env_collection,
        "capabilities": [
            "trial_search_frontline",
            "soc_recommendation",
            "ca125_intelligence",
            "eligibility_checklists",
            "confidence_gates"
        ]
    }
