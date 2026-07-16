#!/usr/bin/env python3
"""
Phase D: Compute Hypoxia Signatures from Raw RNA-seq Expression

Purpose:
- Extract TCGA-OV RNA-seq expression data from cBioPortal
- Compute hypoxia signatures from raw expression:
  - Winter 3-gene: log2 transform, mean
  - OV 8-gene: z-score per gene, sum
  - Buffa 51-gene: z-score proxy (mean of z-scores)
- Compare computed vs cBioPortal precomputed scores
- Generate agreement report

Outputs:
- data/tcga_ov_expression_signatures.json
- reports/hypoxia_signature_agreement.md
- reports/hypoxia_signature_agreement.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

import numpy as np
import pandas as pd
import httpx
from scipy.stats import pearsonr, spearmanr
import matplotlib.pyplot as plt

# Add parent for imports
SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPTS_DIR.parent / "data"
REPORTS_DIR = SCRIPTS_DIR.parent / "reports"
FIGURES_DIR = SCRIPTS_DIR.parent / "figures"

# Ensure directories exist
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
FIGURES_DIR.mkdir(parents=True, exist_ok=True)

# cBioPortal API
CBIOPORTAL_URL = "https://www.cbioportal.org/api"
STUDY_ID = "ov_tcga_pan_can_atlas_2018"
SAMPLE_LIST_ID = "ov_tcga_pan_can_atlas_2018_rna_seq_v2_mrna"
EXPR_PROFILE_ID = "ov_tcga_pan_can_atlas_2018_rna_seq_v2_mrna_median_all_sample_Zscores"

# Hypoxia signature gene lists
WINTER_GENES = ['VEGFA', 'SLC2A1', 'PGAM1']
OV_8_GENES = ['AKAP12', 'ALDOC', 'ANGPTL4', 'CITED2', 
              'ISG20', 'PPP1R15A', 'PRDX5', 'TGFBI']

# Buffa 51-gene hypoxia signature (from Buffa et al., 2010)
BUFFA_51_GENES = [
    'ADM', 'AK3', 'ALDOA', 'ALDOC', 'ANGPTL4', 'ANKRD37', 'BNIP3', 'C4orf14',
    'CDKN3', 'COL5A1', 'DDIT4', 'DUSP1', 'ENO1', 'ENO2', 'FAM162A', 'GAPDH',
    'GPI', 'HILPDA', 'HK1', 'HK2', 'IER3', 'IGFBP1', 'IGFBP3', 'JUN', 'LDHA',
    'LOXL2', 'MIF', 'MT1E', 'MT2A', 'NDRG1', 'NDST1', 'P4HA1', 'PDK1', 'PFKFB3',
    'PFKL', 'PGK1', 'PGM1', 'PLOD2', 'PPFIA4', 'SLC2A1', 'SLC2A3', 'SLC2A5',
    'SRPX', 'STC1', 'STC2', 'TFRC', 'TPI1', 'TPST1', 'VEGFA', 'VHL', 'WSB1'
]


def extract_tcga_patient_id(sample_id: str) -> Optional[str]:
    """Extract patient ID from TCGA sample ID.
    
    TCGA sample IDs: TCGA-XX-XXXX-XX
    Patient IDs: TCGA-XX-XXXX
    """
    parts = sample_id.split('-')
    if len(parts) >= 3:
        return '-'.join(parts[:3])
    return None


def get_entrez_ids(genes: List[str]) -> Dict[str, int]:
    """Map gene symbols to Entrez Gene IDs using cBioPortal API."""
    print(f"📊 Mapping {len(genes)} gene symbols to Entrez IDs...")
    
    entrez_map = {}
    with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as client:
        for gene in genes:
            try:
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


def get_sample_ids(sample_list_id: str) -> List[str]:
    """Get all sample IDs from a sample list."""
    print(f"📊 Fetching sample IDs from {sample_list_id}...")
    
    with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as client:
        response = client.get(f"{CBIOPORTAL_URL}/sample-lists/{sample_list_id}")
        response.raise_for_status()
        data = response.json()
        sample_ids = data.get("sampleIds", [])
    
    print(f"   ✅ Found {len(sample_ids)} samples")
    return sample_ids


def fetch_expression_data(
    profile_id: str,
    sample_ids: List[str],
    entrez_ids: List[int]
) -> pd.DataFrame:
    """Fetch expression data from cBioPortal molecular data API.
    
    Args:
        profile_id: Molecular profile ID (e.g., EXPR_PROFILE_ID)
        sample_ids: List of sample IDs
        entrez_ids: List of Entrez Gene IDs
    
    Returns:
        Long-form DataFrame with columns: sampleId, entrezGeneId, value
    """
    print(f"📊 Fetching expression data for {len(entrez_ids)} genes across {len(sample_ids)} samples...")
    
    all_rows = []
    chunk_size = 100  # Process samples in batches
    
    with httpx.Client(
        timeout=120,
        headers={"Accept": "application/json", "Content-Type": "application/json"}
    ) as client:
        for i in range(0, len(sample_ids), chunk_size):
            chunk_samples = sample_ids[i:i+chunk_size]
            
            payload = {
                "sampleIds": chunk_samples,
                "entrezGeneIds": entrez_ids
            }
            
            try:
                response = client.post(
                    f"{CBIOPORTAL_URL}/molecular-profiles/{profile_id}/molecular-data/fetch",
                    params={"projection": "SUMMARY"},
                    json=payload
                )
                response.raise_for_status()
                data = response.json()
                
                # Handle paginated response
                if isinstance(data, dict) and "items" in data:
                    data = data["items"]
                
                if data:
                    all_rows.extend(data)
                    print(f"   Fetched chunk {i//chunk_size + 1}/{(len(sample_ids)-1)//chunk_size + 1}: {len(data)} data points")
            
            except Exception as e:
                print(f"   ⚠️  Error fetching chunk {i//chunk_size + 1}: {e}")
    
    if not all_rows:
        print(f"   ⚠️  No expression data retrieved")
        return pd.DataFrame()
    
    df = pd.DataFrame(all_rows)
    
    # Keep relevant columns
    keep_cols = ["sampleId", "entrezGeneId", "value"]
    if "patientId" in df.columns:
        keep_cols.append("patientId")
    
    df = df[[c for c in keep_cols if c in df.columns]].copy()
    
    print(f"   ✅ Retrieved {len(df)} expression values")
    return df


def compute_winter_score(
    expression_df: pd.DataFrame,
    gene_to_entrez: Dict[str, int],
    sample_to_patient: Dict[str, str]
) -> pd.DataFrame:
    """Compute Winter 3-gene hypoxia score.
    
    Note: Current expression data is z-scores, not raw counts.
    For true replication, we'd need raw expression for log2 transform.
    This computes a z-score-based proxy.
    
    Returns:
        DataFrame with columns: patient_id, winter_computed
    """
    # Get Entrez IDs for Winter genes
    winter_entrez = [gene_to_entrez.get(g) for g in WINTER_GENES if g in gene_to_entrez]
    missing_genes = [g for g in WINTER_GENES if g not in gene_to_entrez]
    
    if missing_genes:
        print(f"   ⚠️  Missing Winter genes: {missing_genes}")
    
    if len(winter_entrez) == 0:
        return pd.DataFrame(columns=["patient_id", "winter_computed"])
    
    # Filter expression to Winter genes
    winter_expr = expression_df[expression_df["entrezGeneId"].isin(winter_entrez)].copy()
    
    if len(winter_expr) == 0:
        return pd.DataFrame(columns=["patient_id", "winter_computed"])
    
    # Map sample to patient
    if "patientId" not in winter_expr.columns:
        winter_expr["patientId"] = winter_expr["sampleId"].map(sample_to_patient)
    
    # Pivot to wide format (genes as columns, samples as rows)
    winter_wide = winter_expr.pivot_table(
        index="patientId",
        columns="entrezGeneId",
        values="value",
        aggfunc="mean"  # If multiple samples per patient, take mean
    )
    
    # Mean across genes (z-score proxy - note: not true log2 mean)
    winter_score = winter_wide.mean(axis=1)
    
    result = pd.DataFrame({
        "patient_id": winter_score.index,
        "winter_computed": winter_score.values
    })
    
    return result


def compute_ov8_score(
    expression_df: pd.DataFrame,
    gene_to_entrez: Dict[str, int],
    sample_to_patient: Dict[str, str]
) -> pd.DataFrame:
    """Compute OV 8-gene hypoxia score.
    
    Formula: z-score per gene (across samples), then sum across genes
    Note: Expression data is already z-scored, so we use values directly.
    
    Returns:
        DataFrame with columns: patient_id, ov8_computed
    """
    # Get Entrez IDs for OV 8 genes
    ov8_entrez = [gene_to_entrez.get(g) for g in OV_8_GENES if g in gene_to_entrez]
    missing_genes = [g for g in OV_8_GENES if g not in gene_to_entrez]
    
    if missing_genes:
        print(f"   ⚠️  Missing OV8 genes: {missing_genes}")
    
    if len(ov8_entrez) == 0:
        return pd.DataFrame(columns=["patient_id", "ov8_computed"])
    
    # Filter expression to OV 8 genes
    ov8_expr = expression_df[expression_df["entrezGeneId"].isin(ov8_entrez)].copy()
    
    if len(ov8_expr) == 0:
        return pd.DataFrame(columns=["patient_id", "ov8_computed"])
    
    # Map sample to patient
    if "patientId" not in ov8_expr.columns:
        ov8_expr["patientId"] = ov8_expr["sampleId"].map(sample_to_patient)
    
    # Pivot to wide format
    ov8_wide = ov8_expr.pivot_table(
        index="patientId",
        columns="entrezGeneId",
        values="value",
        aggfunc="mean"
    )
    
    # Sum across genes (values are already z-scores)
    ov8_score = ov8_wide.sum(axis=1)
    
    result = pd.DataFrame({
        "patient_id": ov8_score.index,
        "ov8_computed": ov8_score.values
    })
    
    return result


def compute_buffa_score(
    expression_df: pd.DataFrame,
    gene_to_entrez: Dict[str, int],
    sample_to_patient: Dict[str, str]
) -> pd.DataFrame:
    """Compute Buffa 51-gene hypoxia score using z-score proxy.
    
    Formula: z-score per gene (across samples), then mean across genes
    This is a proxy for ssGSEA (as per manager decision).
    Note: Expression data is already z-scored, so we use values directly.
    
    Returns:
        DataFrame with columns: patient_id, buffa_computed
    """
    # Get Entrez IDs for Buffa genes
    buffa_entrez = [gene_to_entrez.get(g) for g in BUFFA_51_GENES if g in gene_to_entrez]
    missing_genes = [g for g in BUFFA_51_GENES if g not in gene_to_entrez]
    missing_count = len(missing_genes)
    
    if missing_count > 0:
        print(f"   ⚠️  Missing Buffa genes: {missing_count}/{len(BUFFA_51_GENES)}")
        if missing_count <= 5:  # Show if few missing
            print(f"      Missing: {missing_genes[:5]}")
    
    if len(buffa_entrez) == 0:
        return pd.DataFrame(columns=["patient_id", "buffa_computed"])
    
    # Filter expression to Buffa genes
    buffa_expr = expression_df[expression_df["entrezGeneId"].isin(buffa_entrez)].copy()
    
    if len(buffa_expr) == 0:
        return pd.DataFrame(columns=["patient_id", "buffa_computed"])
    
    # Map sample to patient
    if "patientId" not in buffa_expr.columns:
        buffa_expr["patientId"] = buffa_expr["sampleId"].map(sample_to_patient)
    
    # Pivot to wide format
    buffa_wide = buffa_expr.pivot_table(
        index="patientId",
        columns="entrezGeneId",
        values="value",
        aggfunc="mean"
    )
    
    # Mean across genes (z-score proxy for ssGSEA)
    buffa_score = buffa_wide.mean(axis=1)
    
    result = pd.DataFrame({
        "patient_id": buffa_score.index,
        "buffa_computed": buffa_score.values
    })
    
    return result


def load_precomputed_scores(cohort_path: Path) -> pd.DataFrame:
    """Load precomputed hypoxia scores from cohort JSON."""
    print(f"📊 Loading precomputed scores from {cohort_path.name}...")
    
    with open(cohort_path) as f:
        data = json.load(f)
    
    patients = data.get("cohort", {}).get("patients", [])
    
    rows = []
    for pt in patients:
        patient_id = pt.get("patient_id")
        hypoxia = pt.get("hypoxia", {})
        
        rows.append({
            "patient_id": patient_id,
            "buffa_precomputed": hypoxia.get("buffa_score"),
            "ragnum_precomputed": hypoxia.get("ragnum_score"),
            "winter_precomputed": hypoxia.get("winter_score"),
        })
    
    df = pd.DataFrame(rows)
    print(f"   ✅ Loaded {len(df)} patients")
    
    return df


def compare_scores(
    computed: pd.Series,
    precomputed: pd.Series,
    score_name: str
) -> Dict[str, Any]:
    """Compare computed vs precomputed scores."""
    # Merge on patient_id
    merged = pd.DataFrame({
        "computed": computed,
        "precomputed": precomputed
    }).dropna()
    
    if len(merged) == 0:
        return {
            "n_compared": 0,
            "correlation": None,
            "correlation_p": None,
            "mean_diff": None,
            "std_diff": None,
        }
    
    # Correlation
    r, p = pearsonr(merged["computed"], merged["precomputed"])
    
    # Difference statistics
    diff = merged["computed"] - merged["precomputed"]
    
    return {
        "n_compared": len(merged),
        "correlation": float(r),
        "correlation_p": float(p),
        "mean_diff": float(diff.mean()),
        "std_diff": float(diff.std()),
        "computed_mean": float(merged["computed"].mean()),
        "computed_std": float(merged["computed"].std()),
        "precomputed_mean": float(merged["precomputed"].mean()),
        "precomputed_std": float(merged["precomputed"].std()),
    }


def plot_agreement(
    precomputed: pd.Series,
    computed: pd.Series,
    score_name: str,
    out_path: Path,
    stats: Dict[str, Any]
) -> None:
    """Plot agreement between computed and precomputed scores."""
    merged = pd.DataFrame({
        "precomputed": precomputed,
        "computed": computed
    }).dropna()
    
    if len(merged) == 0:
        return
    
    fig, ax = plt.subplots(figsize=(8, 8))
    
    ax.scatter(merged["precomputed"], merged["computed"], alpha=0.5, s=20)
    
    # Diagonal line
    min_val = min(merged["precomputed"].min(), merged["computed"].min())
    max_val = max(merged["precomputed"].max(), merged["computed"].max())
    ax.plot([min_val, max_val], [min_val, max_val], 'r--', alpha=0.5, label='Perfect agreement')
    
    # Labels
    ax.set_xlabel(f"Precomputed {score_name} Score")
    ax.set_ylabel(f"Computed {score_name} Score")
    ax.set_title(f"{score_name} Score Agreement\nr={stats.get('pearson_r', 0):.3f}, n={stats.get('n_compared', 0)}")
    ax.legend()
    ax.grid(True, alpha=0.25)
    
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def generate_agreement_report(
    output_data: Dict[str, Any],
    md_path: Path,
    comparisons: Dict[str, Any]
) -> None:
    """Generate markdown agreement report."""
    md_lines = [
        "# Hypoxia Signature Agreement Report",
        "",
        f"**Generated:** {output_data['metadata']['created_at']}",
        f"**Study:** {output_data['metadata']['study_id']}",
        f"**Expression Profile:** {output_data['metadata']['expression_profile']}",
        "",
        "## Summary",
        "",
        f"- **Total Patients:** {output_data['metadata']['n_patients']}",
        f"- **Expression Format:** Z-scores (already normalized)",
        "",
        "## Signature Definitions",
        "",
    ]
    
    for sig_name, sig_info in output_data["signatures"].items():
        md_lines.extend([
            f"### {sig_name.upper()}",
            f"- **Genes:** {', '.join(sig_info['genes'])}",
            f"- **Formula:** {sig_info['formula']}",
            f"- **Computed for:** {sig_info['n_computed']} patients",
        ])
        if sig_info.get("missing_genes"):
            md_lines.append(f"- **Missing Genes:** {', '.join(sig_info['missing_genes'])}")
        md_lines.append("")
    
    md_lines.extend([
        "## Comparisons",
        "",
    ])
    
    for sig_name, comp in comparisons.items():
        md_lines.extend([
            f"### {sig_name.upper()}",
            f"- **Patients Compared:** {comp['n_compared']}",
            f"- **Pearson r:** {comp['pearson_r']:.3f} (p={comp['pearson_p']:.4f})",
            f"- **Spearman r:** {comp['spearman_r']:.3f} (p={comp['spearman_p']:.4f})",
            f"- **Mean Difference:** {comp['mean_diff']:.3f}",
            f"- **Std Difference:** {comp['std_diff']:.3f}",
            "",
        ])
    
    md_lines.extend([
        "## Notes",
        "",
        "- Expression data from cBioPortal is already z-scored",
        "- Winter signature uses z-score proxy (not true log2 mean) due to data format",
        "- OV8 and Buffa signatures use z-scores directly",
        "",
    ])
    
    with open(md_path, 'w') as f:
        f.write('\n'.join(md_lines))


def main() -> int:
    ap = argparse.ArgumentParser(description="Compute hypoxia signatures from raw RNA-seq expression")
    ap.add_argument(
        "--cohort_json",
        type=str,
        default=str(DATA_DIR / "tcga_ov_hypoxia_enriched.json"),
        help="Path to hypoxia-enriched cohort JSON (for precomputed scores)",
    )
    ap.add_argument(
        "--output_json",
        type=str,
        default=str(DATA_DIR / "tcga_ov_expression_signatures.json"),
        help="Output JSON path for computed signatures",
    )
    args = ap.parse_args()
    
    cohort_path = Path(args.cohort_json)
    output_path = Path(args.output_json)
    
    if not cohort_path.exists():
        print(f"❌ Cohort file not found: {cohort_path}")
        return 1
    
    print("=" * 80)
    print("PHASE D: COMPUTE HYPOXIA SIGNATURES FROM RAW RNA-SEQ")
    print("=" * 80)
    print()
    
    # Step 1: Get sample IDs
    print("📊 Step 1: Getting sample IDs...")
    sample_ids = get_sample_ids(SAMPLE_LIST_ID)
    
    if not sample_ids:
        print("❌ Could not fetch sample IDs")
        return 1
    
    # Step 2: Map gene symbols to Entrez IDs
    print()
    print("📊 Step 2: Mapping gene symbols to Entrez IDs...")
    all_genes = list(set(WINTER_GENES + OV_8_GENES + BUFFA_51_GENES))
    gene_to_entrez = get_entrez_ids(all_genes)
    
    if len(gene_to_entrez) == 0:
        print("❌ Could not map any genes to Entrez IDs")
        return 1
    
    # Step 3: Create sample-to-patient mapping
    print()
    print("📊 Step 3: Creating sample-to-patient mapping...")
    sample_to_patient = {sid: extract_tcga_patient_id(sid) for sid in sample_ids}
    sample_to_patient = {k: v for k, v in sample_to_patient.items() if v}  # Remove None values
    print(f"   ✅ Mapped {len(sample_to_patient)} samples to patients")
    
    # Step 4: Fetch expression data
    print()
    print("📊 Step 4: Fetching expression data from cBioPortal...")
    entrez_ids = list(gene_to_entrez.values())
    expression_df = fetch_expression_data(EXPR_PROFILE_ID, sample_ids, entrez_ids)
    
    if expression_df.empty:
        print("❌ Could not fetch expression data")
        return 1
    
    # Add patient ID if not present
    if "patientId" not in expression_df.columns:
        expression_df["patientId"] = expression_df["sampleId"].map(sample_to_patient)
        expression_df = expression_df[expression_df["patientId"].notna()].copy()
    
    print(f"   ✅ Expression data: {len(expression_df)} values for {expression_df['patientId'].nunique()} patients")
    
    # Step 5: Compute signatures
    print()
    print("📊 Step 5: Computing hypoxia signatures...")
    
    winter_df = compute_winter_score(expression_df, gene_to_entrez, sample_to_patient)
    ov8_df = compute_ov8_score(expression_df, gene_to_entrez, sample_to_patient)
    buffa_df = compute_buffa_score(expression_df, gene_to_entrez, sample_to_patient)
    
    print(f"   ✅ Winter: {len(winter_df)} patients")
    print(f"   ✅ OV8: {len(ov8_df)} patients")
    print(f"   ✅ Buffa: {len(buffa_df)} patients")
    
    # Step 6: Load precomputed scores
    print()
    print("📊 Step 6: Loading precomputed scores...")
    precomputed_df = load_precomputed_scores(cohort_path)
    
    # Step 7: Merge and compare
    print()
    print("📊 Step 7: Comparing computed vs precomputed scores...")
    
    # Merge all computed scores
    computed_df = precomputed_df[["patient_id"]].copy()
    
    for score_df, score_name in [(winter_df, "winter"), (ov8_df, "ov8"), (buffa_df, "buffa")]:
        if not score_df.empty:
            computed_df = computed_df.merge(
                score_df,
                on="patient_id",
                how="left"
            )
    
    # Merge with precomputed
    comparison_df = precomputed_df.merge(
        computed_df,
        on="patient_id",
        how="inner",
        suffixes=("_precomputed", "_computed")
    )
    
    # Compare each signature
    comparisons = {}
    
    for score_name, precomputed_col, computed_col in [
        ("winter", "winter_precomputed", "winter_computed"),
        ("buffa", "buffa_precomputed", "buffa_computed"),
    ]:
        if precomputed_col in comparison_df.columns and computed_col in comparison_df.columns:
            valid = comparison_df[[precomputed_col, computed_col]].dropna()
            
            if len(valid) > 10:  # Minimum for correlation
                pearson_r, pearson_p = pearsonr(valid[precomputed_col], valid[computed_col])
                spearman_r, spearman_p = spearmanr(valid[precomputed_col], valid[computed_col])
                
                comparisons[score_name] = {
                    "n_compared": len(valid),
                    "pearson_r": float(pearson_r),
                    "pearson_p": float(pearson_p),
                    "spearman_r": float(spearman_r),
                    "spearman_p": float(spearman_p),
                    "mean_diff": float((valid[computed_col] - valid[precomputed_col]).mean()),
                    "std_diff": float((valid[computed_col] - valid[precomputed_col]).std()),
                }
                
                print(f"   {score_name.upper()}: r={pearson_r:.3f} (p={pearson_p:.4f}), n={len(valid)}")
                
                # Plot agreement
                fig_path = FIGURES_DIR / f"hypoxia_agreement_{score_name}.png"
                plot_agreement(
                    valid[precomputed_col],
                    valid[computed_col],
                    score_name.upper(),
                    fig_path,
                    comparisons[score_name]
                )
            else:
                print(f"   ⚠️  {score_name.upper()}: Insufficient data (n={len(valid)})")
    
    # Step 8: Save results
    print()
    print("📊 Step 8: Saving results...")
    
    output_data = {
        "metadata": {
            "created_at": datetime.utcnow().isoformat() + "Z",
            "study_id": STUDY_ID,
            "expression_profile": EXPR_PROFILE_ID,
            "phase": "D",
            "n_patients": len(comparison_df),
            "note": "Expression data is z-scores. Winter signature uses z-score proxy (not true log2 mean)."
        },
        "gene_mapping": {
            gene: entrez for gene, entrez in gene_to_entrez.items()
        },
        "signatures": {
            "winter": {
                "genes": WINTER_GENES,
                "formula": "z-score proxy (mean of z-scores) - NOTE: not true log2 mean",
                "n_computed": len(winter_df),
                "missing_genes": [g for g in WINTER_GENES if g not in gene_to_entrez]
            },
            "ov8": {
                "genes": OV_8_GENES,
                "formula": "sum of z-scores (already z-scored)",
                "n_computed": len(ov8_df),
                "missing_genes": [g for g in OV_8_GENES if g not in gene_to_entrez]
            },
            "buffa": {
                "genes": BUFFA_51_GENES,
                "formula": "mean of z-scores (ssGSEA proxy)",
                "n_computed": len(buffa_df),
                "missing_genes": [g for g in BUFFA_51_GENES if g not in gene_to_entrez]
            }
        },
        "comparisons": comparisons,
        "patient_scores": comparison_df.to_dict(orient="records")
    }
    
    with open(output_path, 'w') as f:
        json.dump(output_data, f, indent=2)
    
    print(f"   ✅ Saved computed signatures: {output_path}")
    
    # Generate markdown report
    md_path = REPORTS_DIR / "hypoxia_signature_agreement.md"
    generate_agreement_report(output_data, md_path, comparisons)
    print(f"   ✅ Saved agreement report: {md_path}")
    
    print()
    print("=" * 80)
    print("✅ PHASE D COMPLETE")
    print("=" * 80)
    
    return 0


if __name__ == "__main__":
    exit(main())

