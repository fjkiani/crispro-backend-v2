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
        from ...resistance_prophet_service import get_resistance_prophet_service
        from ...resistance_playbook_service import get_resistance_playbook_service
        from dataclasses import is_dataclass

        prophet = get_resistance_prophet_service()
        playbook = get_resistance_playbook_service()

        mutations = state.mutations
        disease = state.disease or 'ovarian'
        profile = state.patient_profile or {}

        # ── Run Resistance Prediction ──────────────────────────────────────
        # RES-E2E-B1 FIX: route through the real ResistanceProphetService.predict_resistance.
        # The previous calls (predict_platinum_resistance / predict_mm_resistance) do not
        # exist on the service — they raised AttributeError and left the upload E2E
        # resistance path dark. predict_resistance is the single production entry and
        # returns a serialized legacy dict (return_object=False) with risk_level,
        # signals_detected, provenance, etc.
        drug_class = (
            profile.get('current_drug_class')
            or profile.get('drug_class')
            or 'Platinum'  # ovarian default; upload path is platinum-centric
        )
        treatment_history = profile.get('prior_therapies') or []
        if isinstance(treatment_history, list):
            treatment_history = [
                t if isinstance(t, dict) else {'name': str(t)} for t in treatment_history
            ]
        else:
            treatment_history = []

        prediction = await prophet.predict_resistance(
            patient_id=state.patient_id,
            disease_type=disease,
            current_sae_features=profile.get('sae_features') or {},
            baseline_sae_features={},
            treatment_history=treatment_history,
            current_drug_class=drug_class,
            mutations=mutations,
            return_object=False,
            timing_context=profile.get('timing_context'),
            spine=profile.get('spine'),
            ctdna_tier=profile.get('ctdna_tier'),
        )
        if not isinstance(prediction, dict):
            # Defensive: predict_resistance(return_object=False) yields a serialized dict.
            if is_dataclass(prediction) and not isinstance(prediction, type):
                prediction = dataclass_to_dict(prediction)
            else:
                prediction = {'error': 'Unknown prediction format'}

        # ── Playbook: Next-line Options ────────────────────────────────────
        # RES-E2E FIX: harvest detected genes from BOTH driver_alerts (genomic
        # resistance drivers, e.g. NF1/CCNE1 — where predict_resistance actually
        # surfaces detected genes) AND detected pathway-level signals. The prior
        # logic only read signals_detected with a 'gene' key that the legacy
        # serializer does not emit, so detected_genes was always empty.
        detected_genes = prediction.get('detected_genes') or []
        if not detected_genes:
            seen = set()
            # 1) Genomic driver alerts (authoritative detected-gene source)
            for a in prediction.get('driver_alerts', []) or []:
                gene = (a or {}).get('gene')
                if gene and gene not in seen:
                    seen.add(gene)
                    detected_genes.append({
                        'gene': gene,
                        'mechanism': a.get('mechanism'),
                        'evidence_tier': a.get('evidence_tier'),
                        'source': 'driver_alert',
                    })
            # 2) Detected pathway-level signals (carry signaltype, not gene)
            for s in prediction.get('signals_detected', []) or []:
                if not s.get('detected', False):
                    continue
                gene = s.get('gene') or s.get('signaltype') or s.get('signal_type')
                if gene and gene not in seen:
                    seen.add(gene)
                    detected_genes.append({'gene': gene, 'source': 'signal'})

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
