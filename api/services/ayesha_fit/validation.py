"""
Validation logic for Ayesha Therapy Fit.
"""
from typing import Dict, Any, List, Optional
import os
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

def validate_scenario(level: str, scenario_id: str, scenario_data: Dict[str, Any]) -> List[str]:
    """Validate scenario schema and requirements."""
    from .scenarios import BASELINE_EXPR
    errors = []
    
    lvl = level.upper()
    if lvl == "L2":
        completeness = scenario_data.get("completeness_score", 0.0)
        if not (0.70 <= completeness <= 0.80):
            errors.append(f"L2 completeness should be 0.70-0.80, got {completeness}")
        tumor_additions = scenario_data.get("tumor_context_additions", {})
        if "hrd_score" not in tumor_additions:
            errors.append("L2 scenario missing hrd_score")
        if "tmb" not in tumor_additions:
            errors.append("L2 scenario missing tmb")
            
    elif lvl == "L3":
        completeness = scenario_data.get("completeness_score", 0.0)
        if not (0.82 <= completeness <= 0.88):
            errors.append(f"L3 completeness should be 0.82-0.88, got {completeness}")
        tumor_additions = scenario_data.get("tumor_context_additions", {})
        expr = tumor_additions.get("expression", {})
        if not expr:
            errors.append("L3 scenario missing expression dict")
        else:
            missing_genes = set(BASELINE_EXPR.keys()) - set(expr.keys())
            if len(missing_genes) > 50:
                errors.append(f"L3 scenario missing {len(missing_genes)} required genes")
                
    if errors:
        raise ValueError(f"Scenario {scenario_id} validation failed: {'; '.join(errors)}")
    return errors

def validate_demo_scenarios(strict: Optional[bool] = None, prune_on_failure: bool = True) -> Dict[str, Any]:
    """Validate all registered scenarios."""
    from .scenarios import L2_SCENARIOS, L3_SCENARIOS
    from .constants import AYESHA_BASE_PROFILE
    from .utils import normalize_scenario_payload
    from .builder import build_mutations_for_api, build_tumor_context_for_api
    import copy

    def _env_bool(name: str) -> Optional[bool]:
        raw = os.getenv(name)
        if raw is None: return None
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    strict_env = _env_bool("AYESHA_THERAPY_FIT_SCENARIO_STRICT")
    if strict is None:
        if strict_env is not None:
            strict = strict_env
        else:
            env = os.getenv("ENVIRONMENT", "development").lower()
            strict = env in ("dev", "development", "local")

    def _fail(msg: str):
        if strict: raise RuntimeError(msg)
        logger.error(msg)

    report = {
        "validated_at": datetime.now().isoformat(),
        "l2": {"ok": [], "failed": []},
        "l3": {"ok": [], "failed": []}
    }

    # L2 Validation
    for sid in list(L2_SCENARIOS.keys()):
        try:
            s_norm = normalize_scenario_payload("L2", sid, L2_SCENARIOS[sid])
            validate_scenario("L2", sid, s_norm)
            profile = copy.deepcopy(AYESHA_BASE_PROFILE)
            profile["somatic_mutations"] = s_norm.get("somatic_mutations", [])
            profile["tumor_context"].update(s_norm.get("tumor_context_additions", {}))
            if len(build_mutations_for_api(profile)) == 0:
                raise ValueError("Empty mutations")
            report["l2"]["ok"].append(sid)
        except Exception as e:
            report["l2"]["failed"].append({"id": sid, "error": str(e)})
            _fail(f"L2 Invalid: {sid}: {e}")
            if prune_on_failure: L2_SCENARIOS.pop(sid, None)

    # L3 Validation
    for sid in list(L3_SCENARIOS.keys()):
        try:
            s_norm = normalize_scenario_payload("L3", sid, L3_SCENARIOS[sid])
            validate_scenario("L3", sid, s_norm)
            report["l3"]["ok"].append(sid)
        except Exception as e:
            report["l3"]["failed"].append({"id": sid, "error": str(e)})
            _fail(f"L3 Invalid: {sid}: {e}")
            if prune_on_failure: L3_SCENARIOS.pop(sid, None)

    return report
