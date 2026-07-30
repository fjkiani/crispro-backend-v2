"""
Kill Chain VCF Parser — Extract resistance-relevant genes from VCF files.

Parses Foundation/Tempus/generic VCF output and maps detected genes
against the Kill Chain's GENE_TO_RESISTANCE_CLASS lookup.

Usage:
    from api.services.kill_chain.vcf_parser import parse_vcf_for_resistance

    # From file path (requires cyvcf2: pip install cyvcf2)
    results = parse_vcf_for_resistance("/path/to/panel.vcf")

    # From manual gene list (no dependencies)
    results = classify_genes_for_kill_chain(["BRCA1", "TP53", "KEAP1"])

    # Feed into Kill Chain
    from api.services.kill_chain import KillChainPolicy
    kc = KillChainPolicy(patient_id="AK")
    if results:
        kc.get_resistance_class(results)
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from api.services.kill_chain.vectors import GENE_TO_RESISTANCE_CLASS

logger = logging.getLogger(__name__)


def classify_genes_for_kill_chain(
    genes: List[str],
) -> List[Dict[str, str]]:
    """
    Classify a list of gene names against the Kill Chain's gene→resistance map.

    This is the NO-DEPENDENCY path: you provide gene names (e.g., manually
    extracted from a clinical report) and get back Kill Chain classifications.

    Args:
        genes: List of gene symbols (case-insensitive).

    Returns:
        List of dicts with {gene, resistance_class, variant_type}.
        Only genes that match GENE_TO_RESISTANCE_CLASS are returned.
    """
    results: List[Dict[str, str]] = []
    seen = set()

    for gene_raw in genes:
        gene = gene_raw.strip().upper()
        if gene in seen:
            continue
        seen.add(gene)

        if gene in GENE_TO_RESISTANCE_CLASS:
            rc = GENE_TO_RESISTANCE_CLASS[gene]
            results.append({
                "gene": gene,
                "resistance_class": rc.value,
                "variant_type": "somatic",  # default; caller can override
            })
            logger.info(f"[VCFParser] {gene} → {rc.value}")
        else:
            logger.debug(f"[VCFParser] {gene} — not in Kill Chain gene map")

    return results


def parse_vcf_for_resistance(
    vcf_path: str,
    gene_info_key: str = "GENE",
    fallback_ann_key: str = "ANN",
) -> List[Dict[str, Any]]:
    """
    Parse a VCF file and extract genes mapped to Kill Chain resistance classes.

    Supports FoundationOne CDx, Tempus xT, and any VCF with gene annotations
    in the INFO field.

    Args:
        vcf_path: Path to .vcf or .vcf.gz file.
        gene_info_key: INFO field key containing gene name (default: "GENE").
        fallback_ann_key: Fallback annotation key if gene_info_key not found.
                          Parses SnpEff/VEP ANN field format.

    Returns:
        List of dicts with {gene, resistance_class, chrom, pos, ref, alt, variant_type}.

    Raises:
        ImportError: If cyvcf2 is not installed.
    """
    try:
        from cyvcf2 import VCF
    except ImportError:
        raise ImportError(
            "cyvcf2 is required for VCF parsing. Install with: pip install cyvcf2\n"
            "Alternatively, use classify_genes_for_kill_chain() with a manual gene list."
        )

    results: List[Dict[str, Any]] = []
    seen_genes: set = set()

    vcf_reader = VCF(vcf_path)
    for variant in vcf_reader:
        # Try primary gene info key
        gene = None
        try:
            gene = variant.INFO.get(gene_info_key)
        except Exception:
            pass

        # Fallback: parse ANN/EFF field for gene name
        if not gene:
            try:
                ann = variant.INFO.get(fallback_ann_key, "")
                if ann and isinstance(ann, str):
                    # SnpEff ANN format: Allele|Annotation|Impact|Gene|...
                    parts = ann.split("|")
                    if len(parts) >= 4:
                        gene = parts[3]
            except Exception:
                pass

        if not gene or not isinstance(gene, str):
            continue

        gene = gene.strip().upper()
        if gene in seen_genes:
            continue

        if gene in GENE_TO_RESISTANCE_CLASS:
            seen_genes.add(gene)
            rc = GENE_TO_RESISTANCE_CLASS[gene]
            results.append({
                "gene": gene,
                "resistance_class": rc.value,
                "chrom": variant.CHROM,
                "pos": variant.POS,
                "ref": variant.REF,
                "alt": ",".join(variant.ALT) if variant.ALT else "",
                "variant_type": "somatic",
            })
            logger.info(
                f"[VCFParser] {gene} @ {variant.CHROM}:{variant.POS} → {rc.value}"
            )

    logger.info(
        f"[VCFParser] Parsed {vcf_path}: "
        f"{len(results)} resistance-relevant genes found"
    )
    return results


def extract_report_fields_manual(
    genes: Optional[List[str]] = None,
    hrd_score: Optional[float] = None,
    tmb: Optional[float] = None,
    msi_status: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Extract and format clinical report fields for Kill Chain ingestion.

    This is the MANUAL DATA ENTRY path: the oncologist reads values from
    a Foundation/Tempus PDF report and enters them into Ayesha's form.

    Args:
        genes: List of gene names from the report's somatic mutations section.
        hrd_score: HRD composite score (e.g., LOH score from Foundation).
        tmb: Tumor Mutational Burden in mut/Mb.
        msi_status: MSI status string (e.g., "MSS", "MSI-H").

    Returns:
        Dict formatted for BundleRequest fields:
        {
            "variant_genes": [...],       # → body.variant_genes
            "tumor_context_updates": {    # → merge into profile
                "hrd_score": float,
                "tmb": float,
                "msi_status": str,
            },
            "resistance_classifications": [...],  # Kill Chain matches
        }
    """
    variant_genes = []
    resistance_hits = []

    if genes:
        for gene_raw in genes:
            gene = gene_raw.strip().upper()
            entry = {"gene": gene, "variant_type": "somatic"}
            variant_genes.append(entry)

            if gene in GENE_TO_RESISTANCE_CLASS:
                rc = GENE_TO_RESISTANCE_CLASS[gene]
                resistance_hits.append({
                    "gene": gene,
                    "resistance_class": rc.value,
                })

    return {
        "variant_genes": variant_genes,
        "tumor_context_updates": {
            k: v for k, v in {
                "hrd_score": hrd_score,
                "tmb": tmb,
                "msi_status": msi_status,
            }.items() if v is not None
        },
        "resistance_classifications": resistance_hits,
        "kill_chain_genes_mapped": len(resistance_hits),
        "total_genes_reported": len(variant_genes),
    }
