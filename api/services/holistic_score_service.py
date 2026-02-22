"""
Unified Patient-Trial-Dose Feasibility Score Service

THE MOAT: First end-to-end patient-trial-dose optimization.
No other platform integrates mechanism-based matching with PGx safety.

Formula: Holistic Score = (0.5 × Mechanism Fit) + (0.3 × Eligibility) + (0.2 × PGx Safety)

Each component: 0.0 - 1.0
- Mechanism Fit: cosine similarity between patient 7D vector and trial MoA
- Eligibility: probability of meeting trial criteria (normalized)
- PGx Safety: inverted toxicity risk (1.0 = safe, 0.0 = contraindicated)

Manager-approved (current) formula:
- (0.4 × Mechanism Fit) + (0.3 × Eligibility) + (0.15 × PGx Safety) + (0.15 × Resistance Risk)
- Resistance Risk is optional and requires `patient_profile.sae_features`.

Research Use Only - Not for Clinical Decision Making

Owner: Zo (Lead Agent)
Created: January 2026
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any, Tuple
import asyncio
import logging
import math

logger = logging.getLogger(__name__)

# Phase 5: Modular Scoring Gates
from .scoring.gates.base import GateStatus, GateSeverity
from .scoring.gates.standard_gates import RecruitingGate, AgeGate, DiseaseGate, LocationGate
from .scoring.gates.biomarker_gates import FOLR1Gate, PlatinumGate, HRDGate, MMRGate

# Manager-Approved Score Weights
MECHANISM_FIT_WEIGHT = 0.4   # Tumor-drug pathway alignment
ELIGIBILITY_WEIGHT = 0.3     # Traditional criteria
PGX_SAFETY_WEIGHT = 0.15     # Dosing tolerability
RESISTANCE_RISK_WEIGHT = 0.15 # Time-to-resistance outcome

# Thresholds
CONTRAINDICATION_THRESHOLD = 0.1  # PGx adjustment ≤ 0.1 = contraindicated


# --- PHASE 4: AUDITABLE RANKING CONFIG ---
MARS_RULES_VERSION = "v1.0.0-phase4"
TAGS_SCHEMA_VERSION = "v1.0.0"
SCORING_ENGINE_VERSION = "v2.1.0-honest-ranking"

@dataclass
class RankingTrace:
    """Auditable trace of why a trial received its score."""
    trial_id: str
    patient_profile_used: Dict[str, Any]
    gate_results: List[Dict[str, Any]]
    score_components: List[float]
    pre_gate_score: float
    post_gate_score: float
    final_score: float
    hard_fail: bool
    hard_fail_reasons: List[str]
    version_hashes: Dict[str, str]

@dataclass
class HolisticScoreResult:
    """Unified Patient-Trial-Dose Feasibility Score"""
    
    # Final score used for ranking (post-gate)
    holistic_score: float  # 0.0 - 1.0 (Strict Post-Gate)
    
    # Pre-gate score (model view)
    pre_gate_score: float
    
    # Component scores
    mechanism_fit_score: float   # 0.0 - 1.0
    eligibility_score: float     # 0.0 - 1.0
    pgx_safety_score: float      # 0.0 - 1.0
    resistance_risk_score: float # 0.0 - 1.0
    
    # Component weights (for transparency)
    weights: Dict[str, float]
    
    # Detailed breakdown
    mechanism_alignment: Dict[str, float]  # Per-pathway alignment
    eligibility_breakdown: List[str]       # Human-readable gate messages (for UI/audit)
    pgx_details: Dict[str, Any]            # Pharmacogene details
    
    # Interpretation
    interpretation: str           # "HIGH", "MEDIUM", "LOW", "CONTRAINDICATED"
    recommendation: str           # Human-readable recommendation
    caveats: List[str]            # Warnings/caveats
    
    # Provenance
    provenance: Dict[str, Any]

    # Resistance risk provenance (from Kill Chain, SAE Prophet, or default fallback)
    resistance_risk_provenance: Optional[Dict[str, Any]] = None
    # Explicit semantic fields — replaces the overloaded resistance_risk_is_default:
    resistance_risk_policy_ran: bool = False           # True when KillChain processed patient data
    resistance_risk_conclusion_is_default: bool = True  # True when policy result is still neutral 0.5

    # Optional structured gate outputs (keep defaults at end for dataclass ordering)
    eligibility_gate_results: Optional[List[Dict[str, Any]]] = None
    
    # Phase 4 Auditability (optional)
    ranking_trace: Optional[RankingTrace] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class HolisticScoreService:
    """
    Computes Unified Patient-Trial-Dose Feasibility Score.
    
    THE MOAT: Answers "Will this patient THRIVE in this trial?"
    not just "Does this patient qualify?"
    """
    
    def __init__(self):
        self._mechanism_ranker = None
        self._pgx_service = None
        self._resistance_service = None
        
        # Initialize Eligibility Gates (Phase 5)
        self.gates = [
            RecruitingGate(),
            DiseaseGate(),
            AgeGate(),
            LocationGate(),
            FOLR1Gate(),
            PlatinumGate(),
            HRDGate(),
            MMRGate()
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
    
    async def _compute_resistance_risk(
        self,
        patient_profile: Dict[str, Any],
        drug: Optional[str],
        trial: Dict[str, Any]
    ) -> Tuple[float, Dict[str, Any]]:
        """
        Compute resistance risk score using Resistance Prophet or Kill Chain policy.

        Score semantics (authoritative):
            score = 1.0 − P(resistance)   →   range [0.0, 1.0]
            1.0 = Low resistance probability = GOOD for patient (treatment likely effective)
            0.0 = High resistance probability = BAD for patient (treatment likely ineffective)
            Therefore: risk_level="HIGH" ↔ score≈0.2  (P(resistance)≈0.8)
                       risk_level="LOW"  ↔ score≈0.8  (P(resistance)≈0.2)
        The field name "resistance_risk_score" reflects RESISTANCE RISK, not treatment benefit —
        a LOW score means HIGH risk. See holistic scoring weights for how this flows into holistic_score.

        Priority:
          1. kill_chain in patient_profile  → use get_resistance_risk_score() (patient-derived)
          2. sae_features present           → use Resistance Prophet
          3. Neither present               → default 0.5 (neutral/RUO)
        """
        # ── Kill Chain short-circuit (highest priority) ───────────────────
        kill_chain = patient_profile.get("kill_chain")
        if kill_chain is not None:
            try:
                kc_score, kc_is_default, kc_prov = kill_chain.get_resistance_risk_score()
                return kc_score, {
                    "source": "kill_chain_policy",
                    "kill_chain_state": kill_chain.state.value,
                    "resistance_risk_score": kc_score,
                    # Explicit semantic fields (manager-requested split)
                    "resistance_risk_policy_ran": True,             # policy evaluated patient data
                    "resistance_risk_conclusion_is_default": kc_is_default,  # False when 2-of-3 fires
                    # Deprecated — kept for UI back-compat; prefer the two fields above
                    "resistance_risk_is_default": kc_is_default,
                    "provenance": kc_prov,
                    "risk_level": "LOW" if kc_score >= 0.5 else "HIGH",
                    "ruo": True,
                }
            except Exception as e:
                logger.warning(f"[KillChain] get_resistance_risk_score() failed: {e}; falling through to SAE path")

        # ── SAE features path (unchanged) ─────────────────────────────────
        sae_features = patient_profile.get("sae_features")
        
        # Fallback if no SAE features (can't predict)
        if not sae_features:
            # Neutral score: don't reward missing data.
            return 0.5, {
                "risk_level": "UNKNOWN",
                "reason": "No SAE features provided",
                "source": "default",
                "kill_chain_state": None,
                "resistance_risk_policy_ran": False,
                "resistance_risk_conclusion_is_default": True,
                "resistance_risk_is_default": True,  # deprecated alias
            }
        
        try:
            service = self._get_resistance_service()
            
            # Infer drug class (simple mapping or pass drug name)
            # Prophet V2 handles "PARP" vs "Platinum" strings well
            # Try to get drug from trial if not provided
            if not drug:
                interventions = trial.get("interventions", [])
                for intervention in interventions:
                    if isinstance(intervention, dict):
                        drug_names = intervention.get("drug_names", []) or intervention.get("drugs", [])
                        if drug_names:
                            drug = drug_names[0] if isinstance(drug_names, list) else drug_names
                            break
            
            drug_class = "PARP_inhibitor" if drug and "olaparib" in drug.lower() else (drug or "unknown")
            
            prediction = await service.predict_resistance(
                patient_id=patient_profile.get("patient_id", "ANON"),
                disease_type=patient_profile.get("disease", "ovarian"),
                current_sae_features=sae_features,
                baseline_sae_features=None, # Not available in simple scoring
                treatment_history=[], 
                current_drug_class=drug_class,
                mutations=patient_profile.get("mutations")
            )
            
            # Normalize Probability to Score (1.0 = Good)
            # Prophet returns probability of RESISTANCE (Bad)
            resistance_prob = prediction.get("probability", 0.0)
            risk_level = prediction.get("risk_level", "LOW")
            
            # Score = 1.0 - resistance_prob
            score = max(0.0, min(1.0, 1.0 - resistance_prob))
            return round(score, 3), {
                "risk_level": risk_level,
                "probability": resistance_prob,
                "drug_class": drug_class,
                "source": "resistance_prophet",
                "kill_chain_state": None,
                "resistance_risk_policy_ran": False,
                "resistance_risk_conclusion_is_default": False,
                "resistance_risk_is_default": False,  # deprecated alias
            }
            
        except Exception as e:
            logger.warning(f"Resistance prediction failed: {e}")
            # Neutral score on error to avoid inflating ranks.
            return 0.5, {
                "risk_level": "ERROR", "error": str(e),
                "source": "resistance_prophet_error",
                "kill_chain_state": None,
                "resistance_risk_policy_ran": False,
                "resistance_risk_conclusion_is_default": True,
                "resistance_risk_is_default": True,  # deprecated alias
            }

    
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
            trial: Trial data including:
                - nct_id: Trial ID
                - moa_vector: 7D mechanism vector
                - conditions: List of conditions
                - overall_status: Recruiting status
                - eligibility_criteria: Trial criteria (optional)
            pharmacogenes: List of {gene, variant} for PGx screening
            drug: Drug name for dosing guidance (optional, extracted from trial if not provided)
        
        Returns:
            HolisticScoreResult with score, breakdown, and interpretation
        """
        caveats = []
        
        # Use germline_variants from patient if pharmacogenes not provided
        if pharmacogenes is None:
            pharmacogenes = patient_profile.get("germline_variants", [])
        
        # 1. Compute Mechanism Fit Score (0.5 weight)
        mechanism_fit_score, mechanism_alignment = self._compute_mechanism_fit(
            patient_profile, trial
        )
        if mechanism_fit_score is None:
            mechanism_fit_score = 0.5  # Default if no mechanism vector
            caveats.append("Mechanism vector not available - using default 0.5")
        
        # 2. Compute Eligibility with Detailed Gates (Phase 4c)
        eligibility_score, gate_results = self._compute_eligibility(
            patient_profile, trial
        )
        
        # 3. Compute PGx Safety Score (0.15 weight)
        pgx_safety_score, pgx_details = await self._compute_pgx_safety(
            pharmacogenes, drug, trial
        )
        if pgx_details.get("contraindicated"):
            caveats.append(f"CONTRAINDICATED: {pgx_details.get('reason')}")
        
        # 4. Compute Resistance Risk (0.15 weight)
        resistance_risk_score, resistance_details = await self._compute_resistance_risk(
            patient_profile, drug, trial
        )
        if resistance_details.get("risk_level") == "HIGH":
            caveats.append("High risk of early resistance detected")
        
        # 5. Compute PRE-GATE Holistic Score
        pre_gate_score = (
            MECHANISM_FIT_WEIGHT * mechanism_fit_score +
            ELIGIBILITY_WEIGHT * eligibility_score +
            PGX_SAFETY_WEIGHT * pgx_safety_score +
            RESISTANCE_RISK_WEIGHT * resistance_risk_score
        )
        
        # 6. Apply Hard Gates (Strict Scoring Contract)
        hard_fails = [g for g in gate_results if g["severity"] == "HARD" and g["status"] == "FAIL"]
        
        if hard_fails:
            post_gate_score = 0.0
            is_hard_fail = True
            hard_fail_reasons = [f"{g['gate']} gate failed" for g in hard_fails]
        else:
            post_gate_score = pre_gate_score
            is_hard_fail = False
            hard_fail_reasons = []

        # 7. Generate Interpretation
        interpretation, recommendation = self._interpret_score(
            post_gate_score, mechanism_fit_score, eligibility_score, 
            pgx_safety_score, pgx_details, IsHardFail=is_hard_fail, trial=trial
        )

        # 8. Construct Eligibility Breakdown from Source of Truth
        eligibility_breakdown = []
        for g in gate_results:
            status = str(g.get("status") or "").upper()
            if status == "SKIP":
                continue
            if status == "PASS":
                icon = "✅"
            elif status == "FAIL":
                icon = "⛔"
            elif status in {"WARN"}:
                icon = "⚠️"
            else:
                icon = "ℹ️"
            # Use specific message if available, else generic
            eligibility_breakdown.append(f"{icon} {g.get('message', g['gate'])}")
        
        if is_hard_fail:
             eligibility_breakdown.append("⛔ HARD CRITERIA FAILED")

        patient_biomarkers = patient_profile.get("biomarkers", {})
        
        # High-level components for audit trace
        score_components = [
            mechanism_fit_score,
            eligibility_score,
            pgx_safety_score,
            resistance_risk_score
        ]

        # 9. Create RankingTrace (Phase 4c Strict)
        trace = RankingTrace(
            trial_id=trial.get("nct_id", "UNKNOWN"),
            patient_profile_used={
                "disease": patient_profile.get("disease"),
                "biomarkers": patient_biomarkers,
                "germline_status": patient_profile.get("germline_status"),
                "location": patient_profile.get("location_state")
            },
            gate_results=gate_results,
            score_components=score_components,
            pre_gate_score=round(pre_gate_score, 3),
            post_gate_score=round(post_gate_score, 3),
            final_score=round(post_gate_score, 3), # Kept for back-compat if needed, else redundant
            hard_fail=is_hard_fail,
            hard_fail_reasons=hard_fail_reasons,
            version_hashes={
                "mars_rules": MARS_RULES_VERSION,
                "tags_schema": TAGS_SCHEMA_VERSION,
                "scoring_engine": SCORING_ENGINE_VERSION
            }
        )
        
        return HolisticScoreResult(
            holistic_score=round(post_gate_score, 3), # STRICT: Always 0.0 if fail
            pre_gate_score=round(pre_gate_score, 3),
            mechanism_fit_score=round(mechanism_fit_score, 3),
            eligibility_score=round(eligibility_score, 3),
            pgx_safety_score=round(pgx_safety_score, 3),
            resistance_risk_score=round(resistance_risk_score, 3),
            resistance_risk_provenance=resistance_details,
            # Explicit semantic fields extracted from resistance_details
            resistance_risk_policy_ran=bool(
                (resistance_details or {}).get("resistance_risk_policy_ran", False)
            ),
            resistance_risk_conclusion_is_default=bool(
                (resistance_details or {}).get("resistance_risk_conclusion_is_default", True)
            ),
            weights={
                # Canonical keys (backend)
                "mechanism_fit": MECHANISM_FIT_WEIGHT,
                "eligibility": ELIGIBILITY_WEIGHT,
                "pgx_safety": PGX_SAFETY_WEIGHT,
                "resistance_risk": RESISTANCE_RISK_WEIGHT,
                # UI-friendly aliases (frontend expects these in some places)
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
                "version": "1.2",
                "formula": "Strict Hard Gates -> 0.0",
                "ruo": "Research Use Only"
            },
            ranking_trace=trace
        )
    
    def _dict_to_vector(self, moa_dict: Dict[str, float]) -> List[float]:
        """Convert MoA dict to 7D array in canonical order."""
        order = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux"]
        return [moa_dict.get(k, moa_dict.get(k.upper(), 0.0)) for k in order]
    
    def _compute_mechanism_fit(
        self,
        patient_profile: Dict[str, Any],
        trial: Dict[str, Any]
    ) -> Tuple[Optional[float], Dict[str, float]]:
        """
        Compute mechanism fit score from 7D vectors.
        
        Handles both array format [0.95, 0.0, ...] and dict format {"ddr": 0.95, ...}
        Uses magnitude-weighted cosine similarity from mechanism_fit_ranker.
        """
        patient_vector = patient_profile.get("mechanism_vector")
        trial_moa = trial.get("moa_vector")
        
        if not patient_vector or not trial_moa:
            return None, {}
        
        # Convert dict to array if needed (trials agent returns dict format)
        if isinstance(trial_moa, dict):
            trial_moa = self._dict_to_vector(trial_moa)
        if isinstance(patient_vector, dict):
            patient_vector = self._dict_to_vector(patient_vector)
        
        # Ensure vectors are same length (7D expected)
        if len(patient_vector) != len(trial_moa):
            logger.warning(
                f"Vector length mismatch: patient={len(patient_vector)}, "
                f"trial={len(trial_moa)}"
            )
            return None, {}
        
        # L2 normalize
        patient_norm = self._l2_normalize(patient_vector)
        trial_norm = self._l2_normalize(trial_moa)
        
        # Cosine similarity
        score = sum(p * t for p, t in zip(patient_norm, trial_norm))
        score = max(0.0, min(1.0, score))  # Clamp to [0, 1]
        
        # Pathway alignment breakdown
        pathway_names = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux"]
        alignment = {}
        for i, name in enumerate(pathway_names[:len(patient_vector)]):
            # Product of normalized values shows alignment strength
            alignment[name] = round(patient_norm[i] * trial_norm[i], 3)
        
        return round(score, 3), alignment
    
    def _l2_normalize(self, vector: List[float]) -> List[float]:
        """L2 normalize a vector."""
        magnitude = math.sqrt(sum(x * x for x in vector))
        if magnitude == 0:
            return [0.0] * len(vector)
        return [x / magnitude for x in vector]
    
    def _compute_eligibility(
        self,
        patient_profile: Dict[str, Any],
        trial: Dict[str, Any]
    ) -> Tuple[float, List[Dict[str, Any]]]:
        """
        Compute eligibility score using initialized Gates.
        Returns: (score, gate_results)
        """
        gate_results = []
        score_components = []
        
        hard_fail = False
        for gate in self.gates:
            result = gate.evaluate(patient_profile, trial)
            gate_results.append(result.to_dict())
            
            # Check for immediate hard fail
            if result.severity == GateSeverity.HARD and result.status == GateStatus.FAIL:
                hard_fail = True

            # Only include score if not SKIPPED
            if result.status != GateStatus.SKIP:
                score_components.append(result.score)
        
        if hard_fail:
            final_score = 0.0
        elif score_components:
             final_score = sum(score_components) / len(score_components)
        else:
            final_score = 0.5
        
        return round(final_score, 3), gate_results
    
    async def _compute_pgx_safety(
        self,
        pharmacogenes: Optional[List[Dict[str, str]]],
        drug: Optional[str],
        trial: Dict[str, Any]
    ) -> Tuple[float, Dict[str, Any]]:
        """
        Compute PGx safety score from pharmacogene variants.
        
        Returns inverted adjustment factor:
        - 1.0 = no variants (fully safe)
        - 0.5 = 50% dose reduction needed
        - 0.0 = contraindicated
        """
        # Try to get drug from trial interventions if not provided
        if not drug:
            interventions = trial.get("interventions", [])
            for intervention in interventions:
                if isinstance(intervention, dict):
                    drug_names = intervention.get("drug_names", []) or intervention.get("drugs", [])
                    if drug_names:
                        drug = drug_names[0] if isinstance(drug_names, list) else drug_names
                        break
        
        if not pharmacogenes:
            return 1.0, {
                "status": "not_screened", 
                "reason": "No germline variants provided",
                "contraindicated": False
            }
        
        if not drug:
            return 1.0, {
                "status": "not_screened",
                "reason": "No drug specified for PGx screening",
                "contraindicated": False
            }
        
        details = {
            "drug": drug,
            "variants_screened": [],
            "contraindicated": False,
            "dose_adjustments": []
        }
        
        min_adjustment = 1.0
        
        try:
            pgx_service = self._get_pgx_service()
            
            # Screen each pharmacogene
            for pgx in pharmacogenes:
                gene = pgx.get("gene", "")
                variant = pgx.get("variant", "")
                
                if not gene:
                    continue
                
                # Use PGx screening service
                screening_result = await pgx_service.screen_drugs(
                    drugs=[{"name": drug}],
                    germline_variants=[pgx],
                    treatment_line=None,
                    prior_therapies=None,
                    disease=None
                )
                
                drug_result = screening_result.get(drug, {})
                adjustment = drug_result.get("adjustment_factor", 1.0)
                tier = drug_result.get("toxicity_tier", "LOW")
                
                details["variants_screened"].append({
                    "gene": gene,
                    "variant": variant,
                    "toxicity_tier": tier,
                    "adjustment_factor": adjustment
                })
                
                if adjustment <= CONTRAINDICATION_THRESHOLD:
                    details["contraindicated"] = True
                    details["reason"] = f"{gene} {variant}: Contraindicated for {drug}"
                    min_adjustment = 0.0
                elif adjustment < min_adjustment:
                    min_adjustment = adjustment
                    reduction_pct = int((1 - adjustment) * 100)
                    details["dose_adjustments"].append(
                        f"{gene} {variant}: {reduction_pct}% dose reduction for {drug}"
                    )
        
        except Exception as e:
            logger.error(f"PGx screening failed: {e}")
            return 1.0, {
                "status": "error",
                "reason": f"PGx screening failed: {str(e)}",
                "contraindicated": False
            }
        
        details["pgx_safety_score"] = min_adjustment
        return min_adjustment, details
    
    def _interpret_score(
        self,
        holistic_score: float,
        mechanism_fit: float,
        eligibility: float,
        pgx_safety: float,
        pgx_details: Dict[str, Any],
        trial: Dict[str, Any],
        IsHardFail: bool = False
    ) -> Tuple[str, str]:
        """Generate interpretation and recommendation."""
        
        nct_id = trial.get("nct_id", trial.get("nctId", "this trial"))
        
        # Check for hard contraindication
        if pgx_details.get("contraindicated"):
            return "CONTRAINDICATED", (
                f"⛔ CONTRAINDICATED for {nct_id}: {pgx_details.get('reason')}. "
                f"Consider alternative trial without this drug class or enroll "
                f"with modified protocol (pre-approved dose adjustment)."
            )
        
        # Check for hard eligibility fail
        if eligibility <= 0.0:
            return "INELIGIBLE", (
                f"❌ INELIGIBLE for {nct_id}: Patient does not meet hard eligibility "
                f"criteria (recruiting status, age, or other requirements). "
                f"Consider alternative trials."
            )
        
        # Interpret holistic score
        if holistic_score >= 0.8:
            return "HIGH", (
                f"✅ HIGH PROBABILITY for {nct_id} (score: {holistic_score:.2f}). "
                f"Strong mechanism alignment ({mechanism_fit:.2f}), meets eligibility "
                f"({eligibility:.2f}), and no significant PGx concerns ({pgx_safety:.2f}). "
                f"Recommend proceeding with enrollment."
            )
        
        elif holistic_score >= 0.6:
            concerns = []
            if mechanism_fit < 0.6:
                concerns.append(f"moderate mechanism fit ({mechanism_fit:.2f})")
            if eligibility < 0.8:
                concerns.append(f"eligibility concerns ({eligibility:.2f})")
            if pgx_safety < 0.8:
                concerns.append(f"dose adjustment may be needed ({pgx_safety:.2f})")
            
            concern_str = ", ".join(concerns) if concerns else "borderline scores"
            return "MEDIUM", (
                f"⚠️ MODERATE PROBABILITY for {nct_id} (score: {holistic_score:.2f}). "
                f"Proceed with caution due to: {concern_str}. "
                f"Consider additional workup before enrollment."
            )
        
        elif holistic_score >= 0.4:
            return "LOW", (
                f"⚠️ LOW PROBABILITY for {nct_id} (score: {holistic_score:.2f}). "
                f"Significant concerns: mechanism fit={mechanism_fit:.2f}, "
                f"eligibility={eligibility:.2f}, PGx safety={pgx_safety:.2f}. "
                f"Consider alternative trials with better alignment."
            )
        
        else:
            return "VERY_LOW", (
                f"❌ VERY LOW PROBABILITY for {nct_id} (score: {holistic_score:.2f}). "
                f"Poor alignment across multiple dimensions. "
                f"Recommend alternative trial search."
            )
    
    async def compute_batch(
        self,
        patient_profile: Dict[str, Any],
        trials: List[Dict[str, Any]],
        pharmacogenes: Optional[List[Dict[str, str]]] = None
    ) -> List[Dict[str, Any]]:
        """
        Compute holistic scores for multiple trials.
        
        Returns ranked list by holistic score (descending).
        """
        results: List[Dict[str, Any]] = []
        # Parallelize scoring
        tasks = []
        
        for trial in trials:
            # Extract drug from trial for PGx screening
            drug = None
            interventions = trial.get("interventions", [])
            for intervention in interventions:
                if isinstance(intervention, dict):
                    drug_names = intervention.get("drug_names", []) or intervention.get("drugs", [])
                    if drug_names:
                        drug = drug_names[0] if isinstance(drug_names, list) else drug_names
                        break
            
            tasks.append(
                self.compute_holistic_score(
                    patient_profile=patient_profile,
                    trial=trial,
                    pharmacogenes=pharmacogenes,
                    drug=drug
                )
            )
        
        # Run all scoring tasks concurrently
        score_results = await asyncio.gather(*tasks, return_exceptions=True)
        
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
                "title": trial.get("title", trial.get("brief_title")),
                "holistic_score": result.holistic_score,
                "mechanism_fit_score": result.mechanism_fit_score,
                "eligibility_score": result.eligibility_score,
                "pgx_safety_score": result.pgx_safety_score,
                "resistance_risk_score": result.resistance_risk_score,
                "interpretation": result.interpretation,
                "recommendation": result.recommendation,
                "caveats": result.caveats,
                # Optional breakdowns (when available) to support deterministic UIs
                "eligibility_breakdown": getattr(result, "eligibility_breakdown", None),
                "pgx_details": getattr(result, "pgx_details", None),
                "mechanism_alignment": getattr(result, "mechanism_alignment", None),
                # Phase 4 Auditability
                "ranking_trace": asdict(result.ranking_trace) if result.ranking_trace else None,
            })
        
        # Sort by holistic score (descending)
        results.sort(key=lambda x: x.get("holistic_score", 0), reverse=True)
        
        return results


# Factory function
_holistic_service_instance = None

def get_holistic_score_service() -> HolisticScoreService:
    """Get singleton instance of HolisticScoreService."""
    global _holistic_service_instance
    if _holistic_service_instance is None:
        _holistic_service_instance = HolisticScoreService()
    return _holistic_service_instance
