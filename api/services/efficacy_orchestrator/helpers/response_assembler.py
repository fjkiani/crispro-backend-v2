"""
Response Assembler Helper
Extracts response assembly logic.
"""
from typing import List, Dict, Optional, Any
from ..models import EfficacyResponse
from ..config import MIN_CONFIDENCE_THRESHOLD
from ..ruo_honesty import build_ruo_status

def assemble_response(
    response: EfficacyResponse,
    drugs_out: List[Dict],
    seq_scores: List,
    pathway_scores: Dict,
    cohort_signals: Optional,
    calibration_snapshot: Optional,
    request: Any,
    sl_result: Optional[Dict],
    insights: Any,
    clinvar_result: Optional
) -> EfficacyResponse:
    """
    Assemble final response with provenance.
    
    Args:
        response: Response object to populate
        drugs_out: List of drug result dicts
        seq_scores: Sequence scores
        pathway_scores: Pathway scores
        cohort_signals: Cohort signals
        calibration_snapshot: Calibration snapshot
        request: Efficacy request
        sl_result: Synthetic lethality result
        insights: Insights bundle
        clinvar_result: ClinVar result
        
    Returns:
        Populated response object
    """
    filtered_count_before = len(drugs_out)
    
    # FILTER: Remove low-confidence defaults
    include_low_confidence = bool((request.options or {}).get("include_low_confidence", False))
    if include_low_confidence:
        response.provenance["low_confidence_filter"] = "skipped_by_request_option"
        filtered_count_after = len(drugs_out)
    else:
        drugs_out = [d for d in drugs_out if d.get("confidence", 0.0) >= MIN_CONFIDENCE_THRESHOLD]
        filtered_count_after = len(drugs_out)
    
    # If all drugs filtered, add explicit NONE entry
    if not drugs_out:
        drugs_out = [{
            "name": "NONE",
            "confidence": 0.0,
            "moa": "Insufficient evidence",
            "evidence_tier": "insufficient",
            "rationale": [{
                "type": "threshold",
                "message": f"All drugs scored below confidence threshold ({MIN_CONFIDENCE_THRESHOLD})"
            }]
        }]
        response.provenance['low_confidence_filter'] = True
        response.provenance['rejected_all_drugs'] = True
        response.provenance['filtered_count'] = filtered_count_before
    else:
        response.provenance['confidence_threshold_applied'] = MIN_CONFIDENCE_THRESHOLD
        response.provenance['filtered_count'] = filtered_count_after
        response.provenance['rejected_count'] = filtered_count_before - filtered_count_after
    
    # Determine overall evidence tier
    if drugs_out:
        top_drug = drugs_out[0]
        response.evidence_tier = top_drug["evidence_tier"]
        
        # Add confidence breakdown for top drug
        response.provenance["confidence_breakdown"] = {
            "top_drug": top_drug.get("name"),
            "confidence": top_drug.get("confidence"),
            "tier": top_drug.get("evidence_tier"),
            "badges": top_drug.get("badges", []),
            "rationale": top_drug.get("rationale", []),
            "S_contribution": next((r.get("percentile", 0) for r in top_drug.get("rationale", []) if r.get("type") == "sequence"), 0),
            "P_contribution": next((r.get("percentile", 0) for r in top_drug.get("rationale", []) if r.get("type") == "pathway"), 0),
            "E_contribution": next((r.get("strength", 0) for r in top_drug.get("rationale", []) if r.get("type") == "evidence"), 0),
            "pathway_disruption": pathway_scores
        }
    
    # Extract SAE features if requested
    if (request.options or {}).get("include_sae_features"):
        try:
            from api.services.sae_service import extract_sae_features_from_real_data, sae_features_to_dict
            
            sae_bundle = extract_sae_features_from_real_data(
                variant=request.mutations[0] if request.mutations else {},
                evo_scores={
                    "delta": seq_scores[0].sequence_disruption if seq_scores else 0.0,
                    "calibrated_seq_percentile": (seq_scores[0].calibrated_seq_percentile or 0.0) if seq_scores else 0.0,
                    "hotspot_floor_applied": False
                } if seq_scores else None,
                insights={
                    "functionality": getattr(insights, "functionality", 0.0),
                    "chromatin": getattr(insights, "chromatin", 0.0),
                    "essentiality": getattr(insights, "essentiality", 0.0),
                    "regulatory": getattr(insights, "regulatory", 0.0)
                },
                pathway_disruption=pathway_scores,
                fusion_score=None,
                clinvar_data=(
                    (lambda c: (
                        {"classification": (
                            c.get("classification") or 
                            (c.get("clinvar",{}) if isinstance(c.get("clinvar"), dict) else {}).get("classification")
                        )}
                    ))(getattr(clinvar_result, "deep_analysis", {}))
                    if getattr(clinvar_result, "deep_analysis", None) else None
                ),
                toxicity_factors=None,
                offtarget_result=None,
                evidence_data=None,
                cohort_signals=cohort_signals if cohort_signals else None
            )
            
            response.sae_features = sae_features_to_dict(sae_bundle)
            
            if "confidence_breakdown" in response.provenance:
                response.provenance["confidence_breakdown"]["sae_attribution"] = {
                    "boosting_features": sae_bundle.boosting_features,
                    "limiting_features": sae_bundle.limiting_features,
                    "overall_impact": sae_bundle.overall_impact
                }
            
            response.provenance["sae_enabled"] = True
        except Exception as e:
            response.provenance["sae_error"] = str(e)
            response.provenance["sae_enabled"] = False
    
    # Set response fields
    response.drugs = drugs_out
    response.cohort_signals = cohort_signals
    response.calibration_snapshot = calibration_snapshot
    response.scoring_strategy = {
        "approach": seq_scores[0].scoring_mode if seq_scores else "none",
        "source": seq_scores[0].scoring_strategy.get("source", "unknown") if seq_scores else "unknown",
        "models_tested": seq_scores[0].scoring_strategy.get("models_tested", []) if seq_scores else [],
        "windows_tested": seq_scores[0].scoring_strategy.get("windows_tested", []) if seq_scores else [],
        "ablation_mode": (request.ablation_mode or "SPE").upper()
    }
    
    # ── AOCS OV-PLATINUM-01 RUO honesty surface ──────────────────────────────
    # If any scored drug carried the S-quarantine block (platinum/ovarian context),
    # surface the RUO disclaimer + honest sequence status + AOCS null summary at the
    # top level of provenance. Additive keys only; no clinical/predictive claims.
    try:
        _s_quarantined = any(
            isinstance(d, dict) and d.get("s_quarantine") for d in (drugs_out or [])
        )
        response.provenance["ruo_status"] = build_ruo_status(_s_quarantined)
    except Exception:
        # Never fail assembly on the honesty surface; default to a safe RUO stamp.
        response.provenance["ruo_status"] = build_ruo_status(False)

    # Minimal provenance for lifts/components used
    response.provenance["lifts"] = {
        "ablation_mode": (request.ablation_mode or "SPE").upper()
    }
    
    # Optional: trials shortlist stub
    try:
        if (request.options or {}).get("include_trials_stub"):
            response.provenance["trials"] = {
                "shortlist_compression": "50+ → 7",
                "categories": {"likely": 3, "potential": 4, "unlikely": 0}
            }
    except Exception:
        pass
    
    return response
