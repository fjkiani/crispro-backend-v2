"""
Drug Scoring Loop Helper
Extracts drug scoring loop with gates and lifts.
"""
import os
import sys
import logging
from typing import List, Dict, Optional, Any
from ..models import EfficacyRequest
from ..drug_scorer import DrugScorer
from ..cohort_signals import apply_cohort_lifts
from ..sporadic_gates import apply_sporadic_gates
from ...confidence import create_confidence_config

logger = logging.getLogger(__name__)

# Phase 3: Treatment Line Integration
# Import treatment line services from Ayesha's treatment_lines module
ayesha_path = os.path.join(os.path.dirname(__file__), "../../../../../.cursor/ayesha/treatment_lines")
if os.path.exists(ayesha_path) and ayesha_path not in sys.path:
    sys.path.insert(0, ayesha_path)

try:
    from backend.services.treatment_line_integration import (
        compute_treatment_line_features,
        modulate_confidence_with_treatment_line
    )
    from backend.schemas.treatment_history import TreatmentHistory
    TREATMENT_LINE_AVAILABLE = True
except ImportError:
    TREATMENT_LINE_AVAILABLE = False

async def score_drugs_in_panel(
    drug_scorer: DrugScorer,
    panel: List[Dict],
    seq_scores: List,
    pathway_scores: Dict,
    evidence_results: List,
    clinvar_result: Optional,
    insights: Any,
    confidence_config: Dict,
    panel_disease: str,
    request: EfficacyRequest,
    sl_result: Optional[Dict],
    cohort_signals: Optional,
    fast_mode: bool
) -> List[Dict]:
    """
    Score all drugs in panel with gates and lifts.
    
    Args:
        drug_scorer: Drug scorer instance
        panel: Drug panel list
        seq_scores: Sequence scores
        pathway_scores: Pathway scores dict
        evidence_results: Evidence results list
        clinvar_result: ClinVar result
        insights: Insights bundle
        confidence_config: Confidence config
        panel_disease: Panel disease string
        request: Efficacy request
        sl_result: Synthetic lethality result
        cohort_signals: Cohort signals
        fast_mode: Whether fast mode is enabled
        
    Returns:
        List of drug result dicts
    """
    drugs_out = []
    
    for i, drug in enumerate(panel):
        # Apply ablation mode by masking components
        # Default to SP in fast mode to avoid evidence influence
        ablation = (request.ablation_mode or ("SP" if fast_mode else "SPE")).upper()
        use_S = "S" in ablation
        use_P = "P" in ablation
        use_E = "E" in ablation

        # Shallow copies/masks
        masked_seq_scores = seq_scores if use_S else []
        masked_pathway_scores = pathway_scores if use_P else {}
        masked_evidence = (evidence_results[i] if (use_E and i < len(evidence_results)) else None)

        drug_result = await drug_scorer.score_drug(
            drug, masked_seq_scores, masked_pathway_scores,
            masked_evidence, clinvar_result if use_E else None,
            insights, confidence_config, panel_disease,
            include_fda_badges=bool((request.options or {}).get("include_fda_badges", False)),
            sl_result=sl_result
        )

        # ── Matrix-negative suppression (GAP-04 fix) ──────────────────────────
        # System 2 (SL engine) gates recommended_drugs by the Evidence Matrix.
        # System 1 (efficacy panel) is a static panel that scores drugs regardless
        # of mutation profile. This block enforces the same matrix authority:
        # if the SL engine's evidence_matrix says an axis is Not supported / negative,
        # the drug is DROPPED from the panel entirely — not zeroed and serialized
        # as a ghost payload. The matrix is the sole sovereign over therapy display.
        _matrix_suppressed = False
        if sl_result and isinstance(sl_result, dict):
            _em = (
                sl_result.get("evidence_matrix")
                or (sl_result.get("provenance") or {}).get("evidence_matrix")
            )
            if _em and isinstance(_em, dict) and _em.get("rows"):
                try:
                    from api.services.synthetic_lethality.v3.multimodal.pharmacologic_analyzer import (
                        _DRUG_TO_AXIS,
                    )
                    from api.services.synthetic_lethality.v3_contract.matrix import (
                        matrix_axis_tiers,
                        tier_allows_drug_recommendation,
                    )
                    _drug_name_lower = (drug.get("name") or "").lower()
                    _drug_axis = _DRUG_TO_AXIS.get(_drug_name_lower)
                    if _drug_axis:
                        _axis_tiers = matrix_axis_tiers(_em)
                        _drug_tier = _axis_tiers.get(_drug_axis)
                        if _drug_tier and not tier_allows_drug_recommendation(_drug_tier):
                            logger.debug(
                                "matrix_negative_suppression: dropping %s (axis=%s tier=%s)",
                                drug.get("name"), _drug_axis, _drug_tier,
                            )
                            _matrix_suppressed = True
                except Exception as _sup_exc:
                    logger.debug(
                        "matrix_negative_suppression skipped for %s: %s",
                        drug.get("name"), _sup_exc,
                    )
        if _matrix_suppressed:
            continue  # Drop the drug entirely — do not serialize a ghost payload
        # ── End matrix-negative suppression ───────────────────────────────────
        
        # Apply cohort lifts if enabled
        if cohort_signals:
            original_confidence = drug_result.confidence
            drug_result.confidence = apply_cohort_lifts(
                original_confidence, cohort_signals, drug["name"]
            )
        
        # Apply sporadic cancer gates
        sporadic_gates_provenance = None
        germline_status = getattr(request, 'germline_status', 'unknown')
        tumor_context_data = getattr(request, 'tumor_context', None)
        
        should_apply_sporadic_gates = (
            (tumor_context_data is not None and tumor_context_data) or
            (germline_status and germline_status != "unknown")
        )
        
        if should_apply_sporadic_gates:
            try:
                # Convert TumorContext object to dict if needed
                tumor_context_dict = None
                if tumor_context_data:
                    if hasattr(tumor_context_data, '__dict__'):
                        tumor_context_dict = tumor_context_data.__dict__
                    elif isinstance(tumor_context_data, dict):
                        tumor_context_dict = tumor_context_data
                
                # Apply sporadic gates
                original_efficacy = drug_result.efficacy_score
                original_confidence = drug_result.confidence
                
                adjusted_efficacy, adjusted_confidence, sporadic_rationale = apply_sporadic_gates(
                    drug_name=drug["name"],
                    drug_class=drug.get("class", ""),
                    moa=drug.get("moa", ""),
                    efficacy_score=drug_result.efficacy_score,
                    confidence=drug_result.confidence,
                    germline_status=germline_status,
                    tumor_context=tumor_context_dict
                )
                
                # Update drug result if gates changed anything
                if adjusted_efficacy != original_efficacy or adjusted_confidence != original_confidence:
                    drug_result.efficacy_score = adjusted_efficacy
                    drug_result.confidence = adjusted_confidence
                
                # Track provenance
                if sporadic_rationale:
                    sporadic_gates_provenance = {
                        "germline_status": germline_status,
                        "level": sporadic_rationale[-1].get("level", "L0") if sporadic_rationale else "L0",
                        "gates_applied": [r["gate"] for r in sporadic_rationale if "gate" in r],
                        "efficacy_delta": adjusted_efficacy - original_efficacy,
                        "confidence_delta": adjusted_confidence - original_confidence,
                        "rationale": sporadic_rationale
                    }
            except Exception as e:
                logger.warning(f"⚠️  Sporadic gates computation failed for {drug['name']}: {e}")
                sporadic_gates_provenance = {"error": str(e)}
        
        # Apply treatment line modulation if enabled
        treatment_line_provenance = None
        if TREATMENT_LINE_AVAILABLE and request.treatment_history:
            try:
                treatment_hist = TreatmentHistory(**request.treatment_history)
                treatment_line_features = compute_treatment_line_features(
                    drug_name=drug["name"],
                    disease=request.disease or "unknown",
                    treatment_history=treatment_hist
                )
                original_confidence = drug_result.confidence
                modulated_confidence, rationale = modulate_confidence_with_treatment_line(
                    base_confidence=original_confidence,
                    treatment_line_features=treatment_line_features
                )
                drug_result.confidence = modulated_confidence
                treatment_line_provenance = {
                    "current_line": treatment_line_features["current_line"],
                    "prior_therapies": treatment_line_features["prior_therapies"],
                    "line_appropriateness": treatment_line_features["line_appropriateness"],
                    "cross_resistance_risk": treatment_line_features["cross_resistance_risk"],
                    "sequencing_fitness": treatment_line_features["sequencing_fitness"],
                    "nccn_category": treatment_line_features["nccn_category"],
                    "confidence_penalty": original_confidence - modulated_confidence,
                    "rationale": rationale
                }
            except Exception as e:
                logger.warning(f"⚠️  Treatment line computation failed for {drug['name']}: {e}")
                treatment_line_provenance = {"error": str(e)}
        
        # Convert to dict and add provenance
        drug_dict = drug_result.__dict__

        # -----------------------------------------------------------------
        # Feasibility Gate (RUO) — DEPRECATED: Agent 2's evidence_artifacts
        # injection ran AFTER the orchestrator call, wasting compute on
        # structurally impossible drugs. Now using feasibility_gate.py which
        # runs gate-first in therapy_fit/scoring.py.
        #
        # This block surfaces the evidence manifest + RUO flags from the
        # canonical therapy_fit candidates panel for /api/efficacy/predict
        # compatibility. The actual quarantine logic lives in scoring.py.
        # -----------------------------------------------------------------
        try:
            from api.services.therapy_fit.feasibility_gate import compute_feasibility

            # Check if this drug has feasibility data from the panel
            feasibility_data = drug.get("feasibility_gate")
            if feasibility_data:
                feasibility_result = compute_feasibility(drug)
                drug_dict["feasibility_result"] = feasibility_result

                # Surface evidence manifest and RUO flags
                if drug.get("evidence_manifest"):
                    drug_dict["evidence_manifest"] = drug["evidence_manifest"]
                if drug.get("ruo_reasons"):
                    drug_dict["ruo_reasons"] = drug["ruo_reasons"]

                # Quarantine: if feasibility FAILS, cap confidence and suppress efficacy
                if feasibility_result.get("verdict") == "FAIL_EXPOSURE_MISMATCH":
                    try:
                        drug_dict["confidence"] = min(float(drug_dict.get("confidence") or 0.0), 0.15)
                    except Exception:
                        drug_dict["confidence"] = 0.0
                    drug_dict["efficacy_score"] = 0.0
        except Exception as e:
            logger.debug(f"feasibility_gate check skipped: {e}")

        if treatment_line_provenance:
            drug_dict["treatment_line_provenance"] = treatment_line_provenance
        if sporadic_gates_provenance:
            drug_dict["sporadic_gates_provenance"] = sporadic_gates_provenance
        
        drugs_out.append(drug_dict)
    
    # Sort by confidence
    drugs_out.sort(key=lambda d: d["confidence"], reverse=True)
    
    return drugs_out
