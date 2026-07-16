#!/usr/bin/env python3
"""
Phase E: Compute Pathway Burden Features (S/P/E Framework Implementation)

Extracts mutations for DDR, MAPK, and PI3K pathway genes from cBioPortal
and computes pathway burden features using S/P/E-style weighted aggregation.

Features:
- Binary flags: any_mut (1 if any gene mutated, else 0)
- Counts: mut_count (number of mutated genes)
- Gene lists: mutated_genes (list of mutated gene symbols)
- Pathway scores: pathway_score (S/P/E-style weighted aggregation = mean(sequence_proxies))

Sequence Proxy Computation:
- 1.0 for truncating/LOF or known hotspots (KRAS G12/G13/Q61, BRAF V600, TP53 R175/R248/R273)
- 0.5 for missense/unknown

Pathway Score Formula:
- pathway_score = mean([seq_proxy for each mutation in pathway])
- This implements S/P/E framework: weighted aggregation using sequence disruption proxies

Usage:
    cd oncology-coPilot/oncology-backend-minimal
    python3 biomarker_enriched_cohorts/scripts/compute_pathway_burden_features.py \
        --cohort_json biomarker_enriched_cohorts/data/tcga_ov_hypoxia_enriched.json \
        --output_json biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json

    # Allow empty mutations (not recommended for validation):
    python3 biomarker_enriched_cohorts/scripts/compute_pathway_burden_features.py \
        --cohort_json biomarker_enriched_cohorts/data/tcga_ov_hypoxia_enriched.json \
        --output_json biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json \
        --allow-empty

Output:
    biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json
        - Single merged modeling table with:
          - Existing hypoxia scores
          - Existing biomarkers (BRCA, HRD)
          - Pathway burden features (DDR, MAPK, PI3K):
            * Binary flags: any_mut
            * Counts: mut_count
            * Gene lists: mutated_genes
            * Pathway scores: pathway_score (S/P/E-style weighted aggregation)
"""
import argparse
import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Set, Any
from datetime import datetime
import httpx

# Configuration
STUDY_ID = "ov_tcga_pan_can_atlas_2018"
MUTATION_PROFILE = f"{STUDY_ID}_mutations"
CBIOPORTAL_URL = "https://www.cbioportal.org/api"
API_DELAY = 0.5  # Seconds between API calls

# Pathway gene lists (from A0_SCOPE.md)
DDR_GENES = [
    "BRCA1", "BRCA2", "ATM", "ATR", "CHEK2", "PALB2", "RAD51", "RAD51C",
    "RAD51D", "BARD1", "MBD4", "FANCA", "FANCD2"
]

MAPK_GENES = [
    "KRAS", "NRAS", "BRAF", "MAP2K1", "MAP2K2", "MAPK1", "MAPK3", "RAF1"
]

PI3K_GENES = [
    "PIK3CA", "PIK3CB", "PTEN", "AKT1", "AKT2", "MTOR", "TSC1", "TSC2"
]

# Known hotspot mutations (for S/P/E-style sequence proxy)
HOTSPOT_MUTATIONS = {
    "KRAS": ["G12", "G13", "Q61"],
    "NRAS": ["G12", "G13", "Q61"],
    "BRAF": ["V600"],
    "TP53": ["R175", "R248", "R273"]
}


def get_entrez_ids(genes: List[str]) -> Dict[str, int]:
    """Map gene symbols to Entrez Gene IDs using cBioPortal API."""
    print(f"📊 Mapping {len(genes)} gene symbols to Entrez IDs...")
    
    entrez_map = {}
    with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as client:
        for gene in genes:
            try:
                time.sleep(API_DELAY)
                response = client.get(f"{CBIOPORTAL_URL}/genes/{gene}")
                response.raise_for_status()
                data = response.json()
                entrez_id = data.get("entrezGeneId")
                if entrez_id:
                    entrez_map[gene] = int(entrez_id)
                    print(f"   {gene} → {entrez_id}")
                else:
                    print(f"   ⚠️  No Entrez ID found for {gene}")
            except Exception as e:
                print(f"   ⚠️  Error mapping {gene}: {e}")
    
    print(f"   ✅ Mapped {len(entrez_map)}/{len(genes)} genes")
    return entrez_map


