"""
🔱 Air Support — Publication MRD Data Loader
=============================================
Loads real sWGS TF/PF/MRD_group data from the Leandersson/MITO16a publication
(B1_TF_PF_groups.csv + ayesha_mrd_schema.csv) so the MRD layer can render
actual sWGS signals for demonstration, calibration, and cohort-level display.

Usage:
    from api.services.mrd_air_support import get_cohort_mrd_summary, get_patient_mrd

These functions power the Post-Debulking Surgery MRD page with real publication data
while Ayesha awaits her own sWGS results.
"""
import os
import csv
import json
from pathlib import Path
from typing import Dict, List, Optional, Any

# Paths to air-support CSV data (from publications/09-ctdna/data/)
_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_PUB_DATA = _ROOT.parent / "publications" / "09-ctdna" / "data"
_B1_FILE = _PUB_DATA / "B1_TF_PF_groups.csv"
_SCHEMA_FILE = _PUB_DATA / "ayesha_mrd_schema.csv"

# Thresholds from the paper (exploratory, not locked clinical)
TF_CUTOFF = 15.08   # ichorCNA TF%
PF_CUTOFF = 0.1659  # proportion fragments


def _load_b1_cohort() -> List[Dict[str, Any]]:
    """Load B1 timepoint cohort data from Leandersson publication."""
    if not _B1_FILE.exists():
        return []
    
    rows = []
    with open(_B1_FILE, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                rows.append({
                    "patient_id": row.get("Pt_Cod", "").strip(),
                    "age": int(float(row["age"])) if row.get("age") else None,
                    "histotype": row.get("histotype", "").strip(),
                    "stage": row.get("stage", "").strip(),
                    "pfs_months": float(row["pfs"]) if row.get("pfs") else None,
                    "os_months": float(row["os"]) if row.get("os") else None,
                    "tumor_fraction_pct": float(row["B1_TF"]) if row.get("B1_TF") else None,
                    "proportion_fragments": float(row["B1_PF"]) if row.get("B1_PF") else None,
                    "mrd_group": int(float(row["MRD_group"])) if row.get("MRD_group") else None,
                    "responder_status": row.get("responder_status", "").strip() or None,
                })
            except (ValueError, KeyError):
                continue
    return rows


def _load_longitudinal() -> List[Dict[str, Any]]:
    """Load longitudinal B1/B2/B3 MRD records from the schema file."""
    if not _SCHEMA_FILE.exists():
        return []
    
    rows = []
    with open(_SCHEMA_FILE, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                rows.append({
                    "patient_id": row.get("patient_id", "").strip(),
                    "timepoint": row.get("timepoint", "").strip(),
                    "sample_id": row.get("sample_id", "").strip(),
                    "tumor_fraction_pct": float(row["tumor_fraction_pct"]) if row.get("tumor_fraction_pct") else None,
                    "proportion_fragments": float(row["proportion_fragments"]) if row.get("proportion_fragments") else None,
                    "mrd_group": int(float(row["MRD_group"])) if row.get("MRD_group") else None,
                    "mrd_tier": row.get("MRD_tier", "").strip(),
                    "cnv_events": row.get("CNV_events", "").strip() or None,
                    "provenance": row.get("provenance", "").strip(),
                })
            except (ValueError, KeyError):
                continue
    return rows


# ── Public API ──────────────────────────────────────────────────────────────────

def get_cohort_mrd_summary() -> Dict[str, Any]:
    """
    Get cohort-level MRD summary from the publication data.
    Used by the Post-Debulking Surgery page to show population-level context.
    """
    cohort = _load_b1_cohort()
    if not cohort:
        return {"available": False, "reason": "B1_TF_PF_groups.csv not found"}
    
    # Group distributions
    groups = {0: [], 1: [], 2: []}
    for p in cohort:
        g = p.get("mrd_group")
        if g is not None and g in groups:
            groups[g].append(p)
    
    # Survival by group
    survival = {}
    for g, patients in groups.items():
        pfs_vals = [p["pfs_months"] for p in patients if p["pfs_months"] is not None]
        os_vals = [p["os_months"] for p in patients if p["os_months"] is not None]
        survival[f"group_{g}"] = {
            "count": len(patients),
            "median_pfs_months": round(sorted(pfs_vals)[len(pfs_vals)//2], 1) if pfs_vals else None,
            "median_os_months": round(sorted(os_vals)[len(os_vals)//2], 1) if os_vals else None,
        }
    
    # TF/PF distributions
    tf_vals = [p["tumor_fraction_pct"] for p in cohort if p["tumor_fraction_pct"] is not None]
    pf_vals = [p["proportion_fragments"] for p in cohort if p["proportion_fragments"] is not None]
    
    return {
        "available": True,
        "source": "Leandersson et al. (MITO16a)",
        "n_patients": len(cohort),
        "cutoffs": {
            "tf_pct": TF_CUTOFF,
            "pf": PF_CUTOFF,
            "note": "Exploratory cutoffs from publication — NOT validated clinical thresholds"
        },
        "group_survival": survival,
        "tf_stats": {
            "min": round(min(tf_vals), 2) if tf_vals else None,
            "max": round(max(tf_vals), 2) if tf_vals else None,
            "median": round(sorted(tf_vals)[len(tf_vals)//2], 2) if tf_vals else None,
        },
        "pf_stats": {
            "min": round(min(pf_vals), 4) if pf_vals else None,
            "max": round(max(pf_vals), 4) if pf_vals else None,
            "median": round(sorted(pf_vals)[len(pf_vals)//2], 4) if pf_vals else None,
        },
    }


def get_patient_mrd(patient_id: str) -> Optional[Dict[str, Any]]:
    """
    Get all MRD records for a specific publication patient.
    Returns B1/B2/B3 timepoints if available.
    """
    records = _load_longitudinal()
    patient_records = [r for r in records if str(r["patient_id"]) == str(patient_id)]
    
    if not patient_records:
        return None
    
    return {
        "patient_id": patient_id,
        "timepoints": patient_records,
        "provenance": "Leandersson/MITO16a sWGS cfDNA publication data",
    }


def get_publication_patients() -> List[Dict[str, Any]]:
    """Get all B1 patients from the publication for cohort display."""
    return _load_b1_cohort()
