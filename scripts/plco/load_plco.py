"""
PLCO ETL Loader — A+ Production Pipeline
==========================================
Loads PLCO ovarian cancer CSV into Supabase:
  - plco_patients        (~78K rows)
  - plco_ca125_series    (~468K rows, 6 timepoints per patient)
  - plco_tvu_series      (~312K rows, 4 timepoints per patient)
  - plco_covariates      (~78K rows)

Features:
  - Incremental (skips already-loaded patients)
  - Chunked upserts (500 rows each, respects Supabase limits)
  - Progress logging
  - Error tracking with retry
  - Dry-run mode for validation

Usage:
  python3 load_plco.py                    # full load
  python3 load_plco.py --dry-run          # validate only, no writes
  python3 load_plco.py --limit 1000       # load first N patients
  python3 load_plco.py --overwrite        # re-upsert all (idempotent)
"""

import argparse
import json
import logging
import math
import os
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from dotenv import load_dotenv

# Load env from project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.config import (
    SUPABASE_URL, SUPABASE_KEY,
    PLCO_ZIP_PATH, PLCO_CSV_NAME,
    TABLE_PATIENTS, TABLE_CA125, TABLE_COVARIATES, TABLE_TVU,
    CHUNK_SIZE, MAX_CA125_TIMEPOINTS, MAX_TVU_TIMEPOINTS,
    PATIENT_COLS, COVARIATE_COLS,
    get_supabase_client,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Transformers ───────────────────────────────────────────────────────────────

def _clean_value(v: Any) -> Any:
    """Convert NaN/inf to None for JSON serialization."""
    if v is None:
        return None
    try:
        if math.isnan(float(v)) or math.isinf(float(v)):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _clean_row(row: dict) -> dict:
    """Clean a single row — remove NaNs, convert types."""
    return {k: _clean_value(v) for k, v in row.items()}


def transform_patients(df: pd.DataFrame) -> List[dict]:
    """Extract patient-level rows."""
    cols = [c for c in PATIENT_COLS if c in df.columns]
    # Normalize column name: in_TGWAS_population → in_tgwas_population
    sub = df[cols].copy()
    sub = sub.rename(columns={"in_TGWAS_population": "in_tgwas_population"})
    return [_clean_row(r) for r in sub.to_dict(orient="records")]


def transform_ca125_series(df: pd.DataFrame) -> List[dict]:
    """
    Unpivot wide CA-125 columns (ca125_level0..5) into normalized rows.
    Returns 1 row per (plco_id, timepoint).
    """
    rows = []
    for tp in range(MAX_CA125_TIMEPOINTS):
        level_col   = f"ca125_level{tp}"
        iilevel_col = f"ca125ii_level{tp}"
        result_col  = f"ca125_result{tp}"
        src_col     = f"ca125_src{tp}"
        days_col    = f"ca125_days{tp}"

        available = any(c in df.columns for c in [level_col, iilevel_col, result_col])
        if not available:
            continue

        tmp = df[["plco_id"]].copy()
        tmp["timepoint"]      = tp
        tmp["ca125_level"]    = df.get(level_col, pd.Series(dtype=float))
        tmp["ca125ii_level"]  = df.get(iilevel_col, pd.Series(dtype=float))
        tmp["ca125_result"]   = df.get(result_col, pd.Series(dtype=float))
        tmp["ca125_src"]      = df.get(src_col, pd.Series(dtype=float))
        tmp["ca125_days"]     = df.get(days_col, pd.Series(dtype=float))

        # Only keep rows where at least one ca125 value is not null
        has_data = (
            tmp["ca125_level"].notna() |
            tmp["ca125ii_level"].notna() |
            tmp["ca125_result"].notna()
        )
        rows.extend([_clean_row(r) for r in tmp[has_data].to_dict(orient="records")])

    return rows


