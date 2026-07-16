"""
Evidence Gatherer Helper
Extracts evidence gathering logic with timeout handling.
"""
import asyncio
import logging
from typing import Tuple, List, Optional, Dict
from ..models import EfficacyRequest
from ...evidence import literature, clinvar_prior

logger = logging.getLogger(__name__)

async def gather_evidence(
    request: EfficacyRequest,
    panel: List[Dict],
    primary_gene: str,
    primary_variant: Dict,
    fast_mode: bool,
    evidence_enabled_flag: bool
) -> Tuple[List, Optional[Dict], Dict]:
    """
    Gather evidence (literature + ClinVar) with timeout handling.
    
    Args:
        request: Efficacy request
        panel: Drug panel list
        primary_gene: Primary gene symbol
        primary_variant: Primary variant dict
        fast_mode: Whether fast mode is enabled
        evidence_enabled_flag: Whether evidence is enabled
        
    Returns:
        Tuple of (evidence_results, clinvar_result, provenance)
    """
    provenance = {}
    
    # Prefer first somatic variant for PubMed queries when present (tumor-context evidence).
    # Therapy-fit profiles list germline before somatic; using only the first variant skews
    # literature to germline genes (e.g. MBD4) instead of tumor drivers (e.g. TP53).
    lit_gene = primary_gene or ""
    lit_hgvs_p = (primary_variant.get("hgvs_p") if primary_variant else "") or ""
    try:
        for m in request.mutations or []:
            if not isinstance(m, dict):
                continue
            if m.get("origin") == "somatic" and m.get("hgvs_p"):
                lit_gene = str(m.get("gene") or lit_gene)
                lit_hgvs_p = str(m.get("hgvs_p") or lit_hgvs_p)
                break
    except Exception:
        pass
    if lit_gene and lit_hgvs_p and lit_gene != primary_gene:
        provenance["literature_locus"] = {
            "gene": lit_gene,
            "hgvs_p": lit_hgvs_p,
            "note": "somatic_first_for_pubmed",
        }

    # 4) Evidence gathering (parallel) — gated by feature flags and fast mode
    gather_evidence = (not fast_mode) and evidence_enabled_flag and lit_gene and lit_hgvs_p

    evidence_tasks = []
    if gather_evidence:
        # Literature evidence for each drug
        for drug in panel:
            evidence_tasks.append(
                literature(
                    request.api_base, lit_gene, lit_hgvs_p,
                    drug["name"], drug["moa"],
                    disease=request.disease or ""
                )
            )
        # ClinVar prior
        clinvar_task = clinvar_prior(request.api_base, primary_gene, primary_variant)
    else:
        clinvar_task = None
    
    # Execute evidence tasks with timeout handling
    evidence_results = []
    evidence_timeout = False
    if evidence_tasks:
        try:
            evidence_results = await asyncio.wait_for(
                asyncio.gather(*evidence_tasks, return_exceptions=True),
                timeout=30.0  # 30 second timeout
            )
        except asyncio.TimeoutError:
            evidence_timeout = True
            evidence_results = []
            provenance["fallback"] = "evidence_timeout"
    elif fast_mode and not evidence_enabled_flag:
        provenance["fallback"] = "evidence_disabled_fast_mode"
    
    clinvar_result = None
    if clinvar_task:
        try:
            clinvar_result = await asyncio.wait_for(clinvar_task, timeout=10.0)
        except asyncio.TimeoutError:
            clinvar_result = None
            if not evidence_timeout:
                provenance["fallback"] = "clinvar_timeout"
    
    return evidence_results, clinvar_result, provenance
