"""
Script 6 — SLFN11 Methylation Probe Query
==========================================
Source: GEO GSE102119 (Illumina HumanMethylation450 BeadChip, HGSOC)
       "Methylomic signatures of platinum re-sensitization in ovarian cancer"

Target probes: SLFN11 promoter CpG sites on HM450K
Detection rule:
  IF SLFN11 beta > 0.5 (promoter hypermethylated):
    SLFN11_SILENCED = True
    DUAL_RESISTANCE_FLAG = True  (PARPi + Platinum)

Evidence:
  - Murai et al. Mol Cancer Ther 2016 — SLFN11 sensitizes to PARPi
  - Stewart et al. Cancer Cell 2017 — SLFN11 silencing → resistance
  - cfDNA SLFN11 methylation predicts worse PFS in HGSOC

Also queries: GSE146555 (DNA hypomethylation in OV)

Outputs:
  - slfn11_methylation_query.json (probe values + detection rule)
"""

import json
import requests
import gzip
import io
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "data" / "10-slfn11-methylation"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# SLFN11 probe IDs on HM450K (chr17:33,644,771-33,682,267)
# These probes cover the SLFN11 promoter and first exon
SLFN11_PROBES = {
    "cg12584899": {"region": "SLFN11_promoter_TSS200",  "expected_effect": "silencing_when_high"},
    "cg26870824": {"region": "SLFN11_promoter_TSS1500", "expected_effect": "silencing_when_high"},
    "cg18608055": {"region": "SLFN11_body_exon1",       "expected_effect": "silencing_when_high"},
}

SILENCING_THRESHOLD = 0.5  # beta > 0.5 → promoter hypermethylated → SLFN11 silenced
GEO_ACCESSIONS = ["GSE102119", "GSE146555"]


def query_geo_matrix(accession: str) -> dict:
    """Download and scan GEO matrix file for SLFN11 probes."""
    matrix_url = f"https://ftp.ncbi.nlm.nih.gov/geo/series/{accession[:5]}nnn/{accession}/matrix/{accession}_series_matrix.txt.gz"
    
    print(f"[SCRIPT6] Downloading {accession} matrix...")
    try:
        r = requests.get(matrix_url, timeout=120, headers={
            "User-Agent": "Mozilla/5.0 (CrisPRO-KillChain/1.0)"
        })
        if r.status_code != 200:
            print(f"[SCRIPT6] {accession}: HTTP {r.status_code}")
            return {"accession": accession, "status": "download_failed", "http_code": r.status_code}
    except Exception as e:
        print(f"[SCRIPT6] {accession}: {e}")
        return {"accession": accession, "status": "error", "error": str(e)}
    
    print(f"[SCRIPT6] Parsing {len(r.content)} bytes...")
    sample_names = []
    probe_results = {}
    data_started = False
    
    with gzip.open(io.BytesIO(r.content), "rt", errors="replace") as f:
        for line in f:
            if line.startswith("!Sample_title"):
                sample_names = [t.strip().strip('"') for t in line.split("\t")[1:]]
            elif line.startswith('"ID_REF"') or line.startswith("ID_REF"):
                data_started = True
                continue
            elif data_started and not line.startswith("!"):
                parts = line.strip().split("\t")
                probe_id = parts[0].strip('"')
                if probe_id in SLFN11_PROBES:
                    values = []
                    for v in parts[1:]:
                        try:
                            values.append(float(v.strip()))
                        except (ValueError, AttributeError):
                            values.append(None)
                    
                    silenced_count = sum(1 for v in values if v is not None and v > SILENCING_THRESHOLD)
                    total_valid = sum(1 for v in values if v is not None)
                    
                    probe_results[probe_id] = {
                        "region": SLFN11_PROBES[probe_id]["region"],
                        "n_samples": total_valid,
                        "n_silenced": silenced_count,
                        "pct_silenced": round(silenced_count / max(total_valid, 1) * 100, 1),
                        "mean_beta": round(sum(v for v in values if v is not None) / max(total_valid, 1), 4),
                        "min_beta": round(min(v for v in values if v is not None), 4) if total_valid > 0 else None,
                        "max_beta": round(max(v for v in values if v is not None), 4) if total_valid > 0 else None,
                    }
                    print(f"  {probe_id} ({SLFN11_PROBES[probe_id]['region']}): "
                          f"mean={probe_results[probe_id]['mean_beta']}, "
                          f"silenced={silenced_count}/{total_valid} ({probe_results[probe_id]['pct_silenced']}%)")
    
    return {
        "accession": accession,
        "status": "success" if probe_results else "probes_not_found",
        "n_samples": len(sample_names),
        "probes": probe_results,
    }


def main():
    results = {"source": "GEO HM450K/EPIC", "gene": "SLFN11", "datasets": []}
    
    for accession in GEO_ACCESSIONS:
        result = query_geo_matrix(accession)
        results["datasets"].append(result)
    
    # Build detection rule
    results["detection_rule"] = {
        "rule_id": "SLFN11_METHYLATION_SILENCING_V1",
        "gene": "SLFN11",
        "mechanism": "Promoter hypermethylation → SLFN11 silencing → dual PARPi + platinum resistance",
        "kill_chain_class": "SLFN11_SILENCING",
        "kill_chain_tier": "TIER_2",
        "assay_required": "EPIC/450K array or targeted methylation panel (cfDNA capable)",
        "detection_logic": {
            "probes": list(SLFN11_PROBES.keys()),
            "condition": "beta > 0.5 on ANY promoter probe",
            "threshold": SILENCING_THRESHOLD,
        },
        "citations": [
            "Murai et al. Mol Cancer Ther 2016 (SLFN11 sensitizes to PARPi)",
            "Stewart et al. Cancer Cell 2017 (SLFN11 silencing → resistance)",
            "Nogales et al. Cancer Res 2016 (cfDNA SLFN11 methylation in HGSOC)",
        ],
        "clinical_relevance": "SLFN11 cfDNA methylation correlates with worse PFS in advanced HGSOC. "
                              "Dual resistance to PARPi AND platinum makes this a critical blind spot.",
    }
    
    # Save
    out_file = OUTPUT_DIR / "slfn11_methylation_query.json"
    out_file.write_text(json.dumps(results, indent=2))
    print(f"\n[SCRIPT6] ✅ Saved → {out_file}")
    print(f"[SCRIPT6] 🔱 SLFN11 Methylation Query complete.")


if __name__ == "__main__":
    main()
