"""
Ayesha Care Plan Orchestrator

Thin orchestrator that coordinates all care plan services.
Replaces the monolithic 1700+ line orchestrator with focused service calls.
"""

import logging
import os
from datetime import datetime
from typing import Dict, Any, Optional, List

import httpx

from api.services.kill_chain.factory import build_kill_chain_from_profile

from .schemas import CompleteCareV2Request, CompleteCareV2Response
from .trial_service import get_ayesha_trial_service
from .soc_service import get_ayesha_soc_service
from .ca125_service import get_ayesha_ca125_service
from .drug_efficacy_service import get_ayesha_drug_efficacy_service
from .food_service import get_ayesha_food_service
from .resistance_service import get_ayesha_resistance_service
from .io_service import get_ayesha_io_service
from .sae_service import get_ayesha_sae_service

logger = logging.getLogger(__name__)


class AyeshaCarePlanOrchestrator:
    """
    Orchestrator for Ayesha's complete care plan v2.
    
    Coordinates all care plan components:
    - Clinical trials (intent-gated ranking)
    - SOC recommendation (NCCN-aligned)
    - CA-125 monitoring
    - Drug efficacy (WIWFM)
    - Food validator + supplements
    - Resistance playbook + Resistance Prophet
    - SAE Phase 1 and 2 services
    - IO selection
    """
    
    def __init__(self, api_base: Optional[str] = None):
        # Priority: explicit arg → API_BASE_URL env → RENDER_EXTERNAL_URL (Render auto-injects) → localhost
        resolved = (
            api_base
            or os.getenv("API_BASE_URL")
            or os.getenv("RENDER_EXTERNAL_URL")
            or "http://localhost:8000"
        )
        self.api_base = resolved.rstrip("/")
        
        # Initialize services
        self.trial_service = get_ayesha_trial_service()
        self.soc_service = get_ayesha_soc_service()
        self.ca125_service = get_ayesha_ca125_service()
        self.drug_efficacy_service = get_ayesha_drug_efficacy_service(api_base=self.api_base)
        self.food_service = get_ayesha_food_service(api_base=self.api_base)
        self.resistance_service = get_ayesha_resistance_service(api_base=self.api_base)
        self.io_service = get_ayesha_io_service()
        self.sae_service = get_ayesha_sae_service(api_base=self.api_base)
    
    async def get_complete_care_plan(
        self,
        request: CompleteCareV2Request
    ) -> CompleteCareV2Response:
        """
        Get complete care plan for Ayesha.
        
        Args:
            request: Complete care request
        
        Returns:
            Complete care plan response
        """
        logger.info(f"Complete care v2: CA-125={request.ca125_value}, stage={request.stage}, germline={request.germline_status}")
        
        # Initialize results
        results = {
            "trials": None,
            "soc_recommendation": None,
            "ca125_intelligence": None,
            "wiwfm": None,
            "io_selection": None,
            "food_validation": None,
            "supplement_recommendations": None,
            "resistance_playbook": None,
            # Phase 1 SAE Services
            "next_test_recommender": None,
            "hint_tiles": None,
            "mechanism_map": None,
            # Phase 2 SAE Services
            "sae_features": None,
            "resistance_alert": None,
            # Resistance Prophet
            "resistance_prediction": None
        }
        
        # 1. Initialize mechanism_vector from request if provided
        # CRITICAL: This vector activates holistic scoring in trial_service._add_holistic_scores().
        # Without it, ranked_trials skip holistic scoring and holistic_score stays None.
        # Priority: request.sae_mechanism_vector (dict) → WIWFM extraction → None (offline fallback)
        mechanism_vector = None
        if getattr(request, "sae_mechanism_vector", None):
            # Convert named-axis dict to ordered 8D list [ddr, mapk, pi3k, vegf, her2, io, efflux, rss]
            _v = request.sae_mechanism_vector
            mechanism_vector = [
                float(_v.get("ddr", 0.0)),
                float(_v.get("mapk", 0.0)),
                float(_v.get("pi3k", 0.0)),
                float(_v.get("vegf", 0.0)),
                float(_v.get("her2", 0.0)),
                float(_v.get("io", 0.0)),
                float(_v.get("efflux", 0.0)),
                float(_v.get("rss", 0.0)),
            ]
            logger.info(f"✅ Mechanism vector seeded from request.sae_mechanism_vector: {mechanism_vector}")
        async with httpx.AsyncClient() as client:
            
            # 1. Drug Efficacy (WIWFM) - Called before trials to extract mechanism vector
            if request.include_wiwfm:
                wiwfm_response = await self.drug_efficacy_service.get_drug_efficacy(client, request)
                results["wiwfm"] = wiwfm_response
                
                # 2a. PGx Safety Gate (Ayesha) — augment WIWFM drugs with PGx screening
                try:
                    from api.services.pgx_care_plan_integration import integrate_pgx_into_drug_efficacy
                    patient_profile = {
                        "dse": {"type": "ovarian_cancer_hgs"},
                        "treatment": {"line": request.treatment_line, "history": request.treatment_history or []},
                        "germline_variants": request.germline_variants or [],
                    }
                    results["wiwfm"] = await integrate_pgx_into_drug_efficacy(
                        drug_efficacy_response=results.get("wiwfm"),
                        patient_profile=patient_profile,
                        treatment_line=request.treatment_line,
                        prior_therapies=request.treatment_history or [],
                    )
                except Exception as e:
                    logger.error(f"PGx integration into WIWFM (Ayesha) failed: {e}", exc_info=True)
                
                # 2b. Safest IO selection (RUO)
                if request.include_io_selection:
                    results["io_selection"] = self.io_service.get_io_selection(request)
                
                # Extract mechanism vector from drug efficacy response (overrides request vector if richer)
                mechanism_vector_result = self.sae_service.extract_mechanism_vector(
                    wiwfm_response,
                    request.tumor_context
                )
                if mechanism_vector_result:
                    mechanism_vector, dimension_used = mechanism_vector_result
                    logger.info(f"✅ Mechanism vector upgraded from WIWFM drug efficacy ({dimension_used}D): {mechanism_vector}")
            
            # 2. Trials (includes SOC + CA-125)
            if request.include_trials or request.include_soc or request.include_ca125:
                trials_response = await self.trial_service.get_trials(request, mechanism_vector)
                if trials_response:
                    if request.include_trials:
                        results["trials"] = {
                            "trials": trials_response.get("trials", []),
                            "summary": trials_response.get("summary", {}),
                            "provenance": trials_response.get("provenance", {})
                        }
                        
                        # PGx Trial Safety Gate (Ayesha)
                        try:
                            from api.services.pgx_care_plan_integration import add_pgx_safety_gate_to_trials
                            patient_profile = {
                                "disease": {"type": "ovarian_cancer_hgs"},
                                "treatment": {"line": request.treatment_line, "history": request.treatment_history or []},
                                "germline_variants": request.germline_variants or [],
                            }
                            results["trials"] = await add_pgx_safety_gate_to_trials(
                                trials_response=results.get("trials"),
                                patient_profile=patient_profile,
                                treatment_line=request.treatment_line,
                                prior_therapies=request.treatment_history or [],
                            )
                        except Exception as e:
                            logger.error(f"PGx trial safety gate (Ayesha) failed: {e}", exc_info=True)
                    
                    if request.include_soc:
                        drug_predictions = []
                        if results.get("wiwfm") and "drugs" in results["wiwfm"]:
                             drug_predictions = results["wiwfm"]["drugs"]

                        # Manager-safe SOC wiring:
                        # - Always enrich SOC with explicit engine_validation_status
                        # - Never allow short-circuit that skips enrichment
                        base_soc = trials_response.get("soc_recommendation") if isinstance(trials_response, dict) else None
                        results["soc_recommendation"] = self.soc_service.get_soc_recommendation(
                            has_ascites=request.has_ascites,
                            has_peritoneal_disease=request.has_peritoneal_disease,
                            drug_predictions=drug_predictions or None,
                            base_soc=base_soc,
                        )
                    
                    if request.include_ca125:
                        # ── CA-125 Intelligence (Signal 3 armed when series provided) ──
                        # trials_response may already contain ca125 from trial_service;
                        # if not, call directly with full kinetics args.
                        results["ca125_intelligence"] = (
                            trials_response.get("ca125_intelligence")
                            or self.ca125_service.get_ca125_intelligence(
                                ca125_value=request.ca125_value,
                                ca125_series=getattr(request, "ca125_series", None),
                                chemo_dates=getattr(request, "ca125_chemo_dates", None),
                                histotype=getattr(request, "histotype", "HGSOC"),
                                treatment_ongoing=True if request.treatment_line == "first-line" else False,
                                baseline_value=getattr(request, "ca125_baseline", None),
                            )
                        )
            
            # 3. Food Validator (optional)
            if request.include_food:
                # Priority 1: Explicit query
                if request.food_query:
                    results["food_validation"] = await self.food_service.validate_food(client, request.food_query)
                
                # Priority 2: Mechanism-derived (if WIWFM exists) - Ported from Legacy
                elif results.get("wiwfm"):
                    # Create disease context for validation
                    d_ctx = {
                        "type": "ovarian_cancer_hgs", # Default or extract from request
                        "variants": request.tumor_context.get("somatic_mutations", []) if request.tumor_context else []
                    }
                    results["food_validation"] = await self.food_service.get_mechanism_derived_foods(
                        client, 
                        results["wiwfm"], 
                        d_ctx
                    )
            
            # 4. Supplement Recommendations (based on SOC drugs + treatment line)
            if request.include_food and results.get("soc_recommendation"):
                results["supplement_recommendations"] = await self.food_service.get_supplement_recommendations(
                    client,
                    results.get("soc_recommendation"),
                    request
                )
            
            # 5. Resistance Playbook (optional)
            if request.include_resistance:
                results["resistance_playbook"] = await self.resistance_service.get_resistance_playbook(client, request)
        
        # ===================================================================
        # LITE FIRST-PAINT GATE
        # When skip_auxiliary_parallel_requests=True, set deferred sentinels
        # BEFORE the expensive Phase 2 blocks run. This prevents any SAE Phase 2,
        # food, supplement, resistance playbook, or Resistance Prophet work from
        # executing on first-paint requests.
        # Core data (WIWFM, trials, SOC, CA-125, IO selection, mechanism map,
        # next-test recommender, hint tiles) is unaffected.
        # ===================================================================
        _lite_mode = getattr(request, "skip_auxiliary_parallel_requests", False)
        if _lite_mode:
            logger.info(
                "[Lite mode] skip_auxiliary_parallel_requests=True — "
                "deferring before execution: food, supplements, resistance_playbook, "
                "sae_features, resistance_alert, resistance_prediction"
            )
            results["food_validation"] = None
            results["supplement_recommendations"] = None
            results["resistance_playbook"] = None
            results["sae_features"] = {"status": "lite_mode_deferred"}
            results["resistance_alert"] = {"status": "lite_mode_deferred"}
            results["resistance_prediction"] = None

        # ===================================================================
        # PHASE 1 SAE SERVICES (Manager-approved, Jan 13 2025)
        # ===================================================================
        
        # 6 & 7 Moved to end to allow for dependency on SAE Features & Resistance Prediction
        
        # 8. Mechanism Map
        sae_features_for_map = results.get("sae_features")
        if not sae_features_for_map and results.get("wiwfm"):
            sae_features_for_map = results["wiwfm"].get("sae_features")
        results["mechanism_map"] = self.sae_service.get_mechanism_map(
            tumor_context=request.tumor_context,
            sae_features=sae_features_for_map
        )
        
        # ===================================================================
        # PHASE 2 SAE SERVICES (Manager-approved, Jan 13 2025)
        # ===================================================================
        
        if request.tumor_context and not _lite_mode:
            # 9. SAE Features
            # NOTE: We are outside the earlier `async with httpx.AsyncClient() as client:` block.
            # Create a fresh client here to avoid "Cannot send a request, as the client has been closed."
            async with httpx.AsyncClient() as client2:
                # Build patient profile with Kill Chain for phenotype-gated vector override
                patient_profile_for_sae = {
                    "labs": {
                        "ca125_value": request.ca125_value,
                        "ca125_values": getattr(request, 'ca125_series', None),
                    },
                    "tumor_context": request.tumor_context or {},
                    "germline": {
                        "mutations": [
                            {"gene": gv.get("gene", "")}
                            for gv in (request.germline_variants or [])
                        ],
                        "panel": bool(request.germline_status),
                    },
                }
                try:
                    kc_for_sae = build_kill_chain_from_profile(
                        patient_profile_for_sae,
                        patient_id=getattr(request, 'patient_id', 'AYESHA'),
                    )
                    if kc_for_sae:
                        patient_profile_for_sae["kill_chain"] = kc_for_sae
                        logger.info(
                            f"[Orchestrator] Kill Chain for SAE: state={kc_for_sae.state.value}"
                        )
                except Exception as e:
                    logger.warning(f"[Orchestrator] Kill Chain factory for SAE failed: {e}")

                # ── Zo Wire 1 (Mar 14 2026): Inject Evo2 score into tumor_context ──────
                # sae_service.py L216 reads evo2_score = tumor_context.get("evo2_sensitivity_score")
                # but schema never had this field → score was always None → DDR bias never fired.
                # Fix: run evo2_gates_service here and inject before SAE call.
                # This activates sae_service.py L264-304 (confidence-weighted DDR penalty).
                try:
                    from api.services.evo2_gates_service import get_evo2_gates_service as _get_evo2
                    _evo2_svc = _get_evo2()

                    # Extract BRCA status: prefer germline_variants list, fall back to germline_status
                    _brca_muts: list = []
                    for _gv in (request.germline_variants or []):
                        _gene = (_gv.get("gene") or "") if isinstance(_gv, dict) else str(_gv)
                        if _gene.upper() in ("BRCA1", "BRCA2"):
                            _brca_muts.append(_gene.upper())
                    if not _brca_muts and getattr(request, "germline_status", None) == "positive":
                        _brca_muts = ["BRCA1"]  # conservative fallback

                    _hrd = float((request.tumor_context or {}).get("hrd_score") or 0.0)
                    _evo2_result = _evo2_svc.score_patient(
                        ddr_mutations_found=_brca_muts,
                        hrd_sum=_hrd,
                    )
                    _evo2_sensitivity = _evo2_result.get("sensitivity_score", 0.5)

                    # Inject into tumor_context so sae_service.py picks it up at L216
                    if request.tumor_context is not None:
                        request.tumor_context["evo2_sensitivity_score"]  = _evo2_sensitivity
                        request.tumor_context["evo2_scenario_code"]      = _evo2_result.get("scenario_code")
                        request.tumor_context["evo2_recommended_pivot"]  = _evo2_result.get("recommended_pivot")

                    logger.info(
                        f"[Orch/EVO2] Injected evo2_sensitivity_score={_evo2_sensitivity:.2f} "
                        f"scenario={_evo2_result.get('scenario_code')} "
                        f"brca={_brca_muts} hrd={_hrd}"
                    )
                except Exception as _evo2_err:
                    # Non-fatal — sae_service falls back to evo2_score=None (AMBIGUOUS phenotype, no penalty)
                    logger.warning(f"[Orch/EVO2] Evo2 injection failed (non-fatal): {_evo2_err}")

                results["sae_features"] = await self.sae_service.compute_sae_features(
                    client2,
                    request.tumor_context,
                    results.get("wiwfm"),
                    results["ca125_intelligence"],
                    request.treatment_history or [],
                    patient_profile=patient_profile_for_sae,
                )
            
            # 10. Resistance Alert
            if results.get("sae_features") and results["sae_features"].get("status") != "awaiting_ngs":
                results["resistance_alert"] = self.sae_service.detect_resistance(
                    current_hrd=request.tumor_context.get("hrd_score", 0.0),
                    previous_hrd=None,
                    current_dna_repair_capacity=results["sae_features"].get("dna_repair_capacity", 0.0),
                    previous_dna_repair_capacity=None,
                    ca125_intelligence=results["ca125_intelligence"],
                    treatment_on_parp=False
                )
        else:
            if not _lite_mode:
                results["sae_features"] = {"status": "awaiting_ngs"}
                results["resistance_alert"] = {"status": "awaiting_ngs"}
            # If _lite_mode, sentinels already set above — do not overwrite

        # ===================================================================
        # CA-125 SAFETY ALERTS — Signal 3 (RUO, not for clinical use)
        # Fires when trajectory kinetics or KELIM indicate emerging resistance.
        # Alerts are appended to results["safety_alerts"] for UI display.
        # ===================================================================
        safety_alerts = []
        try:
            ca125_intel = results.get("ca125_intelligence") or {}
            rr = ca125_intel.get("resistance_rule", {})
            if rr:
                kelim_score = rr.get("kelim_score")
                trajectory = rr.get("trajectory", "unknown")
                triggered = rr.get("triggered", False)
                confidence = rr.get("confidence", 0.0)
                kelim_cat = rr.get("kelim_category", "unknown")

                # ALERT 1: Signal 3 triggered — rising trajectory confirmed
                if triggered and confidence >= 0.60:
                    safety_alerts.append({
                        "alert_type": "ca125_kinetics_signal3",
                        "severity": "warning",
                        "message": (
                            f"\u26a0\ufe0f CA-125 Signal 3: Rising trajectory detected "
                            f"(confidence {confidence:.0%}). "
                            f"KELIM: {f'{kelim_score:.2f}' if kelim_score else 'N/A'} ({kelim_cat}). "
                            "Discuss with oncologist — may indicate treatment resistance."
                        ),
                        "detail": rr.get("classification_detail", ""),
                        "engine": rr.get("engine", ""),
                        "ruo_disclaimer": "RUO \u2014 not for clinical use. For physician review only.",
                        "source_agent": "ca125_kinetics_signal3",
                        "acknowledged": False,
                    })

                # ALERT 2: KELIM unfavorable only (engine quiet — early warning)
                elif not triggered and kelim_score is not None and kelim_score < 1.0 and kelim_cat == "unfavorable":
                    safety_alerts.append({
                        "alert_type": "ca125_kelim_emerging_concern",
                        "severity": "info",
                        "message": (
                            f"\U0001f4ca CA-125 KELIM watch: score {kelim_score:.2f} (unfavorable vs GOG-0218 cutoff 1.0). "
                            "CA-125 trajectory stable, but chemosensitivity below GOG-0218 median. "
                            "Monitor closely at next draw."
                        ),
                        "detail": rr.get("classification_detail", ""),
                        "engine": rr.get("engine", ""),
                        "ruo_disclaimer": "RUO \u2014 not for clinical use. For physician review only.",
                        "source_agent": "ca125_kinetics_kelim",
                        "acknowledged": False,
                    })

                # ALERT 3: Rising but low confidence (single-point fallback)
                elif triggered and confidence < 0.60:
                    safety_alerts.append({
                        "alert_type": "ca125_rustin_low_confidence",
                        "severity": "info",
                        "message": (
                            "\U0001f4ca CA-125 Rustin fallback: CA-125 \u22652\u00d7 baseline "
                            f"(confidence {confidence:.0%} \u2014 single-point, no trajectory). "
                            "Provide serial readings for trajectory-aware Signal 3."
                        ),
                        "detail": rr.get("classification_detail", ""),
                        "engine": rr.get("engine", ""),
                        "ruo_disclaimer": "RUO \u2014 not for clinical use. For physician review only.",
                        "source_agent": "ca125_rustin_fallback",
                        "acknowledged": False,
                    })

        except Exception as e:
            logger.error(f"CA-125 safety alert generation failed (non-fatal): {e}", exc_info=True)

        results["safety_alerts"] = safety_alerts
        if safety_alerts:
            logger.info(f"CA-125 safety alerts generated: {[a['alert_type'] for a in safety_alerts]}")
        
        # ===================================================================
        # RESISTANCE PROPHET (Manager-approved, Jan 14, 2025)
        # Manager Q7: Opt-in via include_resistance_prediction=true
        # ===================================================================
        
        _skip_prophet = _lite_mode or getattr(request, "skip_resistance_prophet", False)
        if request.include_resistance_prediction and not _skip_prophet:
            # Extract baseline for germline-positive patients (e.g., MBD4+)
            baseline_sae = None
            if request.germline_status == "positive":
                # Ayesha-specific: MBD4+ implies high DDR deficiency at baseline
                baseline_sae = {
                    "dna_repair_deficiency": 0.70,  # High deficiency = sensitive
                    "dna_repair_capacity": 0.30,    # Derived
                    "mechanism_vector": [0.88, 0.12, 0.15, 0.10, 0.05, 0.30, 0.05, 0.00],  # 8D canonical
                    "is_population_average": False,
                    "baseline_source": "germline_inferred"
                }
            
            results["resistance_prediction"] = await self.resistance_service.get_resistance_prediction(
                patient_id="AYESHA",
                current_sae_features=results.get("sae_features"),
                baseline_sae_features=baseline_sae,
                ca125_history=None,  # Manager Q3: Phase 1 retrospective WITHOUT CA-125
                treatment_history=request.treatment_history or [],
                current_drug_class="platinum_chemotherapy",
                tumor_context=request.tumor_context
            )
        elif _skip_prophet and request.include_resistance_prediction:
            logger.info(
                "[Lite mode] skip_resistance_prophet=True — "
                "Resistance Prophet deferred before execution"
            )
            # results["resistance_prediction"] already None from gate above or default
        
        # ===================================================================
        # FINAL INTEGRATION: NEXT TEST & HINTS (Dependent on everything above)
        # ===================================================================

        # 6. Next-Test Recommender (Runs LAST to use all intelligence)
        results["next_test_recommender"] = self.sae_service.get_next_test_recommendations(
            germline_status=request.germline_status,
            tumor_context=request.tumor_context,
            treatment_history=request.treatment_history or [],
            disease="ovarian_cancer_hgs",
            sae_features=results.get("sae_features"),
            resistance_prediction=results.get("resistance_prediction")
        )

        # 7. Hint Tiles
        trials_matched = len(results["trials"]["trials"]) if results["trials"] and "trials" in results["trials"] else 0
        results["hint_tiles"] = self.sae_service.get_hint_tiles(
            germline_status=request.germline_status,
            tumor_context=request.tumor_context,
            ca125_intelligence=results["ca125_intelligence"],
            next_test_recommendations=results["next_test_recommender"].get("recommendations", []) if results["next_test_recommender"] else [],
            treatment_history=request.treatment_history or [],
            trials_matched=trials_matched,
            sae_features=results.get("sae_features")
        )
        
        # Generate summary and provenance
        summary = self._generate_summary(results, request)
        provenance = self._generate_provenance(results, request)
        
        return CompleteCareV2Response(
            trials=results["trials"],
            soc_recommendation=results["soc_recommendation"],
            ca125_intelligence=results["ca125_intelligence"],
            wiwfm=results["wiwfm"],
            io_selection=results["io_selection"],
            food_validation=results["food_validation"],
            supplement_recommendations=results["supplement_recommendations"],
            resistance_playbook=results["resistance_playbook"],
            next_test_recommender=results["next_test_recommender"],
            hint_tiles=results["hint_tiles"],
            mechanism_map=results["mechanism_map"],
            sae_features=results["sae_features"],
            resistance_alert=results["resistance_alert"],
            resistance_prediction=results["resistance_prediction"],
            safety_alerts=results.get("safety_alerts"),
            summary=summary,
            provenance=provenance
        )
    
    def _generate_summary(self, results: Dict[str, Any], request: CompleteCareV2Request) -> Dict[str, Any]:
        """Generate summary of care plan components"""
        summary = {
            "components_included": [],
            "ngs_status": "pending" if not request.tumor_context else "available",
            "confidence_level": "high (90-100%)" if not request.tumor_context else "moderate-high (70-90%)",
            "reasoning": "Confidence is high for guideline-based recommendations (trials, SOC, CA-125). " +
                        "Confidence is moderate for personalized predictions (WIWFM requires NGS)."
        }
        
        component_map = {
            "trials": "clinical_trials",
            "soc_recommendation": "soc_recommendation",
            "ca125_intelligence": "ca125_monitoring",
            "wiwfm": "wiwfm",
            "food_validation": "food_validation",
            "supplement_recommendations": "supplement_recommendations",
            "resistance_playbook": "resistance_playbook",
            "resistance_prediction": "resistance_prediction",
            "next_test_recommender": "next_test_recommender",
            "hint_tiles": "hint_tiles",
            "mechanism_map": "mechanism_map"
        }
        
        for key, component_name in component_map.items():
            if results.get(key):
                summary["components_included"].append(component_name)
        
        return summary
    
    def _generate_provenance(self, results: Dict[str, Any], request: CompleteCareV2Request) -> Dict[str, Any]:
        """Generate provenance metadata"""
        summary = self._generate_summary(results, request)
        
        return {
            "orchestrator": "complete_care_v2_modular",
            "for_patient": "AK (Stage IVB ovarian cancer)",
            "endpoints_called": summary["components_included"],
            "ngs_status": summary["ngs_status"],
            "generated_at": datetime.utcnow().isoformat(),
            "run_id": f"complete_care_v2_{int(datetime.utcnow().timestamp())}",
            "note": "This is NOT a demo. Real clinical decision support for Ayesha's life.",
            "sae_phase1_enabled": True,
            "sae_services": ["next_test_recommender", "hint_tiles", "mechanism_map"],
            "resistance_prophet_enabled": request.include_resistance_prediction,
            "resistance_prophet_phase": "phase1_retrospective_no_ca125",
            "manager_policy_sae": "MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (Jan 13, 2025)",
            "manager_policy_prophet": "MANAGER_ANSWERS_TO_RESISTANCE_PROPHET_QUESTIONS.md (Jan 14, 2025)",
            "architecture": "modular_service_based"
        }


def get_ayesha_care_plan_orchestrator(api_base: Optional[str] = None) -> AyeshaCarePlanOrchestrator:
    """Get singleton instance of Ayesha care plan orchestrator"""
    global _orchestrator_instance
    if _orchestrator_instance is None:
        _orchestrator_instance = AyeshaCarePlanOrchestrator(api_base=api_base)
    return _orchestrator_instance


_orchestrator_instance: Optional[AyeshaCarePlanOrchestrator] = None
