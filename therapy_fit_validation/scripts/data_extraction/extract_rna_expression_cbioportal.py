#!/usr/bin/env python3
"""
Extract RNA expression data from cBioPortal for TCGA-OV patients.

This script:
1. Fetches RNA-seq expression data from cBioPortal for ov_tcga study
2. Maps expression values to patient IDs in the cohort
3. Adds expression data to biomarkers.expression in the cohort JSON

Usage:
    python extract_rna_expression_cbioportal.py \
        --cohort data/tcga_ov_469_runner_contract.json \
        --output data/tcga_ov_469_runner_contract_with_expression.json
"""

import argparse
import json
import time
from pathlib import Path
from typing import Dict, List, Set, Optional, Any
import httpx

# cBioPortal API base URL
CBIOPORTAL_API = "https://www.cbioportal.org/api"
STUDY_ID = "ov_tcga"
PROFILE_ID = "ov_tcga_rna_seq_v2_mrna"  # RNA Seq V2 RSEM

# Required genes from ovarian pathway model
OVARIAN_PATHWAYS = {
    'DDR': [
        'BRCA1', 'BRCA2', 'PALB2', 'RAD51C', 'RAD51D', 'BRIP1', 'BARD1',
        'ATM', 'ATR', 'CHEK1', 'CHEK2', 'RAD51', 'RAD52', 'RAD54L',
        'FANCA', 'FANCB', 'FANCC', 'FANCD2', 'FANCE', 'FANCF', 'FANCG',
        'MRE11A', 'RAD50', 'NBN', 'XRCC2', 'XRCC3'
    ],
    'PI3K': [
        'PIK3CA', 'PIK3CB', 'PIK3CD', 'PIK3CG', 'PIK3R1', 'PIK3R2', 'PIK3R3',
        'AKT1', 'AKT2', 'AKT3', 'PTEN', 'TSC1', 'TSC2', 'MTOR',
        'PDK1', 'RPS6KB1', 'RPS6KB2', 'EIF4EBP1', 'RHEB', 'RICTOR', 'RPTOR'
    ],
    'VEGF': [
        'VEGFA', 'VEGFB', 'VEGFC', 'VEGFD',
        'KDR', 'FLT1', 'FLT4',
        'ANGPT1', 'ANGPT2', 'TEK', 'TIE1',
        'PECAM1', 'VWF', 'ENG', 'KIT', 'PDGFRA', 'PDGFRB'
    ],
    'MAPK': [
        'KRAS', 'NRAS', 'HRAS', 'BRAF', 'RAF1', 'MAP2K1', 'MAP2K2',
        'MAPK1', 'MAPK3', 'NF1', 'RASA1', 'RASA2', 'SPRED1', 'SPRED2'
    ],
    'EFFLUX': [
        'ABCB1', 'ABCC1', 'ABCC2', 'ABCC3', 'ABCC4', 'ABCC5', 'ABCC6',
        'ABCG2', 'SLC22A1', 'SLC22A2', 'SLC22A3'
    ]
}

# Flatten all genes into a single list
ALL_GENES = []
for pathway_genes in OVARIAN_PATHWAYS.values():
    ALL_GENES.extend(pathway_genes)
ALL_GENES = sorted(set(ALL_GENES))  # Remove duplicates, sort


def get_entrez_gene_ids(client: httpx.Client, gene_symbols: List[str]) -> Dict[str, int]:
    """
    Map HUGO gene symbols to Entrez Gene IDs.
    
    Returns:
        Dict mapping gene symbol -> Entrez ID
    """
    symbol_to_entrez = {}
    
    print(f"Fetching Entrez IDs for {len(gene_symbols)} genes...")
    for i, gene in enumerate(gene_symbols):
        if (i + 1) % 10 == 0:
            print(f"  Progress: {i+1}/{len(gene_symbols)}")
        
        try:
            # Try exact match first
            r = client.get(f"{CBIOPORTAL_API}/genes", params={"geneId": gene}, timeout=30.0)
            r.raise_for_status()
            genes = r.json()
            
            # Find exact match
            matched = None
            for g in genes:
                if g.get("hugoGeneSymbol", "").upper() == gene.upper():
                    matched = g
                    break
            
            if matched:
                entrez_id = matched.get("entrezGeneId")
                if entrez_id and entrez_id != 1:  # Skip invalid ID
                    symbol_to_entrez[gene] = entrez_id
                else:
                    print(f"    Warning: {gene} has invalid Entrez ID: {entrez_id}")
            elif genes and len(genes) > 0:
                # Fallback to first result
                entrez_id = genes[0].get("entrezGeneId")
                if entrez_id and entrez_id != 1:
                    symbol_to_entrez[gene] = entrez_id
                    print(f"    Note: Using first result for {gene}: {genes[0].get('hugoGeneSymbol')}")
            
            time.sleep(0.1)  # Rate limiting
        except Exception as e:
            print(f"  Warning: Failed to get Entrez ID for {gene}: {e}")
    
    print(f"  Mapped {len(symbol_to_entrez)}/{len(gene_symbols)} genes")
    return symbol_to_entrez


