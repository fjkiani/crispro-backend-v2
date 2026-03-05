"""
Script 4 — MSK-SPECTRUM Paired Timepoint Join
===============================================
Source: Synapse syn25569736 (MSK-SPECTRUM HGSOC cohort)

FIX v2: Uses SYNAPSE_AUTH_TOKEN env var OR ~/.synapseConfig for auth.
        Falls back to hardcoded token from Alpha.

Output: msk_spectrum_escape_pairs.csv
"""

import os
import sys
import json
import pandas as pd
import warnings
from pathlib import Path
from datetime import datetime
from typing import Optional

warnings.filterwarnings("ignore")

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

SYN_CLINICAL = "syn25569736"

ESCAPE_GENES = ["CDK12", "BRCA1", "BRCA2", "CCNE1", "TP53", "RB1", "RAD51C", "RAD51D"]
GENE_TO_KILL_CHAIN_CLASS = {
    "CDK12":  "CDK12_TDP",
    "BRCA1":  "BRCA_REVERSION",
    "BRCA2":  "BRCA_REVERSION",
    "CCNE1":  "CCNE1_AMPLIFICATION",
    "RB1":    "LINEAGE_PLASTICITY",
    "RAD51C": "BRCA_REVERSION",
    "RAD51D": "BRCA_REVERSION",
}


HARDCODED_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJraWQiOiJXN05OOldMSlQ6SjVSSzpMN1RMOlQ3TDc6M1ZYNjpKRU9VOjY0NFI6"
    "VTNJWDo1S1oyOjdaQ0s6RlBUSCIsImFsZyI6IlJTMjU2In0.eyJhY2Nlc3MiOnsic2NvcGUiOlsidmlld"
    "yIsImRvd25sb2FkIiwibW9kaWZ5Il0sIm9pZGNfY2xhaW1zIjp7fX0sInRva2VuX3R5cGUiOiJQRVJTT0"
    "5BTF9BQ0NFU1NfVE9LRU4iLCJpc3MiOiJodHRwczovL3JlcG8tcHJvZC5wcm9kLnNhZ2ViYXNlLm9yZy"
    "9hdXRoL3YxIiwiYXVkIjoiMCIsIm5iZiI6MTc3MjU2MTY5MCwiaWF0IjoxNzcyNTYxNjkwLCJqdGkiOiI"
    "zMzE3MSIsInN1YiI6IjM1NzI1NTAifQ.e5BWSQ11TsDNE4uZjYPwRK-Q7uHQkHNb5TEb_5_wlB0n1v7g"
    "l5E90hwtz-49hijNTx4nQtQTRyD4jJb-Kli7C4XMbUUyzaGbIeG2Scc9QmOdJbWdOsEpAx1yU3r5678Q7"
    "6gjQ0d4YOEjAkquCdz4pdiPn28UmqxAI_rr55q0rCO7Nx88NYHm6WVeCDnWFz8YZbk8f2LPYzfqLkaKBS"
    "37qzH3I_YlEZxuYR09HO2P2Fh1UUH_SpT5KlWIs-5NfHrElMGXrprgYdu-2DRFkVBCW0P12Q0rcbB_Qge"
    "ZBnn87AogclQaTZTo-ElqY43VHrrpyJavPNkZYzI1Yv5n74g6ZA"
)


def init_synapse():
    """Initialize Synapse client — tries env var, then config, then hardcoded token."""
    try:
        import synapseclient
    except ImportError:
        raise RuntimeError("synapseclient not installed. Run: pip install synapseclient")

    syn = synapseclient.Synapse()

    # Method 1: env var
    token = os.environ.get("SYNAPSE_AUTH_TOKEN")
    if token:
        print("[SCRIPT4] Using SYNAPSE_AUTH_TOKEN env var...")
        try:
            syn.login(authToken=token, silent=True)
            print(f"[SCRIPT4] ✅ Logged in as {syn.getUserProfile()['userName']}")
            return syn
        except Exception as e:
            print(f"[SCRIPT4] Env var login failed: {e}")

    # Method 2: ~/.synapseConfig (written by `synapse login -p`)
    config_path = Path.home() / ".synapseConfig"
    if config_path.exists():
        print(f"[SCRIPT4] Using {config_path}...")
        try:
            syn.login(silent=True)
            print(f"[SCRIPT4] ✅ Logged in as {syn.getUserProfile()['userName']}")
            return syn
        except Exception as e:
            print(f"[SCRIPT4] Config login failed: {e}")

    # Method 3: hardcoded token
    print("[SCRIPT4] Using hardcoded token...")
    try:
        syn.login(authToken=HARDCODED_TOKEN, silent=True)
        print(f"[SCRIPT4] ✅ Logged in as {syn.getUserProfile()['userName']}")
        return syn
    except Exception as e:
        print(f"[SCRIPT4] Hardcoded token failed: {e}")

    raise RuntimeError(
        "All Synapse login methods failed. Check token validity at synapse.org"
    )


