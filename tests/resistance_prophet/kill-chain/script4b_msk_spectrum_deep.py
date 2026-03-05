"""
Script 4b — MSK-SPECTRUM Deep Explorer
========================================
Explores the folders that script4 missed:
  1. MSK-IMPACT (syn52458614) — likely has longitudinal panel data
  2. CNA file (syn39607857) — copy number for escape genes
  3. Cohort MAF — build per-patient resistance profile

Run: export SYNAPSE_AUTH_TOKEN="your_token" && python3 script4b_msk_spectrum_deep.py
"""

import os
import sys
import json
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)
CACHE_DIR = OUTPUT_DIR / "synapse_cache"
CACHE_DIR.mkdir(exist_ok=True)

ESCAPE_GENES = ["CDK12", "BRCA1", "BRCA2", "CCNE1", "TP53", "RB1", "RAD51C", "RAD51D", "PALB2"]
GENE_TO_CLASS = {
    "CDK12":  "CDK12_TDP",
    "BRCA1":  "BRCA_REVERSION",
    "BRCA2":  "BRCA_REVERSION",
    "CCNE1":  "CCNE1_AMPLIFICATION",
    "RB1":    "LINEAGE_PLASTICITY",
    "RAD51C": "BRCA_REVERSION",
    "RAD51D": "BRCA_REVERSION",
    "PALB2":  "BRCA_REVERSION",
}

# Known Synapse IDs from the project tree
SYN_MSK_IMPACT = "syn52458614"
SYN_CNA        = "syn39607857"
SYN_MAF        = "syn39607858"
SYN_SEGMENTS   = "syn39607860"


def init_synapse():
    import synapseclient
    syn = synapseclient.Synapse()
    token = os.environ.get("SYNAPSE_AUTH_TOKEN")
    if not token:
        print("❌ Set SYNAPSE_AUTH_TOKEN env var first")
        sys.exit(1)
    syn.login(authToken=token, silent=True)
    print(f"✅ Logged in as {syn.getUserProfile()['userName']}")
    return syn


def explore_folder(syn, folder_id, depth=0, max_depth=3):
    """Recursively explore a Synapse folder and list all files."""
    indent = "  " * depth
    files_found = []
    try:
        children = list(syn.getChildren(folder_id, includeTypes=["file", "folder"]))
    except Exception as e:
        print(f"{indent}⚠️ Cannot access {folder_id}: {e}")
        return files_found

    for child in children:
        name = child.get("name", "")
        cid = child.get("id", "")
        ctype = "folder" if "Folder" in child.get("type", "") else "file"
        icon = "📁" if ctype == "folder" else "📄"
        print(f"{indent}{icon} {name} ({cid})")

        if ctype == "file":
            files_found.append({"id": cid, "name": name, "parent": folder_id})
        elif ctype == "folder" and depth < max_depth:
            sub = explore_folder(syn, cid, depth + 1, max_depth)
            files_found.extend(sub)

    return files_found


def download(syn, entity_id):
    entity = syn.get(entity_id, downloadLocation=str(CACHE_DIR), ifcollision="overwrite.local")
    return Path(entity.path)


