import json
import os
from typing import List, Dict, Any, Optional
from datetime import datetime
from api.schemas.ayesha_target import TargetedBriefV1, RankedOptionV1, CandidateQuery
from api.services.therapy_fit.scoring import scorer, RankedOptionV1 as ScoredOption

class TargetedTherapyService:
    def __init__(self):
        self._candidates_dir = os.path.join(os.path.dirname(__file__), "candidates")
        self._candidates_cache: Dict[str, List[Dict[str, Any]]] = {}

    def _candidates_path_for_disease(self, disease: str) -> str:
        """Return the candidate universe file for the given disease.
        Falls back to ovarian.json only when an explicit disease-specific file exists.
        If no file matches, returns ovarian.json as the current default universe.
        """
        if disease:
            slug = disease.lower().replace(" ", "_").replace("-", "_")
            candidate = os.path.join(self._candidates_dir, f"{slug}.json")
            if os.path.exists(candidate):
                return candidate
        return os.path.join(self._candidates_dir, "ovarian.json")

    def _load_candidates(self, disease: str = "") -> List[Dict[str, Any]]:
        path = self._candidates_path_for_disease(disease)
        if path in self._candidates_cache:
            return self._candidates_cache[path]
        try:
            with open(path, "r") as f:
                self._candidates_cache[path] = json.load(f)
            return self._candidates_cache[path]
        except Exception as e:
            print(f"CRITICAL: Failed to load candidate universe ({path}): {e}")
            return []

    def _get_safety_adapter(self, drug_name: str) -> Optional[Dict]:
        return None

    def _get_trials_adapter(self, mechanism: str, drug_class: str) -> int:
        # GAP-2 removed: no hardcoded PARP=12 fake trial count.
        # Real trial counts come from the scoring engine's SQL/Astra fallback.
        return 0

    def _get_wiwfm_adapter(self, drug_name: str) -> Optional[Dict]:
        return None

    async def generate_brief(self, query: CandidateQuery) -> TargetedBriefV1:
        try:
            # Defensive Context Handling
            context = query.disease_context or {}

            # Derive disease from context for candidate universe selection
            disease = (
                context.get("disease")
                or context.get("cancer_type")
                or context.get("histology")
                or ""
            )

            candidates = self._load_candidates(disease)
            ranked_options = []

            # Inject prognosis override
            if query.simulate_prognosis:
                context["prognosis"] = {"status": query.simulate_prognosis}

            # Calculate Completeness (MDC requirement)
            completeness = "L1"
            tc = context.get("tumor_context", {})
            if tc and "somatic_mutations" in tc:
                completeness = "L2"

            # === AUDIT LOGIC ===
            wiwfm_ok = False
            trials_ok = False
            safety_ok = False
            fallback_used = False
            provenance_list = []

            for cand in candidates:
                try:
                    d_name = cand.get("drug_name")
                    mec = cand.get("mechanism", "")
                    cls = cand.get("class", "")

                    safety_data = self._get_safety_adapter(d_name)
                    trials_count = self._get_trials_adapter(mec, cls)
                    wiwfm_data = self._get_wiwfm_adapter(d_name)

                    result: ScoredOption = await scorer.score(
                        candidate=cand,
                        context=context,
                        wiwfm_data=wiwfm_data,
                        safety_data=safety_data,
                        trials_count=trials_count,
                    )

                    ranked_options.append(result)

                    if result.impact_score.source == "WIWFM": wiwfm_ok = True
                    if result.access_bonus.source == "MoA_Trials_Astra": trials_ok = True
                    if result.access_bonus.source == "MoA_Trials_SQL": fallback_used = True
                    if result.safety_mult.source == "SafetyService": safety_ok = True

                    for prov in [result.impact_score, result.access_bonus, result.safety_mult]:
                        if prov.confidence == "HIGH" or prov.source == "MoA_Trials_SQL":
                            key = f"{prov.source}:{d_name}"
                            if not any(p["id"] == key for p in provenance_list):
                                provenance_list.append({
                                    "source": prov.source,
                                    "id": key,
                                    "confidence": prov.confidence,
                                    "used_for": f"{d_name} Analysis",
                                })
                except Exception as e:
                    print(f"Skipping candidate {cand.get('drug_name', 'Unknown')}: {e}")
                    continue

            # --- PHASE 4: CALIBRATION ---
            # GAP-1 removed: no unconditional PARP score floor of 92.
            # GAP-4 removed: no hardcoded current_drug_class="PARP Inhibitor" resistance call.
            # Calibration banding only — no score overrides.
            try:
                for result in ranked_options:
                    score = result.total_score if hasattr(result, "total_score") else result.final_score
                    if score >= 0.60:
                        result.clinical_band = "D (Low/VUS)"
                    else:
                        result.clinical_band = "E (Theoretical)"

                # Deprioritize hormonal therapy for non-LGSOC histologies only.
                # This is the only score adjustment retained — it is histology-gated,
                # not drug-class-hardcoded, and does not boost any specific drug.
                histology_upper = str(context.get("histology", "")).upper()
                is_lgsoc = (
                    "LOW" in histology_upper
                    or "LGSOC" in histology_upper
                    or "ENDOMETRIOID" in histology_upper
                )

                for result in ranked_options:
                    d_name = result.drug_name.lower()
                    d_class = result.drug_class.lower()
                    original_score = result.final_score
                    is_percentage = original_score > 1.0
                    score_100 = original_score if is_percentage else original_score * 100.0

                    if "hormonal" in d_class and not is_lgsoc and "tamoxifen" not in d_name:
                        if score_100 > 40:
                            score_100 = 40.0
                            result.molecular_rationale = (
                                (result.molecular_rationale or "")
                                + " [Deprioritized: Hormonal secondary for non-LGSOC histology]"
                            )

                    result.final_score = score_100 if is_percentage else (score_100 / 100.0)

            except Exception as e:
                print(f"Phase 4 calibration error: {e}")

            # Sort by Score (Desc)
            ranked_options.sort(key=lambda x: x.final_score, reverse=True)

            # Assign Ranks
            current_rank = 1
            for opt in ranked_options:
                if opt.safety_flag != "DISCARD":
                    opt.rank = current_rank
                    current_rank += 1
                else:
                    opt.rank = 999

            grade = "C"
            if wiwfm_ok and trials_ok and safety_ok and not fallback_used:
                grade = "A"
            elif (wiwfm_ok or trials_ok) and fallback_used:
                grade = "B"
            elif fallback_used:
                grade = "B-"

            return TargetedBriefV1(
                patient_id=query.patient_id,
                timestamp=datetime.now().isoformat(),
                completeness_level=completeness,
                options=ranked_options,
                engine_call_summary={
                    "wiwfm_ok": wiwfm_ok,
                    "trials_ok": trials_ok,
                    "safety_ok": safety_ok,
                    "fallback_used": fallback_used,
                },
                provenance_list=provenance_list,
                evidence_grade=grade,
                metadata={
                    "universe_size": len(candidates),
                    "disease_universe": disease or "ovarian_fallback",
                    "simulated_prognosis": query.simulate_prognosis,
                    "engine_version": "ZETA_V1_HARDENED",
                },
            )
        except Exception as e:
            print(f"Top-level error in generate_brief: {e}")
            import traceback
            traceback.print_exc()
            return TargetedBriefV1(
                patient_id=query.patient_id if query else "unknown",
                timestamp=datetime.now().isoformat(),
                completeness_level="L0_ERROR",
                options=[],
                metadata={"error": str(e), "trace": "logged"},
            )


targeted_therapy_service = TargetedTherapyService()
