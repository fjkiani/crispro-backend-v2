"""
Ayesha Resistance Service

Handles resistance playbook and Resistance Prophet for Ayesha's care plan.
"""

import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

import httpx

from datetime import datetime
from dataclasses import asdict

from api.services.resistance_prophet_service import get_resistance_prophet_service
from api.services.resistance_prophet.clinical_test_router import TestRouter
from api.services.resistance_prophet.schemas import ResistancePrediction
from api.services.resistance_prophet.spine import ResistanceDataSpine, SpineRegimenEntry, SpineProvenance

logger = logging.getLogger(__name__)

# Repo root is six parents up from this file:
# ayesha_care_plan -> services -> api -> oncology-backend-minimal -> oncology-coPilot -> repo.
SAE_PLATINUM_PROOF_CACHE = (
    Path(__file__).resolve().parents[5] / "docs/proofs/.cache_sae_platinum_valid"
)
_GRCH38_TOKENS = {"GRCH38", "HG38"}
_GRCH37_TOKENS = {"GRCH37", "HG19", "GRCH37P13"}


def _assembly_token(variant: Dict[str, Any]) -> str:
    raw = variant.get("build") or variant.get("assembly") or variant.get("genome_build") or ""
    return str(raw).upper().replace(" ", "").replace("-", "").replace(".", "").replace("_", "")


def _allele_fields(variant: Dict[str, Any]) -> Optional[Tuple[str, int, str, str]]:
    chrom = variant.get("chrom") if variant.get("chrom") is not None else variant.get("chromosome")
    pos = variant.get("pos") if variant.get("pos") is not None else variant.get("position")
    ref = variant.get("ref") or variant.get("reference") or variant.get("ref_allele")
    alt = variant.get("alt") or variant.get("alternate") or variant.get("alt_allele")
    if chrom is None or pos is None or not ref or not alt:
        return None
    chrom_s = str(chrom).strip()
    if chrom_s.lower().startswith("chr"):
        chrom_s = chrom_s[3:]
    if chrom_s == "23":
        chrom_s = "X"
    elif chrom_s == "24":
        chrom_s = "Y"
    try:
        pos_i = int(pos)
    except (TypeError, ValueError):
        return None
    return chrom_s, pos_i, str(ref).strip().upper(), str(alt).strip().upper()


def _proof_cache_hit(chrom: str, pos: int, ref: str, alt: str) -> bool:
    root = SAE_PLATINUM_PROOF_CACHE
    if not root.exists():
        return False
    if (root / f"{chrom}_{pos}_{ref}_{alt}.json").exists():
        return True
    return any(root.glob(f"{chrom}_{pos}_{ref}_{alt}_s*.json"))


def _collect_simulation_variants(simulation_params: Dict[str, Any]) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for key in ("mutations", "somatic_mutations", "germline_variants", "variants"):
        value = simulation_params.get(key)
        if isinstance(value, list):
            found.extend(item for item in value if isinstance(item, dict))
    tumor_context = simulation_params.get("tumor_context")
    if isinstance(tumor_context, dict):
        for key in ("somatic_mutations", "mutations", "variants", "germline_variants"):
            value = tumor_context.get(key)
            if isinstance(value, list):
                found.extend(item for item in value if isinstance(item, dict))
    return found


