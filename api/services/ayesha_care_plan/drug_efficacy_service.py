"""
Ayesha Drug Efficacy Service

Handles WIWFM (drug efficacy predictions) for Ayesha's care plan.
"""

import logging
import os
from typing import Dict, Any, Optional

import httpx

logger = logging.getLogger(__name__)


def _resolve_api_base() -> str:
    """Resolve the correct api_base for self-calls.

    Priority:
      1. API_BASE_URL env var (explicit override)
      2. RENDER_EXTERNAL_URL (auto-injected by Render)
      3. localhost:8000 (local dev)
    """
    explicit = os.getenv("API_BASE_URL")
    if explicit:
        return explicit.rstrip("/")
    render_url = os.getenv("RENDER_EXTERNAL_URL")
    if render_url:
        return render_url.rstrip("/")
    return "http://localhost:8000"


class AyeshaDrugEfficacyService:
    """Service for drug efficacy (WIWFM)"""
    
    def __init__(self, api_base: str = None):
        self.api_base = (api_base or _resolve_api_base()).rstrip("/")
        logger.info(f"[AyeshaDrugEfficacyService] api_base resolved to: {self.api_base}")
    
    async def get_drug_efficacy(
        self,
        client: httpx.AsyncClient,
        request: Any  # CompleteCareV2Request
    ) -> Optional[Dict[str, Any]]:
        """
        Get drug efficacy predictions (WIWFM).
        
        If tumor_context provided → full WIWFM S/P/E
        If no tumor_context → return "awaiting NGS" message
        
        Args:
            client: httpx async client
            request: Complete care request
        
        Returns:
            Drug efficacy response dict or None if error
        """
        try:
            # Check if NGS data available
            tumor_context = request.tumor_context or {}
            somatic_mutations = tumor_context.get("somatic_mutations", [])

            # Build the best-available mutation list for WIWFM, even pre-NGS.
            #
            # Pre-NGS reality for Ayesha:
            # - Germline variants often have HGVS (e.g., MBD4 frameshift)
            # - Somatic context may be IHC-derived (e.g., TP53 gene-level without coords)
            # We still want to compute a clearly-labeled preview rather than show "Not run".
            germline_variants = request.germline_variants or []
            preview_mutations = []
            # Somatic (may be gene-only / IHC)
            for m in somatic_mutations or []:
                if not isinstance(m, dict):
                    continue
                gene = m.get("gene") or m.get("hugo_gene_symbol") or m.get("gene_symbol")
                if not gene:
                    continue
                preview_mutations.append(
                    {
                        "gene": gene,
                        "variant": m.get("variant") or None,
                        "hgvs_p": m.get("hgvs_p") or m.get("protein_change") or m.get("proteinChange") or None,
                        "hgvs_c": m.get("hgvs_c") or m.get("hgvs_canonical") or None,
                        # If we have GRCh38 coordinates, pass them through so Evo2/Fusion can run
                        # without asking clinicians to hand-enter coords.
                        "chrom": m.get("chrom") or None,
                        "pos": m.get("pos") or None,
                        "ref": m.get("ref") or None,
                        "alt": m.get("alt") if (m.get("alt") is not None) else None,
                        "build": m.get("build") or None,
                        "consequence": m.get("consequence") or None,
                        "evidence": m.get("evidence") or None,
                        "source": m.get("source") or "somatic",
                    }
                )

            # Germline (often allele-incomplete, but HGVS is still useful for truncation/frameshift heuristics)
            for g in germline_variants or []:
                if not isinstance(g, dict):
                    continue
                gene = g.get("gene") or g.get("hugo_gene_symbol") or g.get("gene_symbol")
                if not gene:
                    continue
                preview_mutations.append(
                    {
                        "gene": gene,
                        "hgvs_c": g.get("variant") or g.get("hgvs_c") or None,
                        "hgvs_p": g.get("protein_change") or g.get("hgvs_p") or None,
                        "chrom": g.get("chrom") or None,
                        "pos": g.get("pos") or None,
                        "ref": g.get("ref") or None,
                        "alt": g.get("alt") if (g.get("alt") is not None) else None,
                        "build": g.get("build") or None,
                        "consequence": g.get("consequence") or None,
                        "classification": g.get("classification") or None,
                        "zygosity": g.get("zygosity") or None,
                        "source": "germline",
                    }
                )

            # Deduplicate by (gene, hgvs_p, hgvs_c, source) to keep payload stable
            dedup = []
            seen = set()
            for m in preview_mutations:
                k = (
                    str(m.get("gene") or "").upper(),
                    str(m.get("hgvs_p") or ""),
                    str(m.get("hgvs_c") or ""),
                    str(m.get("source") or ""),
                )
                if k in seen:
                    continue
                seen.add(k)
                dedup.append(m)
            preview_mutations = dedup
            
            # We need actual tumor NGS data (allele-complete somatic variants or HRD/TMB),
            # not just gene names / IHC proxies.
            def _somatic_source_is_ngs(mdict: Dict[str, Any]) -> bool:
                src = str((mdict or {}).get("source") or "").strip().lower()
                return src in {
                    "ngs",
                    "tumor_ngs",
                    "panel",
                    "ctdna",
                    "foundation",
                    "tempus",
                    "guardant",
                }

            def _somatic_has_actionable_alleles(mdict: Dict[str, Any]) -> bool:
                chrom = mdict.get("chrom") or mdict.get("chr")
                pos = mdict.get("pos") or mdict.get("position")
                ref = mdict.get("ref")
                alt = mdict.get("alt")
                return bool(chrom) and bool(pos) and (ref is not None) and (alt is not None)

            has_actionable_ngs = (
                any(
                    isinstance(m, dict)
                    and _somatic_source_is_ngs(m)
                    and (
                        _somatic_has_actionable_alleles(m)
                        or m.get("hgvs_p")
                        or m.get("protein_change")
                        or m.get("variant")
                    )
                    for m in (somatic_mutations or [])
                )
                or bool(tumor_context.get("hrd_score"))
                or bool(tumor_context.get("tmb"))
            )
            
            if not has_actionable_ngs:
                # L1 PREVIEW MODE (pre-NGS):
                # - Compute a best-effort ranking from currently known germline + IHC context
                # - Mark outputs explicitly as preview (RUO) and DO NOT imply patient-fit certainty
                logger.info("ℹ️  WIWFM L1 preview: no actionable NGS (HRD/TMB/coords) available; running best-effort preview")
                payload = {
                    "mutations": preview_mutations,
                    "disease": "ovarian_cancer_hgs",
                    "patient_context": {
                        "germline_status": request.germline_status,
                        "tumor_context": tumor_context,
                        "inputs_kind": "L1_preview",
                    },
                    "options": {
                        # Keep this deterministic-ish for demos; evidence/literature may be sparse and slow.
                        "include_evidence": False,
                        "include_insights": True,
                        "fast": True,
                        # Ensure WIWFM returns a continuous RUO scalar even when Evidence is ablated off
                        # (otherwise tier defaults to "insufficient" and efficacy collapses to 0.0).
                        "include_low_confidence": True,
                        # IMPORTANT: Do NOT allow heuristic sequence scoring for Ayesha.
                        # If we cannot score with true allele-complete SNVs (coords), we should surface
                        # "awaiting_ngs" rather than fabricate a numeric sequence score.
                        "allow_heuristic_sequence": False,
                    },
                }
                if request.drug_query:
                    payload["drug"] = request.drug_query

                response = await client.post(
                    f"{self.api_base}/api/efficacy/predict",
                    json=payload,
                    timeout=5.0,  # Fast-fail: if self-call hangs, return awaiting_ngs immediately
                )
                if response.status_code == 200:
                    data = response.json() or {}
                    # Wrap with explicit preview status so UI can label correctly.
                    data.setdefault("provenance", {})
                    data["provenance"].update(
                        {
                            "wiwfm_status": "preview_l1",
                            "inputs_kind": "L1_preview",
                            "note": "Preview computed from germline + IHC context (no HRD/TMB/allele-complete somatic coords).",
                        }
                    )
                    data["status"] = "preview_l1"
                    data["message"] = (
                        "Preview computed from currently available inputs (germline + IHC). "
                        "Full personalized WIWFM requires tumor NGS (somatic variants/HRD/TMB/MSI)."
                    )
                    data["ngs_fast_track"] = {
                        "ctDNA": "Guardant360 - somatic BRCA/HRR, TMB, MSI",
                        "tissue_HRD": "MyChoice - HRD score for PARP maintenance planning (7-14 days)",
                        "IHC": "WT1/PAX8/p53 - confirm high-grade serous histology (1-3 days)",
                    }
                    return data
                logger.warning(f"WIWFM L1 preview API error: {response.status_code}")
                # Fall back to awaiting_ngs if even preview fails
                return {
                    "status": "awaiting_ngs",
                    "message": "Personalized drug efficacy predictions require tumor NGS data (somatic mutations, HRD, TMB, MSI)",
                    "ngs_fast_track": {
                        "ctDNA": "Guardant360 - somatic BRCA/HRR, TMB, MSI",
                        "tissue_HRD": "MyChoice - HRD score for PARP maintenance planning (7-14 days)",
                        "IHC": "WT1/PAX8/p53 - confirm high-grade serous histology (1-3 days)",
                    },
                    "confidence": None,
                    "note": "Once NGS available, WIWFM will provide Evo2-powered S/P/E drug ranking with 70-85% confidence",
                }
            
            # Has NGS → call full WIWFM
            if not somatic_mutations:
                logger.warning("⚠️  No somatic mutations provided - WIWFM may return default rankings")
            
            payload = {
                "mutations": somatic_mutations,
                "disease": "ovarian_cancer_hgs",
                "patient_context": {
                    "germline_status": request.germline_status,
                    "tumor_context": tumor_context
                },
                "options": {
                    "include_synthetic_lethality": True,  # Enable SL analysis
                    "include_evidence": True,  # Enable full evidence
                    "include_insights": True,  # Ensure insights are called
                    "fast": False  # Disable fast mode to get full S/P/E + insights
                }
            }
            
            if request.drug_query:
                payload["drug"] = request.drug_query
            
            response = await client.post(
                f"{self.api_base}/api/efficacy/predict",
                json=payload,
                timeout=5.0,  # Fast-fail: if self-call hangs, return None immediately
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info(f"✅ Drug efficacy: {len(data.get('drugs', []))} drugs ranked")
                return data
            else:
                logger.warning(f"Drug efficacy API error: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"Drug efficacy call failed: {str(e)}")
            return None


def get_ayesha_drug_efficacy_service(api_base: Optional[str] = None) -> AyeshaDrugEfficacyService:
    """Get singleton instance of Ayesha drug efficacy service"""
    global _drug_efficacy_service_instance
    if _drug_efficacy_service_instance is None:
        _drug_efficacy_service_instance = AyeshaDrugEfficacyService(api_base=api_base)
    return _drug_efficacy_service_instance


_drug_efficacy_service_instance: Optional[AyeshaDrugEfficacyService] = None