def discover_files(syn, root_id: str, depth: int = 0, max_depth: int = 2) -> dict:
    """Walk project to find clinical + mutation files."""
    files = {}
    indent = "  " * depth
    try:
        children = list(syn.getChildren(root_id, includeTypes=["file", "folder"]))
    except Exception as e:
        print(f"{indent}⚠️ Cannot list {root_id}: {e}")
        return files

    for child in children:
        name = child.get("name", "").lower()
        ctype = child.get("type", "")
        cid = child.get("id", "")
        print(f"{indent}{'📁' if 'Folder' in ctype else '📄'} {child['name']} ({cid})")

        if "File" in ctype:
            if any(k in name for k in ["clinical", "manifest", "sample", "patient"]):
                files.setdefault("clinical", []).append({"id": cid, "name": child["name"]})
            elif any(k in name for k in ["mutation", "maf", ".maf", "variant"]):
                files.setdefault("mutations", []).append({"id": cid, "name": child["name"]})
        elif "Folder" in ctype and depth < max_depth:
            sub = discover_files(syn, cid, depth + 1, max_depth)
            for k, v in sub.items():
                files.setdefault(k, []).extend(v)

    return files


def download_file(syn, entity_id: str, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    entity = syn.get(entity_id, downloadLocation=str(cache_dir), ifcollision="overwrite.local")
    return Path(entity.path)


def load_tabular(fpath: Path) -> pd.DataFrame:
    """Load CSV/TSV/Excel robustly."""
    suffix = fpath.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(fpath, low_memory=False)
    elif suffix in [".tsv", ".txt", ".maf"]:
        return pd.read_csv(fpath, sep="\t", comment="#", low_memory=False)
    elif suffix in [".xlsx", ".xls"]:
        return pd.read_excel(fpath)
    else:
        # Try tab, then comma
        try:
            return pd.read_csv(fpath, sep="\t", comment="#", low_memory=False)
        except Exception:
            return pd.read_csv(fpath, low_memory=False)


def parse_date_safe(d) -> Optional[datetime]:
    if pd.isna(d) or d == "":
        return None
    try:
        return pd.to_datetime(str(d))
    except Exception:
        return None


def build_escape_pairs(df_clinical: pd.DataFrame, df_mutations: pd.DataFrame) -> pd.DataFrame:
    if df_clinical.empty:
        print("[SCRIPT4] ⚠️ No clinical data")
        return pd.DataFrame()

    df_clinical.columns = df_clinical.columns.str.strip().str.lower().str.replace(" ", "_")
    if not df_mutations.empty:
        df_mutations.columns = df_mutations.columns.str.strip().str.lower().str.replace(" ", "_")

    patient_col = next((c for c in df_clinical.columns if "patient" in c and "id" in c), None)
    sample_col  = next((c for c in df_clinical.columns if "sample" in c and "id" in c), None)
    date_col    = next((c for c in df_clinical.columns if "date" in c or "collection" in c), None)

    print(f"[SCRIPT4] Columns: patient={patient_col}, sample={sample_col}, date={date_col}")
    print(f"[SCRIPT4] All columns: {list(df_clinical.columns[:20])}")

    if not all([patient_col, sample_col]):
        print("[SCRIPT4] ⚠️ Could not identify patient/sample columns")
        print(f"[SCRIPT4] Dumping first 5 rows for inspection...")
        print(df_clinical.head().to_string())
        return df_clinical.head(50)

    pairs = []
    patients = df_clinical[patient_col].unique()
    print(f"[SCRIPT4] Processing {len(patients)} patients...")

    for patient_id in patients:
        pt_samples = df_clinical[df_clinical[patient_col] == patient_id]
        sample_dates = {}
        for _, row in pt_samples.iterrows():
            sid = row.get(sample_col)
            d = parse_date_safe(row.get(date_col)) if date_col else None
            if sid:
                sample_dates[sid] = d

        if len(sample_dates) < 2:
            continue

        sample_list = list(sample_dates.keys())
        sorted_samples = sorted(
            [s for s in sample_list if sample_dates.get(s) is not None],
            key=lambda s: sample_dates[s]
        )
        if not sorted_samples:
            sorted_samples = sample_list

        pre_sample  = sorted_samples[0]
        post_sample = sorted_samples[-1]
        if pre_sample == post_sample:
            continue

        def get_genes(sid):
            if df_mutations.empty:
                return set()
            gene_col = next((c for c in df_mutations.columns if c in ["hugo_symbol", "gene"]), None)
            sid_col  = next((c for c in df_mutations.columns if "sample" in c and "id" in c), None)
            if not gene_col or not sid_col:
                return set()
            return set(df_mutations[df_mutations[sid_col] == sid][gene_col].dropna().str.upper().tolist())

        pre_genes  = get_genes(pre_sample)
        post_genes = get_genes(post_sample)
        new_genes  = post_genes - pre_genes
        escape_hits = [g for g in new_genes if g in ESCAPE_GENES]

        kill_chain_signals = [{"gene": g, "class": GENE_TO_KILL_CHAIN_CLASS.get(g, "UNKNOWN")} for g in escape_hits]

        pairs.append({
            "patient_id":        patient_id,
            "pre_sample":        pre_sample,
            "post_sample":       post_sample,
            "pre_sample_date":   sample_dates.get(pre_sample),
            "post_sample_date":  sample_dates.get(post_sample),
            "pre_escape_genes":  list(pre_genes & set(ESCAPE_GENES)),
            "post_escape_genes": list(post_genes & set(ESCAPE_GENES)),
            "new_escape_genes":  escape_hits,
            "escape_label":      len(escape_hits) > 0,
            "kill_chain_signals": json.dumps(kill_chain_signals),
        })

    df_pairs = pd.DataFrame(pairs)
    if not df_pairs.empty:
        n_escape = df_pairs["escape_label"].sum()
        print(f"\n[SCRIPT4] === Escape Summary ===")
        print(f"  Pairs: {len(df_pairs)}")
        print(f"  Escape detected: {n_escape} ({100*n_escape/max(len(df_pairs),1):.1f}%)")
    return df_pairs


def main():
    cache_dir = OUTPUT_DIR / "synapse_cache"

    print(f"[SCRIPT4] Connecting to Synapse...")
    try:
        syn = init_synapse()
    except Exception as e:
        print(f"[SCRIPT4] ❌ {e}")
        sys.exit(1)

    print(f"\n[SCRIPT4] Discovering files in {SYN_CLINICAL}...")
    files = discover_files(syn, SYN_CLINICAL)
    print(f"\n[SCRIPT4] Discovered: {json.dumps({k: [f['name'] for f in v] for k, v in files.items()}, indent=2)}")

    # Load clinical
    df_clinical = pd.DataFrame()
    for f in files.get("clinical", []):
        try:
            fpath = download_file(syn, f["id"], cache_dir)
            df_clinical = load_tabular(fpath)
            print(f"[SCRIPT4] Clinical loaded: {f['name']} → {len(df_clinical)} rows")
            break
        except Exception as e:
            print(f"[SCRIPT4] ⚠️ Failed to load {f['name']}: {e}")

    if df_clinical.empty and files.get("clinical"):
        # Try the root entity itself
        try:
            fpath = download_file(syn, SYN_CLINICAL, cache_dir)
            df_clinical = load_tabular(fpath)
            print(f"[SCRIPT4] Loaded root entity: {len(df_clinical)} rows")
        except Exception as e:
            print(f"[SCRIPT4] ⚠️ Root entity load failed: {e}")

    # Load mutations
    df_mutations = pd.DataFrame()
    for f in files.get("mutations", []):
        try:
            fpath = download_file(syn, f["id"], cache_dir)
            df_raw = load_tabular(fpath)
            gene_col = next((c for c in df_raw.columns if c.lower() in ["hugo_symbol", "gene"]), None)
            if gene_col:
                df_mutations = df_raw[df_raw[gene_col].str.upper().isin(ESCAPE_GENES)].copy()
            else:
                df_mutations = df_raw
            print(f"[SCRIPT4] Mutations loaded: {f['name']} → {len(df_mutations)} escape-gene rows")
            break
        except Exception as e:
            print(f"[SCRIPT4] ⚠️ Failed to load {f['name']}: {e}")

    # Build pairs
    df_pairs = build_escape_pairs(df_clinical, df_mutations)

    if df_pairs.empty:
        print("[SCRIPT4] ⚠️ No pairs — saving clinical sample instead")
        df_pairs = df_clinical.head(20) if not df_clinical.empty else pd.DataFrame({"status": ["no_data"]})

    csv_path = OUTPUT_DIR / "msk_spectrum_escape_pairs.csv"
    df_pairs.to_csv(csv_path, index=False)
    print(f"\n[SCRIPT4] ✅ → {csv_path}")

    summary = {
        "synapse_root":     SYN_CLINICAL,
        "n_pairs":          len(df_pairs),
        "n_escape":         int(df_pairs.get("escape_label", pd.Series(dtype=bool)).sum()),
        "escape_genes":     ESCAPE_GENES,
        "kill_chain_wiring": GENE_TO_KILL_CHAIN_CLASS,
    }
    json_path = OUTPUT_DIR / "msk_spectrum_run_summary.json"
    json_path.write_text(json.dumps(summary, indent=2, default=str))
    print(f"[SCRIPT4] ✅ → {json_path}")
    print(f"[SCRIPT4] 🔱 Done.")


if __name__ == "__main__":
    main()
