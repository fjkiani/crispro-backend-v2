"""
Ayesha SAE Service

Handles SAE Phase 1 and Phase 2 services for Ayesha's care plan.
"""

import logging
from typing import Dict, Any, Optional, List

from api.services.next_test_recommender import get_next_test_recommendations
from api.services.hint_tiles_service import get_hint_tiles
from api.services.mechanism_map_service import get_mechanism_map
from api.services.sae_feature_service import compute_sae_features
from api.services.resistance_detection_service import detect_resistance
from api.services.pathway_to_mechanism_vector import get_mechanism_vector_from_response
from api.services.sae.ddr_phenotype import (
    DDRResistancePhenotype,
    classify_ddr_phenotype,
    build_phenotype_annotation,
)


from .utils import extract_insights_bundle

logger = logging.getLogger(__name__)


class AyeshaSAEService:
    """Service for SAE Phase 1 and Phase 2 services"""
    
    def __init__(self, api_base: str = "http://localhost:8000"):
        self.api_base = api_base
    
    def get_next_test_recommendations(
        self,
        germline_status: str,
        tumor_context: Optional[Dict[str, Any]],
        treatment_history: List[Dict[str, Any]],
        disease: str,
        sae_features: Optional[Dict[str, Any]] = None,
        resistance_prediction: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Get next-test recommendations (Phase 1 SAE).
        
        Manager's priority: HRD → ctDNA → SLFN11 → ABCB1
        
        Args:
            germline_status: Germline mutation status
            tumor_context: Tumor context
            treatment_history: Treatment history
            disease: Disease type
            sae_features: SAE features (optional, for dynamic prioritization)
            resistance_prediction: Resistance Prophet output (optional)
        
        Returns:
            Next-test recommendations dict
        """
        try:
            # Flatten treatment history to list of strings for recommender
            history_strings = []
            for t in treatment_history:
                if isinstance(t, dict):
                    # Try common keys
                    name = t.get("drug") or t.get("name") or t.get("agent") or "unknown"
                    history_strings.append(name)
                elif isinstance(t, str):
                    history_strings.append(t)
            
            return get_next_test_recommendations(
                germline_status=germline_status,
                tumor_context=tumor_context,
                treatment_history=history_strings,
                disease=disease,
                sae_features=sae_features,
                resistance_prediction=resistance_prediction
            )
        except Exception as e:
            logger.error(f"Next-test recommender failed: {e}")
            return {
                "error": str(e),
                "recommendations": [],
                "note": "Service temporarily unavailable"
            }
    
    def get_hint_tiles(
        self,
        germline_status: str,
        tumor_context: Optional[Dict[str, Any]],
        ca125_intelligence: Optional[Dict[str, Any]],
        next_test_recommendations: List[Dict[str, Any]],
        treatment_history: List[Dict[str, Any]],
        trials_matched: int,
        sae_features: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Get hint tiles (Phase 1 SAE).
        
        Max 4, suggestive tone, priority: Test → Trials → Monitor → Avoid
        
        Args:
            germline_status: Germline mutation status
            tumor_context: Tumor context
            ca125_intelligence: CA-125 intelligence
            next_test_recommendations: Next-test recommendations
            treatment_history: Treatment history
            trials_matched: Number of trials matched
            sae_features: SAE features (optional, for hotspot detection)
        
        Returns:
            Hint tiles dict
        """
        try:
            return get_hint_tiles(
                germline_status=germline_status,
                tumor_context=tumor_context,
                ca125_intelligence=ca125_intelligence,
                next_test_recommendations=next_test_recommendations,
                treatment_history=treatment_history,
                trials_matched=trials_matched,
                sae_features=sae_features
            )
        except Exception as e:
            logger.error(f"Hint tiles failed: {e}")
            return {
                "error": str(e),
                "hint_tiles": [],
                "note": "Service temporarily unavailable"
            }
    
    def get_mechanism_map(
        self,
        tumor_context: Optional[Dict[str, Any]],
        sae_features: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Get mechanism map (Phase 1 SAE).
        
        Pre-NGS: all gray; Post-NGS: color-coded
        
        Args:
            tumor_context: Tumor context
            sae_features: SAE features (optional)
        
        Returns:
            Mechanism map dict
        """
        try:
            return get_mechanism_map(
                tumor_context=tumor_context,
                sae_features=sae_features
            )
        except Exception as e:
            logger.error(f"Mechanism map failed: {e}")
            return {
                "error": str(e),
                "chips": [],
                "status": "error",
                "note": "Service temporarily unavailable"
            }
    
    async def compute_sae_features(
        self,
        client: Any,  # httpx.AsyncClient
        tumor_context: Optional[Dict[str, Any]],
        wiwfm_response: Optional[Dict[str, Any]],
        ca125_intelligence: Optional[Dict[str, Any]],
        treatment_history: List[Dict[str, Any]],
        patient_profile: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Compute SAE features (Phase 2 SAE) with DDR phenotype-gated vector override.

        Pipeline:
          1. Extract pathway scores (WIWFM or proxy fallback)
          2. compute_sae_features() → base mechanism_vector + SAEFeatures
          3. Classify DDR resistance phenotype (ESCAPE / ENHANCED / AMBIGUOUS)
          4. Evo2 confidence-weighted DDR bias (gated: skip when ENHANCED)
          5. Kill Chain vector override (ESCAPE → full override, ENHANCED → MAPK shift,
             AMBIGUOUS → no override + watchlist entry)

        Args:
            client:             httpx async client
            tumor_context:      Tumor context with HRD, somatic mutations, evo2_sensitivity_score
            wiwfm_response:     WIWFM response (for pathway scores)
            ca125_intelligence: CA-125 intelligence
            treatment_history:  Treatment history
            patient_profile:    Full patient profile dict (for Kill Chain state + HRD history)

        Returns:
            SAE features dict enriched with ddr_resistance_phenotype,
            mechanism_vector_source, and optional watchlist/conflict fields.
        """
        if not tumor_context:
            return {"status": "awaiting_ngs"}

        try:
            # ── Step 1: Pathway scores (WIWFM or proxy) ───────────────────────────────
            pathway_scores = None
            sae_source = "proxy"

            if wiwfm_response:
                wiwfm_prov = wiwfm_response.get("provenance", {})
                pathway_scores = wiwfm_prov.get("confidence_breakdown", {}).get("pathway_disruption")
                if pathway_scores:
                    sae_source = "wiwfm_extracted"
                    logger.info(f"✅ Extracted pathway scores from WIWFM: {pathway_scores}")
                else:
                    logger.warning("⚠️  pathway_disruption not in WIWFM response — using proxy defaults")

            if not pathway_scores:
                pathway_scores = {"ddr": 0.5, "mapk": 0.2, "pi3k": 0.2, "vegf": 0.3, "her2": 0.0}
                logger.info(f"📊 Using proxy SAE pathway scores (source: {sae_source})")

            # Read Evo2 score early — used in both phenotype classification and bias.
            evo2_score = tumor_context.get("evo2_sensitivity_score")

            # ── Step 2: Insights bundle + base SAE features ────────────────────────
            somatic_mutations = tumor_context.get("somatic_mutations", [])
            logger.info(f"🔍 [P0 FIX] Extracting insights bundle for {len(somatic_mutations)} mutations...")

            insights_bundle = await extract_insights_bundle(
                client, somatic_mutations, api_base=self.api_base
            )
            logger.info(
                f"📊 insights_bundle essentiality={insights_bundle.get('essentiality', 0.0):.3f}"
            )

            sae_result = compute_sae_features(
                insights_bundle=insights_bundle,
                pathway_scores=pathway_scores,
                tumor_context=tumor_context,
                treatment_history=treatment_history,
                ca125_intelligence=ca125_intelligence,
            )

            # ── Step 3: DDR phenotype classification ──────────────────────────────
            hrd_delta    = None
            repair_delta = None
            if patient_profile:
                hrd_history = patient_profile.get("biomarker_history", {}).get("hrd_history", [])
                if len(hrd_history) >= 2:
                    hrd_delta    = hrd_history[-1]["hrd_score"]       - hrd_history[0]["hrd_score"]
                    repair_delta = hrd_history[-1]["repair_capacity"] - hrd_history[0]["repair_capacity"]

            phenotype = classify_ddr_phenotype(
                ddr_burden   = sae_result.get("pathway_burden_ddr"),
                hrd_delta    = hrd_delta,
                repair_delta = repair_delta,
                evo2_score   = evo2_score,
            )
            sae_result["ddr_resistance_phenotype"]  = phenotype.value
            sae_result["ddr_phenotype_annotation"]  = build_phenotype_annotation(
                phenotype,
                sae_result.get("pathway_burden_ddr"),
                hrd_delta, repair_delta, evo2_score,
            )
            logger.info(
                f"[SAE] DDR phenotype: {phenotype.value} "
                f"(ddr={sae_result.get('pathway_burden_ddr')}, "
                f"hrd_delta={hrd_delta}, repair_delta={repair_delta})"
            )

            # ── Step 4: Evo2 confidence-weighted DDR bias (phenotype-gated) ───────
            if evo2_score is not None and evo2_score < 0.4:
                if phenotype != DDRResistancePhenotype.ENHANCED:
                    current_vec = sae_result.get("mechanism_vector", [])
                    if current_vec:
                        current_ddr = current_vec[0]
                        confidence  = 1.0 - (evo2_score / 0.4)
                        penalty     = confidence * 0.25
                        new_ddr     = max(0.05, current_ddr - penalty)
                        sae_result["mechanism_vector"][0] = new_ddr
                        sae_result["evo2_ddr_penalty"] = {
                            "evo2_score":     evo2_score,
                            "confidence":     round(confidence, 2),
                            "penalty":        round(penalty, 3),
                            "ddr_before":     round(current_ddr, 3),
                            "ddr_after":      round(new_ddr, 3),
                            "phenotype_gate": phenotype.value,
                        }
                        logger.info(
                            f"[Evo2Bias] DDR {current_ddr:.3f}→{new_ddr:.3f} "
                            f"(penalty={penalty:.3f}, confidence={confidence:.2f})"
                        )
                else:
                    # ENHANCED + low Evo2 = conflict — log, do not penalize
                    sae_result["signal_conflict"] = {
                        "type":          "evo2_vs_ddr_phenotype",
                        "evo2_score":    evo2_score,
                        "ddr_phenotype": "ENHANCED",
                        "resolution": (
                            "No Evo2 DDR penalty applied. "
                            "Enhanced-repair phenotype takes precedence."
                        ),
                        "note": (
                            "Consider RNA-seq panel for direct transcriptional scoring "
                            "to resolve this conflict."
                        ),
                    }
                    logger.warning(
                        f"[SAE] Signal conflict: ENHANCED phenotype + "
                        f"evo2_score={evo2_score:.2f} — no Evo2 DDR penalty applied."
                    )

            # ── Step 5: Kill Chain phenotype-gated vector override ───────────────
            kill_chain = (patient_profile or {}).get("kill_chain")
            if kill_chain and getattr(kill_chain, "state", None) is not None:
                if kill_chain.state.value == "resistance_detected":
                    resistance_class = kill_chain.current_resistance_class

                    if phenotype == DDRResistancePhenotype.ESCAPE and resistance_class:
                        # ✅ Classic escape: override vector → surface PI3K/IO alternatives
                        strike  = kill_chain.get_next_strike_vector(resistance_class.value)
                        new_vec = strike["sae_mechanism_vector"]
                        sae_result["mechanism_vector"] = [
                            new_vec["ddr"],  new_vec["mapk"], new_vec["pi3k"],
                            new_vec["vegf"], new_vec["her2"], new_vec["io"],
                            new_vec["efflux"],
                        ]
                        sae_result["mechanism_vector_source"] = "kill_chain_escape_override"
                        sae_result["resistance_class"]        = resistance_class.value
                        logger.info(
                            f"[KillChain] ESCAPE override → {resistance_class.value}: "
                            f"vec={sae_result['mechanism_vector']}"
                        )

                    elif phenotype == DDRResistancePhenotype.ENHANCED:
                        # 🔥 Enhanced-repair: keep DDR axis, shift MAPK for CDK2 trials
                        vec = sae_result.get("mechanism_vector", [])
                        if len(vec) >= 2:
                            vec[1] = min(1.0, vec[1] + 0.2)
                        sae_result["mechanism_vector_source"] = "kill_chain_enhanced_repair_shift"
                        sae_result["enhanced_repair_note"] = (
                            "DDR pathway elevated in resistant state. Consistent with "
                            "enhanced-repair resistance mechanism. PARP window: requires "
                            "serial re-evaluation. CDK2 inhibitor trials surfaced."
                        )
                        logger.info("[KillChain] ENHANCED → MAPK +0.2 shift for CDK2 trials")

                    else:  # AMBIGUOUS
                        sae_result["mechanism_vector_source"] = "kill_chain_ambiguous_no_override"
                        sae_result["watchlist_entry"] = {
                            "reason": "DDR phenotype ambiguous at resistance detection",
                            "recommended_action": "Repeat biomarker panel in 6 weeks",
                            "confidence": "LOW",
                        }
                        logger.info("[KillChain] AMBIGUOUS → no override, watchlist entry")

            sae_result.setdefault("mechanism_vector_source", sae_source)
            return sae_result

        except Exception as e:
            logger.error(f"❌ SAE features computation failed: {e}", exc_info=True)
            return None

    
    def detect_resistance(
        self,
        current_hrd: float,
        previous_hrd: Optional[float],
        current_dna_repair_capacity: float,
        previous_dna_repair_capacity: Optional[float],
        ca125_intelligence: Optional[Dict[str, Any]],
        treatment_on_parp: bool
    ) -> Dict[str, Any]:
        """
        Detect resistance (Phase 2 SAE).
        
        2-of-3 triggers, HR restoration, immediate alerts
        
        Args:
            current_hrd: Current HRD score
            previous_hrd: Previous HRD score (optional)
            current_dna_repair_capacity: Current DNA repair capacity
            previous_dna_repair_capacity: Previous DNA repair capacity (optional)
            ca125_intelligence: CA-125 intelligence
            treatment_on_parp: Whether on PARP treatment
        
        Returns:
            Resistance alert dict
        """
        try:
            return detect_resistance(
                current_hrd=current_hrd,
                previous_hrd=previous_hrd,
                current_dna_repair_capacity=current_dna_repair_capacity,
                previous_dna_repair_capacity=previous_dna_repair_capacity,
                ca125_intelligence=ca125_intelligence,
                treatment_on_parp=treatment_on_parp
            )
        except Exception as e:
            logger.error(f"Resistance detection failed: {e}")
            return {"error": str(e), "resistance_detected": False}
    
    def extract_mechanism_vector(
        self,
        wiwfm_response: Optional[Dict[str, Any]],
        tumor_context: Optional[Dict[str, Any]]
    ) -> Optional[tuple]:
        """
        Extract mechanism vector from WIWFM response.
        
        Args:
            wiwfm_response: WIWFM response
            tumor_context: Tumor context
        
        Returns:
            Tuple of (mechanism_vector, dimension_used) or None
        """
        if not wiwfm_response or wiwfm_response.get("status") == "awaiting_ngs":
            return None
        
        try:
            return get_mechanism_vector_from_response(
                wiwfm_response,
                tumor_context=tumor_context,
                use_7d=True  # Use 7D vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
            )
        except Exception as e:
            logger.warning(f"Failed to extract mechanism vector: {e}")
            return None


def get_ayesha_sae_service(api_base: Optional[str] = None) -> AyeshaSAEService:
    """Get singleton instance of Ayesha SAE service"""
    global _sae_service_instance
    if _sae_service_instance is None:
        _sae_service_instance = AyeshaSAEService(api_base=api_base)
    return _sae_service_instance


_sae_service_instance: Optional[AyeshaSAEService] = None