def analyze_maf(maf_path):
    """Deep analysis of MAF file for escape gene profiling."""
    print(f"\n{'='*60}")
    print(f"MAF ANALYSIS: {maf_path.name}")
    print(f"{'='*60}")

    df = pd.read_csv(maf_path, sep="\t", comment="#", low_memory=False)
    print(f"Total mutations: {len(df)}")
    print(f"Unique samples: {df['Tumor_Sample_Barcode'].nunique()}")
    print(f"Unique genes: {df['Hugo_Symbol'].nunique()}")

    # Parse patient IDs from barcodes
    df["patient_id"] = df["Tumor_Sample_Barcode"].str.extract(r"(H\d+)", expand=False)
    print(f"Unique patients: {df['patient_id'].nunique()}")

    # Multi-sample patients
    samples_per_patient = df.groupby("patient_id")["Tumor_Sample_Barcode"].nunique()
    multi = samples_per_patient[samples_per_patient > 1]
    print(f"\nPatients with MULTIPLE samples: {len(multi)}")
    for pid, count in multi.items():
        patient_samples = df[df["patient_id"] == pid]["Tumor_Sample_Barcode"].unique()
        print(f"  {pid}: {count} samples → {list(patient_samples)}")

    # Escape gene profile per patient
    esc = df[df["Hugo_Symbol"].isin(ESCAPE_GENES)].copy()
    print(f"\nEscape gene mutations: {len(esc)}")

    patient_profiles = []
    for pid in df["patient_id"].unique():
        pt_muts = esc[esc["patient_id"] == pid]
        genes_hit = list(pt_muts["Hugo_Symbol"].unique())
        classes = list(set(GENE_TO_CLASS.get(g, "UNKNOWN") for g in genes_hit))

        # Check for co-occurrences
        has_tp53 = "TP53" in genes_hit
        has_rb1 = "RB1" in genes_hit
        has_cdk12 = "CDK12" in genes_hit
        has_brca = any(g in genes_hit for g in ["BRCA1", "BRCA2"])
        has_ccne1 = "CCNE1" in genes_hit

        # Composite flags
        lineage_risk = has_tp53 and has_rb1  # TP53+RB1 co-loss
        cdk12_tdp = has_cdk12

        patient_profiles.append({
            "patient_id":     pid,
            "n_samples":      df[df["patient_id"] == pid]["Tumor_Sample_Barcode"].nunique(),
            "escape_genes":   genes_hit,
            "kill_chain_classes": classes,
            "TP53":           has_tp53,
            "RB1":            has_rb1,
            "CDK12":          has_cdk12,
            "BRCA":           has_brca,
            "CCNE1":          has_ccne1,
            "lineage_risk":   lineage_risk,
            "cdk12_tdp":      cdk12_tdp,
        })

    df_profiles = pd.DataFrame(patient_profiles)

    # Summary
    print(f"\n{'='*40}")
    print("PATIENT RESISTANCE PROFILE SUMMARY")
    print(f"{'='*40}")
    print(f"TP53 mutated:      {df_profiles['TP53'].sum()}/{len(df_profiles)} ({100*df_profiles['TP53'].mean():.1f}%)")
    print(f"CDK12 LOF (TDP):   {df_profiles['cdk12_tdp'].sum()}/{len(df_profiles)} ({100*df_profiles['cdk12_tdp'].mean():.1f}%)")
    print(f"BRCA1/2 LOF:       {df_profiles['BRCA'].sum()}/{len(df_profiles)} ({100*df_profiles['BRCA'].mean():.1f}%)")
    print(f"RB1 LOF:           {df_profiles['RB1'].sum()}/{len(df_profiles)} ({100*df_profiles['RB1'].mean():.1f}%)")
    print(f"TP53+RB1 co-loss:  {df_profiles['lineage_risk'].sum()}/{len(df_profiles)} — LINEAGE PLASTICITY RISK")

    return df_profiles, esc


def analyze_cna(cna_path):
    """Analyze CNA file for escape gene amplifications/deletions."""
    print(f"\n{'='*60}")
    print(f"CNA ANALYSIS: {cna_path.name}")
    print(f"{'='*60}")

    df = pd.read_csv(cna_path, sep="\t", comment="#", low_memory=False)
    print(f"Total CNA rows: {len(df)}")
    print(f"Columns: {list(df.columns[:10])}")

    # Find gene column
    gene_col = None
    for c in df.columns:
        if c.lower() in ["hugo_symbol", "gene", "gene_symbol"]:
            gene_col = c
            break
    if not gene_col:
        print(f"⚠️ No gene column found. Available: {list(df.columns)}")
        # This might be a segments file — check for Sample, Chromosome, etc
        print(f"First row: {df.iloc[0].to_dict()}")
        return None

    # Filter to escape genes
    esc_cna = df[df[gene_col].isin(ESCAPE_GENES)]
    print(f"Escape gene CNA events: {len(esc_cna)}")

    if not esc_cna.empty:
        print("\nEscape gene CNA breakdown:")
        print(esc_cna.groupby(gene_col).size().to_string())

    return esc_cna