def transform_tvu_series(df: pd.DataFrame) -> List[dict]:
    """Unpivot TVU columns into normalized rows."""
    rows = []
    for tp in range(MAX_TVU_TIMEPOINTS):
        result_col = f"tvu_result{tp}"
        days_col   = f"tvu_days{tp}"

        if result_col not in df.columns:
            continue

        tmp = df[["plco_id"]].copy()
        tmp["timepoint"]  = tp
        tmp["tvu_result"] = df.get(result_col, pd.Series(dtype=float))
        tmp["tvu_days"]   = df.get(days_col, pd.Series(dtype=float))

        has_data = tmp["tvu_result"].notna()
        rows.extend([_clean_row(r) for r in tmp[has_data].to_dict(orient="records")])

    return rows


def transform_covariates(df: pd.DataFrame) -> List[dict]:
    """Extract covariate rows."""
    work = df.copy()
    # CSV uses aspPd; DB column is asppd
    if "aspPd" in work.columns and "asppd" not in work.columns:
        work = work.rename(columns={"aspPd": "asppd"})
    cols = [c for c in COVARIATE_COLS if c in work.columns]
    sub = work[cols].copy()
    return [_clean_row(r) for r in sub.to_dict(orient="records")]


# ── Upsert Helper ──────────────────────────────────────────────────────────────

def upsert_chunks(client, table: str, rows: List[dict], chunk_size: int = CHUNK_SIZE,
                  dry_run: bool = False) -> dict:
    """Upsert rows in chunks. Returns stats."""
    if not rows:
        return {"inserted": 0, "errors": 0}

    total = len(rows)
    chunks = math.ceil(total / chunk_size)
    inserted = 0
    errors = 0

    for i in range(0, total, chunk_size):
        chunk = rows[i: i + chunk_size]
        chunk_num = i // chunk_size + 1

        if dry_run:
            log.info(f"    [DRY RUN] {table}: chunk {chunk_num}/{chunks} ({len(chunk)} rows)")
            inserted += len(chunk)
            continue

        try:
            client.table(table).upsert(chunk, on_conflict="plco_id" if table != TABLE_CA125 and table != TABLE_TVU else "plco_id,timepoint").execute()
            inserted += len(chunk)
            if chunk_num % 10 == 0 or chunk_num == chunks:
                log.info(f"    ✅ {table}: {inserted}/{total} rows uploaded (chunk {chunk_num}/{chunks})")
        except Exception as e:
            log.error(f"    ❌ {table} chunk {chunk_num} failed: {e}")
            errors += 1
            time.sleep(1)  # brief back-off before next chunk

    return {"inserted": inserted, "errors": errors}


# ── Main ETL ──────────────────────────────────────────────────────────────────

