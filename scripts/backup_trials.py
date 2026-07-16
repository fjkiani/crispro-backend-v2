import sqlite3
import json
import os
from datetime import datetime

DB_PATH = 'data/clinical_trials.db'
BACKUP_DIR = 'data/backups'
BACKUP_FILE = f'{BACKUP_DIR}/trials_v1_backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json'

def backup_trials():
    if not os.path.exists(DB_PATH):
        print(f"❌ Database not found at {DB_PATH}")
        return

    os.makedirs(BACKUP_DIR, exist_ok=True)
    
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row # Access columns by name
    cur = conn.cursor()
    
    print(f"Reading all trials from {DB_PATH}...")
    try:
        cur.execute("SELECT * FROM trials")
        rows = cur.fetchall()
        
        trials = [dict(row) for row in rows]
        
        print(f"Found {len(trials)} trials.")
        
        with open(BACKUP_FILE, 'w') as f:
            json.dump(trials, f, indent=2)
            
        print(f"✅ Backup successful! Saved to: {BACKUP_FILE}")
        print(f"   (Size: {len(trials)} records)")
        
    except Exception as e:
        print(f"❌ Backup failed: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    backup_trials()
