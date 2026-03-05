"""
Step A — DB Schema Migration
Adds mechanism_class, trial_line_bucket, arm_investigational, arm_comparator,
surface_antigen_target, phase_numeric, hgsoc_relevance, tagged_by, tagged_at
Safe to run multiple times (checks column existence first).
"""
import sqlite3
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"

NEW_COLUMNS = [
    ("arm_investigational",   "TEXT"),
    ("arm_comparator",        "TEXT"),
    ("mechanism_class",       "TEXT"),
    ("trial_line_bucket",     "TEXT"),
    ("surface_antigen_target","TEXT"),
    ("phase_numeric",         "INTEGER"),
    ("hgsoc_relevance",       "TEXT"),
    ("tagged_by",             "TEXT"),
    ("tagged_at",             "TEXT"),
]

def migrate():
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # Get existing columns
    cur.execute("PRAGMA table_info(trials)")
    existing = {row[1] for row in cur.fetchall()}

    added = []
    for col_name, col_type in NEW_COLUMNS:
        if col_name not in existing:
            cur.execute(f"ALTER TABLE trials ADD COLUMN {col_name} {col_type}")
            added.append(col_name)
            print(f"  + Added column: {col_name} ({col_type})")
        else:
            print(f"  ✓ Already present: {col_name}")

    # Add indexes for fast lookup
    indexes = [
        ("idx_trials_mechanism_class",   "mechanism_class"),
        ("idx_trials_line_bucket",       "trial_line_bucket"),
        ("idx_trials_hgsoc_relevance",   "hgsoc_relevance"),
        ("idx_trials_surface_antigen",   "surface_antigen_target"),
        ("idx_trials_phase_numeric",     "phase_numeric"),
        ("idx_trials_tagged_by",         "tagged_by"),
    ]
    for idx_name, col in indexes:
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {idx_name} ON trials({col})"
        )
        print(f"  ✓ Index: {idx_name}")

    conn.commit()
    conn.close()
    print(f"\n✅ Migration complete. Added {len(added)} new columns.")
    return added

if __name__ == "__main__":
    print("=== DB Migration: Adding mechanism indexing columns ===")
    migrate()