def resolve_simulation_sae_mode(
    simulation_params: Dict[str, Any],
) -> Tuple[str, Optional[List[Dict[str, Any]]], Optional[Dict[str, Any]]]:
    """Live SAE when an allele is explicit GRCh38 or already in the proof cache.

    Explicit GRCh37/hg19 stays on the heuristic path even if a cache file exists.
    Missing coordinates stay heuristic. The returned mode is the only value passed
    into Resistance Prophet for this call.
    """
    qualified: List[Dict[str, Any]] = []
    for variant in _collect_simulation_variants(simulation_params):
        fields = _allele_fields(variant)
        if fields is None:
            continue
        chrom, pos, ref, alt = fields
        token = _assembly_token(variant)
        if token in _GRCH37_TOKENS or "GRCH37" in token or "HG19" in token:
            continue
        explicit_38 = token in _GRCH38_TOKENS or token.startswith("GRCH38") or token.startswith("HG38")
        if not explicit_38 and not _proof_cache_hit(chrom, pos, ref, alt):
            continue
        stamped = dict(variant)
        stamped.update(
            {
                "chrom": chrom,
                "pos": pos,
                "ref": ref,
                "alt": alt,
                "build": "GRCh38",
                "assembly": "GRCh38",
            }
        )
        qualified.append(stamped)
    if not qualified:
        return "heuristic", None, None
    return (
        "true_goodfire_32k_ruo",
        qualified,
        {
            "genome_build": "GRCh38",
            "assembly": "GRCh38",
            "somatic_mutations": qualified,
        },
    )


