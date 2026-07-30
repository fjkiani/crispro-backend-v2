"""
Ayesha Trials Router - Candidate Discovery

Functions for discovering trial candidates from the validated SQLite database.
Connects to 'data/clinical_trials.db' (provenance: clinicaltrials.gov).

Feature Flags:
  AYESHA_TRIALS_PINNED_NCTS - Comma-separated NCT IDs to always include (Option A)
  AYESHA_TRIALS_WIDEN_DISCOVERY - Enable DDR drug keyword second-pass (Option B)
"""
from typing import Dict, Any, List, Optional, Set
import logging
import json
import os
from api.services.database_connections import get_db_connections

logger = logging.getLogger(__name__)

# ─── Option A: Pinned Trial IDs ─────────────────────────────────────────────
# Env: AYESHA_TRIALS_PINNED_NCTS=NCT04284969,NCT02655016
# Hardcoded fallback pins — high-value trials that keyword discovery misses.
# Env var is ADDITIVE on top of these.
# Provenance: {source, reason, version} per spec (Feb 22 2026).

PINNED_TRIAL_REGISTRY: Dict[str, Dict[str, str]] = {
    "NCT06619236": {
        "source": "manual_pin_zo",
        "reason": "FOLR1 ADC (Rina-S/Rinatabart sesutecan) Phase 3 — FRα expressed ~70.9% HGSOC any expression (ClinicalTrials.gov NCT06619236 / Genmab, start Feb 2025); global recruiting confirmed; NY sites unverified as of Feb 23 2026 air support; missed by DDR keywords; FDA Fast Track Jan 2024",
        "version": "pins.v2",
    },
    "NCT05445778": {
        "source": "manual_pin_zo",
        "reason": "GLORIOSA: mirvetuximab soravtansine (FOLR1 ADC, DM4 payload) + bevacizumab maintenance — Phase 3 RECRUITING; NY sites confirmed: Mount Sinai NYC, NYU Perlmutter Cancer Center NYC, Northwell Health Lake Success NY, Albany NY (air support Feb 23 2026); missed by DDR keywords",
        "version": "pins.v2",
    },
    "NCT06342986": {
        "source": "manual_pin_zo",
        "reason": "FT536 allogeneic NK cell (iPSC-derived) with IP delivery — Phase 1 RECRUITING; MUC16-targeted; peritoneal delivery for HGSOC disease; missed by DDR keywords; status unverified as of Feb 23 2026",
        "version": "pins.v2",
    },
    "NCT05239143": {
        "source": "manual_pin_zo",
        "reason": "P-MUC1C-ALLO1 MUC1-C CAR-T — Phase 1 ACTIVE_NOT_RECRUITING; MUC1-C targeted; ~90-95% MUC16 expression in advanced OC; IV + IP delivery arms; missed by DDR keywords",
        "version": "pins.v2",
    },
}


def get_pinned_trial_ids() -> List[str]:
    """Return ordered list of pinned NCT IDs. Hardcoded fallbacks + env var additive."""
    seen: set = set(PINNED_TRIAL_REGISTRY)
    result: List[str] = list(PINNED_TRIAL_REGISTRY)
    raw = os.getenv("AYESHA_TRIALS_PINNED_NCTS", "").strip()
    if raw:
        for nct in raw.split(","):
            nct = nct.strip().upper()
            if nct and nct not in seen:
                result.append(nct)
                seen.add(nct)
    return result


def get_pin_provenance(nct_id: str) -> Dict[str, str]:
    """
    Return structured provenance for a pinned NCT ID.

    Returns the PINNED_TRIAL_REGISTRY entry if known, otherwise a generic env-pin entry.
    Callers should attach this dict as trial["pin_provenance"].
    """
    if nct_id in PINNED_TRIAL_REGISTRY:
        return dict(PINNED_TRIAL_REGISTRY[nct_id])  # copy, not reference
    return {
        "source": "env_pin",
        "reason": "Manually pinned via AYESHA_TRIALS_PINNED_NCTS env var",
        "version": "pins.v1",
    }

