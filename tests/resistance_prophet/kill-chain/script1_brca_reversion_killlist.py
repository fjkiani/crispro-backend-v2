"""
Script 1 — BRCA Reversion Kill-List
=====================================
Source: Pettitt et al. 2020 (PMC7611203)
Supplementary Table: 300+ clinical BRCA1/2 reversion mutations
Outputs:
  - brca_reversion_killlist.csv
  - brca_reversion_hashmap.json  (O(1) NGS lookup key: gene:cds_change)

Hardcoded hotspots confirmed in multiple patients (wild-type reversions):
  BRCA1:c.68_69delAG
  BRCA2:c.5946delT

Source URL (no auth required):
  https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7611203/bin/NIHMS1636516-supplement-Supplementary_Table_S1.xlsx
"""

import json
import hashlib
import os
import requests
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

SUPPLEMENTARY_URL = (
    "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7611203/"
    "bin/NIHMS1636516-supplement-Supplementary_Table_S1.xlsx"
)

KNOWN_HOTSPOTS = [
    {"gene": "BRCA1", "cds_change": "c.68_69delAG", "type": "wild_type_reversion", "confidence": "HIGH"},
    {"gene": "BRCA2", "cds_change": "c.5946delT",   "type": "wild_type_reversion", "confidence": "HIGH"},
]


def download_supplementary(url: str, out_path: Path) -> Path:
    print(f"[SCRIPT1] Downloading supplementary from PMC7611203...")
    headers = {"User-Agent": "Mozilla/5.0 (CrisPRO-KillChain-Research/1.0)"}
    r = requests.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    out_path.write_bytes(r.content)
    print(f"[SCRIPT1] Downloaded {len(r.content)} bytes → {out_path}")
    return out_path


def parse_reversion_table(xlsx_path: Path) -> pd.DataFrame:
    """
    Parse the Pettitt 2020 supplementary xlsx.
    Tries all sheets, picks the one with BRCA mutation data.
    """
    print(f"[SCRIPT1] Parsing {xlsx_path}...")
    xls = pd.ExcelFile(str(xlsx_path))
    print(f"[SCRIPT1] Sheets found: {xls.sheet_names}")

    best_df = None
    for sheet in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet, header=None)
        # Find the header row (look for 'gene' or 'BRCA' keyword)
        for i, row in df.iterrows():
            row_str = " ".join(str(v) for v in row.values).upper()
            if "BRCA" in row_str and ("CDS" in row_str or "MUTATION" in row_str or "CHANGE" in row_str):
                df.columns = df.iloc[i].str.strip()
                df = df.iloc[i + 1:].reset_index(drop=True)
                best_df = df
                print(f"[SCRIPT1] Using sheet '{sheet}', header at row {i}")
                break
        if best_df is not None:
            break

    if best_df is None:
        # Fallback: just parse first sheet with raw column names
        best_df = pd.read_excel(xlsx_path, sheet_name=0)
        print(f"[SCRIPT1] Fallback: using first sheet raw. Columns: {list(best_df.columns)}")

    return best_df