class AyeshaResistanceService:
    """Service for resistance playbook and Resistance Prophet"""
    
    def __init__(self, api_base: str = "http://localhost:8000"):
        self.api_base = api_base
        self._prophet_service = None
        self._test_router = TestRouter()
    
    async def get_resistance_playbook(
        self,
        client: httpx.AsyncClient,
        request: Any  # CompleteCareV2Request
    ) -> Optional[Dict[str, Any]]:
        """
        Get resistance playbook.
        
        Requires tumor_context for resistance mechanism detection.
        
        Args:
            client: httpx async client
            request: Complete care request
        
        Returns:
            Resistance playbook response dict or None if error
        """
        tumor_context = request.tumor_context or {}
        germline_positive = getattr(request, "germline_status", "negative") == "positive"
        
        # Unlock if Tumor Context OR Germline Positive
        if not tumor_context and not germline_positive:
            return {
                "status": "awaiting_ngs",
                "message": "Resistance playbook requires tumor NGS or positive Germline status",
                "note": "Once NGS available, resistance playbook will provide SAE-powered combo strategies"
            }
            
        # If Germline Positive but No Tumor Context, synthesize one for the Prophet
        if not tumor_context and germline_positive:
             # Inferred MBD4 context for Ayesha
             tumor_context = {
                 "germline_variants": [{"gene": "MBD4", "variant": "Loss", "classification": "Pathogenic"}],
                 "somatic_mutations": [],
                 "biomarkers": {"p53_status": "MUTANT_TYPE"} # Inferred from HGSOC profile
             }
        
        try:
            payload = {
                "tumor_context": tumor_context,
                "treatment_history": {},  # Empty for treatment-naive
                "sae_features": None  # Will be extracted from drug efficacy if available
            }
            
            response = await client.post(
                f"{self.api_base}/api/care/resistance_playbook",
                json=payload,
                timeout=30.0
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info(f"✅ Resistance playbook: {len(data.get('risks', []))} risks identified")
                return data
            else:
                logger.warning(f"Resistance playbook API error: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"Resistance playbook call failed: {str(e)}")
            return None
    
    async def get_resistance_prediction(
        self,
        patient_id: str = "AYESHA",
        current_sae_features: Optional[Dict[str, Any]] = None,
        baseline_sae_features: Optional[Dict[str, Any]] = None,
        ca125_history: Optional[Any] = None,
        treatment_history: Optional[list] = None,
        current_drug_class: str = "platinum_chemotherapy",
        tumor_context: Optional[Dict[str, Any]] = None,
        # RESEARCH SHADOW ONLY (ZETA_S3_RESEARCH_ENABLED, default off). Pure
        # pass-through to research telemetry; never merged into clinical inputs.
        expression_features: Optional[Dict[str, Any]] = None,
        precomputed_s3: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Get Resistance Prophet prediction.
        
        Manager Q7: Opt-in via include_resistance_prediction=true
        Manager Q3: Phase 1 = retrospective WITHOUT CA-125 (DNA repair + pathway escape)
        
        Args:
            patient_id: Patient identifier
            current_sae_features: Current SAE features
            baseline_sae_features: Baseline SAE features (optional)
            ca125_history: CA-125 history (optional, not used in Phase 1)
            treatment_history: Treatment history
            current_drug_class: Current drug class
            tumor_context: Tumor context with mutations for genomic resistance signal
        
        Returns:
            Resistance prediction dict or None if error
        """
        # Allow prediction if we have baseline (germline-inferred) even without current NGS
        has_current = current_sae_features and current_sae_features.get("status") != "awaiting_ngs"
        has_baseline = baseline_sae_features and not baseline_sae_features.get("is_population_average", True)
        
        if not has_current and not has_baseline:
            return {
                "status": "insufficient_data",
                "message": "Resistance prediction requires tumor NGS data and SAE features",
                "required": ["tumor_context", "sae_features"],
                "note": "Once NGS available, Resistance Prophet will predict treatment failure 3-6 months early"
            }
        
        # For treatment-naive with germline baseline only: use baseline as current (no change expected)
        if not has_current and has_baseline:
            current_sae_features = baseline_sae_features.copy()
            current_sae_features["source"] = "baseline_as_current"
        
        try:
            if self._prophet_service is None:
                self._prophet_service = get_resistance_prophet_service()
            
            # Extract mutations from tumor_context for genomic resistance signal
            mutations = []
            if tumor_context:
                mutations.extend(tumor_context.get("somatic_mutations", []))
                mutations.extend(tumor_context.get("germline_variants", []))
            
            # Create Adapter for Spine (Phase 5/7 Bridge)
            spine = self._hydrate_spine(patient_id, treatment_history or [])

            # Explicit GRCh38 coordinates use the locked SAE aggregate.
            # Missing coords or a missing assembly stay on the heuristic fallback.
            sae_mode = "heuristic"
            context_asm = ""
            if isinstance(tumor_context, dict):
                context_asm = str(
                    tumor_context.get("genome_build") or tumor_context.get("assembly") or ""
                ).upper()
            for mut in mutations:
                if not isinstance(mut, dict):
                    continue
                asm = str(mut.get("build") or mut.get("assembly") or context_asm).upper()
                chrom = mut.get("chrom") or mut.get("chromosome")
                pos = mut.get("pos") or mut.get("position")
                ref = mut.get("ref")
                alt = mut.get("alt")
                if asm in ("GRCH38", "HG38") and chrom and pos is not None and ref and alt:
                    sae_mode = "true_goodfire_32k_ruo"
                    break

            # Call new modular Prophet API
            prediction = await self._prophet_service.predict_resistance(
                patient_id=patient_id,
                disease_type="ovarian",  # Ayesha-specific
                current_sae_features=current_sae_features,
                baseline_sae_features=baseline_sae_features,
                treatment_history=treatment_history or [],
                current_drug_class=current_drug_class,
                mutations=mutations,
                return_object=False, # Default strictly legacy dict
                mode=sae_mode,
                spine=spine, # Pass hydrated spine for PFI calculation
                # Research shadow inputs (RUO). The serialized path attaches the
                # "research_shadow" block; with the flag unset it reports
                # DISABLED_BY_DEFAULT and computes nothing.
                expression_features=expression_features,
                precomputed_s3=precomputed_s3,
            )
            
            # New modular API returns dict directly (via serialize_to_legacy)
            return prediction
            
        except Exception as e:
            logger.error(f"Resistance Prophet prediction failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "message": "Resistance prediction service encountered an error",
                "note": "Contact support if this persists"
            }

    async def simulate_resistance_scenarios(
        self,
        simulation_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Simulate resistance scenarios for 'Glass Box' logic transparency.
        
        Args:
            simulation_params: Dict with keys:
                - simulate_germline: "positive"/"negative"
                - simulate_hrd: float
                - simulate_sig7: float (New for Prognosis)
                - simulate_post_treatment: bool (New for Prognosis Gate)
                - simulate_treatment: List[str]
                - simulate_ca125_trend: optional
        
        Returns:
            Dict containing prediction, recommended_tests, and logic_steps.
        """
        try:
            if self._prophet_service is None:
                self._prophet_service = get_resistance_prophet_service()
                
            # 1. Synthesize Simulation Inputs
            patient_id = simulation_params.get("patient_id", "AYESHA_SIM")
            germline_status = simulation_params.get("simulate_germline", "negative")
            hrd_score = simulation_params.get("simulate_hrd", 42.0)
            sig7_val = simulation_params.get("simulate_sig7", 0.0) # Default 0 (Sensitive)
            treatment_history = simulation_params.get("simulate_treatment", [])
            
            # Synthesize Baseline
            baseline_sae = None
            if germline_status == "positive":
                baseline_sae = {
                    "dna_repair_deficiency": 0.70,
                    "is_population_average": False,
                    "source": "simulated_mbd4_baseline"
                }
            
            # Synthesize Current SAE
            # Map HRD score to 'deficiency' roughly (HRD 80 ~ 0.8 deficiency)
            # BUT for Restoration simulation, we need deficiency to DROP.
            # If default Logic:
            #   Baseline 0.70 (Deficient)
            #   Current 0.30 (Proficient -> Restoration!)
            # So allow explicit 'simulate_deficiency' override if provided, else infer from HRD?
            # HRD score reflects Genomic Scar (Historic).
            # Functional SAE comes from Evo2/RNA/etc.
            # For Simulation UI, maybe we let user set "Current Repair Capacity"?
            # Or we map HRD score. 
            # In Ayesha case, HRD score is fixed (Genomic). The SAE (Functional) changes.
            # Let's use 'simulate_repair_capacity' if available.
            
            repair_capacity = simulation_params.get("simulate_repair_capacity")
            if repair_capacity is None:
               # Heuristic: HRD 100 -> Cap 0.0. HRD 0 -> Cap 1.0.
               repair_capacity = 1.0 - (hrd_score / 100.0)
            
            current_sae = {
                "dna_repair_capacity": repair_capacity,
                "dna_repair_deficiency": 1.0 - repair_capacity,
                "sig7_exposure": sig7_val,
                "status": "simulated"
            }
            
            # 2. Predict (Raw Object). Live SAE verdict when GRCh38 coords or a
            # proof-cache hit exist. Heuristic remains the fallback otherwise.
            sae_mode, sae_mutations, sae_tumor_context = resolve_simulation_sae_mode(
                simulation_params
            )
            prediction_obj: ResistancePrediction = await self._prophet_service.predict_resistance(
                patient_id=patient_id,
                disease_type="ovarian_hgs",
                current_sae_features=current_sae,
                baseline_sae_features=baseline_sae,
                treatment_history=treatment_history,
                current_drug_class="platinum_chemotherapy", # Default or extract
                mutations=sae_mutations,
                tumor_context=sae_tumor_context,
                return_object=True,
                is_post_treatment=simulation_params.get("simulate_post_treatment", True), # Default to True for Ayesha (Post-NACT)
                mode=sae_mode,
                sae_mode=sae_mode,
            )
            
            # 3. Route Tests
            tests, logic_steps = self._test_router.route_tests(
                prediction=prediction_obj
            )
            
            # 4. Serialize
            from api.services.resistance_prophet.shim import serialize_to_legacy
            from api.services.resistance_prophet.research import shadow as research_shadow

            # This path uses return_object=True, so the service-level attachment does
            # not run. Attach the research shadow block to the demo/simulation
            # serialization here. attach() asserts the protected clinical fields are
            # unchanged and fails open. No research input is supplied by the
            # simulation entry point, so both scorers report a not-evaluable status.
            serialized = research_shadow.attach(serialize_to_legacy(prediction_obj))
            provenance = serialized.get("provenance") if isinstance(serialized, dict) else {}
            if not isinstance(provenance, dict):
                provenance = {}
            sae_mode_stamp = provenance.get("sae_mode") or sae_mode
            if isinstance(serialized, dict):
                serialized["sae_mode"] = sae_mode_stamp

            return {
                "prediction": serialized,
                "sae_mode": sae_mode_stamp,
                "recommended_tests": [asdict(t) for t in tests],
                "logic_steps": [asdict(s) for s in logic_steps],
                "simulation_meta": {
                    "inputs": simulation_params,
                    "timestamp": datetime.utcnow().isoformat()
                }
            }
            
        except Exception as e:
            logger.error(f"Simulation failed: {e}", exc_info=True)
            return {"error": str(e)}

    def _hydrate_spine(self, patient_id: str, treatment_history: List[Dict[str, Any]]) -> ResistanceDataSpine:
        """
        Adapter: Convert loose treatment history (frontend dicts) into strict ResistanceDataSpine.
        Requires 'drug' and 'date' fields. Checks for 'Carboplatin'/'Cisplatin' to flag platinum.
        """
        try:
            regimens = []
            for i, tx in enumerate(treatment_history):
                drug_name = tx.get("drug", "Unknown").lower()
                date_str = tx.get("date")
                
                # Heuristic for Platinum (Simple string check)
                is_platinum = "carboplatin" in drug_name or "cisplatin" in drug_name
                regimen_class = "platinum_chemotherapy" if is_platinum else "other"
                
                # Safe date parsing
                start_date = None
                try:
                    if date_str:
                        start_date = datetime.strptime(date_str, "%Y-%m-%d")
                except ValueError:
                    logger.warning(f"Spine Adapter: Invalid date {date_str} for {patient_id}")
                    
                if start_date:
                    # Create verified entry
                    # Note: We treat each infusion as a 'regimen' start for PFI purposes here if single dates.
                    # Or ideally, we group them. But for PFI = (Now - Last Dose), we just need the LAST one correctly.
                    # The Timing Engine logic takes the LAST regimen end_date. 
                    # If we only have start dates (infusions), we assume end_date = start_date + 21 days (default cycle)
                    # or just start_date if single day.
                    # Let's assume standard 21 day cycle for safety.
                    from datetime import timedelta
                    end_date = start_date # + timedelta(days=21) # Optional: Be precise? 
                    # Actually, PFI is usually from END of therapy. 
                    # If this is the last infusion, the "treatment" technically ends then (or + cycle length).
                    # Let's set end_date = start_date for the specific infusion event.
                    
                    entry = SpineRegimenEntry(
                        regimen_id=f"hist_{i}_{date_str}",
                        start_date=start_date,
                        end_date=end_date,
                        regimen_name=tx.get("drug", "Unknown"),
                        regimen_class=regimen_class,
                        drug_names=[d.strip() for d in drug_name.split("+")],
                        provenance=SpineProvenance(
                            source="frontend_injection_adapter",
                            recorded_at=datetime.utcnow(),
                            version="1.0"
                        )
                    )
                    regimens.append(entry)
            
            # Sort by date
            regimens.sort(key=lambda x: x.start_date)
            
            return ResistanceDataSpine(
                patient_id=patient_id,
                regimen_history=regimens,
                provenance=SpineProvenance(
                    source="frontend_injection_adapter",
                    version="1.0",
                    recorded_at=datetime.utcnow()
                )
            )
            
        except Exception as e:
            logger.error(f"Failed to hydrate spine: {e}")
            # Return empty safe spine
            return ResistanceDataSpine(
                patient_id=patient_id,
                regimen_history=[],
                provenance=SpineProvenance(
                    source="error_fallback", 
                    version="0.0",
                    recorded_at=datetime.utcnow()
                )
            )


def get_ayesha_resistance_service(api_base: Optional[str] = None) -> AyeshaResistanceService:
    """Get singleton instance of Ayesha resistance service"""
    global _resistance_service_instance
    if _resistance_service_instance is None:
        _resistance_service_instance = AyeshaResistanceService(api_base=api_base)
    return _resistance_service_instance


_resistance_service_instance: Optional[AyeshaResistanceService] = None