# ─── Option B: Mechanism Widening Keywords ───────────────────────
# Env: AYESHA_TRIALS_WIDEN_DISCOVERY=true
# Covers DDR, FOLR1/ADC, TROP2, and cell therapy — all blind spots for Ayesha HGSOC
DDR_DRUG_KEYWORDS = [
    # DDR — PARP / ATR / WEE1 / CHK
    "olaparib", "ceralasertib", "berzosertib", "elimusertib",
    "niraparib", "rucaparib", "talazoparib", "veliparib",
    "adavosertib", "prexasertib",
    "atr inhibitor", "parp inhibitor", "wee1 inhibitor",
    "chk1 inhibitor", "chk2 inhibitor",
    # FOLR1 / ADC — FRα expressed ~70.9% HGSOC any expression (ClinicalTrials.gov / air support Feb 23 2026)
    "mirvetuximab", "imgn853", "rinatabart", "rina-s",
    "folr1", "folate receptor", "elahere",
    # TROP2 ADC — expressed ~54.8% mod/high HGSOC; sacituzumab / datopotamab
    "sacituzumab", "govitecan", "datopotamab", "trop2", "trop-2",
    "upifitamab",
    # Cell therapy — CAR-T / NK / allogeneic; MUC1-C / FT536
    "car-t", "car t cell", "nk cell", "natural killer cell",
    "allogeneic", "adoptive cell", "muc1", "ft536",
]

# ─── HGSOC Indication Guard ──────────────────────────────────────
# DB contains 34+ contaminated trials (germ cell, pediatric, testicular, multi-cancer baskets).
# These terms in conditions → EXCLUDE. Applied to all discovery paths.
# Audit date: Feb 23 2026. 34 contaminated trials found across 2888 total.
HGSOC_EXCLUSION_TERMS = [
    "germ cell",
    "testicular",
    "pediatric",
    "childhood",
    "embryonal",
    "seminoma",
    "wilms",
    "neuroblastoma",
    "sarcoma",
    "leukemia",
    "lymphoma",
    "myeloma",
    "blastoma",
    "esophageal",
    "anal carcinoma",
    "bladder carcinoma",
]

def _is_widen_discovery_enabled() -> bool:
    # Default to true: Ayesha's MBD4/TP53 profile demands DDR-targeted trial discovery
    return os.getenv("AYESHA_TRIALS_WIDEN_DISCOVERY", "true").lower() in ("true", "1", "yes")


def discover_ddr_combo_candidates(max_candidates: int = 200) -> Dict[str, Any]:
    """
    Option B: Second-pass discovery targeting DDR drug interventions.
    Finds trials that use PARP/ATR/WEE1 drugs regardless of condition label.
    
    Gated behind AYESHA_TRIALS_WIDEN_DISCOVERY=true env var.
    """
    if not _is_widen_discovery_enabled():
        return {"candidate_trial_ids": [], "total_candidates": 0, "provenance": {"source": "ddr_discovery_disabled"}}

    try:
        db_conn = get_db_connections()
        conn = db_conn.get_sqlite_connection()
        if not conn:
            return {"candidate_trial_ids": [], "total_candidates": 0, "provenance": {"source": "ddr_discovery", "error": "connection_failed"}}

        cur = conn.cursor()

        # Detect available columns
        try:
            _cols_cur = conn.cursor()
            _cols_cur.execute("PRAGMA table_info(trials)")
            _available_cols = {row[1] for row in _cols_cur.fetchall()}
        except Exception:
            _available_cols = {"id", "title", "moa_tags"}

        has_full_schema = "interventions_json" in _available_cols and "conditions" in _available_cols and "status" in _available_cols
        
        like_clauses = []
        params = []
        
        if has_full_schema:
            # Build OR clauses for DDR keywords across interventions and title
            for kw in DDR_DRUG_KEYWORDS:
                like_clauses.append("lower(coalesce(interventions_json,'') || ' ' || coalesce(title,'')) LIKE ?")
                params.append(f"%{kw}%")
            keyword_filter = " OR ".join(like_clauses)

            # Build exclusion clauses — block non-HGSOC indication contamination
            excl_clauses = []
            for term in HGSOC_EXCLUSION_TERMS:
                excl_clauses.append("lower(coalesce(conditions,'')) NOT LIKE ?")
                params.append(f"%{term}%")
            exclusion_filter = " AND ".join(excl_clauses)

            query = f"""
            SELECT id FROM trials
            WHERE ({keyword_filter})
            AND (
                lower(coalesce(status,'')) LIKE '%recruiting%'
                OR lower(coalesce(status,'')) LIKE '%active%'
            )
            AND ({exclusion_filter})
            LIMIT ?
            """
        else:
            # Minimal Schema support
            for kw in DDR_DRUG_KEYWORDS:
                like_clauses.append("lower(coalesce(title,'') || ' ' || coalesce(moa_tags,'')) LIKE ?")
                params.append(f"%{kw}%")
            keyword_filter = " OR ".join(like_clauses)
            
            query = f"""
            SELECT id FROM trials
            WHERE ({keyword_filter})
            LIMIT ?
            """
            
        params.append(max_candidates)

        cur.execute(query, params)
        rows = cur.fetchall()
        candidate_ids = [row['id'] for row in rows]

        logger.info(f"🔬 DDR widened discovery: {len(candidate_ids)} candidates found")
        return {
            "candidate_trial_ids": candidate_ids,
            "total_candidates": len(candidate_ids),
            "provenance": {
                "source": "ddr_drug_keyword_discovery",
                "count": len(candidate_ids),
                "keywords_used": len(DDR_DRUG_KEYWORDS),
                "exclusion_terms": len(HGSOC_EXCLUSION_TERMS),
            }
        }
    except Exception as e:
        logger.error(f"❌ DDR discovery failed: {e}", exc_info=True)
        return {"candidate_trial_ids": [], "total_candidates": 0, "provenance": {"source": "ddr_discovery", "error": str(e)}}


