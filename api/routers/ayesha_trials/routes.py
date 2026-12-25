"""
Ayesha Trials Router - Main Router

Modularized router for Ayesha trial search functionality.
Combines discovery, enrichment, and recommendation modules.
"""
from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone
import logging
import json

from api.services.hybrid_trial_search import HybridTrialSearchService
from api.services.ca125_intelligence import get_ca125_service
from api.services.ngs_fast_track import get_ngs_fast_track_service
from api.services.mechanism_fit_ranker import rank_trials_by_mechanism
from api.services.eligibility_extractor import extract_eligibility_requirements
from api.services.ca125_normalizer import normalize_ca125_series
from api.services.kill_chain_policy import KillChainPolicy

from api.services.ayesha_care_plan.soc_service import get_ayesha_soc_service

from .schemas import AyeshaTrialSearchRequest, AyeshaTrialSearchResponse
from .discovery import (
    discover_ayesha_candidates, enrich_sqlite_candidates,
    fetch_pinned_from_ctgov, get_pinned_trial_ids, get_pin_provenance
)
from .enrichment import (
    enrich_trial_with_moa,
    parse_interventions_for_drug_names,
    compute_holistic_scores_for_trials
)
from .recommendations import generate_soc_recommendation
from .refresh import compute_freshness_metadata, refresh_top_trials_bounded
from .recruiting_safety import (
    HEMATOLOGY_CLEARANCE_BANNER,
    hematologic_safety_hold_active,
    is_open_recruiting_status,
    trial_blocked_under_hematologic_hold,
)

logger = logging.getLogger(__name__)

from api.services.persistent_cache import persistent_cache

router = APIRouter(prefix="/api/ayesha/trials", tags=["ayesha"])

