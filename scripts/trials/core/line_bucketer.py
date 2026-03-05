"""
Step D — Line Bucketer
Deterministically assigns trial_line_bucket from title + conditions + eligibility text.
No LLM. Pure regex on stored text.
Buckets: frontline | maintenance | recurrent | platinum_resistant | unknown
"""
import re
import sqlite3
from pathlib import Path
from typing import Optional

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"

# ── Patterns (priority order: platinum_resistant > recurrent > maintenance > frontline) ──
LINE_PATTERNS = {
    "platinum_resistant": [
        r'platinum[.\s-]?resist',
        r'platinum[.\s-]?refract',
        r'\bPRROC\b',
        r'platinum[.\s-]?resist[.\s-]?relapsed',
        r'resistant.*ovarian',
    ],
    "recurrent": [
        r'\brecurrent\b',
        r'\brelapsed\b',
        r'second[.\s-]?line',
        r'third[.\s-]?line',
        r'fourth[.\s-]?line',
        r'\bsalvage\b',
        r'progressive.*disease',
        r'after.*prior.*therap',
        r'≥\s*[23]\s*prior',
        r'beyond.*progression',
        r'post[.\s-]?progression',
    ],
    "maintenance": [
        r'\bmaintenance\b',
        r'\bconsolidation\b',
        r'after.*complete.*response',
        r'after.*partial.*response',
        r'following.*platinum',
        r'post[.\s-]?primary.*therap',
        r'\bconcomitant.*then\b',
    ],
    "frontline": [
        r'first[.\s-]?line',
        r'\bfrontline\b',
        r'newly[.\s-]?diagnosed',
        r'\bneoadjuvant\b',
        r'\bupfront\b',
        r'treatment[.\s-]?na[ïi]ve',
        r'treatment[.\s-]?naive',
        r'initial.*treatment',
        r'primary.*surgery',
        r'interval.*debulk',
        r'FIGO.*stage.*III',
        r'FIGO.*stage.*IV',
        r'stage.*III.*IV.*debulk',
    ],
}


def bucket_from_text(title: str, conditions: str, inclusion: str) -> str:
    """
    Priority bucket assignment: platinum_resistant > recurrent > maintenance > frontline > unknown.
    """
    text = " ".join([
        (title or ""),
        (conditions or ""),
        (inclusion or "")[:500],  # Only first 500 chars of inclusion to avoid false positives
    ]).lower()

    for bucket in ["platinum_resistant", "recurrent", "maintenance", "frontline"]:
        for pattern in LINE_PATTERNS[bucket]:
            if re.search(pattern, text, re.IGNORECASE):
                return bucket

    return "unknown"


def run_line_bucketing(view_only: bool = True, limit: int = 2000):
    """Assign trial_line_bucket for all VIEW trials. Writes to DB."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    if view_only:
        cur.execute(f"""
            SELECT t.id, t.title, t.conditions, t.inclusion_criteria
            FROM trials t
            INNER JOIN v_discovery_all_active v ON t.id = v.id
            LIMIT {limit}
        """)
    else:
        cur.execute(f"""
            SELECT id, title, conditions, inclusion_criteria
            FROM trials
            LIMIT {limit}
        """)

    rows = cur.fetchall()
    print(f"Processing {len(rows)} trials for line bucketing...")

    bucket_counts = {b: 0 for b in ["frontline", "maintenance", "recurrent", "platinum_resistant", "unknown"]}
    updated = 0

    for row in rows:
        bucket = bucket_from_text(
            row["title"] or "",
            row["conditions"] or "",
            row["inclusion_criteria"] or "",
        )
        cur.execute(
            "UPDATE trials SET trial_line_bucket = ? WHERE id = ?",
            (bucket, row["id"])
        )
        bucket_counts[bucket] += 1
        updated += 1

    conn.commit()
    conn.close()

    print(f"\n✅ Line bucketing complete. Updated {updated} trials.")
    print("Bucket distribution:")
    for bucket, count in bucket_counts.items():
        pct = (count / updated * 100) if updated else 0
        print(f"  {bucket:20s}: {count:4d} ({pct:.1f}%)")

    return bucket_counts


if __name__ == "__main__":
    run_line_bucketing(view_only=True)