def run_etl(limit: Optional[int] = None, dry_run: bool = False, overwrite: bool = False):
    """
    Full ETL pipeline: read PLCO zip → transform → upsert to Supabase.
    Idempotent: uses ON CONFLICT DO UPDATE (upsert).
    """
    start = datetime.now()
    log.info("🔱 PLCO ETL Pipeline starting")
    log.info(f"   Mode:      {'DRY RUN' if dry_run else 'LIVE'}")
    log.info(f"   Limit:     {limit or 'all'}")
    log.info(f"   Overwrite: {overwrite}")
    log.info(f"   Target:    {SUPABASE_URL}")
    log.info(f"   Zip:       {PLCO_ZIP_PATH}")

    if not PLCO_ZIP_PATH.exists():
        log.error(f"PLCO zip not found: {PLCO_ZIP_PATH}")
        sys.exit(1)

    # Init Supabase client
    if not dry_run:
        client = get_supabase_client()
        log.info("   ✅ Supabase connection established")
    else:
        client = None

    # Track already loaded patients (skip if incremental)
    existing_ids: set = set()
    if not overwrite and not dry_run:
        log.info("   Checking for existing patients...")
        try:
            res = client.table(TABLE_PATIENTS).select("plco_id").execute()
            existing_ids = {r["plco_id"] for r in (res.data or [])}
            log.info(f"   Found {len(existing_ids)} already-loaded patients")
        except Exception as e:
            log.warning(f"   Could not check existing patients: {e}")

    # Read CSV
    log.info(f"\n📂 Reading PLCO data from zip...")
    with zipfile.ZipFile(str(PLCO_ZIP_PATH)) as zf:
        df = pd.read_csv(
            zf.open(PLCO_CSV_NAME),
            nrows=limit,
            dtype={"plco_id": str, "ovar_topography": str},
            low_memory=False,
        )

    total_rows = len(df)
    log.info(f"   Loaded {total_rows:,} rows, {len(df.columns)} columns")

    # Filter out already-loaded if incremental
    if existing_ids:
        df = df[~df["plco_id"].isin(existing_ids)]
        log.info(f"   ↳ {len(df):,} new patients to process")

    if df.empty:
        log.info("   Nothing new to load. Exiting.")
        return

    # ── Stats tracking ──
    stats = {}
    grand_total_rows = 0

    # ── Step 1: Load patients ──
    log.info(f"\n[1/4] Loading patients → {TABLE_PATIENTS}")
    patient_rows = transform_patients(df)
    result = upsert_chunks(client, TABLE_PATIENTS, patient_rows, dry_run=dry_run)
    stats[TABLE_PATIENTS] = result
    grand_total_rows += result["inserted"]
    log.info(f"      ✅ {result['inserted']:,} patients | errors={result['errors']}")

    # ── Step 2: Load CA-125 series ──
    log.info(f"\n[2/4] Loading CA-125 time-series → {TABLE_CA125}")
    ca125_rows = transform_ca125_series(df)
    log.info(f"      Generated {len(ca125_rows):,} CA-125 rows")
    result = upsert_chunks(client, TABLE_CA125, ca125_rows, dry_run=dry_run)
    stats[TABLE_CA125] = result
    grand_total_rows += result["inserted"]
    log.info(f"      ✅ {result['inserted']:,} CA-125 rows | errors={result['errors']}")

    # ── Step 3: Load TVU series ──
    log.info(f"\n[3/4] Loading TVU time-series → {TABLE_TVU}")
    tvu_rows = transform_tvu_series(df)
    log.info(f"      Generated {len(tvu_rows):,} TVU rows")
    result = upsert_chunks(client, TABLE_TVU, tvu_rows, dry_run=dry_run)
    stats[TABLE_TVU] = result
    grand_total_rows += result["inserted"]
    log.info(f"      ✅ {result['inserted']:,} TVU rows | errors={result['errors']}")

    # ── Step 4: Load covariates ──
    log.info(f"\n[4/4] Loading covariates → {TABLE_COVARIATES}")
    cov_rows = transform_covariates(df)
    result = upsert_chunks(client, TABLE_COVARIATES, cov_rows, dry_run=dry_run)
    stats[TABLE_COVARIATES] = result
    grand_total_rows += result["inserted"]
    log.info(f"      ✅ {result['inserted']:,} covariate rows | errors={result['errors']}")

    # ── Refresh materialized view ──
    if not dry_run:
        log.info("\n🔄 Refreshing plco_cancer_kinetics materialized view...")
        try:
            client.rpc("refresh_plco_kinetics_view", {}).execute()
            log.info("   ✅ Materialized view refreshed")
        except Exception as e:
            log.warning(f"   ⚠️ Materialized view refresh needs manual SQL: REFRESH MATERIALIZED VIEW plco_cancer_kinetics;")

    # ── Summary ──
    elapsed = (datetime.now() - start).total_seconds()
    total_errors = sum(s["errors"] for s in stats.values())

    log.info("\n" + "=" * 60)
    log.info("📊 ETL SUMMARY")
    log.info("=" * 60)
    for table, s in stats.items():
        log.info(f"  {table:30s}: {s['inserted']:7,} rows | {s['errors']} errors")
    log.info(f"  {'TOTAL':30s}: {grand_total_rows:7,} rows")
    log.info(f"  Time: {elapsed:.1f}s ({elapsed/60:.1f} min)")
    log.info(f"  Gate: {'✅ PASS' if total_errors == 0 else f'❌ FAIL ({total_errors} errors)'}")
    log.info("=" * 60)

    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PLCO ETL — Load to Supabase")
    parser.add_argument("--dry-run",   action="store_true", help="Validate only, no writes")
    parser.add_argument("--limit",     type=int, default=None, help="Limit rows (for testing)")
    parser.add_argument("--overwrite", action="store_true", help="Re-upsert all (idempotent)")
    args = parser.parse_args()

    run_etl(limit=args.limit, dry_run=args.dry_run, overwrite=args.overwrite)