def main():
    syn = init_synapse()

    # ── PART 1: Explore MSK-IMPACT folder ──────────────────────
    print(f"\n{'='*60}")
    print(f"EXPLORING MSK-IMPACT FOLDER ({SYN_MSK_IMPACT})")
    print(f"{'='*60}")
    impact_files = explore_folder(syn, SYN_MSK_IMPACT)
    print(f"\nTotal files in MSK-IMPACT: {len(impact_files)}")

    # Download any MAF/clinical files found
    impact_mafs = [f for f in impact_files if any(k in f["name"].lower() for k in [".maf", "mutation", "variant"])]
    impact_clinical = [f for f in impact_files if any(k in f["name"].lower() for k in ["clinical", "sample", "patient", "manifest", ".tsv", ".csv", ".txt"])]

    print(f"\nMAF files found: {[f['name'] for f in impact_mafs]}")
    print(f"Clinical-like files found: {[f['name'] for f in impact_clinical]}")

    # Download and analyze any MAF files from MSK-IMPACT
    for maf_info in impact_mafs:
        try:
            fpath = download(syn, maf_info["id"])
            print(f"\n📄 Downloaded: {fpath}")
            if fpath.stat().st_size > 100:
                profiles, esc = analyze_maf(fpath)
                csv_path = OUTPUT_DIR / f"msk_impact_{maf_info['name'].replace('.', '_')}_profiles.csv"
                profiles.to_csv(csv_path, index=False)
                print(f"✅ Profiles saved → {csv_path}")
        except Exception as e:
            print(f"⚠️ Error with {maf_info['name']}: {e}")

    # Download clinical-like files
    for clin_info in impact_clinical:
        try:
            fpath = download(syn, clin_info["id"])
            print(f"\n📄 Downloaded clinical file: {fpath}")
            df = pd.read_csv(fpath, sep="\t" if fpath.suffix in [".tsv", ".txt", ".maf"] else ",",
                           comment="#", low_memory=False)
            print(f"Rows: {len(df)}, Columns: {list(df.columns[:15])}")
            # Check for Sample/Patient columns
            for col in df.columns:
                if any(k in col.lower() for k in ["sample", "patient", "barcode"]):
                    print(f"  📋 {col}: {df[col].nunique()} unique values")
                    print(f"     Examples: {list(df[col].dropna().unique()[:5])}")
        except Exception as e:
            print(f"⚠️ Error with {clin_info['name']}: {e}")

    # ── PART 2: CNA file ──────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"DOWNLOADING CNA FILE ({SYN_CNA})")
    print(f"{'='*60}")
    try:
        cna_path = download(syn, SYN_CNA)
        esc_cna = analyze_cna(cna_path)
        if esc_cna is not None and not esc_cna.empty:
            csv_path = OUTPUT_DIR / "msk_spectrum_escape_cna.csv"
            esc_cna.to_csv(csv_path, index=False)
            print(f"✅ Escape CNA saved → {csv_path}")
    except Exception as e:
        print(f"⚠️ CNA download/analysis error: {e}")

    # ── PART 3: Re-analyze WGS MAF ────────────────────────────
    wgs_maf = CACHE_DIR / "cohort.maf"
    if wgs_maf.exists():
        profiles, esc = analyze_maf(wgs_maf)
        csv_path = OUTPUT_DIR / "msk_spectrum_wgs_patient_profiles.csv"
        profiles.to_csv(csv_path, index=False)
        print(f"✅ WGS patient profiles → {csv_path}")

        # Detailed escape gene table
        esc_detail = esc[["patient_id", "Tumor_Sample_Barcode", "Hugo_Symbol",
                          "Variant_Classification", "HGVSp_Short", "Chromosome",
                          "Start_Position"]].copy()
        esc_detail["kill_chain_class"] = esc_detail["Hugo_Symbol"].map(GENE_TO_CLASS)
        csv_path2 = OUTPUT_DIR / "msk_spectrum_escape_mutations_detail.csv"
        esc_detail.to_csv(csv_path2, index=False)
        print(f"✅ Escape mutations detail → {csv_path2}")

    # ── FINAL SUMMARY ─────────────────────────────────────────
    print(f"\n{'='*60}")
    print("FINAL SUMMARY")
    print(f"{'='*60}")
    print(f"Files generated:")
    for f in sorted(OUTPUT_DIR.glob("msk_spectrum_*")):
        print(f"  {f.name} ({f.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
