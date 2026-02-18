import sys
import os
import sqlite3

# Add project root to path
sys.path.append(os.getcwd())

from api.routers.ayesha_trials.discovery import discover_ayesha_candidates
from api.services.database_connections import get_db_connections

def check_leakage():
    print("🔍 AUDIT: Checking for Trial Leakage in `discover_ayesha_candidates`...")
    
    # Run the actual discovery function
    result = discover_ayesha_candidates(max_candidates=1000)
    candidate_ids = result.get("candidate_trial_ids", [])
    
    print(f"👉 Found {len(candidate_ids)} candidates using Strict Mode.")
    
    if not candidate_ids:
        print("⚠️ No candidates found. DB might be empty or query too strict.")
        return

    # Check for leakage using the SAME database connection
    db_conn = get_db_connections()
    conn = db_conn.get_sqlite_connection()
    conn.row_factory = sqlite3.Row # Enable dictionary-like access to rows
    cur = conn.cursor()
    
    # get conditions for these ids
    placeholders = ','.join(['?'] * len(candidate_ids))
    cur.execute(f"SELECT id, conditions, title FROM trials WHERE id IN ({placeholders})", candidate_ids)
    rows = cur.fetchall()
    
    leakage_terms = ["polycystic", "infertility", "endometrial", "cervical", "uterine"]
    leaked_trials = []
    
    for row in rows:
        cond = (row['conditions'] or "").lower()
        title = (row['title'] or "").lower()
        
        # Check if any leakage term is present AND "ovarian" is NOT the primary context (simple heuristic)
        # Actually, if we found it, it PASSED the strict query. 
        # So we just want to see if any strictly "bad" terms are present without "ovarian" context?
        # The strict query allows "endometrial" only if strictly excluded.
        # Let's just print what matched "polycystic"
        
        for term in leakage_terms:
            if term in cond and "ovarian" not in cond and "high grade" not in cond:
                 leaked_trials.append(f"{row['id']}: {row['title']} ({row['conditions']})")
            elif term in cond:
                 # It has the term, but also has "ovarian". 
                 # The detailed query excludes "endometrial" even if "ovarian" is present? 
                 # No, the query is: (Likely Ovarian) AND (Not Endometrial).
                 # So if a trial has "Ovarian Cancer, Endometrial Cancer", it will be EXCLUDED.
                 # This is INTENTIONAL for Phase 1 to be strict.
                 if term == "endometrial" or term == "polycystic":
                     leaked_trials.append(f"{row['id']} [MIXED/STRICT_VIOLATION]: {row['title']} ({row['conditions']})")

    if leaked_trials:
        print(f"❌ LEAKAGE DETECTED: {len(leaked_trials)} trials found with forbidden terms:")
        for t in leaked_trials[:10]:
            print(f"  - {t}")
        if len(leaked_trials) > 10: print("  ... and more.")
    else:
        print("✅ NO LEAKAGE DETECTED. Strict filters are working.")
        print("   (Checked against: polycystic, infertility, endometrial, cervical)")

if __name__ == "__main__":
    check_leakage()
