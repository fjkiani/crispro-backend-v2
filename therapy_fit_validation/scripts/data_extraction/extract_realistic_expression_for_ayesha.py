#!/usr/bin/env python3
"""
Extract realistic expression values for Ayesha's L3 scenario.

This script:
1. Finds TCGA-OV patients with TP53 mutations + HRD-high status (similar to Ayesha)
2. Extracts their RNA expression data from cBioPortal
3. Calculates median expression values for all OVARIAN_PATHWAYS genes
4. Outputs realistic expression values for L3_SCENARIO

Usage:
    python extract_realistic_expression_for_ayesha.py \
        --output data/ayesha_l3_expression_values.json
"""

import argparse
import json
import time
from pathlib import Path
from typing import Dict, List, Set, Optional, Any
import httpx
import statistics

# cBioPortal API base URL
CBIOPORTAL_API = "https://www.cbioportal.org/api"
STUDY_ID = "ov_tcga"
PROFILE_ID = "ov_tcga_rna_seq_v2_mrna"  # RNA Seq V2 RSEM

# Required genes from ovarian pathway model (ALL genes, not just subset)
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

print(f"📊 Total genes required: {len(ALL_GENES)}")


def get_entrez_gene_ids(client: httpx.Client, gene_symbols: List[str]) -> Dict[str, int]:
    """
    Map HUGO gene symbols to Entrez Gene IDs (exact match only).
    
    Returns:
        Dict mapping gene symbol -> Entrez ID
    """
    symbol_to_entrez = {}
    
    print(f"🔍 Fetching Entrez IDs for {len(gene_symbols)} genes...")
    for i, gene in enumerate(gene_symbols):
        if (i + 1) % 10 == 0:
            print(f"   Progress: {i+1}/{len(gene_symbols)}")
        
        try:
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
                    print(f"   ⚠️  {gene}: Invalid Entrez ID {entrez_id}")
            else:
                print(f"   ⚠️  {gene}: No exact match found")
            
            time.sleep(0.1)  # Rate limiting
            
        except Exception as e:
            print(f"   ❌ {gene}: Error - {e}")
            continue
    
    print(f"✅ Mapped {len(symbol_to_entrez)}/{len(gene_symbols)} genes")
    return symbol_to_entrez


def get_tp53_hrd_high_patients(client: httpx.Client) -> List[str]:
    """
    Find TCGA-OV patients with TP53 mutations and HRD-high status.
    
    Returns:
        List of patient IDs
    """
    print("🔍 Finding TP53+HRD-high patients...")
    
    # Get mutation profile ID
    r = client.get(f"{CBIOPORTAL_API}/molecular-profiles", params={"studyId": STUDY_ID})
    r.raise_for_status()
    profiles = r.json()
    
    mutation_profile = None
    for p in profiles:
        if "mutations" in p.get("molecularProfileId", "").lower():
            mutation_profile = p.get("molecularProfileId")
            break
    
    if not mutation_profile:
        raise ValueError("No mutation profile found")
    
    print(f"   Using profile: {mutation_profile}")
    
    # Get TP53 mutations (Entrez ID 7157)
    r = client.post(
        f"{CBIOPORTAL_API}/molecular-profiles/{mutation_profile}/mutations/fetch",
        params={"projection": "DETAILED"},
        json={"entrezGeneIds": [7157]}  # TP53
    )
    r.raise_for_status()
    tp53_mutations = r.json()
    
    tp53_patient_ids = set()
    for mut in tp53_mutations:
        patient_id = mut.get("patientId")
        if patient_id:
            tp53_patient_ids.add(patient_id)
    
    print(f"   Found {len(tp53_patient_ids)} patients with TP53 mutations")
    
    # Get HRD scores from clinical data
    r = client.get(
        f"{CBIOPORTAL_API}/studies/{STUDY_ID}/clinical-data",
        params={
            "clinicalDataType": "PATIENT",
            "projection": "DETAILED"
        }
    )
    r.raise_for_status()
    clinical_data = r.json()
    
    # Find HRD-high patients (HRD_SCORE >= 42 or HRD_STATUS = "HIGH")
    hrd_high_patients = set()
    for row in clinical_data:
        attr_id = row.get("clinicalAttributeId", "").upper()
        patient_id = row.get("patientId")
        value = row.get("value")
        
        if not patient_id:
            continue
        
        if "HRD" in attr_id and value:
            try:
                hrd_score = float(value)
                if hrd_score >= 42:  # HRD-high threshold
                    hrd_high_patients.add(patient_id)
            except (ValueError, TypeError):
                if str(value).upper() in ["HIGH", "HRD-HIGH", "HRD_HIGH"]:
                    hrd_high_patients.add(patient_id)
    
    print(f"   Found {len(hrd_high_patients)} patients with HRD-high")
    
    # Intersection: TP53 + HRD-high (similar to Ayesha)
    similar_patients = list(tp53_patient_ids & hrd_high_patients)
    
    print(f"   ✅ Found {len(similar_patients)} patients with TP53+HRD-high (similar to Ayesha)")
    
    return similar_patients


