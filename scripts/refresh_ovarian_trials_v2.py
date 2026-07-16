"""
🔱 Operation TRIAL-FLOOD — Phase 1: Full Ovarian Trials Refresh
Fetches ALL recruiting + active ovarian/fallopian/peritoneal trials from CT.gov API v2.
Upserts into data/clinical_trials.db with full field coverage including summary.
"""
import os
import httpx
import sqlite3
import json
import time
import sys
from typing import List, Dict, Any, Set

# Constants
API_BASE = "https://clinicaltrials.gov/api/v2/studies"
DB_PATH = os.getenv("SQLITE_DB_PATH", "data/clinical_trials.db")
MAX_TRIALS = 1500  # CT.gov has ~1,109 active ovarian — margin for growth

# Multi-pass conditions to cover the full ovarian cancer landscape
CONDITION_QUERIES = [
    "Ovarian Cancer",
    "Fallopian Tube Cancer",
    "Peritoneal Cancer",
    "High Grade Serous Carcinoma",
]

STATUSES = "RECRUITING,ACTIVE_NOT_RECRUITING"

# Mechanism tagging keywords — matches discovery.py's MECHANISM_WIDENING_KEYWORDS
MECHANISM_KEYWORDS = {
    "PARP": ["olaparib", "niraparib", "rucaparib", "talazoparib", "veliparib", "parp"],
    "ATR": ["ceralasertib", "berzosertib", "elimusertib", "atr inhibitor"],
    "WEE1": ["adavosertib", "wee1"],
    "IO": ["pembrolizumab", "nivolumab", "atezolizumab", "durvalumab", "avelumab", "ipilimumab", "anti-pd", "checkpoint", "immunotherapy"],
    "ADC": ["mirvetuximab", "trastuzumab deruxtecan", "sacituzumab", "antibody-drug conjugate", "adc"],
    "VEGF": ["bevacizumab", "cediranib", "anti-angiogen"],
    "CAR-T": ["car-t", "car t", "chimeric antigen"],
    "PI3K": ["alpelisib", "pi3k"],
}


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_trials_page(condition: str, next_page_token: str = None) -> Dict[str, Any]:
    params = {
        "format": "json",
        "query.cond": condition,
        "filter.overallStatus": STATUSES,
        "pageSize": 50,
        "countTotal": "true",
    }
    if next_page_token:
        params["pageToken"] = next_page_token

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(API_BASE, params=params)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        print(f"❌ API Request failed for '{condition}': {e}")
        return {}


def process_trial(study: Dict[str, Any]) -> Dict[str, Any]:
    protocol = study.get("protocolSection", {})
    ident = protocol.get("identificationModule", {})
    nct_id = ident.get("nctId")
    if not nct_id:
        return None

    status_mod = protocol.get("statusModule", {})
    status = status_mod.get("overallStatus", "Unknown")

    design = protocol.get("designModule", {})
    phases = design.get("phases", [])
    phase_str = ", ".join(phases) if phases else "Not Applicable"

    cond_mod = protocol.get("conditionsModule", {})
    conditions = ", ".join(cond_mod.get("conditions", []))

    # Interventions
    arms = protocol.get("armsInterventionsModule", {})
    interventions = arms.get("interventions", [])
    intervention_names = [i.get("name") for i in interventions]

    # Locations
    contacts = protocol.get("contactsLocationsModule", {})
    locations = contacts.get("locations", [])
    parsed_locations = []
    for loc in locations:
        parsed_locations.append({
            "facility": loc.get("facility"),
            "city": loc.get("city"),
            "state": loc.get("state"),
            "zip": loc.get("zip"),
            "country": loc.get("country"),
            "status": loc.get("status")
        })

    # Eligibility
    elig_mod = protocol.get("eligibilityModule", {})
    inclusion = elig_mod.get("eligibilityCriteria", "")

    # Summary — CRITICAL: was missing before
    desc_mod = protocol.get("descriptionModule", {})
    summary = desc_mod.get("briefSummary", "")

    # Mechanism tags — scan interventions + summary for known mechanisms
    tags = set()
    search_text = " ".join(intervention_names + [summary, conditions]).lower()
    for mech, keywords in MECHANISM_KEYWORDS.items():
        if any(kw in search_text for kw in keywords):
            tags.add(mech)

    return {
        "id": nct_id,
        "title": ident.get("briefTitle") or ident.get("officialTitle"),
        "status": status,
        "phases": phase_str,
        "conditions": conditions,
        "interventions_json": json.dumps(intervention_names),
        "locations_full_json": json.dumps(parsed_locations),
        "inclusion_criteria": inclusion,
        "summary": summary,
        "mechanism_tags": json.dumps(sorted(tags)),
        "last_updated": status_mod.get("lastUpdateSubmitDate"),
    }


