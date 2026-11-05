"""
PLCO Pipeline Configuration
============================
Single source of truth for all PLCO Supabase ETL configuration.
Reads from environment variables (PLCO_SUPABASE_URL, PLCO_SUPABASE_SERVICE_KEY).
"""
import os
from pathlib import Path
from dataclasses import dataclass, field

# ── Paths ──────────────────────────────────────────────────────────────────────
BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
PLCO_DATA_DIR = BACKEND_ROOT.parent.parent / "package-plco-2010.2026-02-27" / "Ovarian"
PLCO_ZIP_PATH = PLCO_DATA_DIR / "ovar_data_t20241011.csv.zip"
PLCO_CSV_NAME = "ovar_data_t20241011.csv"

# ── Supabase ───────────────────────────────────────────────────────────────────
SUPABASE_URL = (
    os.environ.get("PLCO_SUPABASE_URL")
    or os.environ.get("SUPABASE_URL", "")
)
SUPABASE_KEY = (
    os.environ.get("PLCO_SUPABASE_SERVICE_KEY")
    or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
)

# ── Table names (prefixed for isolation in shared project) ─────────────────────
TABLE_PATIENTS   = "plco_patients"
TABLE_CA125      = "plco_ca125_series"
TABLE_COVARIATES = "plco_covariates"
TABLE_TVU        = "plco_tvu_series"

# ── ETL tuning ────────────────────────────────────────────────────────────────
CHUNK_SIZE = 500          # rows per upsert batch (Supabase REST limit)
MAX_CA125_TIMEPOINTS = 6  # 0..5
MAX_TVU_TIMEPOINTS   = 4  # 0..3

# ── Column mappings for each table ────────────────────────────────────────────
PATIENT_COLS = [
    "plco_id", "arm", "age", "agelevel", "race7", "center", "rndyear", "sex",
    "ovar_cancer", "ovar_stage", "ovar_stage_7e",
    "ovar_grade", "ovar_histtype", "ovar_topography", "ovar_morphology",
    "ovar_cancer_diagdays", "ovar_cancer_first",
    "ovar_curative_surg", "ovar_curative_chemo", "ovar_primary_trt",
    "ovar_exitstat", "ovar_exitage", "ovar_exitdays",
    "is_dead", "mortality_exitdays", "mortality_exitstat",
    "d_cause_of_death", "d_seer_death", "d_dthovar",
    "in_TGWAS_population", "dual", "ovary_trial_flag",
    "build_cancers", "build_incidence_cutoff",
]

COVARIATE_COLS = [
    "plco_id",
    "bmi_curr", "bmi_20", "bmi_50", "weight_f", "height_f",
    "post_menopausal", "fmenstr", "lmenstr", "menstrs_stat_type",
    "pack_years", "cig_stat", "cig_years", "cig_stop",
    "fh_cancer", "ovarsumm_fh", "ovarsumm_fh_cnt", "breast_fh", "breast_fh_cnt",
    "endometriosis", "benign_ovcyst", "uterine_fib",
    "tubal", "tuballig",
    "bcontr_f", "bcontrt", "horm_f", "horm_stat", "curhorm",
    "hyperten_f", "diabetes_f", "hearta_f", "stroke_f",
    "ca125_history", "ca125_prot",
    "educat", "marital", "hispanic_f",
    "preg_f", "livec", "prega",
    "asppd", "ibuppd",  # CSV may use aspPd; loader lowercases via column select
]

def get_supabase_client():
    """Return authenticated Supabase client."""
    from supabase import create_client
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError(
            "Missing PLCO_SUPABASE_URL or PLCO_SUPABASE_SERVICE_KEY in environment"
        )
    return create_client(SUPABASE_URL, SUPABASE_KEY)