@router.post("/search", response_model=AyeshaTrialSearchResponse)
async def search_ayesha_trials(request: AyeshaTrialSearchRequest):
    """
    Search for clinical trials for AK (Stage IVB ovarian cancer).
    Modularized implementation using "Real" logic (SQLite + Runtime Tagging).
    """
    # ─── Cache check ────────────────────────────────────────────────────────────
    # Cache key based on the request parameters that affect results.
    # Excludes fields like ca125_value that only affect ancillary intelligence.
    _cache_key = (
        f"ayesha_trials_search_{request.stage}_{request.germline_status}_{request.location_state}_"
        f"{request.treatment_line}_{request.max_results}_{request.include_closed}_"
        f"{request.blasts_pct}_{request.anc}_{request.platelets}_{request.safety_hold}"
    )
    _cached = persistent_cache.get(_cache_key)
    if _cached:
        logger.info(f"⚡ trials/search cache HIT — {_cache_key}")
        try:
            return AyeshaTrialSearchResponse(**_cached)
        except Exception as _e:
            logger.warning(f"Cache deserialization failed, recomputing: {_e}")
    # ─────────────────────────────────────────────────────────────────────────────
    try:
        logger.info(f"Ayesha trial search (Modular): CA-125={request.ca125_value}, stage={request.stage}")

        hematologic_hold = hematologic_safety_hold_active(
            blasts_pct=request.blasts_pct,
            anc=request.anc,
            platelets=request.platelets,
            safety_hold=request.safety_hold,
        )
        
        # Initialize services
        ca125_service = get_ca125_service()
        ngs_service = get_ngs_fast_track_service()

        if hematologic_hold:
            soc = generate_soc_recommendation(request)
            ca125_result = None
            if request.ca125_value:
                try:
                    ca125_result = ca125_service.analyze_ca125(request.ca125_value)
                except Exception as e:
                    logger.warning(f"CA125 analysis failed under hold: {e}")
            if not ca125_result:
                ca125_result = {
                    "status": "not_evaluated",
                    "trend": "unknown",
                    "risk_assessment": "Data unavailable",
                    "message": "CA-125 level required for analysis",
                }
            hold_summary = {
                "total_candidates": 0,
                "hard_filtered": 0,
                "top_results": 0,
                "avg_match_score": 0,
                "avg_confidence_gate": 0,
                "freshness_metrics": {"refreshed_on_login": 0, "stale_count": 0, "fresh_count": 0},
                "hematologic_safety_hold": True,
            }
            hold_provenance = {
                "search_method": "hematologic_safety_hold_fail_closed",
                "generated_at": datetime.utcnow().isoformat(),
                "hold_reason": HEMATOLOGY_CLEARANCE_BANNER["code"],
            }
            hold_response = AyeshaTrialSearchResponse(
                trials=[],
                soc_recommendation=soc,
                ca125_intelligence=ca125_result,
                ngs_fast_track=ngs_service.generate_ngs_checklist({"stage": request.stage}),
                summary=hold_summary,
                provenance=hold_provenance,
                kill_chain_output=None,
                hematologic_safety_hold=True,
                clinical_safety_banner=dict(HEMATOLOGY_CLEARANCE_BANNER),
            )
            return hold_response
        
        # 1. Candidate Discovery (SQLite First)
        # Provenance: Local database search (Ovarian + Recruiting)
        candidate_discovery = discover_ayesha_candidates(
            location_state=request.location_state,
            max_candidates=500
        )
        candidate_trial_ids = candidate_discovery.get("candidate_trial_ids", [])
        
        # 2. Basic Enrichment (Get Title/Status/Interventions)
        raw_trials = enrich_sqlite_candidates(candidate_trial_ids, max_trials=100)
        
        # 2b. Option A: Fetch pinned trials missing from SQLite DB
        enriched_nct_ids = {t.get("nct_id") for t in raw_trials}
        pinned_ids = get_pinned_trial_ids()
        missing_pinned = [nct for nct in pinned_ids if nct not in enriched_nct_ids]
        if missing_pinned:
            logger.info(f"📌 Fetching {len(missing_pinned)} pinned trial(s) from ClinicalTrials.gov: {missing_pinned}")
            fetched_pinned = fetch_pinned_from_ctgov(missing_pinned)
            raw_trials.extend(fetched_pinned)
        
        # Tag inclusion_reason + structured pin_provenance for provenance
        pinned_set = set(pinned_ids)
        ddr_widened = set(candidate_discovery.get("provenance", {}).get("ddr_widened_ncts", []))
        for trial in raw_trials:
            nct = trial.get("nct_id", "")
            if nct in pinned_set:
                trial.setdefault("inclusion_reason", "pinned")
                # Task A: structured pin provenance {source, reason, version}
                trial.setdefault("pin_provenance", get_pin_provenance(nct))
            elif nct in ddr_widened:
                trial.setdefault("inclusion_reason", "ddr_intervention_match")
            else:
                trial.setdefault("inclusion_reason", "discovery")
        
        # 3. Deep Enrichment (MoA + Drug Names - Real Logic)
        enriched_trials = []
        for trial in raw_trials:
            enrich_trial_with_moa(trial)
            parse_interventions_for_drug_names(trial)
            
            # Phase 3: Auditable Tagging (Regex Gates)
            trial["eligibility_requirements"] = extract_eligibility_requirements(trial)
            
            enriched_trials.append(trial)
            
        # 4. Filter Logic (Real Filters - Updated P0 Fix)
        # Only keeping robust filters: Status, Location, and Treatment Line
        filtered_trials = []
        hard_filtered = [] # For summary stats
        target_line = (request.treatment_line or "either").strip().lower()

        def _normalize_state(value: Any) -> str:
            v = str(value or "").strip()
            if not v:
                return ""
            u = v.upper()
            if u in {"NY", "NJ", "CT"}:
                return u
            if v.lower() in {"new york"}:
                return "NY"
            if v.lower() in {"new jersey"}:
                return "NJ"
            if v.lower() in {"connecticut"}:
                return "CT"
            return u
        
        # Helper for Line of Therapy Bucketing
        def bucket_trial_line(t: Dict[str, Any]) -> str:
            """
            Deterministic trial line bucket for Ayesha UX.
            Returns one of: frontline | maintenance | recurrent | platinum_resistant | unknown
            """
            txt = " ".join([
                str(t.get("title", "") or ""),
                str(t.get("conditions", "") or ""),
                str(t.get("inclusion_criteria", "") or ""),
                str(t.get("summary", "") or ""),
            ]).lower()

            # Most specific first
            if any(x in txt for x in ["platinum-resistant", "platinum resistant", "platinum-refractory", "platinum refractory", "progression within 6 months", "recurrence within 6 months", "< 6 months"]):
                return "platinum_resistant"
            if any(x in txt for x in ["maintenance", "consolidation", "post-chemotherapy", "after chemotherapy"]):
                return "maintenance"
            if any(x in txt for x in ["newly diagnosed", "first-line", "frontline", "1l", "up-front", "upfront", "neoadjuvant", "interval debulking", "primary debulking"]):
                return "frontline"
            if any(x in txt for x in ["recurrent", "relapsed", "refractory", "salvage", "second-line", "third-line", "2l", "3l", "later line"]):
                return "recurrent"
            return "unknown"

        for trial in enriched_trials:
            status_raw = trial.get("status", "")
            status_lower = str(status_raw).lower()
            if "suspended" in status_lower or "terminated" in status_lower:
                hard_filtered.append(trial)
                continue
            if not is_open_recruiting_status(status_raw, include_closed=request.include_closed):
                hard_filtered.append(trial)
                continue
            if hematologic_hold and trial_blocked_under_hematologic_hold(trial):
                hard_filtered.append(trial)
                continue
            
            # Location Filter (Strict NY Metro)
            if request.location_state == "NY":
                matched_sites = 0
                locations = trial.get("locations", [])
                # If no location data, we might have to skip or keep? 
                # Strict Rules: Skip if no matching site.
                for loc in locations:
                    state_norm = _normalize_state(loc.get("state"))
                    if state_norm in {"NY", "NJ", "CT"}:
                        matched_sites += 1
                trial["location_match"] = {"matched": matched_sites > 0, "matched_sites_count": matched_sites}
                if matched_sites == 0:
                    hard_filtered.append(trial)
                    continue 

            # Line of Therapy Filter
            bucket = bucket_trial_line(trial)
            trial["trial_line_bucket"] = bucket
            if target_line not in ["any", "either", "all"]:
                # Request schema uses: first-line | recurrent | either
                if target_line in {"first-line", "firstline", "frontline", "1l"}:
                    allowed = {"frontline", "maintenance", "unknown"}
                elif target_line in {"recurrent", "relapsed", "second-line", "later"}:
                    allowed = {"recurrent", "platinum_resistant", "unknown"}
                else:
                    # Unknown request value: do not hard filter.
                    allowed = None

                if allowed and bucket not in allowed:
                    hard_filtered.append(trial)
                    continue
            
            filtered_trials.append(trial)

        ranked_trials = filtered_trials
        
        # 5. Mechanism Fit Ranking (P0 Fix #4)
        # ⚔️ Ported from Monolith: Apply alpha/beta ranking if vector provided
        if request.sae_mechanism_vector and ranked_trials:
            logger.info(f"⚔️ Applying mechanism fit ranking (α=0.7, β=0.3)")
            
            trials_for_ranking = []
            for trial in ranked_trials:
                trials_for_ranking.append({
                    "nct_id": trial.get("nct_id"),
                    "title": trial.get("title", ""),
                    "eligibility_score": trial.get("match_score", 0.7),
                    "moa_vector": trial.get("moa_vector"),
                    "moa_source": trial.get("moa_source"),
                    "moa_confidence": trial.get("moa_confidence"),
                    "moa_vector_status": trial.get("moa_vector_status"),
                })
            
            try:
                ranked_by_mechanism = rank_trials_by_mechanism(
                    sae_mechanism_vector=request.sae_mechanism_vector,
                    trials=trials_for_ranking,
                    # alpha/beta are set as module defaults (0.7/0.3)
                )
                
                # Map back to main list
                # BUGFIX 2025-02-17: rank_trials_by_mechanism returns List[Dict], not List[TrialMechanismScore].
                # Use t["key"] not t.key to avoid AttributeError.
                mechanism_scores = {
                    t["nct_id"]: {
                        "mechanism_fit_score": t["mechanism_fit_score"],
                        "combined_score": t["combined_score"],
                        "alignment_breakdown": t["mechanism_alignment"],
                        "boost_applied": t["boost_applied"],
                        "moa_vector_status": t.get("moa_vector_status", "real"),
                    }
                    for t in ranked_by_mechanism
                }

                from api.services.mechanism_fit_ranker import resolve_moa_vector_status

                for trial in ranked_trials:
                    nct_id = trial.get("nct_id")
                    if nct_id in mechanism_scores:
                        trial["mechanism_alignment"] = mechanism_scores[nct_id]
                        trial["match_score"] = mechanism_scores[nct_id]["combined_score"]
                        trial["mechanism_fit_score"] = mechanism_scores[nct_id]["mechanism_fit_score"]
                        trial["moa_vector_status"] = mechanism_scores[nct_id]["moa_vector_status"]
                    else:
                        trial.setdefault(
                            "moa_vector_status",
                            resolve_moa_vector_status(trial),
                        )
                
                # Re-sort based on new scores
                ranked_trials.sort(key=lambda t: t.get("match_score", 0), reverse=True)
                logger.info(f"✅ Mechanism fit ranking complete: {len(ranked_by_mechanism)} trials re-ranked")
            
            except Exception as e:
                logger.warning(f"⚠️ Mechanism fit ranking failed (non-critical): {e}")

        # 6. Holistic Scoring (if requested)
        # kill_chain is hoisted here so kill_chain_output (Task C) can always reference it
        # regardless of whether sae_mechanism_vector was supplied.
        kill_chain: Optional[KillChainPolicy] = None

        if request.sae_mechanism_vector:
             # Extract biomarker status for scoring
             tumor_ctx = request.tumor_context or {}
             
             # 1. FOLR1
             folr1_val = tumor_ctx.get("folr1_status", "").upper()
             
             # 2. Platinum Status (Infer from treatment_line if not in context)
             plat_val = tumor_ctx.get("platinum_status", "").upper()
             if not plat_val:
                 tl = request.treatment_line.lower()
                 if "resistant" in tl: plat_val = "RESISTANT"
                 elif "sensitive" in tl: plat_val = "SENSITIVE"
                 elif "refractory" in tl: plat_val = "REFRACTORY"
                 
             # 3. HRD Status
             hrd_val = "UNKNOWN"
             if "brca" in request.germline_status.lower() and "negative" not in request.germline_status.lower():
                  hrd_val = "POSITIVE"
             elif tumor_ctx.get("hrd_status"):
                  hrd_val = tumor_ctx.get("hrd_status").upper()

             # ── Kill Chain: build from ca125_history when series present ──────
             # Guardrail: only attach when sae_mechanism_vector is ALSO present
             # (no vector = no holistic scoring = kill_chain unused anyway).
             _raw_series = request.ca125_history or []
             if _raw_series:
                 _normalised = normalize_ca125_series(
                     _raw_series,
                     baseline_date=request.ca125_baseline_date or "2024-01-01",
                 )
                 if _normalised:
                     kill_chain = KillChainPolicy(patient_id="ayesha_request")
                     for _pt in _normalised:
                         kill_chain.add_ca125(value=_pt["value"], date=_pt["date"])

                     # ── HRD second signal channel (2-of-3 trigger) ─────────────
                     # Item format: {date, hrd_score, repair_capacity}
                     # HRD_SHIFT fires when hrd_score drops >10 from baseline.
                     # REPAIR_SHIFT fires when |repair_capacity - baseline| > 0.2.
                     # Either + CA125_RISING → HIGH confidence → conclusion_is_default=False.
                     for _hrd in (request.hrd_history or []):
                         if not isinstance(_hrd, dict):
                             continue
                         try:
                             kill_chain.add_hrd_event(
                                 hrd_score=float(_hrd["hrd_score"]),
                                 repair_capacity=float(_hrd["repair_capacity"]),
                                 date=str(_hrd["date"])[:10],
                             )
                         except (KeyError, TypeError, ValueError) as _e:
                             logger.warning(f"[KillChain] hrd_history item skipped: {_e}")

                     for _rep in (request.repair_shift_events or []):
                         if not isinstance(_rep, dict):
                             continue
                         try:
                             kill_chain.add_repair_shift(
                                 repair_capacity=float(_rep["repair_capacity"]),
                                 date=str(_rep["date"])[:10],
                             )
                         except (KeyError, TypeError, ValueError) as _e:
                             logger.warning(f"[KillChain] repair_shift item skipped: {_e}")

                     _kc_state = kill_chain.state.value
                     _kc_score, _kc_is_default, _ = kill_chain.get_resistance_risk_score()
                     logger.info(
                         f"[KillChain] attached — "
                         f"ca125_points={len(_normalised)} "
                         f"hrd_points={len(request.hrd_history or [])} "
                         f"repair_points={len(request.repair_shift_events or [])} "
                         f"state={_kc_state} "
                         f"resistance_risk_score={_kc_score} "
                         f"conclusion_is_default={_kc_is_default}"
                     )


             # Compute scores using trusted service
             ranked_trials = await compute_holistic_scores_for_trials(
                 ranked_trials, 
                 {
                    "mechanism_vector": request.sae_mechanism_vector,
                    "disease": "ovarian cancer",
                    # Enables PGx safety term (when present)
                    "germline_variants": request.germline_variants or [],
                    "location_state": request.location_state,
                    "germline_status": request.germline_status,
                    # Enables resistance-risk term (when present)
                    "sae_features": request.sae_features,
                    "biomarkers": {
                        "folr1": folr1_val,
                        "platinum": plat_val,
                        "hrd": hrd_val
                    },
                    # Kill Chain policy (None when no ca125_history or no vector)
                    "kill_chain": kill_chain,
                 }
             )
        else:
            # Fallback sort by MoA confidence or just scraped date if no vector
            def get_conf_score(t):
                val = t.get("moa_confidence")
                if isinstance(val, (int, float)): return float(val)
                if isinstance(val, str):
                    v = val.lower()
                    if "high" in v: return 0.9
                    if "medium" in v: return 0.6
                    if "low" in v: return 0.3
                return 0.0
                
            ranked_trials.sort(key=get_conf_score, reverse=True)

        # 6. Pagination / Limit + Pin Guarantee
        # Step 6a: take the top N by score
        top_trials = ranked_trials[:request.max_results]
        top_ncts = {t.get("nct_id") for t in top_trials if t.get("nct_id")}

        # Step 6b: guarantee pinned NCTs only when still recruiting and not safety-blocked.
        pinned_registry_ids = set(get_pinned_trial_ids())
        for ranked_trial in ranked_trials:
            nct = ranked_trial.get("nct_id")
            if not nct or nct not in pinned_registry_ids or nct in top_ncts:
                continue
            if not is_open_recruiting_status(ranked_trial.get("status"), include_closed=request.include_closed):
                logger.info(f"📌 Pin skip (not recruiting): {nct}")
                continue
            if hematologic_hold and trial_blocked_under_hematologic_hold(ranked_trial):
                logger.info(f"📌 Pin skip (hematologic hold): {nct}")
                continue
            top_trials.append(ranked_trial)
            top_ncts.add(nct)
            logger.info(f"📌 Pin guarantee: inserted {nct} beyond max_results cutoff")

        top_ids = [t.get("nct_id") for t in top_trials if t.get("nct_id")]
        
        # 7. Refresh Check (Bounded)
        # ⚔️ Ported from Monolith: Limit refresh to top 20 to prevent timeouts
        refreshed_data = {}
        if top_ids:
            try:
                refreshed_data = await refresh_top_trials_bounded(
                    top_ids,
                    max_trials=min(20, len(top_ids)),
                    timeout_seconds=5.0
                )
                logger.info(f"✅ Bounded refresh completed: {len(refreshed_data)}/{len(top_ids)} trials refreshed")
            except Exception as e:
                logger.warning(f"⚠️ Bounded refresh failed (non-critical): {e}")
             
        # 8. Final Assembly
        for trial in top_trials:
            # Apply refresh updates
            if trial.get("nct_id") in refreshed_data:
                rd = refreshed_data[trial.get("nct_id")]
                trial["status"] = rd.get("status", trial.get("status"))
                trial["last_refreshed_at"] = rd.get("last_updated")
                
            # Deterministic source_url — always populate per TrialCardRenderContract
            nct = trial.get("nct_id", "")
            trial.setdefault("source_url", f"https://clinicaltrials.gov/study/{nct}" if nct else None)

            # Compute freshness
            trial["freshness"] = compute_freshness_metadata(trial)
            # Populate a unified match_score for frontend consumption with a sensible default
            trial["match_score"] = (
                trial.get("holistic_score")
                or trial.get("mechanism_fit_score")
                or trial.get("moa_confidence")
                or 0.5
            )
            # combined_score at top level = holistic_score when computed, else None
            # (only set by mechanism ranker + holistic scorer — not fabricated when absent)
            trial.setdefault("combined_score", trial.get("holistic_score"))

            
            # Generate Basic Reasoning (Honest)
            # Replaces the deleted "reasoning.py" hallucination generator
            eligibility_notes = []
            if trial.get("status"): eligibility_notes.append(f"Status: {trial['status']}")
            if trial.get("moa_source") != "unknown": eligibility_notes.append(f"MoA Source: {trial['moa_source']}")
            
            trial["reasoning"] = {
                "why_eligible": [f"Matches Ovarian Cancer query"] + eligibility_notes,
                "why_good_fit": [f"Mechanism Fit Score: {trial.get('mechanism_fit_score', 'N/A')}"],
                "whats_required": ["Review inclusion criteria"]
            }
            
            # Eligibility Checklist Stub
            trial["eligibility_checklist"] = {
                "hard_pass_count": 1, 
                "confidence_gate": 0.8 if trial.get("moa_vector") else 0.5,
                "hard_criteria": [{"criterion": "Database Match", "status": "PASS", "value": "Yes"}]
            }
            
            # Scoring Breakdown — use None (not 0.0) when scores not computed,
            # so frontend null guards fire correctly in no-vector mode.
            # Path B contract: combined_score = holistic_score alias.
            # mechanism_rank_score = 0.7×eligibility + 0.3×mechanism_fit (true ranker formula).
            e_score = trial.get("eligibility_score") or 0.0
            m_score = trial.get("mechanism_fit_score") or 0.0
            mechanism_rank_score = round(0.7 * e_score + 0.3 * m_score, 3) if (e_score or m_score) else None

            trial["mechanism_rank_score"] = mechanism_rank_score   # Path B: expose alongside combined
            trial["scoring_breakdown"] = {
                "holistic_score": trial.get("holistic_score"),
                "eligibility_score": trial.get("eligibility_score"),
                "mechanism_fit_score": trial.get("mechanism_fit_score"),      # None when no sae_mechanism_vector
                "mechanism_rank_score": mechanism_rank_score,                  # Path B: 0.7×elig + 0.3×mech
                "pgx_safety_score": trial.get("pgx_safety_score"),
                "resistance_risk_score": trial.get("resistance_risk_score"),
                # Explicit semantic fields (manager-requested split, 2026-02-20)
                "resistance_risk_policy_ran": trial.get("resistance_risk_policy_ran", False),
                "resistance_risk_conclusion_is_default": trial.get("resistance_risk_conclusion_is_default", True),
                "resistance_risk_provenance": trial.get("resistance_risk_provenance", {
                    "source": "default", "ruo": True,
                    "note": "Neutral placeholder; kill chain not attached"
                }),
                "combined_score": trial.get("holistic_score"),                 # None when no sae_mechanism_vector
                "freshness": trial["freshness"],
                # holistic_weights is the 4-component weighting; mechanism_rank_weights is the ranker
                "holistic_weights": {"mechanism_fit": 0.40, "eligibility": 0.30, "pgx_safety": 0.15, "resistance_risk": 0.15},
                "mechanism_rank_weights": {"eligibility": 0.70, "mechanism_fit": 0.30},
            }
            
            # Inclusion provenance
            trial["why_included"] = trial.get("inclusion_reason", "discovery")

        # 9. Ancillary Intelligence
        # Manager-safe SOC: always return explicit engine_validation_status (never imply WIWFM validated SOC here)
        soc_service = get_ayesha_soc_service()
        base_soc = generate_soc_recommendation(request)
        soc = soc_service.get_soc_recommendation(
            has_ascites=request.has_ascites,
            has_peritoneal_disease=request.has_peritoneal_disease,
            drug_predictions=None,
            base_soc=base_soc,
        )
        ca125_result = None
        if request.ca125_value:
            try:
                ca125_result = ca125_service.analyze_ca125(request.ca125_value)
            except Exception as e:
                logger.warning(f"CA125 analysis failed: {e}")
        
        # Ensure not None matching schema
        if not ca125_result:
            ca125_result = {
                "status": "not_evaluated",
                "trend": "unknown",
                "risk_assessment": "Data unavailable", 
                "message": "CA-125 level required for analysis"
            }
        

        # 9. Summary & Provenance
        # ⚔️ Ported from Monolith: Detailed stats
        freshness_stats = {
            "refreshed_on_login": len(refreshed_data),
            "stale_count": sum(1 for t in top_trials if t.get("freshness", {}).get("stale", False)),
            "fresh_count": sum(1 for t in top_trials if not t.get("freshness", {}).get("stale", True)),
            "avg_refresh_age_hours": None
        }
        
        # Compute avg age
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
            "total_candidates": len(candidate_trial_ids),
            "hard_filtered": len(hard_filtered),
            "top_results": len(top_trials),
            "avg_match_score": round(sum(t.get("match_score", 0) for t in top_trials) / len(top_trials), 2) if top_trials else 0,
            "avg_confidence_gate": round(sum(t.get("eligibility_checklist", {}).get("confidence_gate", 0) for t in top_trials) / len(top_trials), 2) if top_trials else 0,
            "freshness_metrics": freshness_stats
        }

        provenance = {
            "search_method": "Real_SQLite_Discovery_Modular",
            "tagging_method": "Runtime_Enrichment",
            "scoring_formula": "Holistic_Score_Service + Mechanism_Ranker",
            "generated_at": datetime.utcnow().isoformat(),
            "refresh_applied": {
                "bounded_refresh_on_login": len(refreshed_data) > 0,
                "trials_refreshed": len(refreshed_data),
                "refresh_sla_hours": 24
            },
            "scoring_transparency": {
                "eligibility_score": "match_score from soft boosts/mechanism ranker",
                "mechanism_fit_score": "from mechanism_alignment if SAE vector provided",
                "freshness_flags": "computed from last_refreshed_at with 24h SLA"
            }
        }

        # ── Task C: Build kill_chain_output for trials response ─────────────
        # Frontend KillChainStatusWidget consumes: policy_ran, state, active_signals,
        # ca125_history, resistance_risk_score, ruo_banner.
        # Always present — shows AWAITING when no CA-125 supplied (never hidden).
        _kc_policy_ran = kill_chain is not None
        _kc_state = kill_chain.state.value if kill_chain else "baseline"
        _kc_active_signals = dict(kill_chain._active_signals) if kill_chain else {}
        _kc_ca125_history = (
            [{"value": e.value, "date": e.date} for e in kill_chain.ca125_history]
            if kill_chain else []
        )
        _kc_rr_score, _kc_rr_is_default, _kc_rr_prov = (
            kill_chain.get_resistance_risk_score() if kill_chain
            else (0.5, True, {"source": "default", "ruo": True, "note": "No CA-125 supplied"})
        )
        kill_chain_output = {
            "policy_ran": _kc_policy_ran,
            "state": _kc_state,
            "active_signals": _kc_active_signals,
            "ca125_history": _kc_ca125_history,
            "resistance_risk_score": _kc_rr_score,
            "resistance_risk_conclusion_is_default": _kc_rr_is_default,  # KillChainStatusWidget compat
            "resistance_risk_provenance": _kc_rr_prov,
            "kill_chain_state": _kc_state,  # KillChainStatusWidget.jsx field alias
            "ruo_banner": (
                "Research Use Only — not clinical guidance. "
                "Resistance signals based on CA-125 kinetics (≥3 readings) + genomic shifts (HRD/REPAIR). "
                "2-of-3 policy. Median lead-time 82d (n=5, gated analysis, RUO gated ≤365d pre-recurrence)."
            ),
        }

        response = AyeshaTrialSearchResponse(
            trials=top_trials,
            soc_recommendation=soc,
            ca125_intelligence=ca125_result,
            ngs_fast_track=ngs_service.generate_ngs_checklist({"stage": request.stage}),
            summary=summary,
            provenance=provenance,
            kill_chain_output=kill_chain_output,
            hematologic_safety_hold=hematologic_hold,
            clinical_safety_banner=dict(HEMATOLOGY_CLEARANCE_BANNER) if hematologic_hold else None,
        )
        # ─── Cache the result ─────────────────────────────────────────────────
        try:
            persistent_cache.set(_cache_key, response.dict(), ttl_seconds=600)  # 10min TTL
            logger.info(f"✅ trials/search cached — key={_cache_key}")
        except Exception as _ce:
            logger.warning(f"Cache write failed (non-critical): {_ce}")
        # ─────────────────────────────────────────────────────────────────────
        return response

    except Exception as e:
        import traceback
        error_msg = f"Modular search failed: {e}\n{traceback.format_exc()}"
        logger.error(error_msg)
        # Write to file for debugging
        try:
            with open("debug_error_ayesha.log", "w") as f:
                f.write(error_msg)
        except:
            pass
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/health")
async def health_check():
    return {"status": "operational", "router": "modular_v2_restored"}