def update_db(trials: List[Dict[str, Any]]):
    conn = get_db_connection()
    cur = conn.cursor()

    # Ensure schema columns exist
    for col in ["last_refreshed_at", "summary", "mechanism_tags"]:
        try:
            cur.execute(f"ALTER TABLE trials ADD COLUMN {col} TEXT")
            print(f"  ✅ Added '{col}' column.")
        except sqlite3.OperationalError:
            pass

    upsert_sql = """
    INSERT INTO trials (
        id, title, status, phases, conditions,
        interventions_json, locations_full_json, inclusion_criteria,
        summary, mechanism_tags, last_refreshed_at
    ) VALUES (
        ?, ?, ?, ?, ?,
        ?, ?, ?,
        ?, ?, CURRENT_TIMESTAMP
    )
    ON CONFLICT(id) DO UPDATE SET
        title = excluded.title,
        status = excluded.status,
        phases = excluded.phases,
        conditions = excluded.conditions,
        interventions_json = excluded.interventions_json,
        locations_full_json = excluded.locations_full_json,
        inclusion_criteria = excluded.inclusion_criteria,
        summary = excluded.summary,
        mechanism_tags = excluded.mechanism_tags,
        last_refreshed_at = CURRENT_TIMESTAMP
    """

    data = []
    for t in trials:
        data.append((
            t['id'], t['title'], t['status'], t['phases'], t['conditions'],
            t['interventions_json'], t['locations_full_json'], t['inclusion_criteria'],
            t.get('summary', ''), t.get('mechanism_tags', '[]')
        ))

    try:
        cur.executemany(upsert_sql, data)
        conn.commit()
        print(f"  💾 Upserted {len(data)} trials into DB.")
    except Exception as e:
        print(f"  ❌ DB update failed: {e}")
    finally:
        conn.close()


def main():
    print("🚀 Operation TRIAL-FLOOD Phase 1: Full Ovarian Refresh")
    print(f"   Targets: {CONDITION_QUERIES}")
    print(f"   Statuses: {STATUSES}")
    print(f"   Max: {MAX_TRIALS}\n")

    all_trials: Dict[str, Dict] = {}  # Dedup by NCT ID

    for condition in CONDITION_QUERIES:
        print(f"📡 Fetching: '{condition}'...")
        next_token = None
        condition_count = 0
        total_available = "?"

        while len(all_trials) < MAX_TRIALS:
            data = fetch_trials_page(condition, next_token)

            if not data:
                break

            if total_available == "?":
                total_available = data.get("totalCount", "?")
                print(f"   CT.gov reports {total_available} total for '{condition}'")

            studies = data.get("studies", [])
            if not studies:
                break

            for study in studies:
                processed = process_trial(study)
                if processed and processed["id"] not in all_trials:
                    all_trials[processed["id"]] = processed
                    condition_count += 1

            next_token = data.get("nextPageToken")
            if not next_token:
                break

            time.sleep(0.5)  # Rate limit courtesy

        print(f"   ✅ '{condition}': {condition_count} new trials (total pool: {len(all_trials)})\n")

    print(f"✨ Total unique trials fetched: {len(all_trials)}")

    if all_trials:
        update_db(list(all_trials.values()))
    else:
        print("⚠️ No trials found.")

    # Final audit
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM trials")
    total = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM trials WHERE last_refreshed_at >= date('now')")
    refreshed_today = cur.fetchone()[0]
    conn.close()

    print(f"\n📊 DB after refresh: {total} total, {refreshed_today} refreshed today")


if __name__ == "__main__":
    main()