def extract_pathway_mutations(pathway_genes: List[str], gene_to_entrez: Dict[str, int]) -> Dict[str, List[Dict[str, Any]]]:
    """Extract mutations for pathway genes from cBioPortal.
    
    Returns:
        Dict mapping patient_id -> list of mutation dicts with:
        - gene: gene symbol
        - hgvs_p: protein change (HGVS_p format)
        - variant_type: variant classification
    """
    print(f"\n📊 Extracting mutations for {len(pathway_genes)} pathway genes...")
    
    # Get Entrez IDs for pathway genes
    entrez_ids = [gene_to_entrez[g] for g in pathway_genes if g in gene_to_entrez]
    
    if not entrez_ids:
        print("   ⚠️  No valid Entrez IDs found for pathway genes")
        return {}
    
    print(f"   Querying {len(entrez_ids)} genes...")
    
    # Fetch mutations from cBioPortal
    mutations_url = f"{CBIOPORTAL_URL}/molecular-profiles/{MUTATION_PROFILE}/mutations/fetch"
    body = {
        "sampleListId": f"{STUDY_ID}_all",
        "entrezGeneIds": entrez_ids
    }
    
    patient_mutations: Dict[str, List[Dict[str, Any]]] = {}
    entrez_to_gene = {v: k for k, v in gene_to_entrez.items()}
    
    try:
        with httpx.Client(timeout=120, headers={"Accept": "application/json"}) as client:
            time.sleep(API_DELAY)
            response = client.post(mutations_url, json=body)
            response.raise_for_status()
            mutations = response.json()
            
            if not isinstance(mutations, list):
                print(f"   ❌ Unexpected response format: {type(mutations)}")
                return {}
            
            print(f"   ✅ Found {len(mutations)} mutations")
            
            # Group by patient and extract mutation details
            for mut in mutations:
                entrez_id = mut.get("entrezGeneId")
                patient_id = mut.get("patientId")
                gene_symbol = entrez_to_gene.get(entrez_id)
                
                if patient_id and gene_symbol:
                    # Extract HGVS_p (protein change) from mutation
                    # cBioPortal uses "proteinChange" field
                    hgvs_p = mut.get("proteinChange") or mut.get("hgvs_p") or mut.get("protein_change") or None
                    variant_type = mut.get("variantType") or mut.get("variant_type") or mut.get("variantClassification") or "unknown"
                    
                    if patient_id not in patient_mutations:
                        patient_mutations[patient_id] = []
                    
                    patient_mutations[patient_id].append({
                        "gene": gene_symbol,
                        "hgvs_p": hgvs_p,
                        "variant_type": variant_type
                    })
            
            print(f"   ✅ Mutations found in {len(patient_mutations)} patients")
            
    except httpx.HTTPStatusError as e:
        print(f"   ❌ HTTP error fetching mutations: {e}")
        print(f"   Response: {e.response.text[:200] if e.response else 'No response'}")
        import traceback
        traceback.print_exc()
        return {}
    except Exception as e:
        print(f"   ❌ Error fetching mutations: {e}")
        import traceback
        traceback.print_exc()
        return {}
    
    return patient_mutations


