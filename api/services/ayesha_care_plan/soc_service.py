"""
Ayesha SOC (Standard of Care) Service

Handles SOC recommendations for Ayesha's care plan.
"""

import logging
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


class AyeshaSOCService:
    """Service for SOC recommendations"""
    
    def __init__(self):
        pass

    def _build_guideline_soc_base(
        self,
        has_ascites: bool,
        has_peritoneal_disease: bool,
    ) -> Dict[str, Any]:
        """
        Deterministic SOC builder (guideline copy).
        This is intentionally static/guideline-based (NOT a prediction).
        """
        regimen_name = "Carboplatin AUC 5-6 + Paclitaxel 175 mg/m²"
        rationale = "NCCN Category 1 for first-line Stage IVB HGSOC"

        add_ons: List[Dict[str, Any]] = []
        if has_ascites or has_peritoneal_disease:
            add_ons.append(
                {
                    "drug": "Bevacizumab 15 mg/kg",
                    "rationale": (
                        "Based on evidence from first-line trials (GOG-0218/ICON7), bevacizumab can be considered "
                        "in advanced disease/high-risk features; patient-specific contraindications apply."
                    ),
                    "confidence": 0.90,
                }
            )

        return {
            "regimen": regimen_name,
            # Backwards compatibility: explicit None to indicate "Guideline (Non-Probabilistic)"
            "confidence": None,
            "rationale": rationale,
            "add_ons": add_ons,
            "evidence": ["NCCN Guidelines v2024", "GOG-218", "ICON7"],
        }
    
    def get_soc_recommendation(
        self,
        has_ascites: bool = False,
        has_peritoneal_disease: bool = False,
        drug_predictions: Optional[list] = None,
        base_soc: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Get SOC recommendation for Stage IVB ovarian cancer.
        
        Args:
            has_ascites: Presence of ascites
            has_peritoneal_disease: Presence of peritoneal disease
            drug_predictions: Optional list of drug efficacy predictions (from WIWFM/SPE)
            base_soc: Optional baseline SOC object (e.g., from trials router). Will be enriched in-place.
        
        Returns:
            SOC recommendation dict with engine validation
        """
        # 1) Build deterministic guideline SOC base (or use provided base_soc)
        soc: Dict[str, Any] = dict(base_soc or self._build_guideline_soc_base(has_ascites, has_peritoneal_disease))

        # Ensure bevacizumab add-on gating is applied even if base_soc came from another builder.
        # We only add if not already present.
        if has_ascites or has_peritoneal_disease:
            add_ons = soc.get("add_ons") if isinstance(soc.get("add_ons"), list) else []
            has_bev = any("bevacizumab" in str(a.get("drug", "")).lower() for a in add_ons if isinstance(a, dict))
            if not has_bev:
                add_ons.append(
                    {
                        "drug": "Bevacizumab 15 mg/kg",
                        "rationale": (
                            "Based on evidence from first-line trials (GOG-0218/ICON7), bevacizumab can be considered "
                            "in advanced disease/high-risk features; patient-specific contraindications apply."
                        ),
                        "confidence": 0.90,
                    }
                )
            soc["add_ons"] = add_ons

        # 2) Make provenance explicit: guideline vs patient-fit
        guideline_confidence = soc.get("confidence")
        soc["guideline_confidence"] = guideline_confidence
        soc["confidence_kind"] = "guideline"
        # Backwards compatibility: keep `confidence` as guideline confidence (never patient-fit).
        soc["confidence"] = guideline_confidence

        engine_validation: Optional[Dict[str, Any]] = None
        engine_validation_status = "wiwfm_not_run"  # default: never imply validation happened
        patient_fit_score: Optional[float] = None
        patient_fit_confidence: Optional[float] = None
        # Debug-friendly context for the UI (kept RUO + non-claimy)
        available_prediction_drugs: List[str] = []
        missing_backbone_drugs: List[str] = []
        
        # Validation via Engine (SPE)
        if drug_predictions:
            engine_validation_status = "wiwfm_missing_drugs"  # upgraded to `wiwfm_run` if we can compute
            # Robust lookup with synonyms
            drug_map = {}
            synonyms = {
                "carboplatin": ["carboplatin", "paraplatin"],
                "paclitaxel": ["paclitaxel", "taxol", "abraxane", "nab-paclitaxel"]
            }
            
            for d in drug_predictions:
                name_lower = str(d.get("name", "")).lower()
                # Map to canonical name
                canonical = name_lower
                for k, v in synonyms.items():
                    if any(s in name_lower for s in v):
                        canonical = k
                        break
                drug_map[canonical] = d
                if name_lower:
                    available_prediction_drugs.append(name_lower)

            carbo_pred = drug_map.get("carboplatin")
            taxol_pred = drug_map.get("paclitaxel")
            
            if carbo_pred and taxol_pred:
                # Efficacy Score: How well it works for THIS patient (0-1)
                carbo_eff = float(carbo_pred.get("efficacy_score", 0.0))
                taxol_eff = float(taxol_pred.get("efficacy_score", 0.0))
                patient_fit_score = (carbo_eff + taxol_eff) / 2.0
                
                # Confidence: How sure the engine is about that score (0-1)
                carbo_conf = float(carbo_pred.get("confidence", 0.0))
                taxol_conf = float(taxol_pred.get("confidence", 0.0))
                patient_fit_confidence = (carbo_conf + taxol_conf) / 2.0
                
                engine_validation = {
                    "patient_fit_score": round(patient_fit_score, 2),
                    "patient_fit_confidence": round(patient_fit_confidence, 2),
                    "backbone_inputs": {
                        "carboplatin": {
                            "efficacy_score": round(carbo_eff, 3),
                            "confidence": round(carbo_conf, 3),
                        },
                        "paclitaxel": {
                            "efficacy_score": round(taxol_eff, 3),
                            "confidence": round(taxol_conf, 3),
                        },
                    },
                    "computation": {
                        "patient_fit_score": "avg(carboplatin.efficacy_score, paclitaxel.efficacy_score)",
                        "patient_fit_confidence": "avg(carboplatin.confidence, paclitaxel.confidence)",
                        "scope": "SOC backbone only (carboplatin + paclitaxel); add-ons are guideline suggestions",
                    },
                    "note": (
                        f"Validation: Carboplatin (Fit {carbo_eff:.2f}, Conf {carbo_conf:.2f}) + "
                        f"Paclitaxel (Fit {taxol_eff:.2f}, Conf {taxol_conf:.2f}). "
                        f"Avg Fit: {patient_fit_score:.2f}"
                    )
                }
                engine_validation_status = "wiwfm_run"
            else:
                # Provide explicit, non-vague reason for UI (and logs).
                if not carbo_pred:
                    missing_backbone_drugs.append("carboplatin")
                if not taxol_pred:
                    missing_backbone_drugs.append("paclitaxel")
                logger.warning(
                    "SOC Service: WIWFM ran but SOC backbone drugs missing for validation. "
                    f"missing={missing_backbone_drugs} available={available_prediction_drugs[:20]}"
                )
        else:
            engine_validation_status = "wiwfm_not_run"
        
        soc["engine_validation_status"] = engine_validation_status
        soc["engine_validation"] = engine_validation
        soc["patient_fit_score"] = None if patient_fit_score is None else round(float(patient_fit_score), 2)
        soc["patient_fit_confidence"] = None if patient_fit_confidence is None else round(float(patient_fit_confidence), 2)
        soc["available_prediction_drugs"] = available_prediction_drugs[:30] if available_prediction_drugs else []
        soc["missing_backbone_drugs"] = missing_backbone_drugs[:] if missing_backbone_drugs else []
        # Optional string for UI: always safe because derived only from status/fields above
        if engine_validation_status != "wiwfm_run":
            if engine_validation_status == "wiwfm_not_run":
                soc["patient_fit_note"] = (
                    "WIWFM overlay not computed for SOC backbone in this response (WIWFM not run or no predictions returned)."
                )
            elif engine_validation_status == "wiwfm_missing_drugs":
                soc["patient_fit_note"] = (
                    "WIWFM ran, but SOC backbone validation needs both carboplatin + paclitaxel predictions. "
                    f"Missing: {', '.join(missing_backbone_drugs) if missing_backbone_drugs else 'unknown'}."
                )
            else:
                soc["patient_fit_note"] = "WIWFM overlay not computed for SOC backbone in this response."
        else:
            soc["patient_fit_note"] = engine_validation.get("note") if engine_validation else "Therapy Fit validation computed."
        
        # 3) Explicit discordance flag (guideline high-confidence vs patient-fit low)
        # This prevents UI from implying "high confidence = good for this patient".
        alignment_flag: Dict[str, Any]
        if engine_validation_status != "wiwfm_run" or patient_fit_score is None:
            if engine_validation_status == "wiwfm_missing_drugs":
                msg = (
                    "WIWFM ran, but SOC backbone overlay could not be computed because required backbone drugs "
                    f"were not present in WIWFM outputs: missing={missing_backbone_drugs or ['unknown']}."
                )
            elif engine_validation_status == "wiwfm_not_run":
                msg = "WIWFM overlay was not computed for SOC backbone in this response."
            else:
                msg = "WIWFM overlay was not computed for SOC backbone in this response."
            alignment_flag = {
                "status": "not_evaluable",
                "severity": "info",
                "message": msg,
                "guideline_confidence": round(guideline_confidence, 2) if guideline_confidence is not None else None,
                "patient_fit_score": soc.get("patient_fit_score"),
                "patient_fit_confidence": soc.get("patient_fit_confidence"),
                "note": "Guideline confidence and patient-fit are different concepts; avoid patient-fit language unless WIWFM ran.",
            }
        else:
            # Severity thresholds are intentionally conservative (manager-safe UX).
            fit = float(patient_fit_score)
            sev = "ok"
            msg = "Guideline SOC and Therapy Fit appear aligned."
            if guideline_confidence and guideline_confidence >= 0.90 and fit <= 0.40:
                sev = "alarm"
                msg = (
                    "Potential discordance: guideline SOC is high-confidence, but Therapy Fit is low. "
                    "Review patient-specific contraindications, tumor context, and missing biomarkers."
                )
            elif guideline_confidence and guideline_confidence >= 0.90 and fit <= 0.60:
                sev = "warn"
                msg = (
                    "Possible discordance: guideline SOC is high-confidence, but Therapy Fit is moderate/low. "
                    "Consider whether additional tumor context (HRD/TMB/MSI, somatic mutations) would change fit."
                )

            extra_notes: List[str] = []
            if patient_fit_confidence is not None and float(patient_fit_confidence) < 0.40:
                extra_notes.append("Engine confidence is low; treat Therapy Fit as RUO/low-certainty.")
            # We currently validate only the core carboplatin+paclitaxel backbone.
            if soc.get("add_ons"):
                extra_notes.append("Add-ons are guideline suggestions; engine validation (if present) covers core backbone only.")

            alignment_flag = {
                "status": "evaluated",
                "severity": sev,
                "message": msg,
                "guideline_confidence": round(guideline_confidence, 2) if guideline_confidence is not None else None,
                "patient_fit_score": round(fit, 2),
                "patient_fit_confidence": None if patient_fit_confidence is None else round(float(patient_fit_confidence), 2),
                "notes": extra_notes,
            }

        soc["alignment_flag"] = alignment_flag

        # Backwards compatibility: Append note to rationale if UI doesn't showing engine_validation (optional)
        if engine_validation:
            try:
                if isinstance(soc.get("rationale"), str):
                    soc["rationale"] += f" | {engine_validation['note']}"
            except Exception:
                pass

        # Ensure provenance object exists and carries explicit status
        prov = soc.get("provenance") if isinstance(soc.get("provenance"), dict) else {}
        prov.update(
            {
                "guideline_source": prov.get("guideline_source") or "NCCN Guidelines v2024",
                "engine_validation_status": engine_validation_status,
            }
        )
        soc["provenance"] = prov
            
        return soc


def get_ayesha_soc_service() -> AyeshaSOCService:
    """Get singleton instance of Ayesha SOC service"""
    global _soc_service_instance
    if _soc_service_instance is None:
        _soc_service_instance = AyeshaSOCService()
    return _soc_service_instance


_soc_service_instance: Optional[AyeshaSOCService] = None
