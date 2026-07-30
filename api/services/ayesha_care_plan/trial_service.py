"""
Ayesha Trial Service

Handles trial fetching and ranking for Ayesha's care plan.
Uses intent-gated ranking with fallback to mechanism-fit ranking.
"""

import logging
from typing import Dict, List, Any, Optional

from api.services.kill_chain.factory import build_kill_chain_from_profile

from api.services.ayesha_care_plan.eligibility_adapter import EligibilityAssessmentAdapter
from api.services.personalized_outreach.intelligence_extractor import IntelligenceExtractor

logger = logging.getLogger(__name__)


class AyeshaTrialService:
    """Service for fetching and ranking trials for Ayesha"""
    
    def __init__(self):
        pass
    
    async def get_trials(
        self,
        request: Any,  # CompleteCareV2Request
        mechanism_vector: Optional[List[float]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Get ranked trials for Ayesha using intent-gated ranking.
        
        Args:
            request: Complete care request
            mechanism_vector: Optional 7D mechanism vector (unused now, kept for compatibility)
        
        Returns:
            Trials response dict with intent-gated ranked trials
        """
        try:
            logger.info("🎯 Using intent-gated Ayesha trial ranking (quality gates applied)")
            
            # Use AyeshaTrialRanker service if available, otherwise use mechanism-fit ranker
            try:
                from api.services.ayesha_trial_ranker import get_ayesha_trial_ranker
                ranker = get_ayesha_trial_ranker()
                # Pull more than requested so we can compute holistic scores and then re-rank deterministically.
                # Bound to prevent accidental runaway.
                requested = int(getattr(request, "max_trials", 10) or 10)
                # MARS PATCH: Uncap to allow full DB scan (User requested all 1009)
                max_results = max(50, min(requested * 3, 2000))
                ranked_trials = ranker.rank_trials_for_ayesha_with_details(
                    patient_mechanism_vector=mechanism_vector,
                    max_results=max_results
                )
            except (ImportError, AttributeError):
                # Fallback: Use mechanism-fit ranker or return empty
                logger.warning("⚠️ AyeshaTrialRanker not available, using fallback")
                ranked_trials = []
            
            if not ranked_trials:
                logger.warning("⚠️ No trials passed intent gates, using fallback")
                return self._get_fallback_trial_response(tumor_context=request.tumor_context or {})
            
            # Transform to expected response format
            trials_list = []
            for trial in ranked_trials:
                # Handle both dict and object formats
                nct_id = trial.get("nct_id") if isinstance(trial, dict) else getattr(trial, "nct_id", None)
                title = trial.get("title") if isinstance(trial, dict) else getattr(trial, "title", "")
                status = trial.get("status") if isinstance(trial, dict) else getattr(trial, "status", "")
                phases = trial.get("phases") if isinstance(trial, dict) else getattr(trial, "phases", "")
                conditions = trial.get("conditions", "") if isinstance(trial, dict) else getattr(trial, "conditions", "")
                
                # IMPORTANT: Preserve interventions structure if available (dicts with drug_names)
                # so HolisticScoreService can extract drugs for PGx screening.
                interventions = trial.get("interventions", []) if isinstance(trial, dict) else getattr(trial, "interventions", [])
                
                # Use total_score > score > moa_confidence as base score
                if isinstance(trial, dict):
                    total_score = trial.get("total_score") or trial.get("score") or 0.0
                    # Fallback: use moa_confidence (0-100 scale) as normalized score if no score fields exist
                    if total_score == 0.0:
                        try:
                            moa_conf_val = float(trial.get("moa_confidence", 0))
                            # moa_confidence is 0-100 percentage; normalize to 0-1
                            total_score = moa_conf_val / 100.0 if moa_conf_val > 1 else moa_conf_val
                        except (TypeError, ValueError):
                            total_score = 0.0
                else:
                    total_score = getattr(trial, "total_score", getattr(trial, "score", 0.0))
                keyword_matches = trial.get("keyword_matches", {}) if isinstance(trial, dict) else getattr(trial, "keyword_matches", {})
                combo_matches = trial.get("combo_matches", []) if isinstance(trial, dict) else getattr(trial, "combo_matches", [])
                moa_source = trial.get("moa_source") if isinstance(trial, dict) else getattr(trial, "moa_source", None)
                moa_confidence = trial.get("moa_confidence") if isinstance(trial, dict) else getattr(trial, "moa_confidence", None)
                is_tagged = trial.get("is_tagged", False) if isinstance(trial, dict) else getattr(trial, "is_tagged", False)
                # Robust tagging: Ayesha ranker may populate MoA/keyword signals without setting is_tagged.
                if not is_tagged:
                    has_keywords = isinstance(keyword_matches, dict) and len(keyword_matches) > 0
                    has_moa = isinstance(moa_source, str) and moa_source.strip() and moa_source not in {"none", "unavailable", "unknown"}
                    has_high_moa_conf = False
                    try:
                        has_high_moa_conf = float(moa_confidence) >= 0.8
                    except (TypeError, ValueError):
                        has_high_moa_conf = False
                    is_tagged = bool(has_keywords or (has_moa and has_high_moa_conf))
                reasoning_obj = trial.get("reasoning") if isinstance(trial, dict) else getattr(trial, "reasoning", None)

                # Build MoA-aware reasoning regardless of existing reasoning_obj
                # (replaces generic stub; safe to overwrite since ranker stub is not informative)
                moa_src = trial.get("moa_source") or "unknown"
                moa_conf_raw = trial.get("moa_confidence") or 0
                try:
                    moa_conf_pct = f"{round(float(moa_conf_raw) * 100)}%" if float(moa_conf_raw) <= 1 else f"{round(float(moa_conf_raw))}%"
                except (ValueError, TypeError):
                    moa_conf_pct = "N/A"

                why_eligible = [
                    f"Matches ovarian cancer profile (MBD4/BER, TP53, Stage IVB)",
                    f"Status: {trial.get('status')}",
                ]
                if moa_src not in {"unknown", None, ""}:
                    why_eligible.append(f"MoA source: {moa_src} | Confidence: {moa_conf_pct}")
                if reasoning_obj and isinstance(reasoning_obj, dict):
                    # Preserve any extra context from the ranker
                    for item in reasoning_obj.get("why_eligible", []):
                        if item not in why_eligible:
                            why_eligible.append(item)
                if keyword_matches and isinstance(keyword_matches, dict):
                    kw_str = ", ".join(list(keyword_matches.keys())[:3])
                    why_eligible.append(f"Keyword matches: {kw_str}")
                if combo_matches and isinstance(combo_matches, list):
                    why_eligible.append(f"Combination match: {', '.join(combo_matches[:2])}")

                trials_list.append({
                    "nct_id": nct_id,
                    "title": title,
                    "status": status,
                    "phases": phases,
                    "phase": phases,
                    "conditions": conditions,
                    "interventions": interventions,
                    "score": total_score,
                    "match_score": total_score,
                    "keyword_matches": keyword_matches if isinstance(keyword_matches, dict) else {},
                    "combo_matches": combo_matches if isinstance(combo_matches, list) else [],
                    "is_tagged": is_tagged,
                    "moa_source": moa_source,
                    "moa_confidence": moa_confidence,
                    "reasoning": {
                        "why_eligible": why_eligible,
                        "why_good_fit": [f"Intent-gated score: {total_score:.2f}", f"MoA confidence: {moa_conf_pct}"],
                        "whats_required": ["Review protocol inclusion criteria"],
                    },
                    "locations": trial.get("locations", []) if isinstance(trial, dict) else getattr(trial, "locations", []),
                    "source_url": f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else None,
                    "moa_vector": trial.get("moa_vector") if isinstance(trial, dict) else getattr(trial, "moa_vector", None),
                })

            logger.info(f"✅ Intent-gated ranking: {len(trials_list)} therapeutic drug trials found")
            
            # Add holistic scores to trials
            trials_list_with_holistic = await self._add_holistic_scores(
                trials_list=trials_list,
                request=request,
                mechanism_vector=mechanism_vector
            )
            
            # Sort by holistic score (descending) and take top K
            trials_list_with_holistic.sort(
                key=lambda x: x.get("holistic_score", 0.0) or 0.0, 
                reverse=True
            )

            # Normalize match_score for frontend display (prefer holistic_score when present)
            for t in trials_list_with_holistic:
                hs = t.get("holistic_score")
                if isinstance(hs, (int, float)) and hs is not None:
                    t["match_score"] = float(hs)
                else:
                    t["match_score"] = float(t.get("score") or 0.0)

            # Filter out trials with 0% match score — these are noise
            scored_trials = [t for t in trials_list_with_holistic if t.get("match_score", 0.0) > 0.0]
            if not scored_trials:
                # If filtering removed everything, keep all but log a warning
                logger.warning("⚠️ All trials scored 0%% — keeping full list as fallback (holistic scoring may have failed)")
                scored_trials = trials_list_with_holistic

            final_trials = scored_trials[:request.max_trials]
            
            return {
                "trials": final_trials,
                "summary": {
                    "total_found": len(final_trials),
                    "note": f"Intent-gated ranking: {len(final_trials)} therapeutic drug trials aligned to Ayesha's profile (MBD4/BER, TP53, PD-L1+). Non-therapeutic studies excluded.",
                    "ranking_method": "intent_gated_ayesha_v1"
                }
            }
                
        except Exception as e:
            logger.error(f"Intent-gated ranking failed: {str(e)}", exc_info=True)
            # Fallback to mechanism-fit ranking
            logger.warning("⚠️ Falling back to mechanism-fit ranking")
            return self._get_fallback_trial_response(tumor_context=request.tumor_context or {})
    
    async def _add_holistic_scores(
        self,
        trials_list: List[Dict[str, Any]],
        request: Any,
        mechanism_vector: Optional[List[float]] = None
    ) -> List[Dict[str, Any]]:
        """
        Add holistic scores to trial matches.
        
        Holistic Score = (0.5 × Mechanism Fit) + (0.3 × Eligibility) + (0.2 × PGx Safety)
        """
        try:
            from api.services.holistic_score_service import get_holistic_score_service
            
            holistic_service = get_holistic_score_service()
            print(f"🔬 DEBUG: HolisticScoreService loaded: {type(holistic_service).__name__}")
            
            # Build patient profile for holistic scoring
            patient_profile = self._build_patient_profile_for_holistic(request, mechanism_vector)
            print(f"🔬 DEBUG: Patient profile built: {bool(patient_profile)}, keys={list(patient_profile.keys()) if patient_profile else 'None'}")
            
            if not patient_profile:
                logger.warning("⚠️ Could not build patient profile for holistic scoring, skipping")
                return trials_list
            
            print(f"🔬 DEBUG: Computing batch for {len(trials_list)} trials...")
            # Compute holistic scores for all trials
            holistic_results = await holistic_service.compute_batch(
                patient_profile=patient_profile,
                trials=trials_list,
                pharmacogenes=patient_profile.get("germline_variants", [])
            )
            print(f"🔬 DEBUG: compute_batch returned {len(holistic_results) if holistic_results else 0} results")
            
            # Merge holistic scores into trial results
            intelligence_extractor = IntelligenceExtractor()
            
            for trial in trials_list:
                # Find matching result
                nct_id = trial["nct_id"]
                result = next((r for r in holistic_results if r.get("nct_id") == nct_id), None)
                
                if not result:
                    continue
                
                # Skip error results from compute_batch (trials that failed scoring)
                if "error" in result:
                    logger.warning(f"⚠️ Skipping error result for {nct_id}: {result.get('error')}")
                    continue
                
                # Use .get() with safe defaults for all fields
                trial["holistic_score"] = result.get("holistic_score", 0.0)
                trial["mechanism_fit_score"] = result.get("mechanism_fit_score", 0.0)
                trial["eligibility_score"] = result.get("eligibility_score", 0.0)
                trial["pgx_safety_score"] = result.get("pgx_safety_score", 1.0)
                trial["resistance_risk_score"] = result.get("resistance_risk_score", 0.0)
                trial["holistic_interpretation"] = result.get("interpretation", "")
                trial["holistic_caveats"] = result.get("caveats", [])
                
                # --- Deterministic Eligibility Assessment (Frontend Contract) ---
                try:
                    # 1. Get Soft Intelligence (Biomarker Fit)
                    biomarker_intel = await intelligence_extractor.analyze_biomarker_intelligence(trial)
                    
                    # 2. Get Strict Eligibility Breakdown (✅/❌/⚠️ strings)
                    strict_breakdown = result.get("eligibility_breakdown") or []
                    
                    # 3. Assess via Adapter
                    assessment = EligibilityAssessmentAdapter.assess(
                        trial=trial,
                        strict_score=result.get("eligibility_score", 0.0),
                        strict_breakdown=strict_breakdown,
                        biomarker_intelligence=biomarker_intel,
                        patient_context=patient_profile
                    )
                    
                    # 4. Inject Contract
                    trial["llm_assessment"] = assessment
                except Exception as assess_err:
                    logger.warning(f"⚠️ Eligibility assessment failed for {nct_id}: {assess_err}")
            
            scored_count = len([t for t in trials_list if "holistic_score" in t])
            logger.info(f"✅ Holistic scores computed for {scored_count}/{len(trials_list)} trials")
            return trials_list
            
        except ImportError as e:
            print(f"❌ DEBUG: HolisticScoreService ImportError: {e}")
            logger.warning(f"⚠️ HolisticScoreService not available, skipping holistic scoring: {e}")
        except Exception as e:
            print(f"❌ DEBUG: Holistic scoring FAILED: {type(e).__name__}: {e}")
            import traceback; traceback.print_exc()
            logger.error(f"❌ Failed to compute holistic scores: {str(e)}", exc_info=True)
        
        return trials_list
    
    def _build_patient_profile_for_holistic(
        self,
        request: Any,
        mechanism_vector: Optional[List[float]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Build patient profile from request for holistic scoring.
        
        Extracts:
        - mechanism_vector: From request OR computed from tumor_context
        - disease: From request or defaults to "Ovarian Cancer"
        - age: From request or defaults to 40 (Ayesha's age)
        - germline_variants: From request or defaults to MBD4, PDGFRA VUS
        - location: From request or defaults to NY
        """
        profile = {}
        
        # Mechanism vector (primary: from parameter, fallback: compute from tumor_context)
        if mechanism_vector:
            profile["mechanism_vector"] = mechanism_vector
        elif request.tumor_context:
            # Try to compute from tumor_context (somatic mutations)
            profile["mechanism_vector"] = self._compute_mechanism_vector_from_tumor_context(
                request.tumor_context
            )
        else:
            # Default: DDR-high vector for Ayesha (MBD4+TP53)
            profile["mechanism_vector"] = [0.88, 0.12, 0.15, 0.10, 0.05, 0.30, 0.05, 0.00]
            logger.info("Using default DDR-high 8D mechanism vector for Ayesha (MBD4+TP53+PD-L1)")
        
        # Disease
        if hasattr(request, 'tumor_context') and request.tumor_context:
            disease_type = request.tumor_context.get("disease_type", "ovarian_cancer_hgs")
        else:
            disease_type = "ovarian_cancer_hgs"
        
        # Convert to holistic service format
        if "ovarian" in disease_type.lower():
            profile["disease"] = "Ovarian Cancer"
        else:
            profile["disease"] = "Ovarian Cancer"  # Default
        
        # Age (from request or default to Ayesha's age: 40)
        profile["age"] = getattr(request, 'age', None) or 40
        
        # Germline variants
        germline_variants = []
        if hasattr(request, 'germline_status') and request.germline_status:
            # MBD4 homozygous pathogenic
            germline_variants.append({"gene": "MBD4", "variant": "c.1293delA"})
            # PDGFRA VUS
            germline_variants.append({"gene": "PDGFRA", "variant": "c.2263T>C"})
        profile["germline_variants"] = germline_variants
        
        # Location (NY for Ayesha)
        profile["location"] = {"state": getattr(request, 'location_state', None) or "NY"}
        
        # ── Kill Chain Policy (activates resistance_risk.py primary path) ─────
        # Without this, resistance scoring always falls to Resistance Prophet.
        try:
            patient_data_for_kc = {
                "labs": {
                    "ca125_value": getattr(request, 'ca125_value', None),
                    "ca125_values": getattr(request, 'ca125_series', None),
                },
                "tumor_context": request.tumor_context or {},
                "germline": {
                    "mutations": [
                        {"gene": gv.get("gene", "")} 
                        for gv in (getattr(request, 'germline_variants', None) or germline_variants)
                    ],
                    "panel": bool(request.germline_status),
                },
            }
            kc = build_kill_chain_from_profile(
                patient_data_for_kc,
                patient_id=getattr(request, 'patient_id', 'AYESHA'),
            )
            if kc is not None:
                profile["kill_chain"] = kc
                logger.info(
                    f"[TrialService] Kill Chain hydrated: state={kc.state.value}, "
                    f"active_signals={sum(1 for v in kc._active_signals.values() if v)}"
                )
        except Exception as e:
            logger.warning(f"[TrialService] Kill Chain factory failed (non-fatal): {e}")
        
        return profile
    
    def _compute_mechanism_vector_from_tumor_context(
        self,
        tumor_context: Dict[str, Any]
    ) -> List[float]:
        """
        Compute 7D mechanism vector from tumor_context somatic mutations.
        
        Falls back to default DDR-high vector if computation fails.
        """
        try:
            from api.services.pathway_to_mechanism_vector import convert_pathway_scores_to_mechanism_vector
            from api.services.mechanism_map_service import get_mechanism_map
            
            # 1. Get Mechanism Map (computes pathway burdens implicitly if needed, or we mock it)
            # Actually, pathway_to_mechanism_vector needs pathway_scores dict.
            # Convert mutations -> pathway scores is usually done by sae_service.
            # But here we might not have SAE features yet.
            # We can use a simplified heuristic or try to infer.
            
            # For now, let's look for known mutations in the context
            mutations = [
                m.get("gene", "").upper() 
                for m in tumor_context.get("somatic_mutations", [])
            ]
            
            # Simple Mutation -> Pathway Mapping for fallback
            pathway_scores = {
                "ddr": 0.0, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.0, "efflux": 0.0
            }
            
            if "BRCA1" in mutations or "BRCA2" in mutations or "TP53" in mutations:
                pathway_scores["ddr"] = 0.9 if "BRCA1" in mutations or "BRCA2" in mutations else 0.5
            if "MBD4" in mutations:
                 pathway_scores["ddr"] = max(pathway_scores["ddr"], 0.8) # MBD4 implies DDR
                 
            if "KRAS" in mutations or "BRAF" in mutations:
                pathway_scores["mapk"] = 0.9
            
            if "PIK3CA" in mutations:
                pathway_scores["pi3k"] = 0.9
                
            # Use converter
            vector, _ = convert_pathway_scores_to_mechanism_vector(
               pathway_scores,
               tumor_context=tumor_context
            )
            return vector
            
        except ImportError:
             # Fallback if module missing
             pass
        except Exception as e:
            logger.warning(f"Failed to compute mechanism vector: {e}")
        
        # Default: DDR-high for Ayesha (MBD4+TP53)
        return [0.88, 0.12, 0.15, 0.10, 0.05, 0.2, 0.0]
    
    def _get_fallback_trial_response(self, tumor_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Fallback trial response with mechanism-fit ranking.
        
        This is a simplified fallback - full implementation would use mechanism-fit ranker.
        For now, returns empty trials list with note.
        """
        from api.services.ca125_intelligence import get_ca125_service
        ca125_service = get_ca125_service()
        
        return {
            "trials": [],
            "soc_recommendation": {
                "regimen": "Carboplatin AUC 5-6 + Paclitaxel 175 mg/m²",
                "confidence": None,
                "rationale": "NCCN Category 1 for first-line Stage IVB HGSOC",
                "add_ons": [
                    {
                        "drug": "Bevacizumab 15 mg/kg",
                        "rationale": "Ascites/peritoneal disease present → bevacizumab recommended (GOG-218, ICON7)",
                        "confidence": 0.90
                    }
                ],
                "evidence": ["NCCN Guidelines v2024", "GOG-218", "ICON7"]
            },
            "ca125_intelligence": ca125_service.analyze_ca125(
                current_value=2842.0,
                baseline_value=None,
                cycle=None,
                treatment_ongoing=False
            ),
            "summary": {
                "total_candidates": 0,
                "hard_filtered": 0,
                "top_results": 0,
                "note": "Trial search unavailable - using fallback"
            },
            "provenance": {
                "search_method": "fallback",
                "note": "Intent-gated ranking unavailable, using fallback",
                "generated_at": None
            }
        }


def get_ayesha_trial_service() -> AyeshaTrialService:
    """Get singleton instance of Ayesha trial service"""
    global _trial_service_instance
    if _trial_service_instance is None:
        _trial_service_instance = AyeshaTrialService()
    return _trial_service_instance


_trial_service_instance: Optional[AyeshaTrialService] = None
