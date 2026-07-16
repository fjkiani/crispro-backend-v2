"""
Regimen MoA Vector Computation

Reuses trial MoA tagging pattern to compute 7D mechanism vectors for regimens.
Maps regimen drugs/types to 7D MoA vectors using keyword matching.

Research Use Only - Not for Clinical Decision Making
"""

from typing import Dict, List, Optional, Any
import logging

logger = logging.getLogger(__name__)


def compute_regimen_moa_vector(
    regimen_drugs: Optional[List[str]],
    regimen_type: Optional[str] = None
) -> List[float]:
    """
    Compute 7D MoA vector for a regimen from drugs or regimen_type.
    
    Reuses trial MoA tagging pattern for consistency.
    Uses same keyword matching as trials (PARP/ATR → DDR, MEK/BRAF → MAPK, etc.)
    
    Args:
        regimen_drugs: List of drug names (e.g., ["carboplatin", "paclitaxel"])
        regimen_type: Regimen type string (e.g., "platinum", "PARPi")
    
    Returns:
        7D mechanism vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
        Default: All zeros if no drugs/type identified
    """
    from api.services.client_dossier.dossier_generator import get_drug_mechanism
    from api.services.pathway_to_mechanism_vector import convert_moa_dict_to_vector
    
    moa_dict = {
        "ddr": 0.0,
        "mapk": 0.0,
        "pi3k": 0.0,
        "vegf": 0.0,
        "her2": 0.0,
        "io": 0.0,
        "efflux": 0.0
    }
    
    # Try drugs first (more specific)
    if regimen_drugs:
        for drug in regimen_drugs:
            if not drug:
                continue
            
            try:
                mechanism = get_drug_mechanism(drug)
                if mechanism and isinstance(mechanism, dict):
                    mechanism_text = mechanism.get("mechanism", "").lower()
                    
                    if not mechanism_text:
                        continue
                    
                    # Use same keyword matching as trials (trial_data_enricher.py lines 129-142)
                    # But with 0.9 instead of 0.7 (higher confidence for known drugs)
                    if any(kw in mechanism_text for kw in ["parp", "atr", "chk", "wee1", "dna repair"]):
                        moa_dict["ddr"] = max(moa_dict["ddr"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["mek", "braf", "kras", "mapk"]):
                        moa_dict["mapk"] = max(moa_dict["mapk"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["pi3k", "akt", "mtor"]):
                        moa_dict["pi3k"] = max(moa_dict["pi3k"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["vegf", "angiogenesis"]):
                        moa_dict["vegf"] = max(moa_dict["vegf"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["her2", "trastuzumab", "pertuzumab"]):
                        moa_dict["her2"] = max(moa_dict["her2"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["pd-1", "pd-l1", "ctla-4", "immuno", "checkpoint"]):
                        moa_dict["io"] = max(moa_dict["io"], 0.9)
                    
                    if any(kw in mechanism_text for kw in ["abcb1", "p-gp", "mdr", "efflux"]):
                        moa_dict["efflux"] = max(moa_dict["efflux"], 0.9)
            
            except Exception as e:
                logger.debug(f"Failed to get mechanism for drug {drug}: {e}")
                continue
    
    # Fallback to regimen_type if no matches from drugs
    if all(v == 0.0 for v in moa_dict.values()) and regimen_type:
        regimen_type_lower = regimen_type.lower()
        
        # Simple mapping from regimen_type
        if "platinum" in regimen_type_lower:
            moa_dict["ddr"] = 0.9
        elif "parp" in regimen_type_lower:
            moa_dict["ddr"] = 0.95
        elif "atr" in regimen_type_lower:
            moa_dict["ddr"] = 0.9
        elif "wee1" in regimen_type_lower:
            moa_dict["ddr"] = 0.85
        elif "checkpoint" in regimen_type_lower or "immuno" in regimen_type_lower:
            moa_dict["io"] = 0.9
        elif "vegf" in regimen_type_lower or "bevacizumab" in regimen_type_lower:
            moa_dict["vegf"] = 0.9
        elif "her2" in regimen_type_lower:
            moa_dict["her2"] = 0.9
    
    # Convert dict to 7D vector
    try:
        vector = convert_moa_dict_to_vector(moa_dict, use_7d=True)
        return vector
    except Exception as e:
        logger.warning(f"Failed to convert MoA dict to vector: {e}")
        return [0.0] * 7
