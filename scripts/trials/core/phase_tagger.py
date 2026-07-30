"""
Step F — Phase Numeric Tagger
Converts phases TEXT column to phase_numeric INTEGER for clean sorting.
PHASE3=3, PHASE2=2, PHASE1=1, PHASE2,PHASE3=2 (lower bound), etc.
"""
import re
import sqlite3
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"


def parse_phase_numeric(phases_text: str) -> int:
    if not phases_text:
        return 0
    text = phases_text.upper()
    # Find all phase numbers mentioned
    nums = re.findall(r'PHASE(\d)', text)
    if nums:
        return max(int(n) for n in nums)
    if "EARLY" in text:
        return 1
    if "NA" in text or "NOT APPLICABLE" in text:
        return 0
    return 0


def run_phase_tagging(limit: int = 5000):
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("SELECT id, phases FROM trials WHERE phase_numeric IS NULL LIMIT ?", (limit,))
    rows = cur.fetchall()
    print(f"Processing {len(rows)} trials for phase_numeric...")

    for row in rows:
        pn = parse_phase_numeric(row["phases"] or "")
        cur.execute("UPDATE trials SET phase_numeric = ? WHERE id = ?", (pn, row["id"]))

    conn.commit()
    conn.close()
    print(f"✅ Phase numeric tagging complete for {len(rows)} trials.")
    return len(rows)


if __name__ == "__main__":
    run_phase_tagging()
