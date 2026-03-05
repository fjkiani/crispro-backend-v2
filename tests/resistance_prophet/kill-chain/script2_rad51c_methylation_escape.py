"""
Script 2 — RAD51C Methylation Escape Detector
================================================
Source: GEO GSE65820 (EPIC/450K methylation array, HGSOC samples)
Target probes: cg05214530 and cg27221688 (RAD51C promoter region)
Detection rule:
  IF beta < 0.2 on EITHER probe at progression:
    RAD51C_METHYLATION_LOSS = True
    PARP_RESISTANCE_FLAG = True

This implements the Kill Chain signal for secondary HR restoration
(NOT a BRCA reversion — a separate escape mechanism via epigenetic silencing loss).

Outputs:
  - rad51c_methylation_escape.csv
  - rad51c_detection_rule.json  (the wired rule for Kill Chain ingestion)
"""

import json
import requests
import io
import gzip
import os
import pandas as pd
from pathlib import Path

try:
    import GEOparse
    GEOPARSE_AVAILABLE = True
except ImportError:
    GEOPARSE_AVAILABLE = False
    print("[SCRIPT2] GEOparse not available — will use direct URL parsing")

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

GEO_ACCESSION = "GSE65820"
# The two RAD51C promoter probes that matter
RAD51C_PROBES = {
    "cg05214530": {"region": "RAD51C_promoter_CpG1", "strand": "fwd"},
    "cg27221688": {"region": "RAD51C_promoter_CpG2", "strand": "rev"},
}
METHYLATION_LOSS_THRESHOLD = 0.2  # beta < 0.2 → methylation loss → gene re-expressed → HR active again
METHYLATION_HIGH_THRESHOLD = 0.7  # beta > 0.7 → gene fully silenced (HRD maintained = good for PARPi)

# Direct GEO soft file URL
GEO_SOFT_URL = f"https://ftp.ncbi.nlm.nih.gov/geo/series/{GEO_ACCESSION[:5]}nnn/{GEO_ACCESSION}/soft/{GEO_ACCESSION}_family.soft.gz"
GEO_MATRIX_URL = f"https://ftp.ncbi.nlm.nih.gov/geo/series/{GEO_ACCESSION[:5]}nnn/{GEO_ACCESSION}/matrix/{GEO_ACCESSION}_series_matrix.txt.gz"

def try_geoparse_approach(accession: str, cache_dir: Path) -> pd.DataFrame:
    """Use GEOparse library to fetch the dataset."""
    print(f"[SCRIPT2] Fetching {accession} via GEOparse...")
    gse = GEOparse.get_GEO(geo=accession, destdir=str(cache_dir), silent=True)

    probe_data_rows = []
    for gsm_name, gsm in gse.gsms.items():
        sample_title = gsm.metadata.get("title", [""])[0]
        sample_chars = str(gsm.metadata.get("characteristics_ch1", ""))
        is_progression = "progress" in sample_chars.lower() or "resist" in sample_chars.lower()

        if gsm.table is not None and not gsm.table.empty:
            df_probe = gsm.table
            for probe_id in RAD51C_PROBES.keys():
                probe_row = df_probe[df_probe["ID_REF"] == probe_id] if "ID_REF" in df_probe.columns else pd.DataFrame()
                if probe_row.empty:
                    probe_row = df_probe[df_probe.index == probe_id]
                if not probe_row.empty:
                    beta_val = float(probe_row.iloc[0]["VALUE"])
                    probe_data_rows.append({
                        "sample_id":             gsm_name,
                        "sample_title":          sample_title,
                        "probe_id":              probe_id,
                        "beta_value":            beta_val,
                        "is_progression_sample": is_progression,
                        "rad51c_region":         RAD51C_PROBES[probe_id]["region"],
                    })
    return pd.DataFrame(probe_data_rows)


def try_matrix_approach(accession: str, cache_dir: Path) -> pd.DataFrame:
    """Fallback: parse series matrix file directly."""
    local_matrix = cache_dir / f"{accession}_series_matrix.txt.gz"
    if not local_matrix.exists():
        print(f"[SCRIPT2] Downloading matrix from GEO FTP...")
        headers = {"User-Agent": "Mozilla/5.0 (CrisPRO-KillChain/1.0)"}
        r = requests.get(GEO_MATRIX_URL, headers=headers, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"Matrix download failed: HTTP {r.status_code}")
        local_matrix.write_bytes(r.content)
        print(f"[SCRIPT2] Matrix downloaded ({len(r.content)} bytes)")

    print(f"[SCRIPT2] Parsing matrix file...")
    rows = []
    sample_names = []
    data_started = False

    with gzip.open(str(local_matrix), "rt", errors="replace") as f:
        for line in f:
            if line.startswith("!Sample_title"):
                sample_names = [t.strip().strip('"') for t in line.split("\t")[1:]]
            elif line.startswith('"ID_REF"') or line.startswith("ID_REF"):
                data_started = True
                continue
            elif data_started and not line.startswith("!"):
                parts = line.strip().split("\t")
                probe_id = parts[0].strip('"')
                if probe_id in RAD51C_PROBES:
                    values = parts[1:]
                    for i, v in enumerate(values):
                        try:
                            beta = float(v.strip())
                        except (ValueError, AttributeError):
                            continue
                        sname = sample_names[i] if i < len(sample_names) else f"sample_{i}"
                        rows.append({
                            "sample_id":             f"GSM_{i}",
                            "sample_title":          sname,
                            "probe_id":              probe_id,
                            "beta_value":            beta,
                            "is_progression_sample": "progress" in sname.lower() or "resist" in sname.lower(),
                            "rad51c_region":         RAD51C_PROBES[probe_id]["region"],
                        })
    return pd.DataFrame(rows)


