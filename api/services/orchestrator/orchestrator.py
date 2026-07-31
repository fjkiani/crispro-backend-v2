"""
MOAT Orchestrator — Thin Coordinator v2 (Modular)

Refactored from 1,266-line monolith to ~350-line pure coordinator (Feb 23 2026).
All business logic has been extracted into the agents/ and utils/ sub-packages.

Pipeline Phases:
1. EXTRACTING: Parse uploaded files, extract mutations
2. ANALYZING: Biomarker, Resistance, Nutrition agents (parallel)
3. RANKING: Drug efficacy ranking + Synthetic Lethality
4. MATCHING: Trial matching
5. PLANNING: Care plan generation
6. MONITORING: Monitoring setup
7. COMPLETE

Public API is backward-compatible:
    orchestrator = get_orchestrator()
    result = await orchestrator.run_full_pipeline(
        mutations=[{"gene": "BRAF", "hgvs_p": "p.V600E"}],
        disease="ovarian"
    )
"""

from typing import Optional, Dict, Any, List, BinaryIO
from datetime import datetime
import asyncio
import logging
import uuid

from .state import PatientState, StatePhase, AlertSeverity
from .state_store import StateStore, get_state_store
from .message_bus import MessageBus, get_message_bus
from .agents import (
    run_biomarker_agent,
    run_resistance_agent,
    run_monitoring_agent,
    run_care_plan_agent,
    run_drug_efficacy_agent,
    run_synthetic_lethality_agent,
    run_trial_matching_agent,
)

logger = logging.getLogger(__name__)


