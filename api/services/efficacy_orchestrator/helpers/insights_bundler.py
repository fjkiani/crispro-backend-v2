"""
Insights Bundler Helper
Extracts insights bundle logic.
"""
import asyncio
from typing import List, Dict, Tuple
from ..models import EfficacyRequest
from ...insights import bundle as bundle_insights, InsightsBundle

async def bundle_insights_for_mutations(
    request: EfficacyRequest,
    mutations: List[Dict],
    fast_mode: bool
) -> Tuple[InsightsBundle, Dict]:
    """
    Bundle insights for all mutations with hgvs_p.
    
    Args:
        request: Efficacy request
        mutations: List of mutation dicts
        fast_mode: Whether fast mode is enabled
        
    Returns:
        Tuple of (insights_bundle, provenance)
    """
    provenance = {}
    insights = InsightsBundle()
    
    if fast_mode:
        provenance["insights"] = "skipped_fast_mode"
        return insights, provenance
    
    # Try to get insights for primary mutation (with hgvs_p)
    primary_mutation = mutations[0] if mutations else {}
    primary_gene = primary_mutation.get("gene", "")
    hgvs_p = primary_mutation.get("hgvs_p", "")
    
    if primary_gene and hgvs_p:
        # Call even if coordinates missing - functionality endpoint works with gene + hgvs_p
        insights = await bundle_insights(
            request.api_base, 
            primary_gene, 
            primary_mutation, 
            hgvs_p
        )
        
        if insights.functionality == 0.0 and insights.essentiality == 0.0:
            # If no insights returned, try calling for all mutations with hgvs_p
            insights_tasks = []
            for mut in mutations:
                if mut.get("hgvs_p") and mut.get("gene"):
                    mut_variant = {
                        "gene": mut.get("gene"),
                        "chrom": mut.get("chrom"),
                        "pos": mut.get("pos"),
                        "ref": mut.get("ref"),
                        "alt": mut.get("alt"),
                        "hgvs_p": mut.get("hgvs_p")
                    }
                    insights_tasks.append(
                        bundle_insights(request.api_base, mut["gene"], mut_variant, mut["hgvs_p"])
                    )
            
            if insights_tasks:
                insights_results = await asyncio.gather(*insights_tasks, return_exceptions=True)
                # Aggregate insights (max of each component across mutations)
                for ins in insights_results:
                    if isinstance(ins, InsightsBundle):
                        insights.functionality = max(insights.functionality, getattr(ins, "functionality", 0.0))
                        insights.chromatin = max(insights.chromatin, getattr(ins, "chromatin", 0.0))
                        insights.essentiality = max(insights.essentiality, getattr(ins, "essentiality", 0.0))
                        insights.regulatory = max(insights.regulatory, getattr(ins, "regulatory", 0.0))
    else:
        provenance["insights"] = "skipped_no_hgvs_p"
    
    return insights, provenance
