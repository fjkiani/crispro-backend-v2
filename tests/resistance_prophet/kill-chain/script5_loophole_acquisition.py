#!/usr/bin/env python3
"""
Script 5: Loophole Data Acquisition — Bypass DAC-Gated Datasets
================================================================
Downloads processed resistance data from paper supplementary tables
instead of waiting for controlled-access raw data.

Sources:
  A) Patch et al. Nature 2015 — Supplementary Tables ZIP
     - ABCB1/MDR1 fusions, BRCA1/2 reversions, RAD51C methylation
     - URL: static-content.springer.com (open access)
  B) Christie et al. Nat Comm 2019 — ABCB1 transcriptional fusions
     - Expanded ABCB1 fusion catalog across OV + breast
     - DOI: 10.1038/s41467-019-09312-9 (open access)
  C) Lin et al. Clin Cancer Res 2021 — ARIEL reversion catalog
     - ~300 BRCA reversion events from rucaparib trials
     - Must be manually downloaded (journal paywall blocks bots)

Run: python3 script5_loophole_acquisition.py
"""

import os
import sys
import json
import zipfile
import requests
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

DOWNLOAD_DIR = Path(__file__).parent / "downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)


def download_file(url, dest_path, label=""):
    """Download a file with progress."""
    print(f"  ⬇ Downloading {label or url}...")
    try:
        resp = requests.get(url, stream=True, timeout=60,
                           headers={"User-Agent": "Mozilla/5.0 (research-bot)"})
        resp.raise_for_status()
        with open(dest_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        size_kb = os.path.getsize(dest_path) / 1024
        print(f"  ✅ Saved → {dest_path} ({size_kb:.0f} KB)")
        return True
    except Exception as e:
        print(f"  ❌ Failed: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════
# SOURCE A: Patch et al. Nature 2015 — Supplementary Tables
# ═══════════════════════════════════════════════════════════════════════
def acquire_patch_2015():
    """
    Patch et al. Nature 2015 (PMID: 26017449)
    "Whole-genome characterization of chemoresistant ovarian cancer"

    Supplementary tables contain:
    - Patient cohort with treatment history
    - Somatic mutations (all WGS calls)
    - Structural variants (including ABCB1/SLC25A40 fusions)
    - BRCA1/2 reversion mutations
    - Methylation changes (BRCA1, RAD51C)
    - Resistance mechanism classifications per patient
    """
    print("\n" + "=" * 64)
    print("SOURCE A: Patch et al. Nature 2015 — Supplementary Tables")
    print("=" * 64)

    # Direct link from nature.com supplementary section
    supp_zip_url = (
        "https://static-content.springer.com/esm/"
        "art%3A10.1038%2Fnature14410/MediaObjects/"
        "41586_2015_BFnature14410_MOESM51_ESM.zip"
    )
    supp_pdf_url = (
        "https://static-content.springer.com/esm/"
        "art%3A10.1038%2Fnature14410/MediaObjects/"
        "41586_2015_BFnature14410_MOESM50_ESM.pdf"
    )

    zip_path = DOWNLOAD_DIR / "patch_2015_supp_tables.zip"
    pdf_path = DOWNLOAD_DIR / "patch_2015_supp_info.pdf"

    # Download supplementary tables ZIP
    if download_file(supp_zip_url, zip_path, "Patch 2015 Supp Tables ZIP"):
        # Extract
        try:
            with zipfile.ZipFile(zip_path, "r") as z:
                z.extractall(DOWNLOAD_DIR / "patch_2015_tables")
                files = z.namelist()
                print(f"  📦 Extracted {len(files)} files:")
                for f in files:
                    print(f"     {f}")
        except Exception as e:
            print(f"  ⚠ ZIP extraction failed: {e}")
            print("  → ZIP may be a single Excel file, trying to read directly...")

    # Download supplementary PDF (methods, extended figures)
    download_file(supp_pdf_url, pdf_path, "Patch 2015 Supp Info PDF")

    # Try to parse if pandas available
    try:
        import pandas as pd
        extract_dir = DOWNLOAD_DIR / "patch_2015_tables"
        if extract_dir.exists():
            for f in extract_dir.iterdir():
                if f.suffix in ('.xlsx', '.xls', '.csv', '.tsv'):
                    print(f"\n  📊 Parsing {f.name}...")
                    try:
                        if f.suffix in ('.xlsx', '.xls'):
                            xl = pd.ExcelFile(f)
                            print(f"     Sheets: {xl.sheet_names}")
                            for sheet in xl.sheet_names:
                                df = pd.read_excel(f, sheet_name=sheet)
                                print(f"     {sheet}: {len(df)} rows × {len(df.columns)} cols")
                                # Look for resistance-relevant columns
                                cols_lower = [c.lower() for c in df.columns]
                                for keyword in ['abcb1', 'brca', 'reversion', 'fusion',
                                               'methylation', 'resistance', 'rad51']:
                                    hits = [c for c in df.columns
                                           if keyword in c.lower()]
                                    if hits:
                                        print(f"     🎯 '{keyword}' columns: {hits}")
                        elif f.suffix in ('.csv', '.tsv'):
                            sep = '\t' if f.suffix == '.tsv' else ','
                            df = pd.read_csv(f, sep=sep)
                            print(f"     {len(df)} rows × {len(df.columns)} cols")
                    except Exception as e:
                        print(f"     ⚠ Parse error: {e}")
    except ImportError:
        print("  ℹ pandas not available — files downloaded, parse manually")


# ═══════════════════════════════════════════════════════════════════════
# SOURCE B: Christie et al. Nat Comm 2019 — ABCB1 Fusions
# ═══════════════════════════════════════════════════════════════════════
def acquire_christie_2019():
    """
    Christie et al. Nature Communications 2019
    "Multiple ABCB1 transcriptional fusions in drug resistant HGSOC and breast"
    DOI: 10.1038/s41467-019-09312-9

    Open access — supplementary data has:
    - Supplementary Data 1: All ABCB1 fusion breakpoints
    - Supplementary Data 2: Expression changes at relapse
    - Supplementary Data 3: Patient timeline with treatment
    """
    print("\n" + "=" * 64)
    print("SOURCE B: Christie et al. Nat Comm 2019 — ABCB1 Fusions")
    print("=" * 64)

    # Nature Communications provides supplementary data files directly
    # The article page is at: https://www.nature.com/articles/s41467-019-09312-9
    base_url = "https://static-content.springer.com/esm/art%3A10.1038%2Fs41467-019-09312-9/MediaObjects/"

    # Supplementary data files (typical naming pattern for Nat Comm)
    supp_files = {
        "41467_2019_9312_MOESM2_ESM.xlsx": "Supplementary Data 1 (ABCB1 fusions)",
        "41467_2019_9312_MOESM3_ESM.xlsx": "Supplementary Data 2",
        "41467_2019_9312_MOESM4_ESM.xlsx": "Supplementary Data 3",
        "41467_2019_9312_MOESM1_ESM.pdf": "Supplementary Information PDF",
    }

    for filename, label in supp_files.items():
        url = base_url + filename
        dest = DOWNLOAD_DIR / f"christie_2019_{filename.split('_')[-1]}"
        download_file(url, dest, label)

    # Also try the main supplementary info link
    alt_url = "https://www.nature.com/articles/s41467-019-09312-9#Sec17"
    print(f"\n  ℹ Full article (open access): https://www.nature.com/articles/s41467-019-09312-9")

    # Parse what we got
    try:
        import pandas as pd
        for f in DOWNLOAD_DIR.glob("christie_2019_*.xlsx"):
            print(f"\n  📊 Parsing {f.name}...")
            try:
                xl = pd.ExcelFile(f)
                print(f"     Sheets: {xl.sheet_names}")
                for sheet in xl.sheet_names[:3]:
                    df = pd.read_excel(f, sheet_name=sheet)
                    print(f"     {sheet}: {len(df)} rows × {len(df.columns)} cols")
                    print(f"     Columns: {list(df.columns[:10])}")
                    # Look for ABCB1 data
                    for col in df.columns:
                        if 'abcb1' in str(col).lower() or 'fusion' in str(col).lower():
                            print(f"     🎯 Found: {col}")
            except Exception as e:
                print(f"     ⚠ Parse error: {e}")
    except ImportError:
        pass


# ═══════════════════════════════════════════════════════════════════════
# SOURCE C: ARIEL Reversion Catalog Check
# ═══════════════════════════════════════════════════════════════════════
def check_ariel_reversion():
    """
    Lin et al. Clin Cancer Res 2021 (PMID: 34045209)
    "BRCA Reversion Mutations in Circulating Tumor DNA Predict
     Primary and Acquired Resistance to the PARP Inhibitor Rucaparib"

    The journal blocks programmatic access (403). Must download manually.
    But we can check PubMed Central for a free full text version.
    """
    print("\n" + "=" * 64)
    print("SOURCE C: ARIEL Reversion Catalog (Lin et al. 2021)")
    print("=" * 64)

    # Try PubMed Central (free full text if NIH-funded)
    pmc_url = "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8338776/"
    print(f"  🔍 Checking PMC for free full text...")

    try:
        resp = requests.get(pmc_url, timeout=30,
                           headers={"User-Agent": "Mozilla/5.0 (research-bot)"})
        if resp.status_code == 200 and "BRCA" in resp.text:
            print(f"  ✅ PMC article accessible at: {pmc_url}")
            print(f"  → Check for supplementary data links in PMC version")

            # Look for supplementary file links in the page
            import re
            supp_links = re.findall(
                r'href="([^"]*(?:supplement|supp|table|data)[^"]*\.(?:xlsx|xls|csv|zip))"',
                resp.text, re.IGNORECASE
            )
            if supp_links:
                print(f"  🎯 Found {len(supp_links)} supplementary file links:")
                for link in supp_links[:5]:
                    if not link.startswith("http"):
                        link = "https://www.ncbi.nlm.nih.gov" + link
                    print(f"     {link}")
                    dest = DOWNLOAD_DIR / f"ariel_reversion_{Path(link).name}"
                    download_file(link, dest, "ARIEL supp")
            else:
                print("  ⚠ No direct supplementary file links found in PMC HTML")
                print("  → Try the journal page manually:")
                print("    https://aacrjournals.org/clincancerres/article/27/15/4265/670481/")
                print("    → Scroll to 'Supplementary Materials' → Download Excel")
        else:
            print(f"  ⚠ PMC page returned status {resp.status_code}")
    except Exception as e:
        print(f"  ❌ PMC check failed: {e}")

    # Alternative: Try the clinical data supplement via AACR
    # AACR often puts supplementary at predictable paths
    aacr_supp_attempts = [
        "https://aacrjournals.org/clincancerres/article-supplement/670481/pdf/cd-20-0193_supplementary_tables.xlsx",
        "https://aacrjournals.org/clincancerres/article-supplement/670481/xls/",
    ]
    for url in aacr_supp_attempts:
        print(f"\n  🔍 Trying AACR supplement path: {url[:80]}...")
        try:
            resp = requests.head(url, timeout=10, allow_redirects=True,
                                headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                print(f"  ✅ Found! Downloading...")
                dest = DOWNLOAD_DIR / "ariel_reversion_supplement.xlsx"
                download_file(url, dest, "ARIEL reversion Excel")
                break
            else:
                print(f"  ❌ Status {resp.status_code}")
        except:
            print(f"  ❌ Connection failed")

    print("\n  📋 MANUAL FALLBACK:")
    print("  1. Open: https://aacrjournals.org/clincancerres/article/27/15/4265/670481/")
    print("  2. Scroll to 'Supplementary Materials'")
    print("  3. Download: CD-20-0193_Supplementary_Tables.xlsx")
    print(f"  4. Save to: {DOWNLOAD_DIR}/ariel_reversion_supplement.xlsx")
    print("  5. Re-run this script to auto-parse")

    # Check if user already downloaded it
    manual_path = DOWNLOAD_DIR / "ariel_reversion_supplement.xlsx"
    if manual_path.exists():
        print(f"\n  ✅ Found manually downloaded file! Parsing...")
        parse_ariel_supplement(manual_path)


def parse_ariel_supplement(xlsx_path):
    """Parse the ARIEL reversion supplement once downloaded."""
    try:
        import pandas as pd
        xl = pd.ExcelFile(xlsx_path)
        print(f"  Sheets: {xl.sheet_names}")

        for sheet in xl.sheet_names:
            df = pd.read_excel(xlsx_path, sheet_name=sheet)
            print(f"\n  📊 {sheet}: {len(df)} rows × {len(df.columns)} cols")
            print(f"  Columns: {list(df.columns[:15])}")

            # Extract reversion events
            rev_cols = [c for c in df.columns
                       if any(k in c.lower() for k in ['reversion', 'brca', 'mutation'])]
            if rev_cols:
                print(f"  🎯 Reversion columns: {rev_cols}")

        # Save summary
        summary = {
            "source": "Lin et al. Clin Cancer Res 2021 (PMID:34045209)",
            "sheets": xl.sheet_names,
            "file": str(xlsx_path),
        }
        summary_path = OUTPUT_DIR / "ariel_reversion_summary.json"
        with open(summary_path, "w") as f:
            json.dump(summary, f, indent=2)
        print(f"\n  ✅ Summary → {summary_path}")
    except Exception as e:
        print(f"  ❌ Parse error: {e}")


# ═══════════════════════════════════════════════════════════════════════
# SOURCE D: TCGA-OV Extended Panel — cBioPortal (our 6 new genes)
# ═══════════════════════════════════════════════════════════════════════
def acquire_tcga_ov_new_genes():
    """
    Query TCGA-OV (already proven to work in Script 3) for our
    6 newly wired genes: CDK12, TP53BP1, SHLD1, SHLD2, MAD2L2, RB1.

    This extends the existing resistance matrix with the new classes.
    """
    print("\n" + "=" * 64)
    print("SOURCE D: TCGA-OV — Extended Gene Panel (6 new genes)")
    print("=" * 64)

    import pandas as pd

    api_base = "https://www.cbioportal.org/api"
    study_id = "ov_tcga_pub"
    profile_id = f"{study_id}_mutations"

    # Our 6 new genes + entrez IDs
    new_genes = {
        "CDK12": 51755,
        "TP53BP1": 7158,
        "SHLD1": 149840,  # C20orf196
        "SHLD2": 284370,  # FAM35A
        "MAD2L2": 10459,  # REV7
        "RB1": 5925,
    }

    results = {}
    for gene_name, entrez_id in new_genes.items():
        print(f"\n  🔍 Querying {gene_name} (Entrez: {entrez_id})...")

        url = f"{api_base}/molecular-profiles/{profile_id}/mutations/fetch"
        payload = {
            "sampleListId": f"{study_id}_all",
            "entrezGeneIds": [entrez_id],
        }
        try:
            resp = requests.post(url, json=payload, timeout=30,
                                headers={"Content-Type": "application/json"})
            if resp.status_code == 200:
                mutations = resp.json()
                print(f"     Found {len(mutations)} mutations")
                if mutations:
                    # Extract mutation types
                    types = {}
                    for m in mutations:
                        mt = m.get("mutationType", "UNKNOWN")
                        types[mt] = types.get(mt, 0) + 1
                    print(f"     Types: {types}")
                    # Count unique patients
                    patients = set()
                    for m in mutations:
                        pid = m.get("patientId", m.get("sampleId", ""))
                        patients.add(pid)
                    print(f"     Unique patients: {len(patients)}")

                results[gene_name] = {
                    "n_mutations": len(mutations),
                    "n_patients": len(patients) if mutations else 0,
                    "mutation_types": types if mutations else {},
                }
            else:
                print(f"     ❌ API error: {resp.status_code}")
                results[gene_name] = {"error": resp.status_code}
        except Exception as e:
            print(f"     ❌ Failed: {e}")
            results[gene_name] = {"error": str(e)}

    # Save results
    out_path = OUTPUT_DIR / "tcga_ov_new_genes_panel.json"
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n  ✅ Extended panel results → {out_path}")

    # Summary
    print("\n  📊 TCGA-OV Extended Gene Panel Summary:")
    print(f"  {'Gene':<10} {'Mutations':>10} {'Patients':>10}")
    print(f"  {'-'*30}")
    for gene, data in results.items():
        if "error" not in data:
            print(f"  {gene:<10} {data['n_mutations']:>10} {data['n_patients']:>10}")
        else:
            print(f"  {gene:<10} {'ERROR':>10}")


# ═══════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("🔱 LOOPHOLE DATA ACQUISITION — Bypassing DAC Gates")
    print("=" * 64)
    print(f"Output: {OUTPUT_DIR}")
    print(f"Downloads: {DOWNLOAD_DIR}")

    acquire_patch_2015()
    acquire_christie_2019()
    check_ariel_reversion()
    acquire_tcga_ov_new_genes()

    print("\n\n" + "=" * 64)
    print("🔱 ACQUISITION COMPLETE")
    print("=" * 64)
    print(f"\n📁 Check {DOWNLOAD_DIR} for raw files")
    print(f"📁 Check {OUTPUT_DIR} for parsed results")
    print("\nNext steps:")
    print("1. Parse Patch 2015 tables → extract ABCB1 fusion catalog")
    print("2. Parse Christie 2019 supp → expanded ABCB1 fusions")
    print("3. Manually download ARIEL Excel → re-run to parse")
    print("4. Wire ABCB1 fusion data into Kill Chain")
