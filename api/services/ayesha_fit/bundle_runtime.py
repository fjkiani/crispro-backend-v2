"""
Lazy-loaded optional dependencies for the Therapy Fit bundle.

Keeps imports out of FastAPI startup; same semantics as former router globals.
"""
import logging
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

TargetedTherapyService = None
KillChainPolicy = None
normalize_ca125_series: Optional[Callable[..., Any]] = None
rss_service = None
io_risk_benefit_gate: Optional[Callable[..., Any]] = None
io_profile_card: Optional[Callable[..., Any]] = None
io_pathway_safety: Optional[Callable[..., Any]] = None
spe_score_patient: Optional[Callable[..., Any]] = None
SPEContext = None


def lazy_load_bundle_services() -> None:
    """Populate module-level refs on first bundle-related request."""
    global TargetedTherapyService, KillChainPolicy, normalize_ca125_series, rss_service
    global io_risk_benefit_gate, io_profile_card, io_pathway_safety
    global spe_score_patient, SPEContext

    if TargetedTherapyService is None:
        try:
            from api.services.therapy_fit.service import TargetedTherapyService as _T

            TargetedTherapyService = _T
        except Exception as e:
            logger.warning(f"TargetedTherapyService not available: {e}")

    if KillChainPolicy is None:
        try:
            from api.services.kill_chain_policy import KillChainPolicy as _K

            KillChainPolicy = _K
        except Exception as e:
            logger.warning(f"KillChainPolicy not available: {e}")

    if normalize_ca125_series is None:
        try:
            from api.services.ca125_normalizer import normalize_ca125_series as _N

            normalize_ca125_series = _N
        except Exception as e:
            logger.warning(f"ca125_normalizer not available: {e}")

    if rss_service is None:
        try:
            from api.services.rss_service import rss_service as _R

            rss_service = _R
        except Exception as e:
            logger.warning(f"rss_service not available: {e}")

    if io_risk_benefit_gate is None:
        try:
            from api.services.io_engine.io_risk_benefit_gate import evaluate_io_risk_benefit as _IO_RBG

            io_risk_benefit_gate = _IO_RBG
        except Exception as e:
            logger.warning(f"IO risk_benefit_gate not available: {e}")

    if io_profile_card is None:
        try:
            from api.services.io_engine.profile_card import generate_io_profile_card as _IO_PC

            io_profile_card = _IO_PC
        except Exception as e:
            logger.warning(f"IO profile_card not available: {e}")

    if io_pathway_safety is None:
        try:
            from api.services.efficacy_orchestrator.io_pathway_safety import (
                compute_io_pathway_confidence as _IO_PS,
            )

            io_pathway_safety = _IO_PS
        except Exception as e:
            logger.warning(f"IO pathway_safety not available: {e}")

    if spe_score_patient is None:
        try:
            from api.services.spe_engine.scorer import score_patient as _SPE_SP
            from api.services.io_engine.io_risk_benefit_gate import SPEContext as _SPE_CTX

            spe_score_patient = _SPE_SP
            SPEContext = _SPE_CTX
        except Exception as e:
            logger.warning(f"SPE engine not available: {e}")


def attach_kill_chain_fields(
    resistance_gate: Dict[str, Any],
    *,
    kc_state: str,
    kc_score: float,
    kc_is_default: bool,
    ca125_points: List[Dict[str, Any]],
) -> Dict[str, Any]:
    resistance_gate["resistance_risk_policy_ran"] = True
    resistance_gate["resistance_risk_conclusion_is_default"] = kc_is_default
    resistance_gate["kill_chain_state"] = kc_state
    resistance_gate["kill_chain_score"] = round(float(kc_score), 4)
    resistance_gate["kill_chain_score_semantics"] = "safety_score_1_is_safe"
    resistance_gate["ca125_history"] = ca125_points
    return resistance_gate