def apply_detection_rule(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply RAD51C methylation loss detection rule.
    Rule: beta < 0.2 on cg05214530 OR cg27221688 → RAD51C_METHYLATION_LOSS = True
    """
    if df.empty:
        print("[SCRIPT2] ⚠️ Empty dataframe — cannot apply detection rule")
        return df

    df = df.copy()
    df["methylation_loss_detected"] = df["beta_value"] < METHYLATION_LOSS_THRESHOLD
    df["methylation_high"] = df["beta_value"] > METHYLATION_HIGH_THRESHOLD
    df["parp_resistance_flag"] = df["methylation_loss_detected"]
    df["kill_chain_signal"] = df["methylation_loss_detected"].map({
        True:  "RAD51C_METHYLATION_LOSS → PARP_RESISTANCE",
        False: "HR_SILENCED (RAD51C methylated → HRD maintained)",
    })
    # FIXED: was incorrectly classified as BRCA_REVERSION
    # RAD51C methylation loss is epigenetic HR restoration, NOT a BRCA reversion
    df["resistance_class"] = df["methylation_loss_detected"].map({
        True:  "HR_RESTORATION_NON_REVERSION",
        False: "NONE",
    })
    df["evidence_tier"] = "TIER_1"  # coded + cited, not yet replay-validated

    # Summary stats
    n_loss = df["methylation_loss_detected"].sum()
    n_total = len(df)
    n_progression = df[df["is_progression_sample"] == True]["methylation_loss_detected"].sum()
    print(f"[SCRIPT2] Detection: {n_loss}/{n_total} samples show RAD51C methylation loss")
    print(f"[SCRIPT2] Progression samples with loss: {n_progression}")

    return df


def build_detection_rule_json(df: pd.DataFrame) -> dict:
    """Package the rule for Kill Chain ingestion."""
    return {
        "rule_id":          "RAD51C_METHYLATION_LOSS_V1",
        "gene":             "RAD51C",
        "mechanism":        "Promoter methylation loss → HR restoration → PARPi resistance",
        "kill_chain_class": "HR_RESTORATION_NON_REVERSION",  # FIXED: was incorrectly BRCA_REVERSION
        "kill_chain_tier":  "TIER_1",
        "assay_required":   "EPIC/450K array or targeted methylation panel",
        "detection_logic": {
            "probes":     list(RAD51C_PROBES.keys()),
            "condition":  "beta < 0.2 on ANY probe",
            "threshold":  METHYLATION_LOSS_THRESHOLD,
        },
        "source":           "GEO GSE65820",
        "citations": [
            "Swisher et al. JNCI 2009 (RAD51C silencing in sporadic HGSOC)",
            "Patch et al. Nature 2015 (ICGC OV: RAD51C at platinum resistance)",
        ],
        "failure_mode":     "No methylation data in NGS — NGS proxy not available for this signal",
        "ngx_proxy":        "None — requires dedicated methylation assay. Flag as PENDING if absent.",
        "stats_on_gse65820": {
            "total_samples_tested": len(df) if not df.empty else 0,
            "samples_with_loss":    int(df["methylation_loss_detected"].sum()) if not df.empty else 0,
        }
    }


def main():
    cache_dir = OUTPUT_DIR / "geo_cache"
    cache_dir.mkdir(exist_ok=True)

    # Try GEOparse first, fall back to matrix parsing
    df_probes = pd.DataFrame()
    if GEOPARSE_AVAILABLE:
        try:
            df_probes = try_geoparse_approach(GEO_ACCESSION, cache_dir)
            print(f"[SCRIPT2] GEOparse: {len(df_probes)} probe rows extracted")
        except Exception as e:
            print(f"[SCRIPT2] GEOparse failed: {e}. Trying matrix approach...")

    if df_probes.empty:
        try:
            df_probes = try_matrix_approach(GEO_ACCESSION, cache_dir)
            print(f"[SCRIPT2] Matrix parse: {len(df_probes)} probe rows extracted")
        except Exception as e:
            print(f"[SCRIPT2] ⚠️ Matrix approach also failed: {e}")
            print("[SCRIPT2] Generating stub output with rule definition only...")
            df_probes = pd.DataFrame([
                {"sample_id": "STUB", "sample_title": "NO_DATA", "probe_id": p,
                 "beta_value": None, "is_progression_sample": False,
                 "rad51c_region": v["region"]}
                for p, v in RAD51C_PROBES.items()
            ])

    # Apply detection rule
    df_probes = apply_detection_rule(df_probes)

    # Save CSV
    csv_path = OUTPUT_DIR / "rad51c_methylation_escape.csv"
    df_probes.to_csv(csv_path, index=False)
    print(f"[SCRIPT2] ✅ CSV saved → {csv_path}")

    # Save detection rule JSON
    rule = build_detection_rule_json(df_probes)
    json_path = OUTPUT_DIR / "rad51c_detection_rule.json"
    json_path.write_text(json.dumps(rule, indent=2))
    print(f"[SCRIPT2] ✅ Detection rule saved → {json_path}")
    print(f"[SCRIPT2] 🔱 RAD51C Methylation Escape Detector complete.")


if __name__ == "__main__":
    main()
