"""
Step E — HGSOC Relevance Tagger
Assigns hgsoc_relevance: 'primary' | 'secondary' | 'basket'
primary:   trial explicitly targets HGSOC / high-grade serous / epithelial ovarian
secondary: ovarian cancer is mentioned but subtype not specified
basket:    solid tumors, gynecologic all-comers (ovarian is one of many)
"""
import re
import sqlite3
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"

PRIMARY_PATTERNS = [
    r'high.?grade.?serous',
    r'\bHGSOC\b',
    r'epithelial.?ovarian',
    r'fallopian.?tube',
    r'\bperitoneal\b',
    r'ovarian.*fallopian',
    r'fallopian.*ovarian',
    r'high.?grade.*ovarian',
    r'platinum.?resistant.?ovarian',
    r'platinum.?sensitive.?ovarian',
    r'serous.*carcinoma',
    r'serous.*ovarian',
]

BASKET_PATTERNS = [
    r'solid.?tumor',
    r'advanced.?solid',
    r'gynecologic.?cancer',
    r'gynecologic.?malignancy',
    r'gynecologic.?oncology',
    r'multiple.?tumor',
    r'pan.?cancer',
    r'tumor.?agnostic',
    r'any.?cancer',
]


def classify_hgsoc_relevance(title: str, conditions: str) -> str:
    text = ((title or "") + " " + (conditions or "")).lower()

    for pattern in PRIMARY_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return "primary"

    for pattern in BASKET_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return "basket"

    # Has ovarian somewhere but didn't match primary patterns
    if re.search(r'\bovarian\b', text, re.IGNORECASE):
        return "secondary"

    return "basket"


def run_hgsoc_relevance_tagging(view_only: bool = True, limit: int = 2000):
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    if view_only:
        cur.execute(f"""
            SELECT t.id, t.title, t.conditions
            FROM trials t
            INNER JOIN v_discovery_all_active v ON t.id = v.id
            LIMIT {limit}
        """)
    else:
        cur.execute(f"SELECT id, title, conditions FROM trials LIMIT {limit}")

    rows = cur.fetchall()
    print(f"Processing {len(rows)} trials for HGSOC relevance...")

    counts = {"primary": 0, "secondary": 0, "basket": 0}
    for row in rows:
        rel = classify_hgsoc_relevance(row["title"], row["conditions"])
        cur.execute("UPDATE trials SET hgsoc_relevance = ? WHERE id = ?", (rel, row["id"]))
        counts[rel] += 1

    conn.commit()
    conn.close()
    print(f"✅ HGSOC relevance done: primary={counts['primary']}, secondary={counts['secondary']}, basket={counts['basket']}")
    return counts


if __name__ == "__main__":
    run_hgsoc_relevance_tagging(view_only=True)
