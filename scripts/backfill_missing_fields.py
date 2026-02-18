"""
🔱 Operation TRIAL-HARDEN — Backfill Missing Fields v2
Patches missing fields for trials already in DB by fetching from CT.gov API.
Now covers: interventions_json, summary, phases, locations_full_json,
            primary_endpoint, inclusion_criteria_full.
"""
import sqlite3
import json
import time
import sys

DB_PATH = "data/clinical_trials.db"


def main():
    print("🔧 Operation TRIAL-HARDEN: Backfill Missing Fields v2")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Fields to check and their CT.gov API mappings
    fields_config = [
        {
            "column": "interventions_json",
            "condition": "(interventions_json IS NULL OR interventions_json = '' OR interventions_json = '[]')",
        },
        {
            "column": "summary",
            "condition": "(summary IS NULL OR summary = '')",
        },
        {
            "column": "phases",
            "condition": "(phases IS NULL OR phases = '')",
        },
        {
            "column": "primary_endpoint",
            "condition": "(primary_endpoint IS NULL OR primary_endpoint = '')",
        },
        {
            "column": "inclusion_criteria_full",
            "condition": "(inclusion_criteria_full IS NULL OR inclusion_criteria_full = '')",
        },
    ]

    # Identify trials missing ANY core field
    conditions = " OR ".join([f["condition"] for f in fields_config])
    cur = conn.cursor()
    cur.execute(f"SELECT id FROM trials WHERE {conditions}")
    nct_ids = [row['id'] for row in cur.fetchall()]

    print(f"  📊 Found {len(nct_ids)} trials with at least one missing field")

    if not nct_ids:
        print("  ✅ All fields populated. Nothing to do.")
        conn.close()
        return

    # Import httpx for API calls
    try:
        import httpx
    except ImportError:
        print("  ❌ httpx not installed. Run: pip install httpx")
        sys.exit(1)

    patched = 0
    errors = 0
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    for i, nct_id in enumerate(nct_ids):
        try:
            time.sleep(0.35)  # Rate limit: ~3 req/sec
            resp = httpx.get(
                f"https://clinicaltrials.gov/api/v2/studies/{nct_id}",
                params={"format": "json"},
                timeout=15.0
            )

            if resp.status_code == 429:
                print(f"  ⚠️ Rate limited at {nct_id}. Waiting 5s...")
                time.sleep(5)
                continue

            if resp.status_code != 200:
                continue

            data = resp.json()
            proto = data.get("protocolSection", {})

            # Extract all fields
            updates = {}

            # interventions_json
            arms_intv = proto.get("armsInterventionsModule", {})
            interventions = arms_intv.get("interventions", [])
            if interventions:
                intv_names = [iv.get("name", "") for iv in interventions if iv.get("name")]
                if intv_names:
                    updates["interventions_json"] = json.dumps(intv_names)

            # summary
            desc = proto.get("descriptionModule", {})
            brief = desc.get("briefSummary", "")
            if brief:
                updates["summary"] = brief

            # phases
            design = proto.get("designModule", {})
            phases_list = design.get("phases", [])
            if phases_list:
                updates["phases"] = ",".join(phases_list)

            # primary_endpoint
            outcomes = proto.get("outcomesModule", {})
            primary = outcomes.get("primaryOutcomes", [])
            if primary:
                endpoint = primary[0].get("measure", "")
                if endpoint:
                    updates["primary_endpoint"] = endpoint

            # inclusion_criteria_full
            eligibility = proto.get("eligibilityModule", {})
            criteria_text = eligibility.get("eligibilityCriteria", "")
            if criteria_text:
                updates["inclusion_criteria_full"] = criteria_text

            # locations_full_json
            contacts_locs = proto.get("contactsLocationsModule", {})
            locations = contacts_locs.get("locations", [])
            if locations:
                updates["locations_full_json"] = json.dumps(locations)

            # Only update fields that are currently missing
            if updates:
                set_clauses = []
                values = []
                cur_check = conn.cursor()
                cur_check.execute(f"SELECT * FROM trials WHERE id = ?", (nct_id,))
                existing = dict(cur_check.fetchone())

                for col, val in updates.items():
                    current = existing.get(col)
                    if not current or current in ('', '[]'):
                        set_clauses.append(f"{col} = ?")
                        values.append(val)

                if set_clauses:
                    set_clauses.append("last_refreshed_at = ?")
                    values.append(now)
                    values.append(nct_id)
                    sql = f"UPDATE trials SET {', '.join(set_clauses)} WHERE id = ?"
                    conn.execute(sql, values)
                    patched += 1

        except Exception as e:
            errors += 1
            if errors <= 3:
                print(f"  ⚠️ {nct_id}: {e}")

        if (i + 1) % 50 == 0:
            conn.commit()
            print(f"  ... {i+1}/{len(nct_ids)} processed ({patched} patched)")

    conn.commit()
    conn.close()
    print(f"\n  💾 Patched {patched}/{len(nct_ids)} trials ({errors} errors)")

    # Post-check
    conn2 = sqlite3.connect(DB_PATH)
    cur2 = conn2.cursor()
    for f in fields_config:
        cur2.execute(f"SELECT COUNT(*) FROM trials WHERE {f['condition']}")
        remaining = cur2.fetchone()[0]
        print(f"  📊 Remaining gaps in {f['column']}: {remaining}")
    conn2.close()


if __name__ == "__main__":
    main()
