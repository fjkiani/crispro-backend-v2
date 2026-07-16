"""
🔱 Operation TRIAL-FLOOD — Phase 2: DDR Cross-Cancer Fetch
Fetches PARP/ATR/WEE1 inhibitor trials across ALL cancer types from CT.gov API v2.
These are trials Ayesha might qualify for based on mechanism, not just diagnosis.
"""
import httpx
import sqlite3
import json
import time
from typing import Dict, Any, List

API_BASE = "https://clinicaltrials.gov/api/v2/studies"
DB_PATH = "data/clinical_trials.db"
MAX_TRIALS = 500

# DDR drug intervention queries — these capture cross-cancer trials
DDR_QUERIES = [
    "olaparib",
    "niraparib",
    "rucaparib",
    "talazoparib",
    "ceralasertib",
    "veliparib",
    "adavosertib",
]

STATUSES = "RECRUITING,ACTIVE_NOT_RECRUITING"


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_page(drug: str, next_token: str = None) -> Dict[str, Any]:
    params = {
        "format": "json",
        "query.intr": drug,
        "filter.overallStatus": STATUSES,
        "pageSize": 50,
        "countTotal": "true",
    }
    if next_token:
        params["pageToken"] = next_token

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(API_BASE, params=params)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        print(f"  ❌ Fetch failed for '{drug}': {e}")
        return {}


def process_trial(study: Dict[str, Any]) -> Dict[str, Any]:
    protocol = study.get("protocolSection", {})
    ident = protocol.get("identificationModule", {})
    nct_id = ident.get("nctId")
    if not nct_id:
        return None

    status_mod = protocol.get("statusModule", {})
    design = protocol.get("designModule", {})
    cond_mod = protocol.get("conditionsModule", {})
    arms = protocol.get("armsInterventionsModule", {})
    elig_mod = protocol.get("eligibilityModule", {})
    desc_mod = protocol.get("descriptionModule", {})
    contacts = protocol.get("contactsLocationsModule", {})

    interventions = arms.get("interventions", [])
    intervention_names = [i.get("name") for i in interventions]

    locations = contacts.get("locations", [])
    parsed_locations = [{
        "facility": loc.get("facility"),
        "city": loc.get("city"),
        "state": loc.get("state"),
        "zip": loc.get("zip"),
        "country": loc.get("country"),
        "status": loc.get("status"),
    } for loc in locations]

    phases = design.get("phases", [])

    return {
        "id": nct_id,
        "title": ident.get("briefTitle") or ident.get("officialTitle"),
        "status": status_mod.get("overallStatus", "Unknown"),
        "phases": ", ".join(phases) if phases else "Not Applicable",
        "conditions": ", ".join(cond_mod.get("conditions", [])),
        "interventions_json": json.dumps(intervention_names),
        "locations_full_json": json.dumps(parsed_locations),
        "inclusion_criteria": elig_mod.get("eligibilityCriteria", ""),
        "summary": desc_mod.get("briefSummary", ""),
    }


def upsert_trials(trials: List[Dict[str, Any]]):
    conn = get_db_connection()
    cur = conn.cursor()

    for col in ["last_refreshed_at", "summary"]:
        try:
            cur.execute(f"ALTER TABLE trials ADD COLUMN {col} TEXT")
        except sqlite3.OperationalError:
            pass

    upsert_sql = """
    INSERT INTO trials (
        id, title, status, phases, conditions,
        interventions_json, locations_full_json, inclusion_criteria,
        summary, last_refreshed_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(id) DO UPDATE SET
        title = excluded.title,
        status = excluded.status,
        phases = excluded.phases,
        conditions = excluded.conditions,
        interventions_json = excluded.interventions_json,
        locations_full_json = excluded.locations_full_json,
        inclusion_criteria = excluded.inclusion_criteria,
        summary = excluded.summary,
        last_refreshed_at = CURRENT_TIMESTAMP
    """

    data = [(
        t['id'], t['title'], t['status'], t['phases'], t['conditions'],
        t['interventions_json'], t['locations_full_json'], t['inclusion_criteria'],
        t.get('summary', '')
    ) for t in trials]

    cur.executemany(upsert_sql, data)
    conn.commit()
    conn.close()
    print(f"  💾 Upserted {len(data)} DDR trials.")


def main():
    print("🔬 Operation TRIAL-FLOOD Phase 2: DDR Cross-Cancer Fetch")
    all_trials: Dict[str, Dict] = {}

    for drug in DDR_QUERIES:
        print(f"\n💊 Fetching: '{drug}'...")
        next_token = None
        drug_count = 0

        while True:
            data = fetch_page(drug, next_token)
            if not data:
                break

            total = data.get("totalCount", "?")
            if drug_count == 0:
                print(f"   CT.gov: {total} trials for '{drug}'")

            studies = data.get("studies", [])
            if not studies:
                break

            for study in studies:
                processed = process_trial(study)
                if processed and processed["id"] not in all_trials:
                    all_trials[processed["id"]] = processed
                    drug_count += 1

            next_token = data.get("nextPageToken")
            if not next_token:
                break

            if len(all_trials) >= MAX_TRIALS:
                print(f"   ⚡ Hit MAX_TRIALS cap ({MAX_TRIALS})")
                break

            time.sleep(0.5)

        print(f"   ✅ '{drug}': {drug_count} new (total pool: {len(all_trials)})")

    print(f"\n✨ Total unique DDR trials: {len(all_trials)}")

    if all_trials:
        upsert_trials(list(all_trials.values()))

    # Audit
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM trials")
    print(f"📊 DB total after DDR fetch: {cur.fetchone()[0]}")
    conn.close()


if __name__ == "__main__":
    main()
