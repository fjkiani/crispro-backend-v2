"""
Core service for Ayesha Therapy Fit analysis and SL.
"""
from typing import Dict, Any, List, Optional
from datetime import datetime
import os
import logging
import asyncio
import time
import sys

from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.synthetic_lethality import SyntheticLethalityAgent
from api.services.synthetic_lethality.models import SyntheticLethalityRequest, MutationInput, SLOptions

from .builder import build_profile_for_level, build_mutations_for_api, build_tumor_context_for_api, calculate_completeness_level
from .utils import _as_dict, _env_str, _env_int, _format_confidence
from .scenarios import L2_SCENARIOS, L3_SCENARIOS, SCENARIO_VERSION_HASH

logger = logging.getLogger(__name__)

# ============================================================================
# Scenario preview cache
# ============================================================================
_SCENARIO_PREVIEW_CACHE: Dict[str, Any] = {
    "generated_at": None,
    "ttl_seconds": None,
    "version_hash": None, # Added Version Hash
    "l2": {},
    "l3": {},
    "errors": [],
}

async def run_therapy_fit_analysis(
    profile: Dict[str, Any],
    level: str,
    is_preview: bool = False
) -> Dict[str, Any]:
    """Run Therapy Fit analysis for a given profile and level."""
    orchestrator = EfficacyOrchestrator()
    mutations = build_mutations_for_api(profile)
    tumor_context = build_tumor_context_for_api(profile)
    
    from api.services.efficacy_orchestrator.models import EfficacyRequest
    request = EfficacyRequest(
        model_id="evo2_1b",
        mutations=mutations,
        disease=profile["disease"],
        germline_status=profile["germline_status"],
        tumor_context=tumor_context,
        options={"include_low_confidence": True}
    )

    try:
        response = await orchestrator.predict(request)
        
        # --- PHASE 4: CALIBRATION & WIRING ---
        
        # 1. Calibration Layer (Clinical Preference Bands)
        # Replacing raw score absolute trust with qualitative bands.
        for drug in (response.drugs or []):
            # RUO / anti-hallucination: always carry explicit label status.
            # Default to UNKNOWN unless a deterministic labeling system exists.
            if isinstance(drug, dict) and "label_status" not in drug:
                drug["label_status"] = "UNKNOWN"  # ON_LABEL | OFF_LABEL | UNKNOWN

            # Deterministic panel visibility: expose citations_count even when upstream omits it.
            if isinstance(drug, dict) and "citations_count" not in drug:
                citations = drug.get("citations") or []
                if isinstance(citations, list):
                    drug["citations_count"] = len(citations)
                else:
                    drug["citations_count"] = 0

            score = drug.get("efficacy_score", 0.0)
            if score >= 0.80:
                drug["clinical_band"] = "A (Preferred)"
            elif score >= 0.60:
                drug["clinical_band"] = "B (Good)"
            elif score >= 0.40:
                drug["clinical_band"] = "C (Consider)"
            else:
                drug["clinical_band"] = "D (Low/VUS)"
                
        # 2. Resistance Wiring (The "Prophet" Connection)
        # Explicit check for longitudinal escape signals
        # NOTE: Resistance Prophet wiring is allowed only in explicit debug/validation mode.
        # Avoid silently injecting “escape warnings” into drug cards during normal runs.
        debug_escape = str(os.getenv("AYESHA_THERAPY_FIT_DEBUG_ESCAPE", "0")).strip().lower() in ("1", "true", "yes", "on")
        if debug_escape:
            from api.services.resistance_prophet_service import get_resistance_prophet_service

            resistance_service = get_resistance_prophet_service()

            # Currently focused on PARPi resistance validation (MSK Scope)
            for drug in (response.drugs or []):
                d_name = (drug.get("name") or drug.get("drug") or "").lower()
                if "olaparib" in d_name or "niraparib" in d_name or "rucaparib" in d_name:
                    try:
                        current_features: Dict[str, Any] = {}
                        if tumor_context.get("ctdna_status") == "RISING":
                            current_features["ctdna_status_override"] = "RISING"
                        current_features.update(tumor_context)

                        pred = await resistance_service.predict_resistance(
                            patient_id="INTERNAL_CALL",
                            disease_type="ovarian_cancer",
                            current_sae_features=current_features,
                            baseline_sae_features={},
                            treatment_history=[{"name": "debug_bypass_history"}],
                            current_drug_class="PARP Inhibitor",
                            mutations=mutations,
                        )

                        if isinstance(pred, dict):
                            risk = pred.get("risklevel")
                            warnings = pred.get("warnings", [])
                        else:
                            risk = pred.risk_level.value
                            warnings = pred.warnings

                        if risk in ["HIGH", "MEDIUM"]:
                            if "mechanism_strip" not in drug or not drug["mechanism_strip"]:
                                drug["mechanism_strip"] = {"top_axes": [], "escape_warning": None}

                            warning_text = "Resistance Prophet (debug): escape risk predicted."
                            if warnings:
                                warning_text += f" ({warnings[0]})"
                            drug["mechanism_strip"]["escape_warning"] = warning_text
                    except Exception as rez_e:
                        logger.warning(f"Resistance wiring failed for {d_name}: {rez_e}")

        # --- END PHASE 4 ---

        # Extract pathway scores for downstream explain layers (7D mechanism panel, etc.)
        pathway_scores = {}
        try:
            cb = (response.provenance or {}).get("confidence_breakdown") or {}
            pathway_scores = cb.get("pathway_disruption") or {}
        except Exception:
            pathway_scores = {}

        completeness = calculate_completeness_level(profile)
        return {
            "level": level,
            "is_preview": is_preview,
            "completeness": completeness,
            "mutations_used": mutations,
            "tumor_context_used": tumor_context,
            "drugs": response.drugs or [],
            "pathway_scores": pathway_scores,
            "provenance": response.provenance or {},
            "analysis_date": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Error running Therapy Fit for {level}: {e}", exc_info=True)
        return {"error": str(e), "level": level}

async def _run_sl_bundle(profile: Dict[str, Any], include_explanations: bool) -> Dict[str, Any]:
    """Run SL agent."""
    muts = build_mutations_for_api(profile)
    sl_muts = [
        MutationInput(
            gene=m["gene"].upper(),
            hgvs_p=m.get("hgvs_p"),
            hgvs_c=m.get("hgvs_c"),
            chrom=m.get("chrom"),
            pos=m.get("pos"),
            ref=m.get("ref"),
            alt=m.get("alt")
        ) for m in muts
    ]
    req = SyntheticLethalityRequest(
        disease=profile.get("disease", "ovarian_cancer"),
        mutations=sl_muts,
        options=SLOptions(include_explanations=include_explanations)
    )
    api_base = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
    agent = SyntheticLethalityAgent(api_base=api_base)
    res = await agent.analyze(req)
    return _as_dict(res)

def _preview_from_efficacy_result(level_result: Dict[str, Any]) -> Dict[str, Any]:
    drugs = level_result.get("drugs") or []
    top = drugs[0] if drugs else {}

    def _best_snippet(d: Dict[str, Any]) -> Optional[str]:
        rationale = d.get("rationale") or []
        for r in rationale:
            if isinstance(r, dict) and r.get("explanation"):
                return r.get("explanation")
        if isinstance(rationale, list) and rationale:
            return str(rationale[0])
        return None

    snippet = _best_snippet(top)
    top_k = []
    for d in (drugs[:3] if isinstance(drugs, list) else []):
        if not isinstance(d, dict):
            continue
        top_k.append({
            "name": d.get("name") or d.get("drug") or "unknown",
            "efficacy_score": d.get("efficacy_score", 0.0),
            "confidence": d.get("confidence", 0.0),
            "evidence_tier": d.get("evidence_tier", "unknown"),
            "badges": d.get("badges", []),
            "clinical_band": d.get("clinical_band"),
        })
    return {
        "top_drug": top.get("name") or top.get("drug") or "unknown",
        "confidence": _format_confidence(top.get("confidence", 0.0)),
        "efficacy_score": top.get("efficacy_score", 0.0),
        "evidence_tier": top.get("evidence_tier", "unknown"),
        "rationale": snippet,
        "badges": top.get("badges", []),
        "citations_count": top.get("citations_count", 0),
        "top_k": top_k,
    }

async def compute_scenario_previews_if_needed() -> Dict[str, Any]:
    """
    Compute scenario previews by running real L2/L3 analyses and caching top-N results.
    Checks SCENARIO_VERSION_HASH for validation.
    """
    mode = _env_str("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_MODE", "lazy").lower()
    if mode == "none":
        return _SCENARIO_PREVIEW_CACHE

    ttl = _env_int("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_TTL_SECONDS", 3600)
    now = time.time()
    last = _SCENARIO_PREVIEW_CACHE.get("generated_at")
    cached_hash = _SCENARIO_PREVIEW_CACHE.get("version_hash")
    
    # Invalidate if Hash mismatch OR TTL expired
    hash_match = (cached_hash == SCENARIO_VERSION_HASH)
    ttl_valid = (last is not None and (now - float(last)) < ttl)
    
    if mode != "refresh" and hash_match and ttl_valid:
        return _SCENARIO_PREVIEW_CACHE

    logger.info(f"Refresing scenario cache. Trigger: hash_match={hash_match}, ttl={ttl_valid}")

    _SCENARIO_PREVIEW_CACHE["generated_at"] = now
    _SCENARIO_PREVIEW_CACHE["ttl_seconds"] = ttl
    _SCENARIO_PREVIEW_CACHE["version_hash"] = SCENARIO_VERSION_HASH
    _SCENARIO_PREVIEW_CACHE["errors"] = []
    _SCENARIO_PREVIEW_CACHE["l2"] = {}
    _SCENARIO_PREVIEW_CACHE["l3"] = {}

    for sid in list(L2_SCENARIOS.keys()):
        try:
            profile = build_profile_for_level("l2", scenario_id=sid)
            res = await run_therapy_fit_analysis(profile, "L2", is_preview=True)
            _SCENARIO_PREVIEW_CACHE["l2"][sid] = _preview_from_efficacy_result(res)
        except Exception as e:
            _SCENARIO_PREVIEW_CACHE["errors"].append({"level": "L2", "scenario_id": sid, "error": str(e)})

    default_l2 = "S1_HRDhigh_TMBhigh"
    for sid in list(L3_SCENARIOS.keys()):
        try:
            profile = build_profile_for_level("l3", scenario_id=default_l2, l3_scenario_id=sid)
            res = await run_therapy_fit_analysis(profile, "L3", is_preview=True)
            _SCENARIO_PREVIEW_CACHE["l3"][sid] = _preview_from_efficacy_result(res)
        except Exception as e:
            _SCENARIO_PREVIEW_CACHE["errors"].append({"level": "L3", "scenario_id": sid, "error": str(e)})

    return _SCENARIO_PREVIEW_CACHE
