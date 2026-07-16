"""
Ayesha Food Service

Handles food validation and supplement recommendations for Ayesha's care plan.
"""

import logging
from typing import Dict, Any, Optional, List

import httpx

from .utils import extract_drugs_from_regimen

logger = logging.getLogger(__name__)


class AyeshaFoodService:
    """Service for food validation and supplement recommendations"""
    
    def __init__(self, api_base: str = "http://localhost:8000"):
        self.api_base = api_base
    
    async def validate_food(
        self,
        client: httpx.AsyncClient,
        food_query: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        """
        Validate food/supplement.
        
        Args:
            client: httpx async client
            food_query: Food/supplement to validate
        
        Returns:
            Food validation response dict or None if error
        """
        if not food_query:
            return None
        
        try:
            payload = {
                "compound": food_query,
                "disease": "ovarian_cancer_hgs",
                "variants": []  # Can add mutations if NGS available
            }
            
            response = await client.post(
                f"{self.api_base}/api/hypothesis/validate_food_dynamic",
                json=payload,
                timeout=60.0
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info(f"✅ Food validator: {food_query} analyzed")
                return data
            else:
                logger.warning(f"Food validator API error: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"Food validator call failed: {str(e)}")
            return None
    
    async def get_supplement_recommendations(
        self,
        client: httpx.AsyncClient,
        soc_recommendation: Optional[Dict[str, Any]],
        request: Any  # CompleteCareV2Request
    ) -> Optional[Dict[str, Any]]:
        """
        Get supplement recommendations based on SOC drugs + treatment line.
        
        Args:
            client: httpx async client
            soc_recommendation: SOC recommendation dict with regimen
            request: Complete care request
        
        Returns:
            Supplement recommendations response dict or None if error
        """
        if not soc_recommendation:
            return None
        
        try:
            # Extract drugs from SOC regimen
            regimen = soc_recommendation.get("regimen", "")
            drugs = extract_drugs_from_regimen(regimen, soc_recommendation.get("add_ons", []))
            
            if not drugs:
                logger.warning("⚠️  No drugs extracted from SOC recommendation - skipping supplement recommendations")
                return None
            
            payload = {
                "drugs": drugs,
                "treatment_line": request.treatment_line or "first-line",
                "disease": "ovarian_cancer_hgs",
                "treatment_history": request.treatment_history or [],
                "germline_variants": request.germline_variants or []
            }
            
            response = await client.post(
                f"{self.api_base}/api/supplements/recommendations",
                json=payload,
                timeout=30.0
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info(f"✅ Supplement recommendations: {len(data.get('recommendations', []))} recommended, {len(data.get('avoid', []))} to avoid")
                return data
            else:
                logger.warning(f"Supplement recommendations API error: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"Supplement recommendations call failed: {str(e)}")
    async def get_mechanism_derived_foods(
        self,
        client: httpx.AsyncClient,
        wiwfm_results: Dict[str, Any],
        disease_context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Derive food recommendations from drug mechanisms (WIWFM results).
        Ported from legacy ayesha_orchestrator.py.
        """
        if not wiwfm_results or "drugs" not in wiwfm_results:
            return None

        # 1. Extract targets from top drugs
        top_drugs = sorted(
            wiwfm_results.get("drugs", []),
            key=lambda x: x.get("efficacy_score", 0.0),
            reverse=True
        )[:3]

        mechanism_to_food = {
            "dna_repair": ["dna_repair_support", "antioxidant"],
            "parp_inhibition": ["dna_repair_support", "folate"],
            "angiogenesis": ["anti_angiogenic", "omega3"],
            "immunotherapy": ["immune_modulation", "vitamin_d"],
            "proteasome": ["anti_inflammatory", "curcumin"],
            "inflammation": ["anti_inflammatory", "omega3", "curcumin"],
            "oxidative_stress": ["antioxidant", "nac", "green_tea"]
        }
        
        food_targets = []
        for drug in top_drugs:
            moa = str(drug.get("moa", "") or "").lower()
            rationale = str(drug.get("rationale", "") or "").lower()
            
            for mech, paths in mechanism_to_food.items():
                if mech in moa or mech in rationale:
                    food_targets.extend(paths)
        
        food_targets = list(set(food_targets))
        if not food_targets:
            return None

        # 2. Map targets to specific compounds
        target_to_compound = {
            "dna_repair_support": ["Vitamin D", "Folate"],
            "antioxidant": ["NAC", "Green Tea"],
            "anti_inflammatory": ["Omega-3", "Curcumin"],
            "immune_modulation": ["Vitamin D", "Omega-3"],
            "anti_angiogenic": ["Green Tea", "Curcumin"],
            "dna_repair": ["Vitamin D", "Folate"],
            "folate": ["Folate", "Vitamin D"]
        }
        
        compounds_to_check = []
        for target in food_targets:
            t_lower = target.lower()
            for key, compounds in target_to_compound.items():
                if key.lower() in t_lower or t_lower in key.lower():
                    compounds_to_check.extend(compounds)
        
        # Deduplicate
        seen = set()
        compounds_to_check = [x for x in compounds_to_check if not (x in seen or seen.add(x))]

        # 3. Validate each compound
        results = []
        for compound in compounds_to_check[:5]: # Cap at 5
             # Reuse existing validation logic but simpler
            try:
                payload = {
                    "compound": compound,
                    "disease": disease_context.get("type", "ovarian_cancer_hgs"),
                    "variants": disease_context.get("variants", [])
                }
                response = await client.post(
                    f"{self.api_base}/api/hypothesis/validate_food_dynamic",
                    json=payload,
                    timeout=10.0 # Faster timeout for batch
                )
                if response.status_code == 200:
                    data = response.json()
                    if data.get("overall_score", 0.0) > 0.4: # Only efficient ones
                        results.append(data)
            except Exception as e:
                logger.warning(f"Failed to validate derived food {compound}: {e}")
                continue
        
        if not results:
             return None
             
        # Sort by score
        results.sort(key=lambda x: x.get("overall_score", 0.0), reverse=True)
        return {
            "source": "drug_mechanism_derived",
            "targets": food_targets,
            "foods": results
        }



def get_ayesha_food_service(api_base: Optional[str] = None) -> AyeshaFoodService:
    """Get singleton instance of Ayesha food service"""
    global _food_service_instance
    if _food_service_instance is None:
        _food_service_instance = AyeshaFoodService(api_base=api_base)
    return _food_service_instance


_food_service_instance: Optional[AyeshaFoodService] = None
