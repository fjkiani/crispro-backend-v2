"""
Biomarker Agent — MOAT Orchestrator

Computes TMB, MSI, and HRD status from a patient mutation list.
Extracted from Orchestrator._run_biomarker_agent() (Feb 23 2026).
"""
import logging
from datetime import datetime
from typing import Dict

logger = logging.getLogger(__name__)


async def run_biomarker_agent(state) -> Dict:
    """
    Run the biomarker calculation agent.

    Args:
        state: PatientState — provides state.mutations and state.disease

    Returns:
        Dict with tmb, msi, hrd, io_eligible, parp_eligible, provenance
    """
    execution = state.start_agent('biomarker')

    try:
        mutations = state.mutations

        # ── STRIC ZETA DOCTRINE: No hallucinating biomarkers ──────────────────
        # TMB and HRD require dedicated assays (e.g., FoundationOne, Myriad).
        # We will not guess them by dividing 3 prompt mutations by 38.0 Mb.
        
        patient_profile = getattr(state, 'patient_profile', {}) or {}
        tumor_context = patient_profile.get('tumor_context', {})
        
        # ── TMB ───────────────────────────────────────────────────────────
        tmb_value = tumor_context.get('tmb_score')
        tmb_classification = 'UNAVAILABLE (Requires Large Panel NGS)'
        if tmb_value is not None:
            tmb_classification = 'TMB-H' if tmb_value >= 10 else ('TMB-M' if tmb_value >= 5 else 'TMB-L')
        else:
            tmb_value = 0.0
            
        # ── MSI (dMMR gene panel, includes EPCAM) ─────────────────────────
        dmmr_genes = {'MLH1', 'MSH2', 'MSH6', 'PMS2', 'EPCAM'}
        mutated_dmmr = [m['gene'] for m in mutations if m.get('gene', '').upper() in dmmr_genes]
        msi_status = 'MSI-H' if (len(mutated_dmmr) >= 2 or any(
            m.get('consequence', '').lower() in ['frameshift', 'nonsense', 'splice']
            for m in mutations if m.get('gene', '').upper() in dmmr_genes
        )) else 'MSS'

        # ── HRD ───────────────────────────────────────────────────────────
        hrd_score = tumor_context.get('hrd_score')
        hrd_status = 'UNAVAILABLE (Requires HRD Assay)'
        if hrd_score is not None:
            hrd_status = 'HRD+' if hrd_score >= 42 else 'HRD-'
            
        # ── Eligibility Flags ─────────────────────────────────────────────
        io_eligible = (tmb_value >= 10) or (msi_status == 'MSI-H')
        parp_eligible = (hrd_status == 'HRD+') or any(
            m.get('gene', '').upper() in {'BRCA1', 'BRCA2'}
            for m in mutations
        )

        result = {
            'tmb': {
                'value': round(tmb_value, 2),
                'classification': tmb_classification,
                'threshold_used': 10.0,
                'method': 'clinical_assay_direct' if tmb_value > 0 else 'none'
            },
            'msi': {
                'status': msi_status,
                'dmmr_genes_mutated': mutated_dmmr,
                'method': 'gene_panel_with_impact',
                'confidence': 'high' if len(mutated_dmmr) >= 2 else 'moderate'
            },
            'hrd': {
                'status': hrd_status,
                'score': hrd_score,
                'method': 'clinical_assay_direct' if hrd_score is not None else 'none',
                'confidence': 'high' if hrd_score is not None else 'none'
            },
            'io_eligible': io_eligible,
            'parp_eligible': parp_eligible,
            'provenance': {
                'calculation_method': 'enhanced_gene_panel',
                'timestamp': datetime.utcnow().isoformat(),
                'disease': state.disease
            }
        }

        execution.complete(result)
        return result

    except Exception as e:
        execution.fail(str(e))
        logger.error(f"Biomarker calculation failed: {e}")
        return {
            'tmb': {'value': 0.0, 'classification': 'TMB-L', 'error': str(e)},
            'msi': {'status': 'MSS', 'error': str(e)},
            'hrd': {'status': 'HRD-', 'error': str(e)},
            'io_eligible': False,
            'parp_eligible': False
        }