class Orchestrator:
    """
    Central orchestrator for the MOAT patient care pipeline.

    Responsibilities:
    - Coordinate agent execution in correct order
    - Manage patient state across all agents
    - Handle parallel execution where dependencies allow
    - Provide error handling and recovery
    - Track execution for audit trail

    All business logic lives in orchestrator/agents/ — this class is a
    pure coordinator only.
    """

    def __init__(
        self,
        state_store: StateStore = None,
        message_bus: MessageBus = None,
        api_base: str = "http://127.0.0.1:8000"
    ):
        self.state_store = state_store or get_state_store()
        self.message_bus = message_bus or get_message_bus()
        self.api_base = api_base

    # ========================================================================
    # MAIN PIPELINE
    # ========================================================================

    async def run_full_pipeline(
        self,
        mutations: List[Dict] = None,
        disease: str = None,
        file: BinaryIO = None,
        file_type: str = None,
        patient_profile: Dict = None,
        patient_id: str = None,
        cytogenetics: Dict = None,
        treatment_line: int = 1,
        prior_therapies: List[str] = None,
        current_regimen: str = None,
        run_async: bool = False,
        skip_agents: List[str] = None
    ) -> PatientState:
        """
        Run the complete end-to-end pipeline.

        Three invocation modes:
        1. Provide mutations directly: mutations=[{"gene": "BRAF", ...}]
        2. Provide file for extraction: file=uploaded_file, file_type='vcf'
        3. Provide patient profile: patient_profile={...}
        """
        if not patient_id:
            patient_id = self._generate_patient_id()

        state = PatientState(patient_id=patient_id)
        state.disease = disease

        if mutations:
            state.mutations = mutations
            state.patient_profile = {
                'patient_id': patient_id,
                'disease': disease,
                'mutations': mutations,
                'cytogenetics': cytogenetics,
                'treatment_line': treatment_line,
                'prior_therapies': prior_therapies,
                'current_regimen': current_regimen
            }

        await self.state_store.save(state)
        logger.info(f"Starting pipeline for patient {patient_id} (disease: {disease})")

        skip_agents = skip_agents or []

        try:
            # Phase 1: Data Extraction
            if file:
                state = await self._run_extraction_phase(state, file, file_type)
            elif patient_profile:
                state.patient_profile = patient_profile
                state.mutations = patient_profile.get('mutations', [])
                state.disease = patient_profile.get('disease', disease)

            if not state.mutations and not state.patient_profile:
                raise ValueError("No patient data provided — need mutations, file, or patient_profile")

            # Phase 2: Parallel Analysis
            state = await self._run_analysis_phase(state, skip_agents)

            # Phase 3: Drug Efficacy Ranking
            if 'drug_efficacy' not in skip_agents:
                state = await self._run_drug_efficacy_phase(state)

            # Phase 3.5: Synthetic Lethality
            if 'synthetic_lethality' not in skip_agents:
                state = await self._run_synthetic_lethality_phase(state)

            # Phase 4: Trial Matching
            if 'trial_matching' not in skip_agents:
                state = await self._run_trial_matching_phase(state)

            # Phase 5: Care Plan
            if 'care_plan' not in skip_agents:
                state = await self._run_care_plan_phase(state)

            # Phase 6: Monitoring
            if 'monitoring' not in skip_agents:
                state = await self._run_monitoring_phase(state)

            state.phase = StatePhase.COMPLETE
            await self.state_store.save(state)
            logger.info(f"Pipeline complete for {patient_id} in {self._get_duration(state)}ms")
            return state

        except Exception as e:
            state.phase = StatePhase.ERROR
            state.add_alert(
                alert_type='pipeline_error',
                message=str(e),
                severity=AlertSeverity.CRITICAL,
                source_agent='orchestrator'
            )
            await self.state_store.save(state)
            logger.error(f"Pipeline failed for {patient_id}: {e}")
            raise

    # ========================================================================
    # PIPELINE PHASE COORDINATORS
    # ========================================================================

    async def _run_extraction_phase(self, state: PatientState, file: BinaryIO, file_type: str) -> PatientState:
        """Phase 1: Extract data from uploaded file."""
        from ..extraction import DataExtractionAgent

        state.phase = StatePhase.EXTRACTING
        await self.state_store.save(state)
        execution = state.start_agent('extraction')

        try:
            agent = DataExtractionAgent()
            profile = await agent.extract(
                file=file,
                file_type=file_type,
                metadata={'patient_id': state.patient_id}
            )
            state.patient_profile = profile.to_dict()
            state.mutations = [m.to_dict() for m in profile.mutations]
            state.disease = profile.disease
            # RES-E2E-G7: enrich the profile with the resistance inputs the upload
            # path previously never built — expression (into sae_features), a
            # ResistanceDataSpine (CA-125 + regimen + genomic + ctDNA), and a
            # derived ctdna_tier — so KELIM / ctDNA / CA-125 light up E2E.
            self._enrich_resistance_inputs(state, profile)
            state.update('patient_profile', state.patient_profile, agent='extraction', reason='File extraction complete')
            state.update('mutations', state.mutations, agent='extraction', reason='Mutations extracted')
            state.update('disease', state.disease, agent='extraction', reason='Disease identified')
            execution.complete({
                'mutation_count': len(state.mutations),
                'disease': state.disease,
                'extraction_method': profile.extraction_provenance.get('extraction_method'),
                'confidence': profile.extraction_provenance.get('confidence', 0)
            })
            logger.info(f"Extraction complete: {len(state.mutations)} mutations, disease={state.disease}")
        except Exception as e:
            execution.fail(str(e))
            state.add_alert(alert_type='extraction_error', message=str(e), severity=AlertSeverity.WARNING, source_agent='extraction')
            logger.error(f"Extraction failed: {e}")
            raise

        await self.state_store.save(state)
        return state

    def _enrich_resistance_inputs(self, state: PatientState, profile) -> None:
        """RES-E2E-G7: build Spine / ctdna_tier / expression features from an
        extracted PatientProfile so the resistance agent receives them E2E.

        Populates on state.patient_profile (a dict):
          - sae_features['expression']: Dict[gene -> float] for transcriptomic risk
          - spine: ResistanceDataSpine (regimen + CA-125 + genomic + ctDNA tracks)
          - ctdna_tier: 'HIGH' | 'LOW' | None derived from the latest sWGS TF
        """
        from datetime import datetime as _dt, date as _date

        pp = state.patient_profile
        if not isinstance(pp, dict):
            return

        # --- Expression -> sae_features['expression'] (G3 wiring) ---
        expr = getattr(profile, 'expression', None) or []
        if expr:
            sae = pp.get('sae_features') or {}
            sae['expression'] = {
                (e.gene if hasattr(e, 'gene') else e.get('gene')): (e.value if hasattr(e, 'value') else e.get('value'))
                for e in expr
            }
            pp['sae_features'] = sae

        # --- Surface treatment history for the resistance agent (G7) ---
        # The agent reads profile['prior_therapies']; extraction stores treatments
        # under clinical_data.prior_treatments. Bridge them so has_prior_tx is
        # correct (otherwise a treated patient is mis-gated as treatment-naive ->
        # NOT_APPLICABLE). Also surface current_drug_class when present.
        _clinical = getattr(profile, 'clinical_data', None)
        _prior = (_clinical.prior_treatments if _clinical else None) or []
        if _prior and not pp.get('prior_therapies'):
            pp['prior_therapies'] = [
                t if isinstance(t, dict) else {'name': str(t)} for t in _prior
            ]
        _cur_tx = (_clinical.current_treatment if _clinical else None)
        if _cur_tx and not pp.get('current_drug_class'):
            pp['current_drug_class'] = _cur_tx

        # --- Build ResistanceDataSpine (G5/G6/G7) ---
        try:
            from ..resistance_prophet.spine import (
                ResistanceDataSpine, SpineRegimenEntry, SpineCA125Entry,
                SpineGenomicEvent, SpineCtDNAEntry, SpineProvenance,
            )
            prov = SpineProvenance(source='DataExtractionAgent', recorded_at=_dt.now())

            # CA-125 series from clinical_data.biomarkers (G6)
            ca125_entries = []
            clinical = getattr(profile, 'clinical_data', None)
            biomarkers = (clinical.biomarkers if clinical else {}) or {}
            ca125_raw = biomarkers.get('ca125') or biomarkers.get('CA125') or biomarkers.get('CA-125')
            if ca125_raw is not None:
                points = ca125_raw if isinstance(ca125_raw, list) else [ca125_raw]
                for p in points:
                    try:
                        if isinstance(p, dict):
                            val = float(p.get('value'))
                            d = p.get('date')
                            pdate = _date.fromisoformat(d) if isinstance(d, str) else (d if isinstance(d, _date) else _date.today())
                        else:
                            val = float(p)
                            pdate = _date.today()
                        ca125_entries.append(SpineCA125Entry(value=val, date=pdate, provenance=prov))
                    except (TypeError, ValueError):
                        continue

            # Regimen history from clinical_data.prior_treatments (best-effort)
            regimen_entries = []
            prior = (clinical.prior_treatments if clinical else []) or []
            for t in prior:
                try:
                    if isinstance(t, dict):
                        names = t.get('drug_names') or ([t.get('name')] if t.get('name') else [])
                        sd = t.get('start_date')
                        ed = t.get('end_date')
                        start = _date.fromisoformat(sd) if isinstance(sd, str) else (sd if isinstance(sd, _date) else _date.today())
                        end = _date.fromisoformat(ed) if isinstance(ed, str) else (ed if isinstance(ed, _date) else None)
                        if names:
                            regimen_entries.append(SpineRegimenEntry(
                                drug_names=[str(n) for n in names], start_date=start,
                                end_date=end, cycles=t.get('cycles'), provenance=prov))
                    elif isinstance(t, str):
                        regimen_entries.append(SpineRegimenEntry(
                            drug_names=[t], start_date=_date.today(), provenance=prov))
                except Exception:
                    continue

            # Genomic events from mutations (G5) — preserve CNA provenance
            genomic_events = []
            for m in (getattr(profile, 'mutations', None) or []):
                gd = m.to_dict() if hasattr(m, 'to_dict') else (m if isinstance(m, dict) else {})
                if not gd:
                    continue
                genomic_events.append(SpineGenomicEvent(
                    gene=gd.get('gene', ''),
                    alteration_type=gd.get('alteration_type'),
                    copy_state=gd.get('copy_state'),
                    copy_number_gain=gd.get('copy_number_gain'),
                    variant=gd.get('hgvs_p') or gd.get('variant'),
                    vaf=gd.get('vaf'),
                    provenance=prov,
                ))

            # ctDNA series (G5)
            ctdna_entries = []
            for c in (getattr(profile, 'ctdna', None) or []):
                cd = c.to_dict() if hasattr(c, 'to_dict') else (c if isinstance(c, dict) else {})
                if not cd:
                    continue
                sd = cd.get('sample_date')
                try:
                    sdate = _date.fromisoformat(sd) if isinstance(sd, str) else (sd if isinstance(sd, _date) else None)
                except ValueError:
                    sdate = None
                ctdna_entries.append(SpineCtDNAEntry(
                    modality=cd.get('modality', 'panel'),
                    tumor_fraction_pct=cd.get('tumor_fraction_pct'),
                    panel_vaf=cd.get('panel_vaf'),
                    proportion_fragments=cd.get('proportion_fragments'),
                    sample_date=sdate, timepoint=cd.get('timepoint'),
                    cnv_events=cd.get('cnv_events') or [], assay=cd.get('assay'),
                    provenance=prov,
                ))

            spine = ResistanceDataSpine(
                patient_id=state.patient_id,
                regimen_history=regimen_entries,
                ca125_series=ca125_entries,
                genomic_events=genomic_events,
                ctdna_series=ctdna_entries,
            )
            # Store the Spine object on state for the resistance agent to consume.
            pp['spine'] = spine
            if ca125_entries:
                # Also expose raw ca125 series for direct KELIM use.
                pp.setdefault('sae_features', {})['ca125_series'] = [
                    {'value': e.value, 'date': e.date.isoformat()} for e in ca125_entries
                ]
        except Exception as e:
            logger.warning(f"RES-E2E-G7: spine construction failed (non-fatal): {e}")

        # --- Derive ctdna_tier from latest sWGS tumor fraction (G4/G7) ---
        try:
            swgs_tfs = [
                c.tumor_fraction_pct for c in (getattr(profile, 'ctdna', None) or [])
                if getattr(c, 'modality', None) == 'swgs' and getattr(c, 'tumor_fraction_pct', None) is not None
            ]
            if swgs_tfs:
                # Exploratory cutoff (Leandersson et al. 2026 B1): TF >= 15.08 -> HIGH
                from ..resistance_prophet.mrd_contracts import TF_CUTOFF_EXPLORATORY
                latest_tf = swgs_tfs[-1]
                pp['ctdna_tier'] = 'HIGH' if latest_tf >= TF_CUTOFF_EXPLORATORY else 'LOW'
                pp['ctdna_tf_cutoff_label'] = 'EXPLORATORY_CUTOFF'
                pp['ctdna_tf_cutoff_value'] = TF_CUTOFF_EXPLORATORY
                pp['ctdna_tf_cutoff_source'] = 'Leandersson_2026_B1_exploratory'
        except Exception as e:
            logger.warning(f"RES-E2E-G7: ctdna_tier derivation failed (non-fatal): {e}")

    async def _run_analysis_phase(self, state: PatientState, skip_agents: List[str]) -> PatientState:
        """Phase 2: Run analysis agents in parallel."""
        state.phase = StatePhase.ANALYZING
        await self.state_store.save(state)

        tasks = []
        task_names = []

        if 'biomarker' not in skip_agents:
            tasks.append(run_biomarker_agent(state))
            task_names.append('biomarker')
        if 'resistance' not in skip_agents:
            tasks.append(run_resistance_agent(state))
            task_names.append('resistance')
        if 'nutrition' not in skip_agents:
            tasks.append(self._run_nutrition_agent(state))
            task_names.append('nutrition')

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for name, result in zip(task_names, results):
                if isinstance(result, Exception):
                    logger.error(f"Agent {name} failed: {result}")
                    state.add_alert(alert_type=f'{name}_error', message=str(result), severity=AlertSeverity.WARNING, source_agent=name)
                else:
                    if name == 'biomarker':
                        state.biomarker_profile = result
                    elif name == 'resistance':
                        state.resistance_prediction = result
                    elif name == 'nutrition':
                        state.nutrition_plan = result

        await self.state_store.save(state)
        return state

    async def _run_drug_efficacy_phase(self, state: PatientState) -> PatientState:
        """Phase 3: Drug efficacy ranking."""
        state.phase = StatePhase.RANKING
        await self.state_store.save(state)
        execution = state.start_agent('drug_efficacy')
        try:
            result = await run_drug_efficacy_agent(state, api_base=self.api_base)
            state.drug_ranking = result.get('ranked_drugs', [])
            state.mechanism_vector = result.get('mechanism_vector', [0.0] * 7)
            execution.complete({
                'drugs_ranked': len(state.drug_ranking),
                'top_drug': state.drug_ranking[0]['drug_name'] if state.drug_ranking else None
            })
        except Exception as e:
            execution.fail(str(e))
            state.add_alert(alert_type='drug_efficacy_error', message=str(e), severity=AlertSeverity.WARNING, source_agent='drug_efficacy')
        await self.state_store.save(state)
        return state

    async def _run_synthetic_lethality_phase(self, state: PatientState) -> PatientState:
        """Phase 3.5: Synthetic lethality & essentiality analysis."""
        state.phase = StatePhase.RANKING
        await self.state_store.save(state)
        execution = state.start_agent('synthetic_lethality')
        try:
            result = await run_synthetic_lethality_agent(state)
            state.synthetic_lethality_result = result
            execution.complete({
                'sl_detected': result.get('synthetic_lethality_detected', False),
                'genes_scored': len(result.get('essentiality_scores', [])),
                'drugs_recommended': len(result.get('recommended_drugs', [])),
                'calculation_time_ms': result.get('calculation_time_ms', 0)
            })
        except Exception as e:
            execution.fail(str(e))
            state.add_alert(alert_type='synthetic_lethality_error', message=str(e), severity=AlertSeverity.WARNING, source_agent='synthetic_lethality')
        await self.state_store.save(state)
        return state

    async def _run_trial_matching_phase(self, state: PatientState) -> PatientState:
        """Phase 4: Clinical trial matching."""
        state.phase = StatePhase.MATCHING
        await self.state_store.save(state)
        execution = state.start_agent('trial_matching')
        try:
            result = await run_trial_matching_agent(state)
            state.update('trial_matches', result.get('matches', []), agent='trial_matching', reason='Trial matching complete')
            execution.complete({
                'trials_matched': len(state.trial_matches),
                'top_trial': state.trial_matches[0].get('nct_id') if state.trial_matches else None,
                'queries_used': len(result.get('queries_used', [])),
                'search_time_ms': result.get('search_time_ms', 0)
            })
        except Exception as e:
            execution.fail(str(e))
            state.add_alert(alert_type='trial_matching_error', message=str(e), severity=AlertSeverity.WARNING, source_agent='trial_matching')
        await self.state_store.save(state)
        return state

    async def _run_care_plan_phase(self, state: PatientState) -> PatientState:
        """Phase 5: Care plan generation."""
        state.phase = StatePhase.PLANNING
        await self.state_store.save(state)
        try:
            state.care_plan = await run_care_plan_agent(state)
        except Exception as e:
            state.add_alert(alert_type='care_plan_error', message=str(e), severity=AlertSeverity.CRITICAL, source_agent='care_plan')
        await self.state_store.save(state)
        return state

    async def _run_monitoring_phase(self, state: PatientState) -> PatientState:
        """Phase 6: Set up monitoring."""
        state.phase = StatePhase.MONITORING
        await self.state_store.save(state)
        execution = state.start_agent('monitoring')
        try:
            result = await run_monitoring_agent(state)
            state.monitoring_config = result
            execution.complete({'configured': True})
        except Exception as e:
            execution.fail(str(e))
            state.add_alert(alert_type='monitoring_error', message=str(e), severity=AlertSeverity.WARNING, source_agent='monitoring')
        await self.state_store.save(state)
        return state

    # ========================================================================
    # NUTRITION AGENT (kept inline — requires NutritionAgent which is unique)
    # ========================================================================

    async def _run_nutrition_agent(self, state: PatientState) -> Dict:
        """Run the nutrition planning agent."""
        execution = state.start_agent('nutrition')
        try:
            from ..nutrition import NutritionAgent

            germline_genes = []
            if state.patient_profile:
                germline_panel = state.patient_profile.get('germline_panel', {})
                if isinstance(germline_panel, dict):
                    germline_genes = [v.get('gene', '') for v in germline_panel.get('variants', []) if v.get('gene')]
                elif hasattr(germline_panel, 'variants'):
                    germline_genes = [v.gene for v in germline_panel.variants if hasattr(v, 'gene')]

            current_drugs = []
            if state.patient_profile:
                current_regimen = state.patient_profile.get('current_regimen', '')
                if current_regimen:
                    current_drugs = [d.strip() for d in current_regimen.replace(',', ' ').replace('+', ' ').split() if d.strip()]

            if not current_drugs and state.drug_ranking:
                for drug in state.drug_ranking[:3]:
                    if isinstance(drug, dict):
                        drug_name = drug.get('name') or drug.get('drug_name') or drug.get('drug') or drug.get('compound')
                        if drug_name:
                            current_drugs.append(str(drug_name))

            if not germline_genes and state.mutations:
                for mut in state.mutations:
                    if isinstance(mut, dict) and mut.get('gene') and mut['gene'] not in germline_genes:
                        germline_genes.append(mut['gene'])

            treatment_line = None
            if state.patient_profile:
                line = state.patient_profile.get('treatment_line', 1)
                if isinstance(line, int):
                    treatment_line = f"{line}-line"

            agent = NutritionAgent(enable_llm=True)
            nutrition_plan = await agent.generate_nutrition_plan(
                patient_id=state.patient_id,
                mutations=state.mutations,
                germline_genes=germline_genes,
                current_drugs=current_drugs,
                disease=state.disease,
                treatment_line=treatment_line
            )
            result = nutrition_plan.to_dict()
            execution.complete(result)
            return result

        except Exception as e:
            execution.fail(str(e))
            logger.error(f"Nutrition agent failed: {e}. Refusing to return placeholder nutrition plan per Zeta doctrine.")
            raise

    # ========================================================================
    # STATE QUERIES
    # ========================================================================

    async def get_state(self, patient_id: str) -> Optional[PatientState]:
        """Get current state for a patient."""
        return await self.state_store.get(patient_id)

    async def get_all_states(self, limit: int = 50, phase: str = None) -> List[PatientState]:
        """Get all patient states with optional filtering."""
        return await self.state_store.get_all(limit=limit, phase=phase)

    async def get_care_plan(self, patient_id: str) -> Optional[Dict]:
        """Get just the care plan for a patient."""
        state = await self.state_store.get(patient_id)
        return state.care_plan if state else None

    # ========================================================================
    # UTILITIES
    # ========================================================================

    def _generate_patient_id(self) -> str:
        return f"PT-{uuid.uuid4().hex[:8].upper()}"

    def _get_duration(self, state: PatientState) -> float:
        return (datetime.utcnow() - state.created_at).total_seconds() * 1000


# Singleton
_orchestrator: Optional[Orchestrator] = None


def get_orchestrator() -> Orchestrator:
    """Get the global orchestrator instance."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = Orchestrator()
    return _orchestrator
