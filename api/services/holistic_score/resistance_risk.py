"""
Resistance Risk Scorer — Holistic Score Package

Computes resistance risk score using Kill Chain policy or Resistance Prophet.
Extracted from HolisticScoreService._compute_resistance_risk() (Feb 23 2026).

Score semantics (authoritative):
    score = 1.0 − P(resistance)   →   range [0.0, 1.0]
    1.0 = low resistance probability = GOOD (treatment likely effective)
    0.0 = high resistance probability = BAD (treatment likely ineffective)

Priority:
    1. kill_chain in patient_profile  → Kill Chain policy (patient-derived)
    2. sae_features present           → Resistance Prophet
    3. Neither present               → default 0.5 (neutral/RUO)
"""

import logging
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


async def compute_resistance_risk(
    patient_profile: Dict[str, Any],
    drug: Optional[str],
    trial: Dict[str, Any],
    resistance_service=None
) -> Tuple[float, Dict[str, Any]]:
    """
    Compute resistance risk score.

    Args:
        patient_profile: Patient data (may include kill_chain, sae_features)
        drug: Drug name from trial (optional)
        trial: Trial dict (used to extract drug if not provided)
        resistance_service: Lazily-injected resistance prophet service

    Returns:
        (score: float, provenance: Dict)
    """
    # ── Kill Chain short-circuit (highest priority) ────────────────────────
    kill_chain = patient_profile.get("kill_chain")
    if kill_chain is not None:
        try:
            kc_score, kc_is_default, kc_prov = kill_chain.get_resistance_risk_score()
            return kc_score, {
                "source": "kill_chain_policy",
                "kill_chain_state": kill_chain.state.value,
                "resistance_risk_score": kc_score,
                "resistance_risk_policy_ran": True,
                "resistance_risk_conclusion_is_default": kc_is_default,
                "provenance": kc_prov,
                "risk_level": "LOW" if kc_score >= 0.5 else "HIGH",
                "ruo": True,
            }
        except Exception as e:
            logger.warning(f"[KillChain] get_resistance_risk_score() failed: {e}; falling through to SAE path")

    # ── SAE features path ──────────────────────────────────────────────────
    sae_features = patient_profile.get("sae_features")

    if not sae_features:
        return 0.5, {
            "risk_level": "UNKNOWN",
            "reason": "No SAE features provided",
            "source": "default",
            "kill_chain_state": None,
            "resistance_risk_policy_ran": False,
            "resistance_risk_conclusion_is_default": True,
        }

    try:
        if resistance_service is None:
            from api.services.resistance_prophet_service import get_resistance_prophet_service
            resistance_service = get_resistance_prophet_service()

        # Extract drug from trial if not provided
        if not drug:
            for intervention in trial.get("interventions", []):
                if isinstance(intervention, dict):
                    drug_names = intervention.get("drug_names", []) or intervention.get("drugs", [])
                    if drug_names:
                        drug = drug_names[0] if isinstance(drug_names, list) else drug_names
                        break

        drug_class = "PARP_inhibitor" if drug and "olaparib" in drug.lower() else (drug or "unknown")

        prediction = await resistance_service.predict_resistance(
            patient_id=patient_profile.get("patient_id", "ANON"),
            disease_type=patient_profile.get("disease", "ovarian"),
            current_sae_features=sae_features,
            baseline_sae_features=None,
            treatment_history=[],
            current_drug_class=drug_class,
            mutations=patient_profile.get("mutations")
        )

        resistance_prob = prediction.get("probability", 0.0)
        risk_level = prediction.get("risk_level", "LOW")
        score = max(0.0, min(1.0, 1.0 - resistance_prob))

        return round(score, 3), {
            "risk_level": risk_level,
            "probability": resistance_prob,
            "drug_class": drug_class,
            "source": "resistance_prophet",
            "kill_chain_state": None,
            "resistance_risk_policy_ran": False,
            "resistance_risk_conclusion_is_default": False,
        }

    except Exception as e:
        logger.warning(f"Resistance prediction failed: {e}")
        return 0.5, {
            "risk_level": "ERROR",
            "error": str(e),
            "source": "resistance_prophet_error",
            "kill_chain_state": None,
            "resistance_risk_policy_ran": False,
            "resistance_risk_conclusion_is_default": True,
        }
