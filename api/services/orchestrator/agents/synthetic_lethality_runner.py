"""
Synthetic Lethality Runner — MOAT Orchestrator

Bridges SyntheticLethalityAgent and converts its dataclass output to dict.
Extracted from Orchestrator._run_synthetic_lethality_agent() and
_convert_sl_result_to_dict() (Feb 23 2026).
"""
import logging
from typing import Dict

from api.orchestrator_runtime import get_self_service_api_base

logger = logging.getLogger(__name__)


async def run_synthetic_lethality_agent(state) -> Dict:
    """
    Run the synthetic lethality & essentiality agent.

    Args:
        state: PatientState

    Returns:
        Dict with synthetic_lethality_detected, essentiality_scores,
        broken_pathways, recommended_drugs, etc.
    """
    from ...synthetic_lethality import (
        DepMapDataUnavailableError,
        SyntheticLethalityAgent,
        SyntheticLethalityRequest,
        MutationInput,
        SLOptions,
    )

    # ── Build Mutation Inputs ─────────────────────────────────────────────
    mutations = [
        MutationInput(
            gene=m.get('gene', ''),
            hgvs_p=m.get('hgvs_p'),
            hgvs_c=m.get('hgvs_c'),
            consequence=m.get('consequence'),
            chrom=m.get('chrom'),
            pos=m.get('pos'),
            ref=m.get('ref'),
            alt=m.get('alt')
        )
        for m in state.mutations
    ]

    request = SyntheticLethalityRequest(
        disease=state.disease or 'unknown',
        mutations=mutations,
        patient_id=getattr(state, 'patient_id', None),
        options=SLOptions(
            model_id='evo2_7b',
            include_explanations=True,
            explanation_audience='clinician'
        )
    )

    _sl_api_base = get_self_service_api_base()
    agent = SyntheticLethalityAgent(api_base=_sl_api_base)
    try:
        result = await agent.analyze(request)
    except DepMapDataUnavailableError as e:
        return {
            "patient_id": getattr(state, "patient_id", None),
            "disease": state.disease or "unknown",
            "gating": {},
            "evidence_matrix": None,
            "synthetic_lethality_detected": False,
            "double_hit_description": None,
            "essentiality_scores": [],
            "broken_pathways": [],
            "essential_pathways": [],
            "recommended_drugs": [],
            "suggested_therapy": None,
            "explanation": None,
            "calculation_time_ms": 0,
            "evo2_used": False,
            "provenance": {
                "status": "data_not_hydrated",
                "code": getattr(e, "code", "data_not_hydrated"),
                "message": str(e),
            },
            "sl_lane_skipped": True,
        }
    return _sl_result_to_dict(result)


def _sl_result_to_dict(result) -> Dict:
    """Convert SyntheticLethalityResult dataclass to a JSON-serializable dict."""
    prov = result.provenance or {}
    return {
        'patient_id': result.patient_id,
        'disease': result.disease,
        'gating': getattr(result, 'gating', None) or {},
        'evidence_matrix': prov.get('evidence_matrix'),
        'synthetic_lethality_detected': result.synthetic_lethality_detected,
        'double_hit_description': result.double_hit_description,
        'essentiality_scores': [
            {
                'gene': s.gene,
                'essentiality_score': s.essentiality_score,
                'essentiality_level': s.essentiality_level.value,
                'sequence_disruption': s.sequence_disruption,
                'pathway_impact': s.pathway_impact,
                'functional_consequence': s.functional_consequence,
                'flags': s.flags,
                'confidence': s.confidence
            }
            for s in result.essentiality_scores
        ],
        'broken_pathways': [
            {
                'pathway_name': p.pathway_name,
                'pathway_id': p.pathway_id,
                'status': p.status.value,
                'genes_affected': p.genes_affected,
                'disruption_score': p.disruption_score,
                'description': p.description
            }
            for p in result.broken_pathways
        ],
        'essential_pathways': [
            {
                'pathway_name': p.pathway_name,
                'pathway_id': p.pathway_id,
                'status': p.status.value,
                'description': p.description
            }
            for p in result.essential_pathways
        ],
        'recommended_drugs': [
            {
                'drug_name': d.drug_name,
                'drug_class': d.drug_class,
                'target_pathway': d.target_pathway,
                'confidence': d.confidence,
                'mechanism': d.mechanism,
                'fda_approved': d.fda_approved,
                'evidence_tier': d.evidence_tier,
                'rationale': d.rationale,
                'matrix_axis': getattr(d, 'matrix_axis', None),
                'override_reason': getattr(d, 'override_reason', None),
            }
            for d in result.recommended_drugs
        ],
        'suggested_therapy': result.suggested_therapy,
        'explanation': {
            'audience': result.explanation.audience,
            'summary': result.explanation.summary,
            'full_explanation': result.explanation.full_explanation,
            'key_points': result.explanation.key_points
        } if result.explanation else None,
        'calculation_time_ms': result.calculation_time_ms,
        'evo2_used': result.evo2_used,
        'provenance': result.provenance
    }
