"""Resistance Prophet → bundle resistance_gate + boardroom framing."""
import asyncio
import dataclasses
import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def frame_boardroom_outcome(
    risk_level: str,
    probability: float,
    signals: list,
) -> Dict[str, Any]:
    """Translate raw resistance signals into clinician-language Outcome A or B."""
    diamond_detected = any(
        s.get("detected") and "Diamond" in (s.get("rationale") or "")
        for s in signals
    )
    mfap4_detected = any(
        s.get("detected") and "MFAP4" in (s.get("rationale") or "")
        for s in signals
    )

    if probability < 0.3 and not mfap4_detected:
        return {
            "outcome": "A",
            "label": "Convergent Evidence (Go-Forward)",
            "summary": (
                "Mechanistic vulnerability signal (SL) plus independent model-derived "
                "resistance screen did not flag intrinsic resistance. "
                "Mechanism-driven therapy/trial selection is more defensible."
            ),
            "evidence": {
                "diamond_corroboration": diamond_detected,
                "mfap4_intrinsic_risk": False,
                "resistance_probability": round(probability, 3),
            },
            "action": "Proceed with SL-guided therapy/trial selection.",
        }

    if mfap4_detected or probability >= 0.5:
        return {
            "outcome": "B",
            "label": "Resistance Veto (Slow Down / Redirect)",
            "summary": (
                "Resistance screen flags baseline non-responsiveness risk. "
                "SL hypothesis should be treated as hypothesis-generating, not action-driving. "
                "Validate further before committing to mechanism-driven selection."
            ),
            "evidence": {
                "diamond_corroboration": diamond_detected,
                "mfap4_intrinsic_risk": mfap4_detected,
                "resistance_probability": round(probability, 3),
            },
            "action": (
                "Validate further: RNA-seq (intrinsic resistance confirmation), "
                "CA-125 baseline/kinetics (monitoring). Consider trials that "
                "account for intrinsic resistance."
            ),
        }

    return {
        "outcome": "INCONCLUSIVE",
        "label": "Insufficient Signal",
        "summary": (
            f"Resistance probability ({probability:.0%}) is moderate. "
            "Additional data needed for definitive gating."
        ),
        "evidence": {
            "diamond_corroboration": diamond_detected,
            "mfap4_intrinsic_risk": mfap4_detected,
            "resistance_probability": round(probability, 3),
        },
        "action": "Order missing tests (RNA-seq, CA-125) to resolve.",
    }


