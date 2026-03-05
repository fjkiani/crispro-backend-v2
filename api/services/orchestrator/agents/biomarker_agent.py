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

        # ── TMB (non-silent variants per Mb) ──────────────────────────────
        exome_size = 38.0  # Mb
        nonsilent_mutations = [
            m for m in mutations
            if m.get('consequence') and 'synonymous' not in m.get('consequence', '').lower()
        ]
        tmb = len(nonsilent_mutations) / exome_size if nonsilent_mutations else 0

        # ── MSI (dMMR gene panel, includes EPCAM) ─────────────────────────
        dmmr_genes = {'MLH1', 'MSH2', 'MSH6', 'PMS2', 'EPCAM'}
        mutated_dmmr = [m['gene'] for m in mutations if m.get('gene', '').upper() in dmmr_genes]
        msi_status = 'MSI-H' if (len(mutated_dmmr) >= 2 or any(
            m.get('consequence', '').lower() in ['frameshift', 'nonsense', 'splice']
            for m in mutations if m.get('gene', '').upper() in dmmr_genes
        )) else 'MSS'

        # ── HRD (comprehensive DDR panel) ─────────────────────────────────
        hrd_genes = {
            'BRCA1', 'BRCA2', 'ATM', 'ATR', 'PALB2', 'RAD51C', 'RAD51D',
            'CHEK1', 'CHEK2', 'FANCA', 'FANCD2', 'FANCL', 'BRIP1', 'BARD1'
        }
        mutated_hrd = [m['gene'] for m in mutations if m.get('gene', '').upper() in hrd_genes]
        hrd_high_impact = any(
            m.get('consequence', '').lower() in ['frameshift', 'nonsense', 'splice', 'stop_gained']
            for m in mutations
            if m.get('gene', '').upper() in hrd_genes
        )
        hrd_status = 'HRD+' if (mutated_hrd and hrd_high_impact) else (
            'HRD-' if not mutated_hrd else 'HRD-uncertain'
        )

        # ── Eligibility Flags ─────────────────────────────────────────────
        io_eligible = tmb >= 10 or msi_status == 'MSI-H'
        parp_eligible = hrd_status == 'HRD+' or any(
            m.get('gene', '').upper() in {'BRCA1', 'BRCA2'}
            for m in mutations
        )

        result = {
            'tmb': {
                'value': round(tmb, 2),
                'classification': 'TMB-H' if tmb >= 10 else ('TMB-M' if tmb >= 5 else 'TMB-L'),
                'threshold_used': 10.0,
                'mutation_count': len(nonsilent_mutations),
                'total_mutations': len(mutations),
                'exome_size_mb': exome_size,
                'method': 'nonsilent_variants_per_mb'
            },
            'msi': {
                'status': msi_status,
                'dmmr_genes_mutated': mutated_dmmr,
                'method': 'gene_panel_with_impact',
                'confidence': 'high' if len(mutated_dmmr) >= 2 else 'moderate'
            },
            'hrd': {
                'status': hrd_status,
                'genes_mutated': mutated_hrd,
                'method': 'comprehensive_ddr_panel',
                'high_impact_detected': hrd_high_impact,
                'confidence': 'high' if hrd_high_impact else 'moderate'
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
