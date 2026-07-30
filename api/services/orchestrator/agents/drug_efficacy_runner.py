"""
Drug Efficacy Runner — MOAT Orchestrator

Bridges the EfficacyOrchestrator service for drug ranking + mechanism vector extraction.
Extracted from Orchestrator._run_drug_efficacy_agent() (Feb 23 2026).
"""
import logging
from typing import Dict

logger = logging.getLogger(__name__)


async def run_drug_efficacy_agent(state, api_base: str = "http://127.0.0.1:8000") -> Dict:
    """
    Run the drug efficacy ranking agent.

    Args:
        state: PatientState
        api_base: Base URL for the Evo2 efficacy API

    Returns:
        Dict with ranked_drugs, mechanism_vector, evidence_tier, run_signature, provenance
    """
    from ..efficacy_orchestrator import EfficacyOrchestrator, EfficacyRequest

    # ── Build Mutation List ───────────────────────────────────────────────
    mutations = []
    for m in state.mutations:
        mut_dict = {k: v for k, v in {
            'gene': m.get('gene', ''),
            'hgvs_p': m.get('hgvs_p'),
            'hgvs_c': m.get('hgvs_c'),
            'chrom': m.get('chrom'),
            'pos': m.get('pos'),
            'ref': m.get('ref'),
            'alt': m.get('alt'),
            'consequence': m.get('consequence')
        }.items() if v is not None}
        mutations.append(mut_dict)

    # ── Build Request ─────────────────────────────────────────────────────
    request = EfficacyRequest(
        mutations=mutations,
        disease=state.disease or 'unknown',
        model_id='evo2_7b',
        options={'adaptive': True, 'ensemble': True},
        api_base=api_base
    )

    orchestrator = EfficacyOrchestrator()
    response = await orchestrator.predict(request)

    # ── Extract Mechanism Vector ──────────────────────────────────────────
    mechanism_vector = [0.0] * 7
    pathway_scores = response.provenance.get('confidence_breakdown', {}).get('pathway_disruption', {})
    if pathway_scores:
        pathway_mapping = {'ddr': 0, 'ras_mapk': 1, 'pi3k': 2, 'vegf': 3, 'her2': 4, 'io': 5, 'efflux': 6}
        for pathway, score in pathway_scores.items():
            idx = pathway_mapping.get(pathway.lower())
            if idx is not None:
                mechanism_vector[idx] = float(score)

    # ── Build Ranked Drug List ────────────────────────────────────────────
    ranked_drugs = sorted([
        {
            'drug_name': drug.get('name', ''),
            'moa': drug.get('moa', ''),
            'efficacy_score': drug.get('efficacy_score', 0.0),
            'confidence': drug.get('confidence', 0.0),
            'evidence_tier': drug.get('evidence_tier', 'insufficient'),
            'badges': drug.get('badges', []),
            'rationale': drug.get('rationale', [])
        }
        for drug in response.drugs
    ], key=lambda x: x['efficacy_score'], reverse=True)

    return {
        'ranked_drugs': ranked_drugs,
        'mechanism_vector': mechanism_vector,
        'evidence_tier': response.evidence_tier,
        'run_signature': response.run_signature,
        'provenance': response.provenance
    }
