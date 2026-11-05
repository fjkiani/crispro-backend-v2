"""
Holistic Score Service — Feature-Complete v2

Rewritten (Feb 23 2026) to reach full feature-parity with holistic_score_service.py monolith:
- 4-component scoring: mechanism_fit (0.4) + eligibility (0.3) + pgx_safety (0.15) + resistance_risk (0.15)
- Phase 5 eligibility gates: RecruitingGate, DiseaseGate, AgeGate, LocationGate, FOLR1Gate, PlatinumGate, HRDGate, MMRGate
- Phase 4 auditability: RankingTrace with version hashes
- Parallel asyncio.gather for batch scoring
"""

from typing import Dict, List, Optional, Any
import asyncio
import logging

from .models import (
    HolisticScoreResult,
    RankingTrace,
    MECHANISM_FIT_WEIGHT,
    ELIGIBILITY_WEIGHT,
    PGX_SAFETY_WEIGHT,
    RESISTANCE_RISK_WEIGHT,
    MARS_RULES_VERSION,
    TAGS_SCHEMA_VERSION,
    SCORING_ENGINE_VERSION,
)
from .mechanism_fit import compute_mechanism_fit
from .eligibility_scorer import compute_eligibility
from .pgx_safety import compute_pgx_safety
from .interpreter import interpret_score
from .resistance_risk import compute_resistance_risk

logger = logging.getLogger(__name__)