def build_killlist(df: pd.DataFrame) -> pd.DataFrame:
    """
    Standardize the reversion table into a canonical Kill Chain format.
    Handles column name ambiguity across Pettitt supplementary formats.
    """
    # Try to find gene and CDS columns
    col_map = {}
    for col in df.columns:
        col_lower = str(col).lower()
        if "gene" in col_lower:
            col_map["gene"] = col
        elif "cds" in col_lower or "c." in col_lower or "mutation" in col_lower or "change" in col_lower:
            col_map["cds_change"] = col
        elif "type" in col_lower or "class" in col_lower or "reversion" in col_lower:
            col_map["reversion_type"] = col
        elif "drug" in col_lower or "parp" in col_lower or "treat" in col_lower:
            col_map["parp_context"] = col
        elif "patient" in col_lower or "sample" in col_lower:
            col_map["sample_id"] = col

    print(f"[SCRIPT1] Column mapping: {col_map}")

    rows = []
    for _, row in df.iterrows():
        gene = str(row.get(col_map.get("gene", ""), "")).strip().upper()
        cds  = str(row.get(col_map.get("cds_change", ""), "")).strip()
        rtype = str(row.get(col_map.get("reversion_type", ""), "")).strip()
        parp  = str(row.get(col_map.get("parp_context", ""), "")).strip()
        sid   = str(row.get(col_map.get("sample_id", ""), "")).strip()

        if not gene or gene in ("NAN", "NONE", ""):
            continue
        if not any(gene.startswith(g) for g in ["BRCA"]):
            continue

        lookup_key = f"{gene}:{cds}"
        rows.append({
            "gene":           gene,
            "cds_change":     cds,
            "reversion_type": rtype or "secondary_reversion",
            "parp_context":   parp,
            "sample_id":      sid,
            "lookup_key":     lookup_key,
            "kill_chain_flag": "BRCA_REVERSION",
            "source":         "Pettitt2020_PMC7611203",
            "evidence_tier":  "TIER_2",
        })

    # Inject our hardcoded hotspots if not already in the list
    existing_keys = {r["lookup_key"] for r in rows}
    for hs in KNOWN_HOTSPOTS:
        key = f"{hs['gene']}:{hs['cds_change']}"
        if key not in existing_keys:
            rows.append({
                "gene":           hs["gene"],
                "cds_change":     hs["cds_change"],
                "reversion_type": hs["type"],
                "parp_context":   "PARPi",
                "sample_id":      "HOTSPOT_INJECTED",
                "lookup_key":     key,
                "kill_chain_flag": "BRCA_REVERSION",
                "source":         "Pettitt2020_hotspot",
                "evidence_tier":  "TIER_2",
            })

    return pd.DataFrame(rows)


def build_hashmap(killlist_df: pd.DataFrame) -> dict:
    """Build O(1) lookup map: lookup_key → kill_chain metadata."""
    hashmap = {}
    for _, row in killlist_df.iterrows():
        hashmap[row["lookup_key"]] = {
            "gene":           row["gene"],
            "cds_change":     row["cds_change"],
            "reversion_type": row["reversion_type"],
            "kill_chain_flag": row["kill_chain_flag"],
            "evidence_tier":  row["evidence_tier"],
            "source":         row["source"],
        }
    return hashmap


def main():
    xlsx_path = OUTPUT_DIR / "pettitt2020_supplementary_s1.xlsx"

    # Step 1: Download
    if not xlsx_path.exists():
        try:
            download_supplementary(SUPPLEMENTARY_URL, xlsx_path)
        except Exception as e:
            print(f"[SCRIPT1] ⚠️ Download failed: {e}")
            print("[SCRIPT1] Generating fallback with known hotspots only...")
            df_raw = pd.DataFrame(KNOWN_HOTSPOTS)
    else:
        print(f"[SCRIPT1] Using cached file: {xlsx_path}")

    # Step 2: Parse
    try:
        df_raw = parse_reversion_table(xlsx_path)
    except Exception as e:
        print(f"[SCRIPT1] ⚠️ Parse error: {e}. Falling back to hotspots only.")
        df_raw = pd.DataFrame(KNOWN_HOTSPOTS)

    # Step 3: Build kill list
    killlist_df = build_killlist(df_raw)
    print(f"[SCRIPT1] Kill list built: {len(killlist_df)} entries")

    # Step 4: Save CSV
    csv_path = OUTPUT_DIR / "brca_reversion_killlist.csv"
    killlist_df.to_csv(csv_path, index=False)
    print(f"[SCRIPT1] ✅ CSV saved → {csv_path}")

    # Step 5: Save hashmap
    hashmap = build_hashmap(killlist_df)
    # Add metadata
    hashmap["__meta__"] = {
        "source":        "Pettitt2020_PMC7611203",
        "kill_chain":    "BRCA_REVERSION",
        "total_entries": len(killlist_df),
        "lookup_format": "GENE:CDS_CHANGE  (e.g. BRCA1:c.68_69delAG)",
        "usage":         "hashmap[f'{gene}:{cds_change}'] → kill_chain_metadata",
    }
    json_path = OUTPUT_DIR / "brca_reversion_hashmap.json"
    json_path.write_text(json.dumps(hashmap, indent=2))
    print(f"[SCRIPT1] ✅ Hashmap saved → {json_path}")
    print(f"[SCRIPT1] 🔱 BRCA Reversion Kill-List complete. {len(killlist_df)} mutations indexed.")


if __name__ == "__main__":
    main()