def compute_pathway_burden(
    patient_id: str,
    ddr_mutations: List[Dict[str, Any]],
    mapk_mutations: List[Dict[str, Any]],
    pi3k_mutations: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Compute pathway burden features for a patient using S/P/E-style weighted aggregation.
    
    Args:
        patient_id: Patient identifier
        ddr_mutations: List of mutation dicts with {gene, hgvs_p, variant_type}
        mapk_mutations: List of mutation dicts
        pi3k_mutations: List of mutation dicts
    
    Returns:
        Dict with pathway burden features:
        - Binary flags: ddr_any_mut, mapk_any_mut, pi3k_any_mut
        - Counts: ddr_mut_count, mapk_mut_count, pi3k_mut_count
        - Gene lists: ddr_mutated_genes, mapk_mutated_genes, pi3k_mutated_genes
        - Pathway scores (S/P/E-style): ddr_pathway_score, mapk_pathway_score, pi3k_pathway_score
    """
    def compute_pathway_score(mutations: List[Dict[str, Any]]) -> float:
        """Compute weighted pathway score using sequence proxies.
        
        Formula: pathway_score = mean([seq_proxy for each mutation])
        This implements S/P/E-style weighted aggregation.
        """
        if not mutations:
            return 0.0
        
        seq_proxies = []
        for mut in mutations:
            gene = mut.get("gene", "")
            hgvs_p = mut.get("hgvs_p")
            seq_proxy = compute_sequence_proxy(set([gene]), gene, hgvs_p)
            seq_proxies.append(seq_proxy)
        
        # Weighted aggregation: mean of sequence proxies
        pathway_score = sum(seq_proxies) / len(seq_proxies) if seq_proxies else 0.0
        return round(pathway_score, 3)
    
    # Extract unique gene symbols for backward compatibility
    ddr_genes = sorted(set(m.get("gene", "") for m in ddr_mutations if m.get("gene")))
    mapk_genes = sorted(set(m.get("gene", "") for m in mapk_mutations if m.get("gene")))
    pi3k_genes = sorted(set(m.get("gene", "") for m in pi3k_mutations if m.get("gene")))
    
    return {
        # Binary flags (backward compatibility)
        "ddr_any_mut": 1 if ddr_mutations else 0,
        "ddr_mut_count": len(ddr_mutations),
        "ddr_mutated_genes": ddr_genes,
        "mapk_any_mut": 1 if mapk_mutations else 0,
        "mapk_mut_count": len(mapk_mutations),
        "mapk_mutated_genes": mapk_genes,
        "pi3k_any_mut": 1 if pi3k_mutations else 0,
        "pi3k_mut_count": len(pi3k_mutations),
        "pi3k_mutated_genes": pi3k_genes,
        # Pathway scores (S/P/E-style weighted aggregation)
        "ddr_pathway_score": compute_pathway_score(ddr_mutations),
        "mapk_pathway_score": compute_pathway_score(mapk_mutations),
        "pi3k_pathway_score": compute_pathway_score(pi3k_mutations),
    }


def compute_sequence_proxy(mutations: Set[str], gene: str, hgvs_p: Optional[str] = None) -> float:
    """Compute S/P/E-style sequence proxy.
    
    Args:
        mutations: Set of gene symbols (unused, kept for backward compatibility)
        gene: Gene symbol (e.g., "BRCA1", "KRAS")
        hgvs_p: Protein change in HGVS_p format (e.g., "p.V600E", "p.R175H")
    
    Returns:
        1.0 for truncating/LOF or known hotspots
        0.5 for missense/unknown
    """
    if not hgvs_p:
        # If no HGVS_p, assume missense/unknown
        return 0.5
    
    hgvs_upper = str(hgvs_p).upper()
    
    # Check for truncating/LOF
    if "*" in hgvs_upper or "FS" in hgvs_upper or "DEL" in hgvs_upper:
        return 1.0
    
    # Check for known hotspots
    if gene in HOTSPOT_MUTATIONS:
        for hotspot in HOTSPOT_MUTATIONS[gene]:
            if hotspot in hgvs_upper:
                return 1.0
    
    # Default: missense/unknown
    return 0.5


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Phase E: Compute pathway burden features for TCGA-OV cohort"
    )
    ap.add_argument(
        "--cohort_json",
        type=str,
        default="biomarker_enriched_cohorts/data/tcga_ov_hypoxia_enriched.json",
        help="Path to hypoxia-enriched cohort JSON",
    )
    ap.add_argument(
        "--output_json",
        type=str,
        default="biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json",
        help="Output JSON path for genomics features",
    )
    ap.add_argument(
        "--allow-empty",
        action="store_true",
        help="Allow output even if no mutations found (default: fail fast)",
    )
    ap.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit number of patients to process (for testing, default: 0 = all patients)",
    )
    args = ap.parse_args()
    
    cohort_path = Path(args.cohort_json)
    output_path = Path(args.output_json)
    
    if not cohort_path.exists():
        print(f"❌ Cohort file not found: {cohort_path}")
        return 1
    
    print("=" * 80)
    print("PHASE E: COMPUTE PATHWAY BURDEN FEATURES")
    print("=" * 80)
    print()
    
    # Load cohort data
    print("📊 Step 1: Loading cohort data...")
    with open(cohort_path, 'r') as f:
        cohort_data = json.load(f)
    
    patients = cohort_data.get("cohort", {}).get("patients", [])
    
    # Apply limit for testing
    if args.limit > 0:
        patients = patients[:args.limit]
        print(f"   ⚠️  TESTING MODE: Limited to {len(patients)} patients (--limit={args.limit})")
    
    print(f"   ✅ Loaded {len(patients)} patients")
    
    # Step 2: Map all pathway genes to Entrez IDs
    print()
    print("📊 Step 2: Mapping pathway genes to Entrez IDs...")
    all_pathway_genes = list(set(DDR_GENES + MAPK_GENES + PI3K_GENES))
    gene_to_entrez = get_entrez_ids(all_pathway_genes)
    
    if len(gene_to_entrez) == 0:
        print("❌ Could not map any genes to Entrez IDs")
        return 1
    
    # Step 3: Extract mutations for each pathway
    print()
    print("📊 Step 3: Extracting mutations from cBioPortal...")
    
    ddr_entrez = {g: gene_to_entrez[g] for g in DDR_GENES if g in gene_to_entrez}
    mapk_entrez = {g: gene_to_entrez[g] for g in MAPK_GENES if g in gene_to_entrez}
    pi3k_entrez = {g: gene_to_entrez[g] for g in PI3K_GENES if g in gene_to_entrez}
    
    ddr_mutations = extract_pathway_mutations(DDR_GENES, gene_to_entrez)
    time.sleep(API_DELAY)
    mapk_mutations = extract_pathway_mutations(MAPK_GENES, gene_to_entrez)
    time.sleep(API_DELAY)
    pi3k_mutations = extract_pathway_mutations(PI3K_GENES, gene_to_entrez)
    
    # Validate mutation extraction (evidence-first hygiene)
    total_mutations = sum(len(muts) for muts in ddr_mutations.values()) + \
                      sum(len(muts) for muts in mapk_mutations.values()) + \
                      sum(len(muts) for muts in pi3k_mutations.values())
    total_patients_with_mutations = len(set(list(ddr_mutations.keys()) + 
                                            list(mapk_mutations.keys()) + 
                                            list(pi3k_mutations.keys())))
    
    if total_mutations == 0:
        error_msg = f"❌ CRITICAL: No mutations found for any pathway genes. This indicates:\n"
        error_msg += f"   - cBioPortal API may have failed\n"
        error_msg += f"   - Study ID or mutation profile may be incorrect\n"
        error_msg += f"   - Network/authentication issues\n"
        error_msg += f"\n   Use --allow-empty to proceed anyway (not recommended for validation)."
        print(error_msg)
        if not args.allow_empty:
            return 1
    
    if total_patients_with_mutations == 0:
        print(f"   ⚠️  WARNING: Mutations found but no patients matched cohort patient IDs")
        if not args.allow_empty:
            print(f"   ❌ Use --allow-empty to proceed anyway")
            return 1
    
    print(f"   ✅ Validation: {total_mutations} mutations found in {total_patients_with_mutations} patients")
    
    # Step 4: Compute pathway burden features for each patient
    print()
    print("📊 Step 4: Computing pathway burden features...")
    
    patient_features = {}
    for patient in patients:
        patient_id = patient.get("patient_id")
        if not patient_id:
            continue
        
        # Get mutations for this patient (now returns list of mutation dicts)
        ddr_mut = ddr_mutations.get(patient_id, [])
        mapk_mut = mapk_mutations.get(patient_id, [])
        pi3k_mut = pi3k_mutations.get(patient_id, [])
        
        # Compute pathway burden (with S/P/E-style weighted aggregation)
        pathway_burden = compute_pathway_burden(patient_id, ddr_mut, mapk_mut, pi3k_mut)
        
        patient_features[patient_id] = {
            **pathway_burden,
            # Add existing biomarkers (for convenience)
            "brca_mutated": patient.get("biomarkers", {}).get("brca_mutated", False),
            "hrd_high": patient.get("biomarkers", {}).get("hrd_high", False),
            "hrd_proxy": patient.get("biomarkers", {}).get("hrd_proxy", "Unknown"),
        }
    
    print(f"   ✅ Computed features for {len(patient_features)} patients")
    
    # Step 5: Merge with existing cohort data
    print()
    print("📊 Step 5: Merging features with cohort data...")
    
    merged_patients = []
    for patient in patients:
        patient_id = patient.get("patient_id")
        features = patient_features.get(patient_id, {})
        
        merged_patient = {
            **patient,
            "pathway_burden": {
                "ddr": {
                    "any_mut": features.get("ddr_any_mut", 0),
                    "mut_count": features.get("ddr_mut_count", 0),
                    "mutated_genes": features.get("ddr_mutated_genes", []),
                    "pathway_score": features.get("ddr_pathway_score", 0.0)  # S/P/E-style weighted aggregation
                },
                "mapk": {
                    "any_mut": features.get("mapk_any_mut", 0),
                    "mut_count": features.get("mapk_mut_count", 0),
                    "mutated_genes": features.get("mapk_mutated_genes", []),
                    "pathway_score": features.get("mapk_pathway_score", 0.0)  # S/P/E-style weighted aggregation
                },
                "pi3k": {
                    "any_mut": features.get("pi3k_any_mut", 0),
                    "mut_count": features.get("pi3k_mut_count", 0),
                    "mutated_genes": features.get("pi3k_mutated_genes", []),
                    "pathway_score": features.get("pi3k_pathway_score", 0.0)  # S/P/E-style weighted aggregation
                }
            },
            "genomics_features": {
                "brca_mutated": features.get("brca_mutated", False),
                "hrd_high": features.get("hrd_high", False),
                "hrd_proxy": features.get("hrd_proxy", "Unknown")
            }
        }
        merged_patients.append(merged_patient)
    
    # Step 6: Compute summary statistics
    print()
    print("📊 Step 6: Computing summary statistics...")
    
    n_ddr_any = sum(1 for p in merged_patients if p["pathway_burden"]["ddr"]["any_mut"] == 1)
    n_mapk_any = sum(1 for p in merged_patients if p["pathway_burden"]["mapk"]["any_mut"] == 1)
    n_pi3k_any = sum(1 for p in merged_patients if p["pathway_burden"]["pi3k"]["any_mut"] == 1)
    
    print(f"   DDR pathway: {n_ddr_any}/{len(merged_patients)} patients with any mutation")
    print(f"   MAPK pathway: {n_mapk_any}/{len(merged_patients)} patients with any mutation")
    print(f"   PI3K pathway: {n_pi3k_any}/{len(merged_patients)} patients with any mutation")
    
    # Step 7: Save output
    print()
    print("📊 Step 7: Saving merged features...")
    
    output_data = {
        "metadata": {
            "created_at": datetime.utcnow().isoformat() + "Z",
            "study_id": STUDY_ID,
            "phase": "E",
            "n_patients": len(merged_patients),
            "source_cohort": str(cohort_path),
            "note": "Single merged modeling table with hypoxia scores, biomarkers, and pathway burden features. Includes S/P/E-style weighted pathway scores (pathway_score = mean(sequence_proxies))."
        },
        "pathway_gene_lists": {
            "ddr": DDR_GENES,
            "mapk": MAPK_GENES,
            "pi3k": PI3K_GENES
        },
        "gene_mapping": gene_to_entrez,
        "summary": {
            "n_ddr_any_mut": n_ddr_any,
            "n_mapk_any_mut": n_mapk_any,
            "n_pi3k_any_mut": n_pi3k_any,
            "pct_ddr_any_mut": round(100 * n_ddr_any / len(merged_patients), 1) if merged_patients else 0,
            "pct_mapk_any_mut": round(100 * n_mapk_any / len(merged_patients), 1) if merged_patients else 0,
            "pct_pi3k_any_mut": round(100 * n_pi3k_any / len(merged_patients), 1) if merged_patients else 0,
        },
        "cohort": {
            "patients": merged_patients
        }
    }
    
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(output_data, f, indent=2)
    
    print(f"   ✅ Saved merged features: {output_path}")
    
    print("\n" + "=" * 80)
    print("✅ PHASE E COMPLETE")
    print("=" * 80)
    print()
    print("SUMMARY:")
    print(f"  Total patients: {len(merged_patients)}")
    print(f"  DDR pathway mutations: {n_ddr_any} ({round(100*n_ddr_any/len(merged_patients), 1)}%)")
    print(f"  MAPK pathway mutations: {n_mapk_any} ({round(100*n_mapk_any/len(merged_patients), 1)}%)")
    print(f"  PI3K pathway mutations: {n_pi3k_any} ({round(100*n_pi3k_any/len(merged_patients), 1)}%)")
    print()
    
    # Report pathway scores (S/P/E-style)
    ddr_scores = [p["pathway_burden"]["ddr"]["pathway_score"] for p in merged_patients if p["pathway_burden"]["ddr"]["pathway_score"] > 0]
    mapk_scores = [p["pathway_burden"]["mapk"]["pathway_score"] for p in merged_patients if p["pathway_burden"]["mapk"]["pathway_score"] > 0]
    pi3k_scores = [p["pathway_burden"]["pi3k"]["pathway_score"] for p in merged_patients if p["pathway_burden"]["pi3k"]["pathway_score"] > 0]
    
    if ddr_scores:
        print(f"  DDR pathway scores (S/P/E): mean={round(sum(ddr_scores)/len(ddr_scores), 3)}, range=[{round(min(ddr_scores), 3)}, {round(max(ddr_scores), 3)}]")
    if mapk_scores:
        print(f"  MAPK pathway scores (S/P/E): mean={round(sum(mapk_scores)/len(mapk_scores), 3)}, range=[{round(min(mapk_scores), 3)}, {round(max(mapk_scores), 3)}]")
    if pi3k_scores:
        print(f"  PI3K pathway scores (S/P/E): mean={round(sum(pi3k_scores)/len(pi3k_scores), 3)}, range=[{round(min(pi3k_scores), 3)}, {round(max(pi3k_scores), 3)}]")
    print()
    print(f"Next step: Use {output_path} for Phase F modeling upgrade")
    print(f"Note: Pathway scores (pathway_score) use S/P/E-style weighted aggregation")
    
    return 0


if __name__ == "__main__":
    exit(main())


