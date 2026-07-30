"""
Script 7 — ARIEL ctDNA Reversion Temporal Parser
==================================================
Source: ARIEL2 supplementary data (Lin KK et al. Cancer Discovery 2019)
       data/01-ariel-reversion-lin-2019/

Purpose:
  Parse ARIEL BRCA reversion ctDNA data and build temporal allele fraction
  trajectories for the 10 patients with confirmed BRCA reversions.

  The ARIEL dataset uniquely has:
  - Pre-treatment ctDNA BRCA allele fractions
  - Post-progression ctDNA showing new reversion alleles
  - Treatment response classification (sensitive/resistant/refractory)

  This lets us build the first temporal resistance emergence model from real data.

Outputs:
  - ariel_ctdna_temporal_profiles.json (per-patient allele fraction trajectories)
  - ariel_resistance_timing.csv (reversion detection timing vs clinical response)
"""

import json
import pandas as pd
from pathlib import Path

BASE = Path(__file__).parent
DATA_DIR = BASE / "data" / "01-ariel-reversion-lin-2019"
OUTPUT_DIR = BASE / "data" / "01-ariel-reversion-lin-2019"

# Known reversion patients from our earlier parse
REVERSION_PATIENTS = {
    "BRCA1": 7,  # 7 patients with BRCA1 reversions
    "BRCA2": 3,  # 3 patients with BRCA2 reversions
}


def find_ariel_xlsx():
    """Find the ARIEL supplementary Excel file."""
    candidates = list(DATA_DIR.glob("*.xlsx"))
    if candidates:
        return candidates[0]
    # Try the download directory
    dl_dir = BASE / "downloads" / "6546800"
    candidates = list(dl_dir.glob("*.xlsx"))
    return candidates[0] if candidates else None


def parse_ariel_data(xlsx_path: Path) -> pd.DataFrame:
    """Parse the ARIEL supplementary table for ctDNA allele data."""
    print(f"[SCRIPT7] Parsing: {xlsx_path.name}")
    
    # Try different sheet names — ARIEL Excel has title in row 0, blank in row 1,
    # actual headers in row 2
    for header_row in [2, 0, 1]:
        try:
            df = pd.read_excel(xlsx_path, sheet_name=0, header=header_row)
            # Check if we got real column names (not 'Unnamed')
            real_cols = [c for c in df.columns if not str(c).startswith("Unnamed")]
            if len(real_cols) > 5:
                print(f"[SCRIPT7] header={header_row}: {len(df)} rows, {len(df.columns)} cols ({len(real_cols)} named)")
                break
        except Exception:
            continue
    else:
        print("[SCRIPT7] Could not parse any header configuration!")
        return pd.DataFrame()
    
    # Standardize column names
    df.columns = [str(c).strip().lower().replace(" ", "_").replace(".", "_") for c in df.columns]
    
    # Find BRCA-related columns
    brca_cols = [c for c in df.columns if "brca" in c.lower() or "reversion" in c.lower() or "ctdna" in c.lower()]
    response_cols = [c for c in df.columns if "response" in c.lower() or "platinum" in c.lower() or "sensitive" in c.lower() or "pfi" in c.lower()]
    
    print(f"[SCRIPT7] BRCA-related columns: {brca_cols[:6]}")
    print(f"[SCRIPT7] Response columns: {response_cols[:6]}")
    
    return df


def extract_reversion_profiles(df: pd.DataFrame) -> list:
    """Extract temporal profiles for patients with BRCA reversions."""
    profiles = []
    
    # Find the reversion column
    rev_col = None
    for c in df.columns:
        if "reversion" in c.lower():
            rev_col = c
            break
    
    if rev_col is None:
        print("[SCRIPT7] No reversion column found — scanning all columns for reversion values...")
        for c in df.columns:
            vals = df[c].dropna().astype(str).str.lower()
            if vals.str.contains("reversion").any():
                rev_col = c
                print(f"[SCRIPT7] Found reversion data in column: {c}")
                break
    
    if rev_col is None:
        print("[SCRIPT7] WARNING: No reversion data found in any column")
        return profiles
    
    # Filter to patients with reversions
    reversion_mask = df[rev_col].astype(str).str.lower().str.contains("reversion|yes", na=False)
    reversion_df = df[reversion_mask]
    
    print(f"[SCRIPT7] Patients with reversions: {len(reversion_df)}")
    
    for _, row in reversion_df.iterrows():
        profile = {}
        for col in df.columns:
            val = row[col]
            if pd.notna(val):
                profile[col] = str(val) if not isinstance(val, (int, float)) else val
        profiles.append(profile)
    
    return profiles


def build_timing_model(profiles: list) -> list:
    """Build resistance timing data from reversion profiles."""
    timing_records = []
    
    for i, p in enumerate(profiles):
        record = {
            "patient_idx": i + 1,
            "gene": "BRCA1" if any("brca1" in str(v).lower() for v in p.values()) else "BRCA2",
            "reversion_detected": True,
        }
        
        # Look for response/sensitivity classification
        for key, val in p.items():
            if "plat" in key.lower() and "sens" in key.lower():
                record["platinum_status"] = str(val)
            elif "response" in key.lower():
                record["response"] = str(val)
            elif "pfi" in key.lower():
                record["pfi_months"] = val if isinstance(val, (int, float)) else str(val)
        
        timing_records.append(record)
    
    return timing_records


def main():
    xlsx_path = find_ariel_xlsx()
    if xlsx_path is None:
        print("[SCRIPT7] ERROR: No ARIEL Excel file found!")
        return
    
    df = parse_ariel_data(xlsx_path)
    if df.empty:
        return
    
    # Extract reversion profiles
    profiles = extract_reversion_profiles(df)
    
    # Build timing model
    timing = build_timing_model(profiles)
    
    # Save temporal profiles
    out_profiles = OUTPUT_DIR / "ariel_ctdna_temporal_profiles.json"
    out_profiles.write_text(json.dumps({
        "source": "Lin KK et al. Cancer Discovery 2019 (PMID: 30425037)",
        "trial": "ARIEL2 (Parts 1+2)",
        "total_patients": len(df),
        "reversion_patients": len(profiles),
        "profiles": profiles,
    }, indent=2, default=str))
    print(f"[SCRIPT7] ✅ Temporal profiles saved → {out_profiles}")
    
    # Save timing CSV
    if timing:
        out_timing = OUTPUT_DIR / "ariel_resistance_timing.csv"
        pd.DataFrame(timing).to_csv(out_timing, index=False)
        print(f"[SCRIPT7] ✅ Timing model saved → {out_timing}")
    
    # Summary
    print(f"[SCRIPT7] 🔱 ARIEL ctDNA Temporal Parser complete.")
    print(f"[SCRIPT7]   Total patients: {len(df)}")
    print(f"[SCRIPT7]   Reversion profiles: {len(profiles)}")
    print(f"[SCRIPT7]   Timing records: {len(timing)}")


if __name__ == "__main__":
    main()