def fetch_pinned_from_ctgov(nct_ids: List[str]) -> List[Dict[str, Any]]:
    """
    Option A fallback: Fetch trial data from ClinicalTrials.gov API v2
    for pinned NCTs that are NOT in the local SQLite DB.
    Returns list of trial dicts in the same shape as enrich_sqlite_candidates output.
    """
    if not nct_ids:
        return []

    fetched = []
    for nct_id in nct_ids:
        try:
            import httpx
            url = f"https://clinicaltrials.gov/api/v2/studies/{nct_id}"
            resp = httpx.get(url, timeout=10.0)
            if resp.status_code != 200:
                logger.warning(f"⚠️ ClinicalTrials.gov returned {resp.status_code} for {nct_id}")
                continue

            data = resp.json()
            proto = data.get("protocolSection", {})
            ident = proto.get("identificationModule", {})
            status_mod = proto.get("statusModule", {})
            design = proto.get("designModule", {})
            cond_mod = proto.get("conditionsModule", {})
            arms_mod = proto.get("armsInterventionsModule", {})

            interventions = []
            for arm_int in (arms_mod.get("interventions") or []):
                interventions.append({
                    "type": arm_int.get("type", ""),
                    "name": arm_int.get("name", ""),
                    "description": arm_int.get("description", ""),
                })

            fetched.append({
                "nct_id": nct_id,
                "title": ident.get("officialTitle") or ident.get("briefTitle") or "Unknown",
                "status": status_mod.get("overallStatus", "Unknown"),
                "phase": ", ".join(design.get("phases", ["Unknown"])),
                "conditions": ", ".join(cond_mod.get("conditions", [])),
                "interventions": interventions,
                "locations": [],
                "eligibility": "",
                "inclusion_criteria": "",
                "summary": proto.get("descriptionModule", {}).get("briefSummary", ""),
                "source": "ctgov_api_v2",
                "inclusion_reason": "pinned",
            })
            logger.info(f"📌 Fetched pinned trial {nct_id} from ClinicalTrials.gov")

        except Exception as e:
            logger.warning(f"⚠️ Failed to fetch {nct_id} from ClinicalTrials.gov: {e}")

    return fetched


