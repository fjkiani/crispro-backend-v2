#!/usr/bin/env python3
"""
Build Hypoxia-Enriched Cohort for TCGA-OV

Extracts:
- Hypoxia scores (BUFFA, RAGNUM, WINTER)
- Survival outcomes (PFS, OS)
- Demographics (AGE)
- Existing biomarkers (BRCA, HRD) from v2 cohort

Output: JSON cohort file for surrogate validation
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

import requests

# Add parent for imports
SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPTS_DIR.parent / "data"

# cBioPortal API
CBIOPORTAL_URL = "https://www.cbioportal.org/api"


def fetch_clinical_data(study_id: str) -> Dict[str, Dict[str, Any]]:
    """Fetch all patient clinical data from cBioPortal."""
    print(f"Fetching clinical data for {study_id}...")
    
    response = requests.get(
        f"{CBIOPORTAL_URL}/studies/{study_id}/clinical-data",
        params={"clinicalDataType": "PATIENT", "pageSize": 10000},
        timeout=120
    )
    response.raise_for_status()
    
    data = response.json()
    
    # Group by patient
    patients = {}
    for entry in data:
        pid = entry.get("patientId")
        if pid not in patients:
            patients[pid] = {}
        patients[pid][entry.get("clinicalAttributeId")] = entry.get("value")
    
    print(f"  Found {len(patients)} patients")
    return patients


def load_existing_cohort(cohort_path: Path) -> Dict[str, Dict[str, Any]]:
    """Load existing enriched cohort for BRCA/HRD data."""
    if not cohort_path.exists():
        print(f"  Warning: Existing cohort not found at {cohort_path}")
        return {}
    
    with open(cohort_path) as f:
        data = json.load(f)
    
    # Convert to dict by patient_id
    existing = {}
    for pt in data.get("cohort", {}).get("patients", []):
        pid = pt.get("patient_id")
        if pid:
            existing[pid] = pt
    
    print(f"  Loaded {len(existing)} patients from existing cohort")
    return existing


def safe_float(val: Any) -> Optional[float]:
    """Safely convert to float."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def build_enriched_cohort(
    clinical_data: Dict[str, Dict[str, Any]],
    existing_cohort: Dict[str, Dict[str, Any]]
) -> Dict[str, Any]:
    """Build the hypoxia-enriched cohort."""
    
    patients = []
    
    for pid, vals in clinical_data.items():
        # Skip if no hypoxia data
        buffa = safe_float(vals.get("BUFFA_HYPOXIA_SCORE"))
        if buffa is None:
            continue
        
        # Get survival data
        pfs_months = safe_float(vals.get("PFS_MONTHS"))
        pfs_status = vals.get("PFS_STATUS")
        os_months = safe_float(vals.get("OS_MONTHS"))
        os_status = vals.get("OS_STATUS")
        
        # Skip if no PFS
        if pfs_months is None:
            continue
        
        # Get age
        age = safe_float(vals.get("AGE"))
        
        # Get BRCA/HRD from existing cohort
        existing_pt = existing_cohort.get(pid, {})
        brca_somatic = existing_pt.get("brca_somatic", "unknown")
        brca_germline = existing_pt.get("germline_brca_status", "unknown")
        hrd_proxy = existing_pt.get("hrd_proxy", "unknown")
        
        # Create patient record
        patient = {
            "patient_id": pid,
            "hypoxia": {
                "buffa_score": buffa,
                "ragnum_score": safe_float(vals.get("RAGNUM_HYPOXIA_SCORE")),
                "winter_score": safe_float(vals.get("WINTER_HYPOXIA_SCORE")),
            },
            "outcomes": {
                "pfs_months": pfs_months,
                "pfs_event": pfs_status == "1:PROGRESSION" or pfs_status == "1:Progressed",
                "pfs_days": pfs_months * 30.44 if pfs_months else None,  # Approximate
                "os_months": os_months,
                "os_event": os_status == "1:DECEASED" if os_status else None,
                "os_days": os_months * 30.44 if os_months else None,
            },
            "platinum_resistant": pfs_months < 6 if pfs_months is not None else None,
            "demographics": {
                "age": age,
            },
            "biomarkers": {
                "brca_somatic": brca_somatic,
                "brca_germline": brca_germline,
                "hrd_proxy": hrd_proxy,
                "brca_mutated": brca_somatic not in ["unknown", None, "WT"] or brca_germline not in ["unknown", None],
                "hrd_high": hrd_proxy in ["HRD-High", "HRD-Intermediate"],
            },
        }
        
        patients.append(patient)
    
    # Calculate summary stats
    n_total = len(patients)
    n_resistant = sum(1 for p in patients if p.get("platinum_resistant"))
    n_sensitive = n_total - n_resistant
    
    buffa_scores = [p["hypoxia"]["buffa_score"] for p in patients if p["hypoxia"]["buffa_score"] is not None]
    median_buffa = sorted(buffa_scores)[len(buffa_scores) // 2] if buffa_scores else None
    
    cohort = {
        "metadata": {
            "created_at": datetime.utcnow().isoformat() + "Z",
            "study_id": "ov_tcga_pan_can_atlas_2018",
            "cohort_type": "hypoxia_enriched",
            "n_patients": n_total,
            "n_platinum_resistant": n_resistant,
            "n_platinum_sensitive": n_sensitive,
            "resistance_rate": n_resistant / n_total if n_total > 0 else 0,
        },
        "thresholds": {
            "buffa_median": median_buffa,
            "platinum_resistance_pfs_months": 6,
        },
        "cohort": {
            "patients": patients
        }
    }
    
    return cohort


def main():
    parser = argparse.ArgumentParser(description="Build hypoxia-enriched cohort for TCGA-OV")
    parser.add_argument("--study_id", default="ov_tcga_pan_can_atlas_2018", help="cBioPortal study ID")
    parser.add_argument("--out_name", default="tcga_ov_hypoxia_enriched", help="Output file name (without .json)")
    parser.add_argument("--existing_cohort", default=None, help="Path to existing cohort for BRCA/HRD data")
    args = parser.parse_args()
    
    # Default existing cohort path
    if args.existing_cohort is None:
        existing_path = DATA_DIR / "tcga_ov_enriched_v2.json"
    else:
        existing_path = Path(args.existing_cohort)
    
    print("=" * 60)
    print("BUILDING HYPOXIA-ENRICHED COHORT")
    print("=" * 60)
    
    # Fetch clinical data
    clinical_data = fetch_clinical_data(args.study_id)
    
    # Load existing cohort for BRCA/HRD
    existing_cohort = load_existing_cohort(existing_path)
    
    # Build enriched cohort
    print("\nBuilding enriched cohort...")
    cohort = build_enriched_cohort(clinical_data, existing_cohort)
    
    # Save output
    out_path = DATA_DIR / f"{args.out_name}.json"
    with open(out_path, "w") as f:
        json.dump(cohort, f, indent=2)
    
    print(f"\n✅ Saved cohort to {out_path}")
    print(f"\nSummary:")
    print(f"  Total patients: {cohort['metadata']['n_patients']}")
    print(f"  Platinum resistant: {cohort['metadata']['n_platinum_resistant']} ({100*cohort['metadata']['resistance_rate']:.1f}%)")
    print(f"  Platinum sensitive: {cohort['metadata']['n_platinum_sensitive']}")
    print(f"  Buffa median: {cohort['thresholds']['buffa_median']:.2f}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())



















