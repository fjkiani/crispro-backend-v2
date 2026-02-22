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

# ─── Option A: Pinned Trial IDs ──────────────────────────────────
# Env: AYESHA_TRIALS_PINNED_NCTS=NCT04284969,NCT02655016
# Hardcoded fallback pins — high-value trials that the keyword discovery misses
# (FOLR1 ADC + cell therapy category gaps). Env var additive on top of these.
_HARDCODED_PINNED_NCTS = [
    "NCT06619236",   # Rina-S (FOLR1 ADC) Phase 3 — NY sites, RECRUITING
    "NCT05445778",   # GLORIOSA: mirvetuximab+bev maintenance — NY/NJ, RECRUITING
    "NCT06342986",   # FT536 IP NK — U Minnesota, RECRUITING (recurrent bucket)
    "NCT05239143",   # P-MUC1C-ALLO1 CAR-T — multi-US, ACTIVE (recurrent bucket)
]

def get_pinned_trial_ids() -> List[str]:
    """Return list of pinned NCT IDs. Hardcoded fallbacks + env var additive."""
    seen = set(_HARDCODED_PINNED_NCTS)
    result = list(_HARDCODED_PINNED_NCTS)
    raw = os.getenv("AYESHA_TRIALS_PINNED_NCTS", "").strip()
    if raw:
        for nct in raw.split(","):
            nct = nct.strip().upper()
            if nct and nct not in seen:
                result.append(nct)
                seen.add(nct)
    return result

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
    # FOLR1 / ADC — overexpressed ~78% HGSOC; mirvetuximab / Rina-S pipeline
    "mirvetuximab", "imgn853", "rinatabart", "rina-s",
    "folr1", "folate receptor", "elahere",
    # TROP2 ADC — expressed 60-80% HGSOC; sacituzumab / datopotamab
    "sacituzumab", "govitecan", "datopotamab", "trop2", "trop-2",
    "upifitamab",
    # Cell therapy — CAR-T / NK / allogeneic; MUC1-C / FT536
    "car-t", "car t cell", "nk cell", "natural killer cell",
    "allogeneic", "adoptive cell", "muc1", "ft536",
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

        # Build OR clauses for DDR keywords across interventions and title
        like_clauses = []
        params = []
        for kw in DDR_DRUG_KEYWORDS:
            like_clauses.append("lower(coalesce(interventions_json,'') || ' ' || coalesce(title,'')) LIKE ?")
            params.append(f"%{kw}%")

        keyword_filter = " OR ".join(like_clauses)

        query = f"""
        SELECT id FROM trials
        WHERE ({keyword_filter})
        AND (
            lower(coalesce(status,'')) LIKE '%recruiting%'
            OR lower(coalesce(status,'')) LIKE '%active%'
        )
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
            query = """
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
        
        # Batch query
        target_ids = list(candidate_ids)[:max_trials]
        placeholders = ','.join(['?'] * len(target_ids))
        
        query = f"""
            SELECT id, title, status, phases, conditions, interventions_json, 
                   locations_full_json, inclusion_criteria, summary,
                   moa_tags, moa_tag_version
            FROM trials
            WHERE id IN ({placeholders})
        """
        
        cur.execute(query, target_ids)
        rows = cur.fetchall()
        
        enriched_trials = []
        for row in rows:
            # Parse JSON fields safely
            interventions = []
            if row['interventions_json']:
                try:
                    loaded = json.loads(row['interventions_json'])
                    interventions = loaded if isinstance(loaded, list) else []
                except:
                    interventions = []
            
            locations = []
            if row['locations_full_json']:
                try:
                    loaded = json.loads(row['locations_full_json'])
                    locations = loaded if isinstance(loaded, list) else []
                except:
                    locations = []

            # Parse moa_tags (comma-separated string → list)
            raw_moa = row['moa_tags'] if 'moa_tags' in row.keys() else None
            moa_tags_list = [t.strip() for t in raw_moa.split(',')] if raw_moa else []

            enriched_trials.append({
                "nct_id": row['id'],
                "title": row['title'] or "Unknown",
                "status": row['status'] or "Unknown",
                "phase": row['phases'] or "Unknown",
                "conditions": row['conditions'] or "Ovarian Cancer",
                "interventions": interventions,
                "locations": locations,
                "eligibility": row['inclusion_criteria'] or "",
                "inclusion_criteria": row['inclusion_criteria'] or "",
                "summary": row['summary'] or "",
                "moa_tags": moa_tags_list,
                "moa_tag_version": row['moa_tag_version'] if 'moa_tag_version' in row.keys() else None,
                "source": "sqlite_db"
            })
            
        return enriched_trials
            
    except Exception as e:
        logger.error(f"❌ Enrichment failed: {e}")
        return []
