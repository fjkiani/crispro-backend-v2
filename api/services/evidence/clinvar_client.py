"""
ClinVar Client: ClinVar prior analysis functionality.
"""
import httpx
import os
from typing import Dict, Any

from .models import ClinvarPrior


async def clinvar_prior(api_base: str, gene: str, variant: Dict[str, Any]) -> ClinvarPrior:
    """
    Call deep_analysis to retrieve ClinVar classification and compute prior strength.
    
    Args:
        api_base: Base API URL
        gene: Gene name
        variant: Variant dictionary with chrom, pos, ref, alt, hgvs_p
        
    Returns:
        ClinvarPrior with classification and prior strength
    """
    result = ClinvarPrior(
        deep_analysis=None,
        prior=0.0
    )
    
    try:
        async with httpx.AsyncClient(timeout=40.0) as client:
            payload = {
                "gene": gene,
                "hgvs_p": variant.get("hgvs_p") or "",
                "assembly": "GRCh38",
                "chrom": str(variant.get("chrom")),
                "pos": int(variant.get("pos")),
                "ref": str(variant.get("ref")).upper(),
                "alt": str(variant.get("alt")).upper(),
            }
            
            r = await client.post(
                f"{api_base}/api/evidence/deep_analysis", 
                json=payload, 
                headers={"Content-Type": "application/json"}
            )
            
            if r.status_code < 400:
                da = r.json() or {}
                clin = (da.get("clinvar") or {})
                cls = str(clin.get("classification") or "").lower()
                review = str(clin.get("review_status") or "").lower()
                
                strong = ("expert" in review) or ("practice" in review)
                moderate = ("criteria" in review)
                prior = 0.0
                
                if cls in ("pathogenic", "likely_pathogenic"):
                    prior = 0.2 if strong else (0.1 if moderate else 0.05)
                elif cls in ("benign", "likely_benign"):
                    prior = -0.2 if strong else (-0.1 if moderate else -0.05)
                
                result.deep_analysis = da
                result.prior = prior
                result.provenance["clinvar_method"] = "api/evidence/deep_analysis"
                result.provenance["classification"] = cls
                result.provenance["review_status"] = review
            else:
                result.provenance["clinvar_error"] = f"HTTP {r.status_code}"
        # Removed fake research canonical fallback per Zeta doctrine

    except Exception as e:
        result.provenance["clinvar_error"] = str(e)
    
    return result


