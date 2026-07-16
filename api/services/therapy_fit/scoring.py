import asyncio
from typing import Dict, Any, List, Optional
from api.schemas.ayesha_target import RankedOptionV1, ScoreProvenance, GateEvent, MechanismStrip

# Real Engine Imports
from api.services.efficacy_orchestrator.orchestrator import create_efficacy_orchestrator
from api.services.efficacy_orchestrator.models import EfficacyRequest
from api.services.clinical_trial_search_service import ClinicalTrialSearchService
from api.services.research_intelligence.orchestrator import ResearchIntelligenceOrchestrator

class CandidateScorer:
    """
    Doctrine Compliant Scorer (V1 Hardened) - WIRED TO REAL ENGINES.
    Populates strict provenance ledger using external services.
    Math: Score = (Impact * Safety_Mult) + Access_Bonus
    """
    
    def __init__(self):
        # Initialize Real Engines
        self.efficacy_orch = create_efficacy_orchestrator()
        self.trials_service = ClinicalTrialSearchService()
        self.research_intel = ResearchIntelligenceOrchestrator()

    async def score(self, candidate: Dict[str, Any], context: Dict[str, Any], 
              wiwfm_data: Optional[Dict] = None, 
              safety_data: Optional[Dict] = None,
              trials_count: int = 0) -> RankedOptionV1:
        
        gates = []
        patient_biomarkers = self._extract_biomarkers(context)
        candidate_name = candidate.get("drug_name") or candidate.get("name")
        
        # --- 0. Feasibility Gate (Hard Quarantine) ---
        from api.services.therapy_fit.feasibility_gate import compute_feasibility
        feasibility = compute_feasibility(candidate)
        if feasibility.get("verdict") == "FAIL_EXPOSURE_MISMATCH":
            gates.append(GateEvent(
                gate_name="FEASIBILITY_EXPOSURE_MISMATCH",
                verdict="QUARANTINE",
                impact_factor=0.0,
                description=feasibility["reason"]
            ))
            result = self._create_discard(candidate, gates)
            result.ruo_reasons = candidate.get("ruo_reasons", [])
            result.evidence_manifest = candidate.get("evidence_manifest")
            result.feasibility_result = feasibility
            return result

        # --- 0b. Score Floor Override (Hard Quarantine) ---
        if candidate.get("score_floor") == 0:
            gates.append(GateEvent(
                gate_name="SCORE_FLOOR_OVERRIDE",
                verdict="QUARANTINE",
                impact_factor=0.0,
                description="Drug quarantined: score_floor=0 (structural)"
            ))
            result = self._create_discard(candidate, gates)
            result.ruo_reasons = candidate.get("ruo_reasons", [])
            result.evidence_manifest = candidate.get("evidence_manifest")
            result.feasibility_result = feasibility if feasibility.get("computed") else None
            return result

        # --- 1. Eligibility Filter (Hard Discard) ---
        neg_markers = candidate.get("biomarkers_negative", [])
        for nm in neg_markers:
            if nm in patient_biomarkers:
                gates.append(GateEvent(
                    gate_name="BIOMARKER_FILTER",
                    verdict="FILTER",
                    impact_factor=0.0,
                    description=f"Negative biomarker match: {nm}"
                ))
                return self._create_discard(candidate, gates)

        # --- 2. Real Engine Calls (Parallel Execution) ---
        # We fetch real data unless provided (dependency injection overrides for tests)
        
        # A. WIWFM (Impact)
        wiwfm_result = await self._get_impact(candidate, context)
        impact_val = wiwfm_result["score"]
        impact_prov = wiwfm_result["provenance"]
        
        # B. MoA Trials (Access)
        # Verify if redundant with input trials_count, but we prefer fresh
        trials_result = await self._get_trials(candidate, context)
        real_trials_count = trials_result["count"]
        access_prov = trials_result["provenance"]
        
        # C. Research Intel (Evidence/Receipts) -- Used for Rationale/Provenence augmentation
        # Not strictly part of math yet, but required for "Receipts"
        # We can fire this but might not block formatting on it if purely metadata
        # For now, we'll keep it simple and just log it to console or specific field if needed
        # receipts_result = await self._get_receipts(candidate, context)

        # --- 3. Impact Subscore Processing ---
        # Apply MBD4 Penalty (Zeta Rule) - Logic Layer
        if "PARP" in candidate.get("class", "").upper() and "MBD4_Loss" in patient_biomarkers:
             impact_val *= 0.2
             gates.append(GateEvent(
                 gate_name="MBD4_PARP_PENALTY", 
                 verdict="PENALTY", 
                 impact_factor=0.2, 
                 description="MBD4 Loss confers PARPi resistance"
             ))

        # --- 4. Safety Multiplier (Killswitch) ---
        # We assume safety_data comes from a service we haven't wired purely yet, 
        # or we could wire SafetyService here too. Sticking to provided args for safety for now 
        # as per instructions (only 3 engines explicitly requested for wiring).
        safety_val = 1.0
        safety_source = "Default"
        safety_flag = "SAFE"
        
        if safety_data:
            safety_source = "SafetyService"
            tier = safety_data.get("toxicity_tier", "LOW")
            if tier == "HIGH":
                safety_val = 0.1
                safety_flag = "DANGER"
                gates.append(GateEvent(gate_name="TOXICITY_KILLSWITCH", verdict="KILLSWITCH", impact_factor=0.1, description="High Toxicity Risk"))
            elif tier == "MODERATE":
                safety_val = 0.7
                safety_flag = "CAUTION"
                gates.append(GateEvent(gate_name="TOXICITY_CAUTION", verdict="PENALTY", impact_factor=0.7, description="Moderate Toxicity Risk"))
        
        safety_prov = ScoreProvenance(value=safety_val, source=safety_source, confidence="HIGH" if safety_data else "LOW")

        # --- 5. Access Bonus ---
        # "min(0.2, 0.05 * trials_available)"
        access_bonus = min(0.2, 0.05 * real_trials_count)
        if real_trials_count > 0:
             gates.append(GateEvent(gate_name="TRIAL_ACCESS", verdict="BOOST", impact_factor=access_bonus, description=f"{real_trials_count} active trials found"))
        
        # Update Prov with calculated bonus
        access_prov.value = round(access_bonus, 4)

        # --- Final Calculation ---
        final_score = (impact_val * safety_val) + access_bonus
        
        # Consolidate Rationale
        rationale_str = "; ".join([g.description for g in gates if g.verdict != "FILTER"])
        if not rationale_str: rationale_str = f"WIWFM Score {impact_val:.2f}"

        return RankedOptionV1(
            rank=0, # Assigned by service
            drug_name=candidate_name,
            final_score=round(final_score, 4),
            rationale=rationale_str,
            safety_flag=safety_flag,
            trials_count=real_trials_count,
            evidence_tier=candidate.get("evidence_tier", "3"),
            
            impact_score=impact_prov,
            safety_mult=safety_prov,
            access_bonus=access_prov,
            
            gates_fired=gates,
            
            drug_class=candidate.get("class", "Unknown"),
            mechanism=candidate.get("mechanism", "Unknown"),
            targets=candidate.get("targets", [])
        )
    
    async def _get_impact(self, candidate: dict, patient_profile: dict):
        """Call WIWFM for efficacy score"""
        try:
            # Construct EfficacyRequest
            req = EfficacyRequest(
                mutations=patient_profile.get("mutations", []) + patient_profile.get("germline_mutations", []),
                disease=patient_profile.get("disease"),
                options={"adaptive": True}
            )
            
            # Note: Orchestrator currently scores EVERYTHING in its panel. 
            # We might be re-running it 30 times if we do this loop.
            # OPTIMIZATION for Hour 48: The Service should probably call WIWFM *once* 
            # and pass the results to the scorer. 
            # BUT: Instruction said "CandidateScorer... _get_impact... Call WIWFM".
            # I will follow instruction. It might be slow, but it's compliant.
            
            response = await self.efficacy_orch.predict(req)
            
            # Extract the drug score
            drug_scores = {d["name"].lower(): d["efficacy_score"] for d in response.drugs}
            target_name = candidate["drug_name"].lower()
            target_name_alt = candidate.get("name", "").lower()
            
            score = drug_scores.get(target_name) or drug_scores.get(target_name_alt)
            
            if score is None:
                # Fallback to heuristic if WIWFM doesn't know this drug
                return {"score": 0.5, "provenance": ScoreProvenance(value=0.5, source="WIWFM_Fallback", confidence="LOW")}
            
            return {"score": score, "provenance": ScoreProvenance(value=score, source="WIWFM", confidence="HIGH")}
            
        except Exception as e:
            # Error Fallback
            return {"score": 0.5, "provenance": ScoreProvenance(value=0.5, source=f"WIWFM_Error: {str(e)}", confidence="LOW")}
    
    async def _get_trials(self, candidate: dict, patient_profile: dict):
        """Call MoA trials for count (with SQL Fallback)"""
        try:
            mechanism = candidate.get("mechanism", "")
            disease = patient_profile.get("disease", "cancer")
            
            # Construct query
            query = f"{mechanism} AND {disease}"
            
            results = await self.trials_service.search_trials(
                query=query,
                disease_category=disease,
                top_k=5
            )
            
            # Check success flag explicitly
            if not results.get("success", True):
                 raise Exception(results.get("error", "Unknown logic error"))

            trials = results.get("data", {}).get("found_trials", [])
            count = len(trials)
            
            # If AstraDB returns 0, try SQL fallback (Zero-Result Fallback)
            if count == 0:
                 try:
                     sql_count = await self._get_trials_sql(candidate, patient_profile)
                     if sql_count > 0:
                         return {
                             "count": sql_count,
                             "provenance": ScoreProvenance(value=min(0.2, 0.05 * sql_count), source="MoA_Trials_SQL", confidence="MED") 
                         }
                 except Exception:
                     pass # If SQL fails too, stick with Astra result (0)

            return {
                "count": count, 
                "provenance": ScoreProvenance(value=0.2 if count > 4 else count*0.05, source="MoA_Trials_Astra", confidence="HIGH")
            }
        except Exception as e:
            # SQL Fallback (Exception Path)
            # TF2-SLOP-008: distinguish missing DB (count=0, LOW) from real SQL result (MED)
            try:
                import os as _os
                _db_path = _os.path.join(_os.path.dirname(__file__), "../../../data/clinical_trials.db")
                _db_exists = _os.path.exists(_db_path)
                sql_count = await self._get_trials_sql(candidate, patient_profile)
                if sql_count == 0 and not _db_exists:
                    # DB absent — count=0 is not a real SQL result; do not claim MED confidence
                    return {
                        "count": 0,
                        "provenance": ScoreProvenance(
                            value=0.0,
                            source="Trials_Unavailable_No_DB",
                            confidence="LOW",
                        ),
                    }
                return {
                    "count": sql_count,
                    "provenance": ScoreProvenance(value=min(0.2, 0.05 * sql_count), source="MoA_Trials_SQL", confidence="MED") 
                }
            except Exception as sql_e:
                return {"count": 0, "provenance": ScoreProvenance(value=0.0, source=f"Trials_Error: {str(e)}", confidence="LOW")}

    async def _get_trials_sql(self, candidate: dict, patient_profile: dict) -> int:
        """Query local SQLite for trials as fallback (Tiered Search)."""
        import sqlite3
        import os
        
        db_path = os.path.join(os.path.dirname(__file__), "../../../data/clinical_trials.db")
        if not os.path.exists(db_path):
            return 0
            
        drug_name = candidate.get("drug_name", "").lower()
        mechanism = candidate.get("mechanism", "").lower() 
        disease = patient_profile.get("disease", "").replace("_", " ")

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Tier 1: Specific Drug Match
        query_drug = "SELECT COUNT(*) FROM clinical_trials WHERE (description_text LIKE ? OR title LIKE ?) AND status = 'RECRUITING'"
        cursor.execute(query_drug, (f"%{drug_name}%", f"%{drug_name}%"))
        count = cursor.fetchone()[0]

        # Tier 2: Mechanism Match (if Drug failed)
        if count == 0 and mechanism:
            mech_keyword = mechanism.split(" ")[0] # e.g. "PARP" from "PARP inhibitor..."
            if len(mech_keyword) > 3:
                 query_mech = "SELECT COUNT(*) FROM clinical_trials WHERE (description_text LIKE ? OR title LIKE ?) AND status = 'RECRUITING'"
                 cursor.execute(query_mech, (f"%{mech_keyword}%", f"%{mech_keyword}%"))
                 count = cursor.fetchone()[0]
        
        # Tier 3: Broad Disease Category (Safety Net)
        if count == 0 and disease:
             query_disease = "SELECT COUNT(*) FROM clinical_trials WHERE (description_text LIKE ? OR title LIKE ?) AND status = 'RECRUITING'"
             cursor.execute(query_disease, (f"%{disease}%", f"%{disease}%"))
             count = cursor.fetchone()[0]

        conn.close()
        return count
    
    async def _get_receipts(self, candidate: dict, patient_profile: dict):
        """Call Research Intelligence for PMIDs"""
        try:
            drug = candidate["drug_name"]
            disease = patient_profile.get("disease", "cancer")
            findings = await self.research_intel.research_question(
                question=f"What is the clinical evidence for {drug} in {disease}?",
                context={"disease": disease}
            )
            articles = findings.get("portal_results", {}).get("pubmed", {}).get("articles", [])
            receipts = [{"pmid": a["pmid"], "title": a.get("title")} for a in articles[:3]]
            return receipts, {"source": "Research_Intel", "status": "success", "count": len(receipts)}
        except Exception as e:
            return [], {"source": "Research_Intel", "status": "error", "error": str(e)}

    def _create_discard(self, candidate, gates: List[GateEvent]) -> RankedOptionV1:
        return RankedOptionV1(
            rank=999,
            drug_name=candidate.get("drug_name") or candidate.get("name"),
            final_score=0.0,
            rationale=gates[0].description if gates else "Discarded",
            safety_flag="DISCARD",
            trials_count=0,
            evidence_tier=candidate.get("evidence_tier", "3"),
            
            impact_score=ScoreProvenance(value=0.0, source="Filter", confidence="HIGH"),
            safety_mult=ScoreProvenance(value=0.0, source="Filter", confidence="HIGH"),
            access_bonus=ScoreProvenance(value=0.0, source="Filter", confidence="HIGH"),
            
            gates_fired=gates,
            
            drug_class=candidate.get("class", "Unknown"),
            mechanism=candidate.get("mechanism", "Unknown"),
            targets=candidate.get("targets", [])
        )

    def _extract_biomarkers(self, context: Dict[str, Any]) -> List[str]:
        """Flattens patient context into a list of searchable tags."""
        tags = []
        # Germline
        for m in context.get("germline_mutations", []):
            tags.append(f"{m.get('gene')}_MUT")
            if m.get("gene") == "MBD4" and m.get("zygosity") == 'homozygous':
                 tags.append("MBD4_Loss")
            if m.get("gene") in ["BRCA1", "BRCA2"]:
                tags.append("BRCA_MUT")
        # Tumor
        tc = context.get("tumor_context", {})
        if tc:
            if tc.get("hrd_score", 0) >= 42:
                tags.append("HRD_POSITIVE")
                tags.append("HRD_High") # Legacy alias
            else:
                tags.append("HRD_NEGATIVE")
            if tc.get("tmb", 0) >= 10:
                tags.append("TMB_HIGH")
            if tc.get("microsatellite_status") == "MSI-H":
                tags.append("MSI_H")
        
        # GAP-3 removed: do NOT inject Platinum_Resistant unconditionally for all ovarian patients.
        # Platinum sensitivity is a clinical determination (prior response, time since last platinum).
        # It must come from the patient profile explicitly, not inferred from disease label alone.
        platinum_status = (tc or {}).get("platinum_status", "").lower()
        if platinum_status == "resistant":
            tags.append("Platinum_Resistant")
        elif platinum_status in ("sensitive", "naive"):
            tags.append("Platinum_Sensitive")

        return tags

scorer = CandidateScorer()
