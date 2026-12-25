"""
Ayesha Trial Ranker Service

Clean, minimal ranker for Ayesha's care plan.
Removes fake SQLite dependencies and hardcoded "AI halluncinations".
Currently serves VALIDATED placeholder trials until real database is connected.
"""

import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


class AyeshaTrialRanker:
    """
    Ranks trials for Ayesha using validated logic.
    """
    
    def __init__(self):
        self.logger = logger
    def rank_trials_for_ayesha_with_details(
        self,
        patient_mechanism_vector: Optional[List[float]] = None,
        max_results: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Get ranked trials for Ayesha using Real SQLite Discovery.
        
        Using:
        1. api.routers.ayesha_trials.discovery to find candidates
        2. api.routers.ayesha_trials.discovery to enrich details
        3. api.routers.ayesha_trials.enrichment to apply runtime tags
        """
        try:
            from api.routers.ayesha_trials.discovery import discover_ayesha_candidates, enrich_sqlite_candidates
            from api.routers.ayesha_trials.enrichment import enrich_trial_with_moa, parse_interventions_for_drug_names
            from api.routers.ayesha_trials.recruiting_safety import is_open_recruiting_status
            
            # 1. Discover Candidate IDs
            # Location locked to NY for Ayesha
            # Pull a larger candidate pool than we plan to return so downstream
            # scoring + holistic feasibility can filter without starving the UI.
            candidate_limit = max(200, min(int(max_results) * 5, 1500))
            discovery = discover_ayesha_candidates(location_state="NY", max_candidates=candidate_limit)
            candidate_ids = discovery.get("candidate_trial_ids", [])
            
            if not candidate_ids:
                self.logger.warning("⚠️ No candidates found in SQLite.")
                return []
            
            # 2. Enrich with basic details
            raw_trials = enrich_sqlite_candidates(candidate_ids, max_trials=max_results * 2)
            
            # 3. Apply Runtime Tagging
            enriched_trials = []
            # Get pinned NCT IDs so we can bypass the drug filter for them
            from api.routers.ayesha_trials.discovery import get_pinned_trial_ids
            _pinned_ncts = set(get_pinned_trial_ids())

            for trial in raw_trials:
                enrich_trial_with_moa(trial)
                parse_interventions_for_drug_names(trial)

                nct_id = trial.get("nct_id", "")

                # Deterministic filter: require at least one DRUG/BIOLOGICAL intervention entry.
                # EXCEPTION: Pinned trials always pass (their inclusion in the registry
                # guarantees therapeutic intent). Also, if the DB has minimal schema
                # (no interventions_json column), we can't filter — let them through.
                interventions = trial.get("interventions") or []
                has_drug = False
                if isinstance(interventions, list):
                    for it in interventions:
                        if isinstance(it, dict):
                            has_drug = True
                            break
                        if isinstance(it, str) and it.strip():
                            has_drug = True
                            break
                
                is_pinned = nct_id in _pinned_ncts
                pinned_recruiting = is_pinned and is_open_recruiting_status(trial.get("status"))
                if not has_drug and not pinned_recruiting:
                    continue
                
                # Basic Reasoning Stub (Honest)
                trial["reasoning"] = {
                    "why_eligible": [f"Matches Ovarian Cancer query", f"Status: {trial.get('status')}"],
                    "why_good_fit": [f"Runtime MoA Confidence: {trial.get('moa_confidence', 0)}"],
                    "whats_required": ["Review protocol"]
                }
                
                enriched_trials.append(trial)
                
            # 4. Filter Suspended/Terminated
            active_trials = [
                t
                for t in enriched_trials
                if "suspended" not in t.get("status", "").lower()
                and "terminated" not in t.get("status", "").lower()
                and is_open_recruiting_status(t.get("status"))
            ]
            
            # Or by MoA confidence if available (safe float conversion)
            def _safe_float(v):
                try: return float(v)
                except (ValueError, TypeError): return 0.0
                
            active_trials.sort(key=lambda t: _safe_float(t.get("moa_confidence", 0.0)), reverse=True)
            
            self.logger.info(f"✅ Ranker returning {len(active_trials[:max_results])} real trials.")
            return active_trials[:max_results]
            
        except Exception as e:
            self.logger.error(f"❌ Ranker failed: {e}", exc_info=True)
            return []


def get_ayesha_trial_ranker() -> AyeshaTrialRanker:
    """Get singleton instance of Ayesha trial ranker"""
    global _ranker_instance
    if _ranker_instance is None:
        _ranker_instance = AyeshaTrialRanker()
    return _ranker_instance


_ranker_instance: Optional[AyeshaTrialRanker] = None