def get_all_samples(client: httpx.Client) -> List[Dict[str, Any]]:
    """Get all samples for the study."""
    print("Fetching all samples from cBioPortal...")
    samples = []
    page = 0
    page_size = 10000
    
    while True:
        try:
            r = client.get(
                f"{CBIOPORTAL_API}/studies/{STUDY_ID}/samples",
                params={"pageNumber": page, "pageSize": page_size},
                timeout=60.0
            )
            r.raise_for_status()
            page_samples = r.json()
            if not page_samples:
                break
            samples.extend(page_samples)
            if len(page_samples) < page_size:
                break
            page += 1
            time.sleep(0.2)
        except Exception as e:
            print(f"Error fetching samples: {e}")
            break
    
    print(f"  Found {len(samples)} samples")
    return samples


def fetch_expression_data(
    client: httpx.Client,
    sample_ids: List[str],
    entrez_ids: List[int],
    batch_size: int = 100
) -> List[Dict[str, Any]]:
    """
    Fetch expression data for samples × genes in batches.
    
    Args:
        client: HTTP client
        sample_ids: List of sample IDs
        entrez_ids: List of Entrez Gene IDs
        batch_size: Number of genes to fetch per batch
    
    Returns:
        List of expression data rows
    """
    all_data = []
    
    print(f"Fetching expression data for {len(sample_ids)} samples × {len(entrez_ids)} genes...")
    
    # Batch by genes (samples can be all at once)
    for i in range(0, len(entrez_ids), batch_size):
        batch_entrez = entrez_ids[i:i+batch_size]
        print(f"  Batch {i//batch_size + 1}/{(len(entrez_ids)-1)//batch_size + 1}: {len(batch_entrez)} genes")
        
        try:
            payload = {
                "sampleIds": sample_ids,
                "entrezGeneIds": batch_entrez
            }
            r = client.post(
                f"{CBIOPORTAL_API}/molecular-profiles/{PROFILE_ID}/molecular-data/fetch",
                json=payload,
                timeout=120.0
            )
            r.raise_for_status()
            batch_data = r.json()
            all_data.extend(batch_data)
            print(f"    Retrieved {len(batch_data)} expression values")
            time.sleep(0.5)  # Rate limiting
        except Exception as e:
            print(f"    Error fetching batch: {e}")
            continue
    
    print(f"  Total expression values retrieved: {len(all_data)}")
    return all_data


def organize_expression_by_patient(
    expr_data: List[Dict[str, Any]],
    entrez_to_symbol: Dict[int, str]
) -> Dict[str, Dict[str, float]]:
    """
    Organize expression data by patient ID.
    
    Returns:
        Dict mapping patient_id -> {gene_symbol: expression_value}
    """
    patient_expression = {}
    
    for row in expr_data:
        patient_id = row.get("patientId")
        sample_id = row.get("sampleId")
        entrez_id = row.get("entrezGeneId")
        value = row.get("value")
        
        if not patient_id or entrez_id not in entrez_to_symbol or value is None:
            continue
        
        gene_symbol = entrez_to_symbol[entrez_id]
        
        if patient_id not in patient_expression:
            patient_expression[patient_id] = {}
        
        # Use patient-level aggregation (if multiple samples, take first or average)
        if gene_symbol not in patient_expression[patient_id]:
            patient_expression[patient_id][gene_symbol] = value
        else:
            # If duplicate, average (shouldn't happen for patient-level, but handle sample-level)
            existing = patient_expression[patient_id][gene_symbol]
            patient_expression[patient_id][gene_symbol] = (existing + value) / 2
    
    print(f"Organized expression for {len(patient_expression)} patients")
    return patient_expression


