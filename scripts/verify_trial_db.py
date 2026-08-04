"""
Verify Trial Database - Pipeline Audit Script
==============================================
Checks whether specific NCT IDs exist in clinical_trials.db
and outputs pipeline-relevant statistics.

Usage:
    cd oncology-coPilot/oncology-backend-minimal
    python scripts/verify_trial_db.py
"""

import sqlite3
import os
import sys
import json

# Target NCTs for audit
TARGET_NCTS = ["NCT04284969", "NCT02655016"]

# DDR drug keywords (for Option B widened discovery audit)
DDR_KEYWORDS = [
    "olaparib", "ceralasertib", "berzosertib", "elimusertib",
    "niraparib", "rucaparib", "talazoparib", "veliparib",
    "atr inhibitor", "parp inhibitor", "wee1 inhibitor",
    "adavosertib", "prexasertib"
]

def find_db():
    """Locate clinical_trials.db"""
    candidates = [
        "data/clinical_trials.db",
        "../data/clinical_trials.db",
        "clinical_trials.db",
    ]
    for path in candidates:
        if os.path.exists(path):
            return os.path.abspath(path)
    return None

def main():
    db_path = find_db()
    if not db_path:
        print("ERROR: clinical_trials.db not found")
        sys.exit(1)

    print(f"Database: {db_path}")
    print(f"Size: {os.path.getsize(db_path) / 1024 / 1024:.1f} MB")
    print("=" * 70)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # 1. Check table schema
    cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='trials'")
    schema = cur.fetchone()
    if schema:
        print(f"\nTable schema: {schema[0][:200]}...")
    else:
        print("ERROR: 'trials' table not found")
        sys.exit(1)

    # 2. Total counts
    cur.execute("SELECT COUNT(*) FROM trials")
    total = cur.fetchone()[0]
    print(f"\nTotal trials in DB: {total}")

    cur.execute("SELECT COUNT(*) FROM trials WHERE lower(coalesce(status,'')) LIKE '%recruiting%' OR lower(coalesce(status,'')) LIKE '%active%'")
    active = cur.fetchone()[0]
    print(f"Active/Recruiting: {active}")

    # Ovarian-relevant (matches discovery query)
    cur.execute("""
        SELECT COUNT(*) FROM trials 
        WHERE (
            (lower(coalesce(conditions,'')) LIKE '%ovarian%' AND lower(coalesce(conditions,'')) NOT LIKE '%polycystic%')
            OR lower(coalesce(conditions,'')) LIKE '%fallopian%'
            OR lower(coalesce(conditions,'')) LIKE '%peritoneal%'
            OR lower(coalesce(title,'')) LIKE '%ovarian cancer%'
            OR lower(coalesce(title,'')) LIKE '%high grade serous%'
        )
    """)
    ovarian = cur.fetchone()[0]
    print(f"Ovarian-relevant: {ovarian}")

    # 3. Check target NCTs
    print("\n" + "=" * 70)
    print("TARGET NCT LOOKUP")
    print("=" * 70)
    for nct_id in TARGET_NCTS:
        cur.execute("SELECT * FROM trials WHERE id = ?", (nct_id,))
        row = cur.fetchone()
        if row:
            d = dict(row)
            print(f"\n✅ FOUND: {nct_id}")
            print(f"   Title:       {d.get('title', 'N/A')[:100]}")
            print(f"   Status:      {d.get('status', 'N/A')}")
            print(f"   Phase:       {d.get('phases', 'N/A')}")
            print(f"   Conditions:  {d.get('conditions', 'N/A')[:120]}")
            interventions = d.get("interventions_json") or d.get("interventions") or "N/A"
            print(f"   Intervent.:  {str(interventions)[:120]}")
        else:
            print(f"\n❌ NOT FOUND: {nct_id}")

    # 4. DDR drug keyword scan
    print("\n" + "=" * 70)
    print("DDR DRUG KEYWORD SCAN (Option B Widened Discovery)")
    print("=" * 70)
    for keyword in DDR_KEYWORDS:
        cur.execute("""
            SELECT COUNT(*) FROM trials 
            WHERE lower(coalesce(interventions_json, '') || coalesce(title, '')) LIKE ?
        """, (f"%{keyword}%",))
        count = cur.fetchone()[0]
        if count > 0:
            print(f"  '{keyword}': {count} trials")

    # 5. MoA vectors check
    moa_path = os.path.join(os.path.dirname(db_path), "..", "api", "resources", "trial_moa_vectors.REBUILT.json")
    if not os.path.exists(moa_path):
        # Try alternate path
        for alt in ["api/resources/trial_moa_vectors.REBUILT.json", "../api/resources/trial_moa_vectors.REBUILT.json"]:
            if os.path.exists(alt):
                moa_path = alt
                break

    print("\n" + "=" * 70)
    print("MOA VECTOR STORE")
    print("=" * 70)
    if os.path.exists(moa_path):
        with open(moa_path) as f:
            moa_data = json.load(f)
        print(f"Offline MoA vectors: {len(moa_data)} trials tagged")
    else:
        print(f"File not found: {moa_path}")

    conn.close()
    print("\n✅ Audit complete.")

if __name__ == "__main__":
    main()
