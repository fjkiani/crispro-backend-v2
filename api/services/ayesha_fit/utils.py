"""
Utility functions for Ayesha Therapy Fit.
"""
from typing import Dict, Any, List, Optional
from datetime import datetime
import dataclasses
import os

def _env_str(key: str, default: str) -> str:
    return os.environ.get(key, default)

def _env_int(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, default))
    except (ValueError, TypeError):
        return default

def _format_confidence(score: float) -> str:
    if not isinstance(score, (int, float)):
        return "Low"
    if score >= 0.9: return "High"
    if score >= 0.7: return "Medium"
    return "Low"

def _normalize_mutation_dict(m: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize mutation dict keys."""
    if not isinstance(m, dict):
        return {}
    out = dict(m)
    if out.get("hgvs_p") is None and out.get("hgvsp") is not None:
        out["hgvs_p"] = out.get("hgvsp")
    if out.get("hgvs_c") is None and out.get("hgvsc") is not None:
        out["hgvs_c"] = out.get("hgvsc")
    if out.get("chrom") is None and out.get("chromosome") is not None:
        out["chrom"] = out.get("chromosome")
    if out.get("pos") is None and out.get("position") is not None:
        out["pos"] = out.get("position")
    return out

def normalize_scenario_payload(level: str, scenario_id: str, scenario_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize scenario payloads."""
    from .scenarios import BASELINE_EXPR
    
    if not isinstance(scenario_data, dict):
        return {}
    
    s = dict(scenario_data)
    lvl = str(level or "").upper()
    
    if "somatic_mutations" not in s and "somaticmutations" in s:
        s["somatic_mutations"] = s.get("somaticmutations")
    if "tumor_context_additions" not in s and "tumorcontextadditions" in s:
        s["tumor_context_additions"] = s.get("tumorcontextadditions")
    
    muts = s.get("somatic_mutations") or []
    if isinstance(muts, dict):
        muts = [muts]
    if isinstance(muts, list):
        s["somatic_mutations"] = [_normalize_mutation_dict(m) for m in muts if isinstance(m, dict)]
    else:
        s["somatic_mutations"] = []
    
    tca = s.get("tumor_context_additions") or {}
    if not isinstance(tca, dict):
        tca = {}
    
    if tca.get("ca125_value") is None and tca.get("ca125value") is not None:
        tca["ca125_value"] = tca.get("ca125value")
    
    if tca.get("hrd_score") is None and tca.get("hrdscore") is not None:
        tca["hrd_score"] = tca.get("hrdscore")
    if tca.get("tmb") is None and tca.get("tmbscore") is not None:
        tca["tmb"] = tca.get("tmbscore")
    
    expr = tca.get("expression")
    
    if isinstance(expr, dict) and expr:
        tca["expression"] = {**BASELINE_EXPR, **expr}
        tca["expression_source"] = "synthetic_baseline+scenario_overrides"
    elif lvl == "L3" and expr == {}:
        tca["expression"] = expr
        
    s["tumor_context_additions"] = tca
    return s

def _as_dict(obj: Any) -> Any:
    """JSON-serializable dict conversion."""
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    if isinstance(obj, (list, tuple)):
        return [_as_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _as_dict(v) for k, v in obj.items()}
    return obj

def _infer_effective_assembly(profile: Dict[str, Any], mutations_used: List[Dict[str, Any]], tumor_context_used: Dict[str, Any]) -> str:
    """Infer genome assembly."""
    for m in (mutations_used or []):
        b = m.get("build") or m.get("genome_build") or m.get("assembly")
        if isinstance(b, str) and b.strip():
            return b.strip()
    tc_b = tumor_context_used.get("genome_build") or tumor_context_used.get("assembly")
    if isinstance(tc_b, str) and tc_b.strip():
        return tc_b.strip()
    return "unknown"
