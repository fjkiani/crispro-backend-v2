"""
Resistance Agent — MOAT Orchestrator

Bridges ResistanceProphetService + ResistancePlaybookService.
Extracted from Orchestrator._run_resistance_agent() (Feb 23 2026).
"""
import logging
from typing import Dict

logger = logging.getLogger(__name__)


async def run_resistance_agent(state) -> Dict:
    """
    Run the resistance prediction agent.

    Args:
        state: PatientState

    Returns:
        Dict with risk_level, signals_detected, detected_genes, next_line_options
    """
    from ..utils.serialization import dataclass_to_dict

    execution = state.start_agent('resistance')

    try:
        from ..resistance_prophet_service import get_resistance_prophet_service
        from ..resistance_playbook_service import get_resistance_playbook_service
        from dataclasses import is_dataclass

        prophet = get_resistance_prophet_service()
        playbook = get_resistance_playbook_service()

        mutations = state.mutations
        disease = state.disease or 'ovarian'
        profile = state.patient_profile or {}

        # ── Run Resistance Prediction ──────────────────────────────────────
        if disease in ['myeloma', 'mm']:
            prediction_obj = await prophet.predict_mm_resistance(
                mutations=mutations,
                drug_class=profile.get('current_drug_class'),
                treatment_line=profile.get('treatment_line', 1),
                prior_therapies=profile.get('prior_therapies'),
                cytogenetics=profile.get('cytogenetics')
            )
        else:
            prediction_obj = await prophet.predict_platinum_resistance(
                mutations=mutations
            )

        # Normalize output to dict
        if is_dataclass(prediction_obj) and not isinstance(prediction_obj, type):
            prediction = dataclass_to_dict(prediction_obj)
        elif isinstance(prediction_obj, dict):
            prediction = prediction_obj
        else:
            prediction = {'error': 'Unknown prediction format'}

        # ── Playbook: Next-line Options ────────────────────────────────────
        detected_genes = prediction.get('detected_genes', [])
        if not detected_genes and prediction.get('signals_detected'):
            detected_genes = [
                {'gene': s.get('gene') or s.get('signal_type', 'UNKNOWN')}
                for s in prediction.get('signals_detected', [])
                if s.get('detected', True)
            ]

        if detected_genes:
            try:
                next_line = await playbook.get_next_line_options(
                    disease=disease,
                    detected_resistance=[g.get('gene', 'UNKNOWN') for g in detected_genes],
                    current_regimen=profile.get('current_regimen'),
                    treatment_line=profile.get('treatment_line', 1),
                    cytogenetics=profile.get('cytogenetics'),
                    prior_therapies=profile.get('prior_therapies')
                )
                prediction['next_line_options'] = next_line
            except Exception as e:
                logger.warning(f"Playbook lookup failed: {e}")

        prediction['detected_genes'] = detected_genes

        execution.complete({
            'risk_level': prediction.get('risk_level'),
            'genes_detected': len(detected_genes)
        })
        return prediction

    except Exception as e:
        execution.fail(str(e))
        raise