def get_patient_samples(client: httpx.Client, patient_ids: List[str]) -> Dict[str, List[str]]:
    """
    Get sample IDs for each patient.
    
    Returns:
        Dict mapping patient_id -> [sample_ids]
    """
    print(f"🔍 Getting samples for {len(patient_ids)} patients...")
    
    r = client.get(f"{CBIOPORTAL_API}/studies/{STUDY_ID}/samples")
    r.raise_for_status()
    all_samples = r.json()
    
    patient_to_samples = {}
    for sample in all_samples:
        patient_id = sample.get("patientId")
        sample_id = sample.get("sampleId")
        
        if patient_id in patient_ids and sample_id:
            if patient_id not in patient_to_samples:
                patient_to_samples[patient_id] = []
            patient_to_samples[patient_id].append(sample_id)
    
    print(f"   ✅ Mapped {len(patient_to_samples)} patients to samples")
    return patient_to_samples


def fetch_expression_data(
    client: httpx.Client,
    sample_ids: List[str],
    entrez_ids: List[int],
    batch_size: int = 100
) -> List[Dict[str, Any]]:
    """
    Fetch expression data in batches.
    
    Returns:
        List of expression data rows
    """
    print(f"📥 Fetching expression data for {len(sample_ids)} samples, {len(entrez_ids)} genes...")
    
    all_data = []
    
    # Batch samples
    for i in range(0, len(sample_ids), batch_size):
        batch_samples = sample_ids[i:i+batch_size]
        print(f"   Batch {i//batch_size + 1}/{(len(sample_ids)-1)//batch_size + 1}: {len(batch_samples)} samples")
        
        try:
            r = client.post(
                f"{CBIOPORTAL_API}/molecular-profiles/{PROFILE_ID}/molecular-data/fetch",
                json={
                    "sampleIds": batch_samples,
                    "entrezGeneIds": entrez_ids
                }
            )
            r.raise_for_status()
            batch_data = r.json()
            
            if isinstance(batch_data, list):
                all_data.extend(batch_data)
            elif isinstance(batch_data, dict):
                all_data.extend(batch_data.get("items", []))
            
            time.sleep(0.5)  # Rate limiting
            
        except Exception as e:
            print(f"   ⚠️  Batch error: {e}")
            continue
    
    print(f"   ✅ Fetched {len(all_data)} expression values")
    return all_data


def calculate_median_expression(
    expr_data: List[Dict[str, Any]],
    entrez_to_symbol: Dict[int, str]
) -> Dict[str, float]:
    """
    Calculate median expression for each gene across all samples.
    
    Returns:
        Dict mapping gene_symbol -> median_expression (log2(TPM+1))
    """
    print("📊 Calculating median expression values...")
    
    # Organize by gene
    gene_values = {}
    for row in expr_data:
        entrez_id = row.get("entrezGeneId")
        value = row.get("value")
        
        if entrez_id not in entrez_to_symbol or value is None:
            continue
        
        gene_symbol = entrez_to_symbol[entrez_id]
        
        if gene_symbol not in gene_values:
            gene_values[gene_symbol] = []
        
        try:
            expr_value = float(value)
            # Values should already be log2(TPM+1) from cBioPortal
            # But check if they need transformation
            if expr_value > 20:  # Likely raw TPM, needs log2 transform
                expr_value = __import__('math').log2(expr_value + 1)
            gene_values[gene_symbol].append(expr_value)
        except (ValueError, TypeError):
            continue
    
    # Calculate medians
    median_expression = {}
    for gene in ALL_GENES:
        if gene in gene_values and len(gene_values[gene]) > 0:
            median_expression[gene] = statistics.median(gene_values[gene])
        else:
            # Missing gene - use pathway average as fallback
            pathway = None
            for p, genes in OVARIAN_PATHWAYS.items():
                if gene in genes:
                    pathway = p
                    break
            
            if pathway:
                # Use median of other genes in same pathway
                pathway_medians = [
                    median_expression.get(g, None)
                    for g in OVARIAN_PATHWAYS[pathway]
                    if g != gene and g in median_expression
                ]
                if pathway_medians:
                    median_expression[gene] = statistics.median(pathway_medians)
                else:
                    # Fallback to global median
                    all_medians = [v for v in median_expression.values()]
                    median_expression[gene] = statistics.median(all_medians) if all_medians else 8.0
            else:
                # Unknown pathway - use global median
                all_medians = [v for v in median_expression.values()]
                median_expression[gene] = statistics.median(all_medians) if all_medians else 8.0
    
    print(f"   ✅ Calculated medians for {len(median_expression)} genes")
    print(f"   📈 Expression range: {min(median_expression.values()):.2f} - {max(median_expression.values()):.2f}")
    
    return median_expression


