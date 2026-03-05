"""
Care Plan Builder — MOAT Orchestrator

Assembles the final care plan from all PatientState outputs.
Extracted from Orchestrator._run_care_plan_agent() (Feb 23 2026).

This is the most complex extration — it touches every field of PatientState.
"""
import logging
from datetime import datetime
from typing import Dict

logger = logging.getLogger(__name__)


async def run_care_plan_agent(state) -> Dict:
    """
    Build the complete care plan from all PatientState outputs.

    Args:
        state: PatientState (fully populated by all preceding phases)

    Returns:
        Dict with executive_summary, sections, alerts, provenance
    """
    execution = state.start_agent('care_plan')

    try:
        generated_at = datetime.utcnow().isoformat()

        # ── Executive Summary ─────────────────────────────────────────────
        executive_summary = {
            'patient_id': state.patient_id,
            'disease': state.disease or 'unknown',
            'mutation_count': len(state.mutations),
            'top_mutations': [
                {'gene': m.get('gene'), 'hgvs_p': m.get('hgvs_p')}
                for m in state.mutations[:5]
            ] if state.mutations else [],
            'biomarker_summary': {
                'tmb': state.biomarker_profile.get('tmb', {}).get('classification', 'TMB-L') if state.biomarker_profile else 'TMB-L',
                'msi': state.biomarker_profile.get('msi', {}).get('status', 'MSS') if state.biomarker_profile else 'MSS',
                'hrd': state.biomarker_profile.get('hrd', {}).get('status', 'HRD-') if state.biomarker_profile else 'HRD-',
                'io_eligible': state.biomarker_profile.get('io_eligible', False) if state.biomarker_profile else False,
                'parp_eligible': state.biomarker_profile.get('parp_eligible', False) if state.biomarker_profile else False
            } if state.biomarker_profile else {},
            'top_drug': state.drug_ranking[0] if (state.drug_ranking and len(state.drug_ranking) > 0) else None,
            'trial_count': len(state.trial_matches) if state.trial_matches else 0,
            'risk_level': state.resistance_prediction.get('risk_level', 'LOW') if state.resistance_prediction else 'LOW'
        }

        # ── Care Plan Sections (ordered) ──────────────────────────────────
        sections = []

        sections.append({
            'title': 'Patient Summary',
            'order': 1,
            'content': {
                'patient_id': state.patient_id,
                'disease': state.disease,
                'mutations': {
                    'count': len(state.mutations),
                    'list': state.mutations[:10]
                },
                'biomarkers': state.biomarker_profile
            }
        })

        if state.biomarker_profile:
            sections.append({
                'title': 'Genomic Biomarkers',
                'order': 2,
                'content': state.biomarker_profile
            })

        if state.resistance_prediction:
            sections.append({
                'title': 'Resistance Assessment',
                'order': 3,
                'content': state.resistance_prediction
            })

        if state.drug_ranking:
            sections.append({
                'title': 'Drug Recommendations',
                'order': 4,
                'content': {
                    'ranked_drugs': state.drug_ranking[:10],
                    'total_drugs': len(state.drug_ranking),
                    'mechanism_vector': state.mechanism_vector
                }
            })

        if state.synthetic_lethality_result:
            sections.append({
                'title': 'Synthetic Lethality Analysis',
                'order': 5,
                'content': {
                    'synthetic_lethality_detected': state.synthetic_lethality_result.get('synthetic_lethality_detected', False),
                    'recommended_drugs': state.synthetic_lethality_result.get('recommended_drugs', [])[:5],
                    'broken_pathways': state.synthetic_lethality_result.get('broken_pathways', [])
                }
            })

        if state.trial_matches:
            sections.append({
                'title': 'Clinical Trial Options',
                'order': 6,
                'content': {
                    'matches': state.trial_matches[:10],
                    'total_matches': len(state.trial_matches)
                }
            })

        if state.nutrition_plan:
            sections.append({
                'title': 'Nutrition & Supportive Care',
                'order': 7,
                'content': state.nutrition_plan
            })

        if state.monitoring_config:
            sections.append({
                'title': 'Monitoring Plan',
                'order': 8,
                'content': state.monitoring_config
            })

        # ── Final Care Plan ───────────────────────────────────────────────
        care_plan = {
            'patient_id': state.patient_id,
            'disease': state.disease,
            'generated_at': generated_at,
            'executive_summary': executive_summary,
            'sections': sections,
            'alerts': [a.to_dict() for a in state.alerts],
            'provenance': {
                'pipeline_version': '2.0',
                'generated_by': 'MOAT Orchestrator v2 (modular)',
                'agents_executed': [ex.agent_name for ex in state.agent_executions],
                'execution_time_ms': sum(ex.duration_ms or 0 for ex in state.agent_executions),
                'data_quality_flags': state.data_quality_flags
            }
        }

        execution.complete(care_plan)
        return care_plan

    except Exception as e:
        execution.fail(str(e))
        logger.error(f"Care plan generation failed: {e}")
        return {
            'patient_id': state.patient_id,
            'disease': state.disease,
            'generated_at': datetime.utcnow().isoformat(),
            'error': str(e),
            'sections': []
        }