def discover_ayesha_candidates(
    location_state: Optional[str] = None,
    max_candidates: int = 200
) -> Dict[str, Any]:
    """
    Query the local SQLite database for relevant trials.
    
    Strategy:
    1. Filter by Condition (Ovarian/Fallopian/Peritoneal).
    2. Filter by Status (Recruiting/Active).
    3. Order by Phase (3 > 2 > 1).
    4. (Option A) Union pinned NCT IDs from AYESHA_TRIALS_PINNED_NCTS.
    5. (Option B) Union DDR drug keyword matches from AYESHA_TRIALS_WIDEN_DISCOVERY.
    
    Args:
        location_state: Optional state code (e.g., 'NY').
        max_candidates: Limit on returned results.
        
    Returns:
        Dict containing list of candidate NCT IDs and provenance metadata.
    """
    try:
        db_conn = get_db_connections()
        conn = db_conn.get_sqlite_connection()
        
        if not conn:
            logger.error("❌ SQLite connection unavailable in discover_ayesha_candidates")
            return {
                "candidate_trial_ids": [],
                "total_candidates": 0,
                "provenance": {"source": "sqlite", "error": "connection_failed"}
            }
        
        cur = conn.cursor()
        
        # ── Source of truth: SQL VIEWs (see scripts/create_views.sql) ──
        # Primary: v_discovery_all_active (RECRUITING + ACTIVE_NOT_RECRUITING + NOT_YET_RECRUITING)
        # This enables the frontend recruiting/non-recruiting toggle.
        # Fallback: inline query for backwards compatibility
        try:
            query = """
            SELECT id FROM v_discovery_all_active
            ORDER BY 
              CASE WHEN upper(coalesce(status,'')) = 'RECRUITING' THEN 0 ELSE 1 END,
              CASE
                WHEN lower(coalesce(phases,'')) LIKE '%phase3%' OR lower(coalesce(phases,'')) LIKE '%phase 3%' THEN 0
                WHEN lower(coalesce(phases,'')) LIKE '%phase2%' OR lower(coalesce(phases,'')) LIKE '%phase 2%' THEN 1
                ELSE 2
              END
            LIMIT ?
            """
            cur.execute(query, (max_candidates,))
            logger.info("✅ Discovery using v_discovery_all_active VIEW")
        except Exception as view_err:
            logger.warning(f"⚠️ VIEW not available ({view_err}), falling back to inline query")
            # Detect available columns to handle both full and minimal schemas
            try:
                _cols_cur = conn.cursor()
                _cols_cur.execute("PRAGMA table_info(trials)")
                _available_cols = {row[1] for row in _cols_cur.fetchall()}
            except Exception:
                _available_cols = {"id", "title", "moa_tags"}

            has_full_schema = "conditions" in _available_cols and "status" in _available_cols

            if has_full_schema:
                # Full schema: use rich conditions/status/phases filtering
                excl_sql = " ".join(
                    [f"AND lower(coalesce(conditions,'')) NOT LIKE '%{term}%'" for term in HGSOC_EXCLUSION_TERMS]
                )
                query = f"""
                SELECT id FROM trials
                WHERE (
                  (lower(coalesce(conditions,'')) LIKE '%ovarian%'
                   AND lower(coalesce(conditions,'')) NOT LIKE '%polycystic%'
                   AND lower(coalesce(conditions,'')) NOT LIKE '%insufficiency%')
                  OR lower(coalesce(conditions,'')) LIKE '%fallopian%'
                  OR lower(coalesce(conditions,'')) LIKE '%peritoneal%'
                  OR lower(coalesce(title,'')) LIKE '%ovarian cancer%'
                  OR lower(coalesce(title,'')) LIKE '%high grade serous%'
                )
                AND (
                  lower(coalesce(conditions,'')) NOT LIKE '%infertility%'
                  AND lower(coalesce(conditions,'')) NOT LIKE '%endometrial%'
                  AND lower(coalesce(conditions,'')) NOT LIKE '%cervical%'
                  AND lower(coalesce(title,'')) NOT LIKE '%polycystic%'
                )
                {excl_sql}
                AND (
                  lower(coalesce(status,'')) LIKE '%recruiting%'
                  OR lower(coalesce(status,'')) LIKE '%active%'
                )
                ORDER BY 
                  CASE WHEN lower(coalesce(status,'')) LIKE '%recruiting%' THEN 0 ELSE 1 END,
                  CASE WHEN lower(coalesce(phases,'')) LIKE '%phase 3%' THEN 0
                       WHEN lower(coalesce(phases,'')) LIKE '%phase 2%' THEN 1
                       ELSE 2 END
                LIMIT ?
                """
            else:
                # Minimal schema (id, title, moa_tags): filter by title only
                # Pinned NCTs (appended below) guarantee the highest-evidence trials
                logger.warning(
                    f"⚠️ Minimal schema detected ({_available_cols}). "
                    "Using title-only discovery — run seed_trials_table.py to hydrate full schema."
                )
                query = """
                SELECT id FROM trials
                WHERE (
                  lower(coalesce(title,'')) LIKE '%ovarian%'
                  OR lower(coalesce(title,'')) LIKE '%fallopian%'
                  OR lower(coalesce(title,'')) LIKE '%peritoneal%'
                  OR lower(coalesce(title,'')) LIKE '%high grade serous%'
                  OR lower(coalesce(title,'')) LIKE '%hgsoc%'
                )
                AND lower(coalesce(title,'')) NOT LIKE '%polycystic%'
                LIMIT ?
                """
            cur.execute(query, (max_candidates,))
        rows = cur.fetchall()
        
        candidate_ids = [row['id'] for row in rows]
        seen: Set[str] = set(candidate_ids)
        
        # ── Option A: Union pinned NCT IDs ──
        pinned_ids = get_pinned_trial_ids()
        pinned_added = []
        for nct in pinned_ids:
            if nct not in seen:
                candidate_ids.append(nct)
                seen.add(nct)
                pinned_added.append(nct)
        if pinned_added:
            logger.info(f"📌 Pinned {len(pinned_added)} trial(s) into discovery: {pinned_added}")

        # ── Option B: Union DDR drug keyword candidates ──
        ddr_result = discover_ddr_combo_candidates(max_candidates=400)
        ddr_added = []
        for nct in ddr_result.get("candidate_trial_ids", []):
            if nct not in seen:
                candidate_ids.append(nct)
                seen.add(nct)
                ddr_added.append(nct)
        if ddr_added:
            logger.info(f"🔬 Widened discovery added {len(ddr_added)} DDR combo trial(s)")
        
        # Cap total to prevent performance issues
        candidate_ids = candidate_ids[:max(max_candidates, 700)]
        
        logger.info(f"✅ Discovered {len(candidate_ids)} candidates from SQLite (limit={max_candidates}, pinned={len(pinned_added)}, ddr={len(ddr_added)})")
        
        return {
            "candidate_trial_ids": candidate_ids,
            "total_candidates": len(candidate_ids),
            "provenance": {
                "source": "sqlite_clinical_trials_db",
                "count": len(candidate_ids),
                "query_type": "ovarian_recruiting_prioritized",
                "pinned_ncts": pinned_added,
                "ddr_widened_ncts": ddr_added,
            }
        }
        
    except Exception as e:
        logger.error(f"❌ Discovery query failed: {e}", exc_info=True)
        return {
            "candidate_trial_ids": [],
            "total_candidates": 0,
            "provenance": {"source": "sqlite", "error": str(e)}
        }

