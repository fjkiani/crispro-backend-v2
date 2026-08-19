"""Research shadow block assembly and the ZETA_S3_RESEARCH_ENABLED feature flag.

Contract
--------
The shadow block is *additive telemetry*. It is attached to the Resistance Prophet
response under a single key and is structurally incapable of changing:

    * the legacy/clinical resistance probability
    * signal aggregation (``compute_probability``)
    * risk stratification (``stratify_risk``)
    * treatment ranking, Kill Chain routing, eligibility or recommendations

``ZETA_S3_RESEARCH_ENABLED`` is disabled by default and gates **computation and
display only**. Enabling it must not perturb any clinical field - there is a test that
asserts byte-identical clinical output with the flag on and off.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

from api.services.resistance_prophet.research import gates as gates_mod
from api.services.resistance_prophet.research import s3_precomputed, track_b_v3

SCHEMA_VERSION = "resistance_prophet.research.shadow.v1"
SHADOW_KEY = "research_shadow"
FLAG_NAME = "ZETA_S3_RESEARCH_ENABLED"

_TRUTHY = {"1", "true", "yes", "on"}

#: Terminal states reported by this integration.
TERMINAL_STATES = (
    "RESISTANCE_PROPHET_SHADOW_INTEGRATION_COMPLETE",
    "TRACK_B_CLINICAL_DEFAULT_NOT_AUTHORIZED",
    "S3_RESEARCH_STRATIFICATION_OPERATIONAL",
    "CLINICAL_DECISION_USE_NOT_AUTHORIZED",
)

#: Fields the shadow block is forbidden from touching in the clinical response.
PROTECTED_CLINICAL_KEYS = (
    "resistance_probability", "probability", "confidence", "risk_level",
    "signals", "signals_detected", "recommended_actions", "actions",
    "treatment_ranking", "eligibility", "kill_chain",
)


def is_research_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """True only when the flag is explicitly set to a truthy value. Default: False."""
    e = os.environ if env is None else env
    return str(e.get(FLAG_NAME, "")).strip().lower() in _TRUTHY


def build_research_shadow(
    expression: Optional[Mapping[str, Any]] = None,
    precomputed_s3: Optional[Any] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Assemble the research shadow block.

    When the flag is disabled, no scorer runs and no model output is produced - only
    the disabled marker and the (informational) gate report.
    """
    enabled = is_research_enabled(env)
    block: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "flag": FLAG_NAME,
        "enabled": enabled,
        "mode": "shadow",
        "influences_routing": False,
        "influences_probability_aggregation": False,
        "intended_use": "RESEARCH_STRATIFICATION",
        "clinical_use": "CLINICAL_DECISION_USE_NOT_AUTHORIZED",
        "terminal_states": list(TERMINAL_STATES),
        "gates": gates_mod.gate_report(),
    }

    if not enabled:
        block["status"] = "DISABLED_BY_DEFAULT"
        block["note"] = (
            "%s is not set. Research scorers were not computed. This flag gates "
            "computation and display only." % FLAG_NAME
        )
        block["models"] = {}
        return block

    block["status"] = "EVALUATED_SHADOW_RUO"
    track_b = track_b_v3.evaluate(expression)
    track_b.update({"lifecycle": "DEPRECATED_FAILED_VALIDATION", "active_scoring": False})
    models: Dict[str, Any] = {"track_b_v3": track_b}
    if precomputed_s3 is not None:
        models["s3_resistance_oriented"] = s3_precomputed.evaluate(precomputed_s3)
    else:
        models["s3_resistance_oriented"] = {
            "model": s3_precomputed.MODEL_ID,
            "schema_version": s3_precomputed.SCHEMA_VERSION,
            "status": "NOT_PROVIDED_PRECOMPUTED_S3_REQUIRED",
            "raw_s3": None,
            "resistance_oriented_score": None,
            "research_stratum": None,
            "absolute_risk": None,
            "influences_routing": False,
            "bam_scoring": {
                "supported": False,
                "gate": "S3_BAM_SCORING_NOT_IMPLEMENTED",
                "reason": (
                    "s3 cannot be computed from a BAM in this repository; supply a "
                    "provenance-verified precomputed s3 value."
                ),
            },
        }
    block["models"] = models

    # Structural invariant: no model may claim routing influence.
    for name, m in models.items():
        if m.get("influences_routing") is not False:
            raise AssertionError("research model %r must not influence routing" % (name,))
    return block


def assert_no_routing_influence(clinical_before: Mapping[str, Any], clinical_after: Mapping[str, Any]) -> None:
    """Assert protected clinical fields are unchanged by shadow attachment."""
    for k in PROTECTED_CLINICAL_KEYS:
        if clinical_before.get(k) != clinical_after.get(k):
            raise AssertionError(
                "shadow integration changed protected clinical field %r: %r -> %r"
                % (k, clinical_before.get(k), clinical_after.get(k))
            )


def attach(
    response: Dict[str, Any],
    expression: Optional[Mapping[str, Any]] = None,
    precomputed_s3: Optional[Any] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Attach the shadow block to a Prophet response without touching clinical fields.

    Fail-open on the clinical path: if shadow assembly raises for any reason, the
    clinical response is returned unmodified apart from an error marker. A research
    telemetry defect must never take down the clinical path.
    """
    snapshot = {k: response.get(k) for k in PROTECTED_CLINICAL_KEYS}
    try:
        response[SHADOW_KEY] = build_research_shadow(
            expression=expression, precomputed_s3=precomputed_s3, env=env
        )
    except Exception as exc:  # pragma: no cover - defensive
        response[SHADOW_KEY] = {
            "schema_version": SCHEMA_VERSION,
            "status": "SHADOW_ERROR",
            "error": str(exc),
            "influences_routing": False,
        }
    after = {k: response.get(k) for k in PROTECTED_CLINICAL_KEYS}
    assert_no_routing_influence(snapshot, after)
    return response