class HolisticScoreService:
    """
    Computes Unified Patient-Trial-Dose Feasibility Score.

    THE MOAT: Answers "Will this patient THRIVE in this trial?"
    not just "Does this patient qualify?"

    Formula (authoritative):
        (0.4 × Mechanism Fit) + (0.3 × Eligibility)
        + (0.15 × PGx Safety) + (0.15 × Resistance Risk)

    Hard Gates override: any HARD FAIL → final score = 0.0
    """

    def __init__(self):
        self._mechanism_ranker = None
        self._pgx_service = None
        self._resistance_service = None

        # Phase 5: Eligibility Gates
        from api.services.scoring.gates.base import GateStatus, GateSeverity
        from api.services.scoring.gates.standard_gates import RecruitingGate, AgeGate, DiseaseGate, LocationGate
        from api.services.scoring.gates.biomarker_gates import FOLR1Gate, PlatinumGate, HRDGate, MMRGate
        self.gates = [
            RecruitingGate(),
            DiseaseGate(),
            AgeGate(),
            LocationGate(),
            FOLR1Gate(),
            PlatinumGate(),
            HRDGate(),
            MMRGate(),
        ]

    def _get_resistance_service(self):
        """Lazy load resistance prophet service."""
        if self._resistance_service is None:
            from api.services.resistance_prophet_service import get_resistance_prophet_service
            self._resistance_service = get_resistance_prophet_service()
        return self._resistance_service

    def _get_mechanism_ranker(self):
        """Lazy load mechanism fit ranker."""
        if self._mechanism_ranker is None:
            from api.services.mechanism_fit_ranker import MechanismFitRanker
            self._mechanism_ranker = MechanismFitRanker()
        return self._mechanism_ranker

    def _get_pgx_service(self):
        """Lazy load PGx screening service."""
        if self._pgx_service is None:
            from api.services.pgx_screening_service import get_pgx_screening_service
            self._pgx_service = get_pgx_screening_service()
        return self._pgx_service

    def _compute_eligibility(self, patient_profile: Dict[str, Any], trial: Dict[str, Any]):
        """Run all eligibility gates and return (score, gate_results as plain dicts)."""
        gate_results = []
        passed = 0
        total = 0

        for gate in self.gates:
            try:
                result = gate.evaluate(patient_profile, trial)
                # GateResult is a dataclass — convert to dict for downstream consumers
                result_dict = result.to_dict() if hasattr(result, 'to_dict') else result
                gate_results.append(result_dict)
                if str(result_dict.get("status", "")).upper() != "SKIP":
                    total += 1
                    if str(result_dict.get("status", "")).upper() == "PASS":
                        passed += 1
            except Exception as e:
                gate_results.append({
                    "gate": type(gate).__name__,
                    "status": "SKIP",
                    "severity": "SOFT",
                    "message": f"Gate error: {e}"
                })

        hard_fails = [g for g in gate_results if g.get("severity") == "HARD" and str(g.get("status", "")).upper() == "FAIL"]
        if hard_fails:
            score = 0.0
        else:
            score = passed / total if total > 0 else 0.5
        return round(score, 3), gate_results

    async def compute_holistic_score(
        self,
        patient_profile: Dict[str, Any],
        trial: Dict[str, Any],
        pharmacogenes: Optional[List[Dict[str, str]]] = None,
        drug: Optional[str] = None
    ) -> HolisticScoreResult:
        """
        Compute unified feasibility score for patient-trial-drug combination.

        Args:
            patient_profile: Patient data including:
                - mechanism_vector: 7D [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
                - disease: Cancer type
                - age: Patient age (optional)
                - mutations: List of mutations (optional)
                - germline_variants: List of {gene, variant} (optional)
                - kill_chain: KillChainState (optional — activates resistance priority path)
                - sae_features: SAE features dict (optional — activates Resistance Prophet path)
            trial: Trial data including nct_id, moa_vector, conditions, overall_status
            pharmacogenes: List of {gene, variant} for PGx screening
            drug: Drug name for PGx/resistance (extracted from trial if not provided)

        Returns:
            HolisticScoreResult with score, breakdown, interpretation, and RankingTrace
        """
        caveats = []

        # Use germline_variants from patient if pharmacogenes not provided
        if pharmacogenes is None:
            pharmacogenes = patient_profile.get("germline_variants", [])

        # 1. Mechanism Fit Score (0.4 weight)
        from .mechanism_fit import compute_mechanism_fit_with_missingness
        mechanism_fit_score, mechanism_alignment, observed, missing = compute_mechanism_fit_with_missingness(
            patient_profile, trial
        )
        if mechanism_fit_score is None:
            mechanism_fit_score = 0.5
            caveats.append("Mechanism vector not available - using default 0.5")

        # 2. Eligibility with Phase 5 Gates (0.3 weight)
        eligibility_score, gate_results = self._compute_eligibility(patient_profile, trial)

        # 3. PGx Safety Score (0.15 weight)
        pgx_service = self._get_pgx_service()
        pgx_safety_score, pgx_details = await compute_pgx_safety(
            pharmacogenes, drug, trial, pgx_service
        )
        if pgx_details.get("contraindicated"):
            caveats.append(f"CONTRAINDICATED: {pgx_details.get('reason')}")

        # 4. Resistance Risk Score (0.15 weight)
        resistance_risk_score, resistance_details = await compute_resistance_risk(
            patient_profile, drug, trial,
            resistance_service=self._resistance_service
        )
        if resistance_details.get("risk_level") == "HIGH":
            caveats.append("High risk of early resistance detected")

        # 5. Compute Pre-Gate Holistic Score
        pre_gate_score = (
            MECHANISM_FIT_WEIGHT * mechanism_fit_score +
            ELIGIBILITY_WEIGHT * eligibility_score +
            PGX_SAFETY_WEIGHT * pgx_safety_score +
            RESISTANCE_RISK_WEIGHT * resistance_risk_score
        )

        # 6. Apply Hard Gates (Strict Scoring Contract)
        hard_fails = [g for g in gate_results if g.get("severity") == "HARD" and g.get("status") == "FAIL"]
        if hard_fails:
            post_gate_score = 0.0
            is_hard_fail = True
            hard_fail_reasons = [f"{g['gate']} gate failed" for g in hard_fails]
        else:
            post_gate_score = pre_gate_score
            is_hard_fail = False
            hard_fail_reasons = []

        # 7. Generate Interpretation (interpret_score has no IsHardFail param —
        #    hard fail is already reflected in post_gate_score=0.0 which drives the
        #    VERY_LOW branch; pass as-is)
        interpretation, recommendation = interpret_score(
            post_gate_score, mechanism_fit_score, eligibility_score,
            pgx_safety_score, pgx_details, trial
        )

        # 8. Build Eligibility Breakdown (Human-readable)
        eligibility_breakdown = []
        for g in gate_results:
            status = str(g.get("status") or "").upper()
            if status == "SKIP":
                continue
            icon = {"PASS": "✅", "FAIL": "⛔", "WARN": "⚠️"}.get(status, "ℹ️")
            eligibility_breakdown.append(f"{icon} {g.get('message', g['gate'])}")
        if is_hard_fail:
            eligibility_breakdown.append("⛔ HARD CRITERIA FAILED")

        # 9. Build RankingTrace (Phase 4 Auditability)
        patient_biomarkers = patient_profile.get("biomarkers", {})
        trace = RankingTrace(
            trial_id=trial.get("nct_id", "UNKNOWN"),
            patient_profile_used={
                "disease": patient_profile.get("disease"),
                "biomarkers": patient_biomarkers,
                "germline_status": patient_profile.get("germline_status"),
                "location": patient_profile.get("location_state")
            },
            gate_results=gate_results,
            score_components=[mechanism_fit_score, eligibility_score, pgx_safety_score, resistance_risk_score],
            pre_gate_score=round(pre_gate_score, 3),
            post_gate_score=round(post_gate_score, 3),
            final_score=round(post_gate_score, 3),
            hard_fail=is_hard_fail,
            hard_fail_reasons=hard_fail_reasons,
            version_hashes={
                "mars_rules": MARS_RULES_VERSION,
                "tags_schema": TAGS_SCHEMA_VERSION,
                "scoring_engine": SCORING_ENGINE_VERSION
            }
        )

        return HolisticScoreResult(
            holistic_score=round(post_gate_score, 3),
            pre_gate_score=round(pre_gate_score, 3),
            mechanism_fit_score=round(mechanism_fit_score, 3),
            eligibility_score=round(eligibility_score, 3),
            pgx_safety_score=round(pgx_safety_score, 3),
            resistance_risk_score=round(resistance_risk_score, 3),
            resistance_risk_provenance=resistance_details,
            resistance_risk_policy_ran=bool(
                (resistance_details or {}).get("resistance_risk_policy_ran", False)
            ),
            resistance_risk_conclusion_is_default=bool(
                (resistance_details or {}).get("resistance_risk_conclusion_is_default", True)
            ),
            weights={
                "mechanism_fit": MECHANISM_FIT_WEIGHT,
                "eligibility": ELIGIBILITY_WEIGHT,
                "pgx_safety": PGX_SAFETY_WEIGHT,
                "resistance_risk": RESISTANCE_RISK_WEIGHT,
                # UI-friendly aliases
                "mechanism": MECHANISM_FIT_WEIGHT,
                "pgx": PGX_SAFETY_WEIGHT,
                "resistance": RESISTANCE_RISK_WEIGHT,
            },
            mechanism_alignment=mechanism_alignment,
            eligibility_breakdown=eligibility_breakdown,
            eligibility_gate_results=gate_results,
            pgx_details=pgx_details,
            interpretation=interpretation,
            recommendation=recommendation,
            caveats=caveats,
            provenance={
                "service": "HolisticScoreService",
                "version": "2.0.0",
                "formula": "Strict Hard Gates → 0.0 | (0.4×mech + 0.3×elig + 0.15×pgx + 0.15×res)",
                "ruo": "Research Use Only"
            },
            ranking_trace=trace,
            missingness_tracking_active=(patient_profile.get("tested_axes") is not None),
            vector_inputs_observed=observed,
            vector_inputs_missing=missing
        )

    async def compute_batch(
        self,
        patient_profile: Dict[str, Any],
        trials: List[Dict[str, Any]],
        pharmacogenes: Optional[List[Dict[str, str]]] = None
    ) -> List[Dict[str, Any]]:
        """
        Compute holistic scores for multiple trials (parallel).

        Returns ranked list by holistic score (descending).
        """
        from dataclasses import asdict

        def extract_drug(trial: Dict) -> Optional[str]:
            for intervention in trial.get("interventions", []):
                if isinstance(intervention, dict):
                    drug_names = intervention.get("drug_names", []) or intervention.get("drugs", [])
                    if drug_names:
                        return drug_names[0] if isinstance(drug_names, list) else drug_names
            return None

        tasks = [
            self.compute_holistic_score(
                patient_profile=patient_profile,
                trial=trial,
                pharmacogenes=pharmacogenes,
                drug=extract_drug(trial)
            )
            for trial in trials
        ]

        score_results = await asyncio.gather(*tasks, return_exceptions=True)
        results = []

        for i, result in enumerate(score_results):
            trial = trials[i]
            if isinstance(result, Exception):
                logger.error(f"Failed to score trial {trial.get('nct_id')}: {result}")
                results.append({
                    "nct_id": trial.get("nct_id", trial.get("nctId")),
                    "title": trial.get("title", trial.get("brief_title")),
                    "holistic_score": 0.0,
                    "error": str(result)
                })
                continue

            results.append({
                "nct_id": trial.get("nct_id", trial.get("nctId")),
                "title": trial.get("title", trial.get("brief_title", "Unknown Title")),
                "holistic_score": result.holistic_score,
                "mechanism_fit_score": result.mechanism_fit_score,
                "eligibility_score": result.eligibility_score,
                "pgx_safety_score": result.pgx_safety_score,
                "resistance_risk_score": result.resistance_risk_score,
                "interpretation": result.interpretation,
                "recommendation": result.recommendation,
                "caveats": result.caveats,
                "eligibility_breakdown": getattr(result, "eligibility_breakdown", None),
                "pgx_details": getattr(result, "pgx_details", None),
                "mechanism_alignment": getattr(result, "mechanism_alignment", None),
                "provenance": getattr(result, "provenance", {}),
                "ranking_trace": asdict(result.ranking_trace) if result.ranking_trace else None,
                "missingness_tracking_active": getattr(result, "missingness_tracking_active", False),
                "vector_inputs_observed": getattr(result, "vector_inputs_observed", []),
                "vector_inputs_missing": getattr(result, "vector_inputs_missing", []),
            })

        results.sort(key=lambda x: x.get("holistic_score", 0), reverse=True)
        return results
