"""
Monitoring Agent — MOAT Orchestrator

Builds monitoring protocol based on risk level and biomarker profile.
Extracted from Orchestrator._run_monitoring_agent() (Feb 23 2026).
"""
import logging
from datetime import datetime
from typing import Dict

logger = logging.getLogger(__name__)


async def run_monitoring_agent(state) -> Dict:
    """
    Run the monitoring setup agent.

    Args:
        state: PatientState

    Returns:
        Dict with frequency, biomarkers, imaging, escalation_thresholds
    """
    execution = state.start_agent('monitoring')

    try:
        resistance = state.resistance_prediction or {}
        biomarker_profile = state.biomarker_profile or {}
        risk_level = resistance.get('risk_level', 'LOW')
        disease = state.disease or 'unknown'

        # ── Disease-specific Primary Biomarker ────────────────────────────
        primary_biomarker = 'CA-125'
        if 'prostate' in disease.lower():
            primary_biomarker = 'PSA'
        elif 'colorectal' in disease.lower() or 'colon' in disease.lower():
            primary_biomarker = 'CEA'
        elif 'breast' in disease.lower():
            primary_biomarker = 'CA 15-3'

        # ── Monitoring Frequency ──────────────────────────────────────────
        if risk_level == 'HIGH' or biomarker_profile.get('tmb', {}).get('classification') == 'TMB-H':
            frequency = 'weekly'
            biomarkers = [primary_biomarker, 'ctDNA', 'LDH']
            imaging_frequency = 'CT every 2 months'
        elif risk_level == 'MEDIUM' or biomarker_profile.get('hrd', {}).get('status') == 'HRD+':
            frequency = 'biweekly'
            biomarkers = [primary_biomarker, 'ctDNA']
            imaging_frequency = 'CT every 3 months'
        else:
            frequency = 'monthly'
            biomarkers = [primary_biomarker]
            imaging_frequency = 'CT every 6 months'

        # ── Escalation Thresholds ─────────────────────────────────────────
        escalation_thresholds = {
            'biomarker_rise_percent': 25 if risk_level == 'HIGH' else 50,
            'new_lesion': True,
            'symptom_worsening': True,
            'performance_status_drop': True
        }

        # ── ctDNA (TMB-H or high risk) ────────────────────────────────────
        ctdna_config = {}
        if biomarker_profile.get('tmb', {}).get('classification') == 'TMB-H' or risk_level == 'HIGH':
            ctdna_config = {
                'enabled': True,
                'frequency': 'monthly',
                'target_mutations': [m.get('gene') for m in state.mutations[:5] if m.get('gene')]
            }

        result = {
            'frequency': frequency,
            'biomarkers': biomarkers,
            'primary_biomarker': primary_biomarker,
            'imaging': imaging_frequency,
            'alerts_enabled': True,
            'escalation_thresholds': escalation_thresholds,
            'ctdna_monitoring': ctdna_config,
            'risk_level': risk_level,
            'provenance': {
                'configured_at': datetime.utcnow().isoformat(),
                'based_on': {
                    'resistance_risk': risk_level,
                    'tmb_status': biomarker_profile.get('tmb', {}).get('classification', 'TMB-L'),
                    'hrd_status': biomarker_profile.get('hrd', {}).get('status', 'HRD-')
                }
            }
        }

        execution.complete(result)
        return result

    except Exception as e:
        execution.fail(str(e))
        logger.error(f"Monitoring configuration failed: {e}")
        return {
            'frequency': 'monthly',
            'biomarkers': ['CA-125'],
            'imaging': 'CT every 6 months',
            'alerts_enabled': True,
            'escalation_thresholds': {'biomarker_rise_percent': 50, 'new_lesion': True},
            'error': str(e)
        }
