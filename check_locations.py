import sqlite3
import json

def check_locations_quality():
    conn = sqlite3.connect('data/clinical_trials.db')
    cur = conn.cursor()
    
    # Check REFRESHED trials first
    rows = cur.execute("SELECT id, locations_full_json FROM trials WHERE last_refreshed_at IS NOT NULL LIMIT 50").fetchall()
    
    if not rows:
        print("⚠️ No refreshed trials found. Checking random...")
        rows = cur.execute("SELECT id, locations_full_json FROM trials LIMIT 50").fetchall()
    
    valid_locations = 0
    ny_locations = 0
    
    print(f"Checking {len(rows)} trials for location data...")
    
    for r in rows:
        nct_id = r[0]
        raw_loc = r[1]
        
        if not raw_loc or raw_loc == 'null':
            print(f"- {nct_id}: No location JSON")
            continue
            
        try:
            locs = json.loads(raw_loc)
            if not isinstance(locs, list):
                print(f"- {nct_id}: Invalid JSON structure")
                continue
                
            valid_locations += 1
            
            # Check for NY
            has_ny = False
            for loc in locs:
                # location struct in CT.gov v2 often needs parsing
                # Usually: {"facility": "Name", "city": "City", "state": "State", ...}
                state = loc.get("state", "")
                city = loc.get("city", "")
                if "New York" in state or "NY" in state or "New York" in city:
                    has_ny = True
                    break
            
            if has_ny:
                ny_locations += 1
                
        except Exception as e:
            print(f"- {nct_id}: Parse error {e}")
            
    print("-" * 30)
    print(f"Valid Location JSONs: {valid_locations}/{len(rows)}")
    print(f"Trials with NY sites: {ny_locations}")

if __name__ == "__main__":
    check_locations_quality()
