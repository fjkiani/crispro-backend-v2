"""
Ayesha Trials Router - Trial Data Enrichment

Functions for enriching trial data with MoA vectors, drug names, and holistic scores.
Uses both Manual Intelligence (Zo's Reviews) and Dynamic Runtime Tagging.
"""
from typing import Dict, List, Any
import logging
from api.services.holistic_score_service import get_holistic_score_service
from api.services.trial_data_enricher import extract_moa_vector_for_trial
from api.services.mechanism_fit_ranker import PATHWAYS_7D  # canonical 7D axis ordering

logger = logging.getLogger(__name__)

def parse_interventions_for_drug_names(trial: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Parse interventions_json and extract drug names from trial data.
    Uses trial_data_enricher logic implicitly via structure, but this helper works on dictionaries directly.
    """
    # Logic copied from original but simplified since trial_data_enricher handles heavy lifting
    # We still need this to structure the 'interventions' field for the frontend/reasoning
    import json
    
    interventions = []
    
    # Try to get from interventions_json (SQLite column)
    interventions_json = trial.get("interventions_json")
    if interventions_json:
        try:
            interventions_data = json.loads(interventions_json) if isinstance(interventions_json, str) else interventions_json
            
            # Normalize to list
            if isinstance(interventions_data, dict):
                interventions_data = [interventions_data]
            
            if isinstance(interventions_data, list):
                for intervention in interventions_data:
                    if isinstance(intervention, dict):
                        name = intervention.get("name") or intervention.get("intervention_name") or ""
                        itype = intervention.get("type") or intervention.get("intervention_type") or ""
                        
                        if itype.upper() in ["DRUG", "BIOLOGICAL", "BIOLOGICAL/VACCINE"]:
                            drug_names = []
                            if name: drug_names.append(name.lower().strip())
                            if "other_name" in intervention:
                                drug_names.append(intervention["other_name"].lower().strip())
                            
                            if drug_names:
                                interventions.append({
                                    "name": name,
                                    "type": itype,
                                    "drug_names": list(set(drug_names))
                                })
        except Exception as e:
            logger.warning(f"Failed to parse interventions for {trial.get('nct_id', 'unknown')}: {e}")

    # Fallback to existing list if parsed failed or empty
    if not interventions and isinstance(trial.get("interventions"), list):
         # Already parsed or simple list
         interventions = trial.get("interventions")

    trial["interventions"] = interventions
    return interventions


def enrich_trial_with_moa(trial: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich trial with MoA vector.
    
    Strategy:
    1. Check Manual Intelligence / Offline Cache (via trial_data_enricher).
    2. Fallback to Runtime Keyword Matching (via trial_data_enricher).
    
    This ensures "Zo's" manual tags are preserved while avoiding "Empty Vector" slop for new trials.
    """
    # Extract utilizing the robust service
    vector, metadata = extract_moa_vector_for_trial(
        trial, 
        allow_runtime_keyword_fallback=True
    )
    
    if vector:
        trial["moa_vector"] = vector
        trial["moa_confidence"] = metadata.get("confidence", 0.7 if metadata.get("source") == "runtime_keyword_matching" else 0.95)
        trial["moa_source"] = metadata.get("source", "unknown")
        src = str(trial["moa_source"]).lower()
        trial["moa_vector_status"] = "proxy" if src in ("runtime_keyword_matching", "keyword", "heuristic") else "real"
        
        # If manually reviewed, bump confidence
        if "manual_intelligence_report" in str(metadata):
             trial["moa_confidence"] = 0.99
    else:
        # Honest missing MoA — do NOT inject all-zero vectors (Manager 27dd7e11).
        trial.pop("moa_vector", None)
        trial["moa_confidence"] = 0.0
        trial["moa_source"] = "none"
        trial["moa_vector_status"] = "missing"

    return trial


async def compute_holistic_scores_for_trials(
    trials: List[Dict[str, Any]],
    patient_profile: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """
    Compute holistic scores using the standard service.
    NOTE: The underlying HolisticScoreService uses 4 components (Mechanism, Eligibility, PGx, Resistance)
    with manager-approved weights. This function attaches the full breakdown for "honest UI".
    """
    if not trials:
        return []
        
    holistic_service = get_holistic_score_service()
    
    # Enrich trials first
    enriched_trials = []
    for trial in trials:
        # 1. MoA Enrichment (Real + Fallback)
        enrich_trial_with_moa(trial)
        # 2. Drug Name Parsing
        parse_interventions_for_drug_names(trial)
        enriched_trials.append(trial)
        
    # Prepare patient profile for scoring
    # Ensure pharmacogenes are passed correctly
    pharmacogenes = patient_profile.get("germline_variants", [])
    
    # Compute in batch (more efficient if service supports it, but loop is safer for error handling)
    scored_trials = []
    
    for trial in enriched_trials:
        try:
            holistic_patient_profile = {
                "patient_id": patient_profile.get("patient_id") or "ANON",
                "mechanism_vector": patient_profile.get("mechanism_vector") or patient_profile.get("sae_mechanism_vector"),
                "disease": patient_profile.get("disease", "ovarian cancer"),
                "age": patient_profile.get("age"),
                "mutations": patient_profile.get("mutations", []),
                "germline_variants": pharmacogenes,
                "location": {"state": patient_profile.get("location_state", "NY")} if patient_profile.get("location_state") else None,
                # Optional but important: enables resistance-risk term in the holistic score.
                "sae_features": patient_profile.get("sae_features"),
                # Kill Chain policy — passed through when ca125_history was provided in the request.
                # holistic_score_service._compute_resistance_risk reads this and bypasses SAE path.
                "kill_chain": patient_profile.get("kill_chain"),
            }


            # Explicitly extract drug for PGx
            drug_name = None
            if trial.get("interventions"):
                # Grab first drug name for now - could be improved to check all
                first_int = trial["interventions"][0]
                if isinstance(first_int, dict) and first_int.get("drug_names"):
                     drug_name = first_int["drug_names"][0]
            
            result = await holistic_service.compute_holistic_score(
                patient_profile=holistic_patient_profile,
                trial=trial,
                pharmacogenes=pharmacogenes,
                drug=drug_name
            )
            
            # Attach results
            trial["holistic_score"] = result.holistic_score
            trial["holistic_interpretation"] = result.interpretation
            trial["holistic_recommendation"] = result.recommendation
            trial["holistic_caveats"] = result.caveats
            trial["holistic_weights"] = result.weights
            trial["holistic_provenance"] = result.provenance
            
            # Components
            trial["mechanism_fit_score"] = result.mechanism_fit_score
            trial["eligibility_score"] = result.eligibility_score
            trial["pgx_safety_score"] = result.pgx_safety_score
            trial["resistance_risk_score"] = result.resistance_risk_score
            # Provenance + default flag from Kill Chain / SAE / fallback
            trial["resistance_risk_provenance"] = result.resistance_risk_provenance or {
                "source": "default", "ruo": True,
                "note": "Neutral placeholder; kill chain not attached"
            }
            # Explicit semantic fields (manager-requested split)
            trial["resistance_risk_policy_ran"] = result.resistance_risk_policy_ran
            trial["resistance_risk_conclusion_is_default"] = result.resistance_risk_conclusion_is_default
            trial["pgx_details"] = result.pgx_details
            trial["mechanism_alignment"] = result.mechanism_alignment
            trial["eligibility_breakdown"] = result.eligibility_breakdown

            
            scored_trials.append(trial)
            
        except Exception as e:
            logger.error(f"Holistic score computation failed for {trial.get('nct_id')}: {e}")
            scored_trials.append(trial) # Keep trial even if scoring fails
            
    # Sort
    scored_trials.sort(key=lambda x: x.get("holistic_score", 0.0) or 0.0, reverse=True)
    
    return scored_trials

def get_trial_moa_vectors():
    """Deprecated - vector loading is handled by trial_data_enricher."""
    return {} 