def map_cohort_to_tcga_ids(cohort: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Try to map cohort patient IDs to TCGA patient IDs.
    
    Since our cohort uses synthetic IDs (TCGAOV_ROW_XXXX), we need to:
    1. Check if there are original TCGA IDs in the data
    2. Or match by other criteria (mutations, etc.)
    
    For now, we'll try to extract TCGA IDs from the original data if available.
    """
    # TODO: This is a placeholder - need to check actual cohort structure
    # For now, we'll work with all TCGA patients and match later
    return {}


def add_expression_to_cohort(
    cohort: List[Dict[str, Any]],
    patient_expression: Dict[str, Dict[str, float]],
    tcga_id_mapping: Optional[Dict[str, str]] = None
) -> List[Dict[str, Any]]:
    """
    Add expression data to cohort patients.
    
    Since we don't have direct TCGA ID mapping, we'll:
    1. Add expression data to all patients (if available)
    2. Or match by some other criteria
    
    For now, we'll add a placeholder that can be filled in later.
    """
    updated_cohort = []
    
    for patient in cohort:
        patient_id = patient.get("patient_id", "")
        updated_patient = dict(patient)
        
        # Initialize biomarkers if missing
        if "biomarkers" not in updated_patient:
            updated_patient["biomarkers"] = {}
        
        # Try to find matching TCGA patient
        # For now, we'll need to manually map or use a different strategy
        # Since we don't have TCGA IDs in the cohort, we'll add expression
        # data structure but leave it empty for now (to be filled by matching)
        
        # Placeholder: We'll need to match patients somehow
        # One approach: Match by sample order or use all available expression
        # For now, add empty expression dict as placeholder
        if "expression" not in updated_patient["biomarkers"]:
            updated_patient["biomarkers"]["expression"] = {}
        
        updated_cohort.append(updated_patient)
    
    return updated_cohort


def main():
    parser = argparse.ArgumentParser(description="Extract RNA expression data from cBioPortal")
    parser.add_argument(
        "--cohort",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/tcga_ov_469_runner_contract.json",
        help="Path to cohort JSON file"
    )
    parser.add_argument(
        "--output",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/tcga_ov_469_runner_contract_with_expression.json",
        help="Output path for cohort with expression data"
    )
    parser.add_argument(
        "--expression-only",
        action="store_true",
        help="Only extract expression data, don't merge with cohort"
    )
    args = parser.parse_args()
    
    cohort_path = Path(args.cohort)
    if not cohort_path.exists():
        print(f"Error: Cohort file not found: {cohort_path}")
        return
    
    # Load cohort
    print(f"Loading cohort from {cohort_path}...")
    with open(cohort_path) as f:
        cohort = json.load(f)
    print(f"  Loaded {len(cohort)} patients")
    
    # Initialize HTTP client
    client = httpx.Client(timeout=120.0)
    
    try:
        # Step 1: Get Entrez Gene IDs
        entrez_map = get_entrez_gene_ids(client, ALL_GENES)
        entrez_ids = list(entrez_map.values())
        entrez_to_symbol = {v: k for k, v in entrez_map.items()}
        
        if not entrez_ids:
            print("Error: No Entrez IDs found. Cannot proceed.")
            return
        
        # Step 2: Get all samples
        samples = get_all_samples(client)
        if not samples:
            print("Error: No samples found. Cannot proceed.")
            return
        
        sample_ids = [s["sampleId"] for s in samples]
        patient_ids = list(set(s["patientId"] for s in samples))
        
        print(f"  Found {len(patient_ids)} unique patients")
        
        # Step 3: Fetch expression data
        expr_data = fetch_expression_data(client, sample_ids, entrez_ids)
        
        if not expr_data:
            print("Error: No expression data retrieved. Cannot proceed.")
            return
        
        # Step 4: Organize by patient
        patient_expression = organize_expression_by_patient(expr_data, entrez_to_symbol)
        
        # Step 5: Save expression data
        expr_output = Path(args.output).parent / "tcga_ov_expression_data.json"
        print(f"\nSaving expression data to {expr_output}...")
        with open(expr_output, "w") as f:
            json.dump(patient_expression, f, indent=2)
        print(f"  Saved expression for {len(patient_expression)} patients")
        
        # Step 6: Merge with cohort (if not expression-only)
        if not args.expression_only:
            print("\nMerging expression data with cohort...")
            # For now, we'll save the expression data separately
            # The actual merging will need patient ID mapping
            print("  Note: Expression data saved separately. Manual mapping needed.")
            print(f"  Expression data: {expr_output}")
            print(f"  Cohort: {cohort_path}")
            print("\n  Next step: Map TCGA patient IDs to cohort patient IDs")
        
    finally:
        client.close()
    
    print("\nDone!")


if __name__ == "__main__":
    main()