async def compute_resistance_gate(
    profile: Dict[str, Any],
    ca125_history: Optional[List[Dict[str, Any]]] = None,
    sae_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute resistance gating for the bundle."""
    sae_features = profile.get("sae_features")
    requested_sae_mode = sae_mode or profile.get("sae_mode")
    if not sae_features and requested_sae_mode != "ruo":
        return {
            "status": "NOT_EVALUATED",
            "reason": "No SAE features available in profile",
            "boardroom_outcome": {
                "outcome": "INCONCLUSIVE",
                "label": "Data Missing",
                "summary": (
                    "Cannot evaluate resistance: SAE features "
                    "(Diamond model + transcriptomic expression) not available. "
                    "Order RNA-seq and genomic profiling."
                ),
                "action": "Order missing tests to enable resistance gating.",
            },
        }

    try:
        from api.services.resistance_prophet_service import (
            get_resistance_prophet_service,
            _extract_coordinate_variants,
        )

        service = get_resistance_prophet_service()

        _drug_class = (
            profile.get("current_drug_class")
            or profile.get("tumor_context", {}).get("current_drug_class")
            or profile.get("treatment_context", {}).get("drug_class")
            or "unknown"
        )
        logger.info("[ResistanceGate] current_drug_class=%r (derived from profile)", _drug_class)

        _timing_context: Optional[Dict[str, Any]] = None
        if ca125_history:
            try:
                _timing_context = {
                    "ca125_series": [
                        {"value": pt.get("value"), "date": pt.get("date")}
                        for pt in ca125_history
                        if pt.get("value") is not None
                    ],
                    "source": "bundle_ca125_history",
                }
                logger.info(
                    "[ResistanceGate] passing ca125_history (%d pts) as timing_context",
                    len(ca125_history),
                )
            except Exception as _tc_e:
                logger.warning("[ResistanceGate] failed to build timing_context: %s", _tc_e)

        _coord_vars = _extract_coordinate_variants(
            mutations=profile.get("somatic_mutations", []),
            tumor_context=profile.get("tumor_context"),
            patient_profile=profile,
        )
        _forced_gate_mode = (os.getenv("AYESHA_RESISTANCE_GATE_MODE") or "").strip().lower()
        if _forced_gate_mode in ("heuristic", "proxy", "ruo"):
            _effective_mode = _forced_gate_mode
        else:
            _effective_mode = (
                "ruo"
                if (requested_sae_mode == "ruo" or bool(_coord_vars))
                else (requested_sae_mode or "heuristic")
            )

        _gate_timeout = float(os.getenv("AYESHA_RESISTANCE_GATE_TIMEOUT_SECONDS", "8.0"))
        try:
            prediction = await asyncio.wait_for(
                service.predict_resistance(
                    patient_id=profile.get("patient_id", "AK"),
                    disease_type=profile.get("disease", "ovarian_cancer"),
                    current_sae_features=sae_features or {},
                    baseline_sae_features={},
                    treatment_history=[],
                    current_drug_class=_drug_class,
                    mutations=profile.get("somatic_mutations", []),
                    return_object=True,
                    mode=_effective_mode,
                    timing_context=_timing_context,
                ),
                timeout=_gate_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "[ResistanceGate] mode=%s timed out after %.1fs — falling back to heuristic",
                _effective_mode,
                _gate_timeout,
            )
            prediction = await service.predict_resistance(
                patient_id=profile.get("patient_id", "AK"),
                disease_type=profile.get("disease", "ovarian_cancer"),
                current_sae_features=sae_features or {},
                baseline_sae_features={},
                treatment_history=[],
                current_drug_class=_drug_class,
                mutations=profile.get("somatic_mutations", []),
                return_object=True,
                mode="heuristic",
                timing_context=_timing_context,
            )

        if hasattr(prediction, "model_dump"):
            data = prediction.model_dump()
        elif hasattr(prediction, "dict"):
            data = prediction.dict()
        elif dataclasses.is_dataclass(prediction):
            data = dataclasses.asdict(prediction)
        elif hasattr(prediction, "__dict__"):
            data = prediction.__dict__
        else:
            data = prediction if isinstance(prediction, dict) else {}

        risk_level = data.get("risk_level", "LOW")
        if hasattr(risk_level, "value"):
            risk_level = risk_level.value
        elif hasattr(risk_level, "name"):
            risk_level = risk_level.name
        risk_level = str(risk_level)
        probability = data.get("probability", 0.0)
        signals_detected = data.get("signals_detected", [])
        active_signals = [s for s in signals_detected if s.get("detected")]
        prov = data.get("provenance") or {}
        resolved_sae_mode = prov.get("sae_mode") or (
            "heuristic_fallback_only" if _effective_mode == "ruo" else "heuristic"
        )

        return {
            "status": "EVALUATED",
            "risk_level": risk_level,
            "resistance_probability": round(probability, 4),
            "therapy_fit_modifier": round(max(0.0, min(1.0, 1.0 - probability)), 3),
            "signals_detected_count": len(active_signals),
            "signals": active_signals,
            "boardroom_outcome": frame_boardroom_outcome(risk_level, probability, signals_detected),
            "drug_class_used": _drug_class,
            "ca125_context_passed": _timing_context is not None,
            "sae_mode": resolved_sae_mode,
            "provenance": prov,
        }

    except Exception as e:
        logger.warning("Resistance gate computation failed: %s", e)
        return {
            "status": "ERROR",
            "reason": str(e),
            "boardroom_outcome": {
                "outcome": "INCONCLUSIVE",
                "label": "Evaluation Failed",
                "summary": f"Resistance gating could not be computed: {e}",
                "action": "Investigate error; resistance gating skipped for this bundle.",
            },
        }