def main():
    parser = argparse.ArgumentParser(description="Extract realistic expression values for Ayesha's L3 scenario")
    parser.add_argument(
        "--output",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/ayesha_l3_expression_values.json",
        help="Output path for expression values"
    )
    parser.add_argument(
        "--min-patients",
        type=int,
        default=5,
        help="Minimum number of similar patients required (default: 5)"
    )
    args = parser.parse_args()
    
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    print("=" * 80)
    print("AYESHA L3 EXPRESSION EXTRACTION")
    print("=" * 80)
    print()
    
    with httpx.Client(timeout=120.0) as client:
        # Step 1: Get Entrez IDs for all required genes
        entrez_map = get_entrez_gene_ids(client, ALL_GENES)
        entrez_ids = list(entrez_map.values())
        entrez_to_symbol = {v: k for k, v in entrez_map.items()}
        
        if len(entrez_ids) < len(ALL_GENES) * 0.8:  # Require at least 80% mapping
            print(f"⚠️  Warning: Only mapped {len(entrez_ids)}/{len(ALL_GENES)} genes")
        
        # Step 2: Find similar patients (TP53 + HRD-high)
        similar_patients = get_tp53_hrd_high_patients(client)
        
        if len(similar_patients) < args.min_patients:
            print(f"⚠️  Warning: Only {len(similar_patients)} similar patients found (minimum: {args.min_patients})")
            print("   Will use all available patients, but results may be less representative")
        
        # Step 3: Get samples for these patients
        patient_to_samples = get_patient_samples(client, similar_patients)
        
        # Flatten to all sample IDs
        all_sample_ids = []
        for samples in patient_to_samples.values():
            all_sample_ids.extend(samples)
        
        if not all_sample_ids:
            raise ValueError("No samples found for similar patients")
        
        print(f"   Using {len(all_sample_ids)} samples from {len(patient_to_samples)} patients")
        
        # Step 4: Fetch expression data
        expr_data = fetch_expression_data(client, all_sample_ids, entrez_ids)
        
        if not expr_data:
            raise ValueError("No expression data fetched")
        
        # Step 5: Calculate median expression
        median_expression = calculate_median_expression(expr_data, entrez_to_symbol)
        
        # Step 6: Organize by pathway for readability
        pathway_expression = {}
        for pathway, genes in OVARIAN_PATHWAYS.items():
            pathway_expression[pathway] = {
                gene: median_expression.get(gene, 8.0)
                for gene in genes
            }
        
        # Step 7: Save results
        output_data = {
            "source": "TCGA-OV (cBioPortal)",
            "study_id": STUDY_ID,
            "profile_id": PROFILE_ID,
            "similar_patients": {
                "criteria": "TP53 mutation + HRD-high (>=42)",
                "n_patients": len(similar_patients),
                "n_samples": len(all_sample_ids),
                "patient_ids": similar_patients[:10]  # First 10 for reference
            },
            "expression_values": median_expression,  # Flat dict for easy use
            "expression_by_pathway": pathway_expression,  # Organized by pathway
            "metadata": {
                "genes_total": len(ALL_GENES),
                "genes_mapped": len(entrez_map),
                "expression_range": {
                    "min": min(median_expression.values()),
                    "max": max(median_expression.values()),
                    "median": statistics.median(median_expression.values())
                },
                "format": "log2(TPM+1)",
                "extraction_date": __import__('datetime').datetime.now().isoformat()
            }
        }
        
        with open(output_path, 'w') as f:
            json.dump(output_data, f, indent=2)
        
        print()
        print("=" * 80)
        print("✅ EXTRACTION COMPLETE")
        print("=" * 80)
        print(f"📁 Output: {output_path}")
        print(f"📊 Genes: {len(median_expression)}/{len(ALL_GENES)}")
        print(f"👥 Similar patients: {len(similar_patients)}")
        print(f"📈 Expression range: {min(median_expression.values()):.2f} - {max(median_expression.values()):.2f}")
        print()
        print("💡 Next step: Update L3_SCENARIO in ayesha_therapy_fit.py with these values")


if __name__ == "__main__":
    main()