def enrich_sqlite_candidates(candidate_ids: List[str], max_trials: int = 100) -> List[Dict[str, Any]]:
    """
    Fetch full trial details for a list of NCT IDs.
    """
    if not candidate_ids:
        return []
        
    try:
        db_conn = get_db_connections()
        conn = db_conn.get_sqlite_connection()
        if not conn:
            return []
            
        cur = conn.cursor()
        
        # Batch query — detect available columns for schema resilience
        target_ids = list(candidate_ids)[:max_trials]
        placeholders = ','.join(['?'] * len(target_ids))

        # Check schema
        try:
            _info_cur = conn.cursor()
            _info_cur.execute("PRAGMA table_info(trials)")
            _available_cols = {row[1] for row in _info_cur.fetchall()}
        except Exception:
            _available_cols = {"id", "title", "moa_tags"}

        # Full schema columns we'd like to have
        _full_cols = ["id", "title", "status", "phases", "conditions", "interventions_json",
                      "locations_full_json", "inclusion_criteria", "summary", "moa_tags", "moa_tag_version"]
        # Only select columns that exist
        _select_cols = [c for c in _full_cols if c in _available_cols]
        if "id" not in _select_cols:
            _select_cols.insert(0, "id")
        if "title" not in _select_cols:
            _select_cols.append("title")

        select_clause = ", ".join(_select_cols)
        query = f"SELECT {select_clause} FROM trials WHERE id IN ({placeholders})"

        cur.execute(query, target_ids)
        rows = cur.fetchall()
        
        enriched_trials = []
        for row in rows:
            # Safe accessor: returns None for missing columns
            def _col(name, default=None):
                try:
                    return row[name]
                except (IndexError, KeyError):
                    return default

            # Parse JSON fields safely
            interventions = []
            raw_intv = _col('interventions_json')
            if raw_intv:
                try:
                    loaded = json.loads(raw_intv)
                    interventions = loaded if isinstance(loaded, list) else []
                except:
                    interventions = []
            
            locations = []
            raw_loc = _col('locations_full_json')
            if raw_loc:
                try:
                    loaded = json.loads(raw_loc)
                    locations = loaded if isinstance(loaded, list) else []
                except:
                    locations = []

            # Parse moa_tags (comma-separated string → list)
            raw_moa = _col('moa_tags')
            moa_tags_list = [t.strip() for t in raw_moa.split(',')] if raw_moa else []

            enriched_trials.append({
                "nct_id": _col('id'),
                "title": _col('title') or "Unknown",
                "status": _col('status') or "Unknown",
                "phase": _col('phases') or "Unknown",
                "conditions": _col('conditions') or "Ovarian Cancer",
                "interventions": interventions,
                "locations": locations,
                "eligibility": _col('inclusion_criteria') or "",
                "inclusion_criteria": _col('inclusion_criteria') or "",
                "summary": _col('summary') or "",
                "moa_tags": moa_tags_list,
                "moa_tag_version": _col('moa_tag_version'),
                "source": "sqlite_db"
            })
            
        return enriched_trials
            
    except Exception as e:
        logger.error(f"❌ Enrichment failed: {e}")
        return []
