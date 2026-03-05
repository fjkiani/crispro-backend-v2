"""
Trial Matching Runner — MOAT Orchestrator

Bridges the TrialMatchingAgent and converts its output to dict.
Extracted from Orchestrator._run_trial_matching_agent() (Feb 23 2026).
"""
import logging
from typing import Dict

logger = logging.getLogger(__name__)


async def run_trial_matching_agent(state) -> Dict:
    """
    Run the clinical trial matching agent.

    Args:
        state: PatientState

    Returns:
        Dict with matches, queries_used, trials_found, top_match, etc.
    """
    from ..trials import TrialMatchingAgent

    # ── Build Patient Profile ─────────────────────────────────────────────
    patient_profile = {
        'patient_id': state.patient_id,
        'disease': state.disease,
        'mutations': state.mutations,
        'germline_status': getattr(state, 'germline_status', None),
        'tumor_context': getattr(state, 'tumor_context', None)
    }

    # ── Build Biomarker Profile (if available) ────────────────────────────
    biomarker_profile = None
    if state.biomarker_profile:
        biomarker_profile = state.biomarker_profile if isinstance(state.biomarker_profile, dict) else {
            'tmb': getattr(state.biomarker_profile, 'tmb', {}),
            'msi': getattr(state.biomarker_profile, 'msi', {}),
            'hrd': getattr(state.biomarker_profile, 'hrd', {})
        }

    mechanism_vector = state.mechanism_vector if hasattr(state, 'mechanism_vector') else None

    # ── Run Agent ─────────────────────────────────────────────────────────
    agent = TrialMatchingAgent()
    result = await agent.match(
        patient_profile=patient_profile,
        biomarker_profile=biomarker_profile,
        mechanism_vector=mechanism_vector,
        max_results=10
    )

    # ── Convert TrialMatch objects to dicts ───────────────────────────────
    matches = [
        {
            'nct_id': match.nct_id,
            'title': match.title,
            'brief_summary': match.brief_summary,
            'phase': match.phase.value,
            'status': match.status.value,
            'mechanism_fit_score': match.mechanism_fit_score,
            'eligibility_score': match.eligibility_score,
            'combined_score': match.combined_score,
            'trial_moa': match.trial_moa.to_vector(),
            'mechanism_alignment': match.mechanism_alignment,
            'why_matched': match.why_matched,
            'url': match.url,
            'locations': match.locations,
            'contact': match.contact
        }
        for match in result.matches
    ]

    return {
        'matches': matches,
        'queries_used': result.queries_used,
        'trials_found': result.trials_found,
        'trials_ranked': result.trials_ranked,
        'top_match': {
            'nct_id': result.top_match.nct_id,
            'title': result.top_match.title,
            'combined_score': result.top_match.combined_score
        } if result.top_match else None,
        'search_time_ms': result.search_time_ms,
        'provenance': result.provenance
    }
