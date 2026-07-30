"""
Step B — Arm Extractor
Separates EXPERIMENTAL arm drugs from ACTIVE_COMPARATOR arms using CT.gov
arm_groups JSON. Falls back to heuristic if arm_groups unavailable.
Output writes arm_investigational and arm_comparator to DB.
"""
import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Tuple

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"

# ── Heuristic comparator drugs (standard of care in ovarian cancer) ──────────
KNOWN_COMPARATORS = {
    "carboplatin", "cisplatin", "oxaliplatin",
    "paclitaxel", "nab-paclitaxel", "docetaxel",
    "gemcitabine", "topotecan", "etoposide",
    "pegylated liposomal doxorubicin", "pld", "doxorubicin",
    "cyclophosphamide", "ifosfamide",
    "vinorelbine", "capecitabine", "pemetrexed",
    "placebo", "physician's choice", "investigator's choice",
    "best supportive care", "bsc",
}

# Known investigational drug name patterns (if arm_groups unavailable,
# anything NOT in KNOWN_COMPARATORS is assumed investigational)


def _extract_from_arm_groups(scraped_data: dict) -> Tuple[List[str], List[str], str]:
    """Parse CT.gov arm_groups to split investigational vs comparator."""
    investigational = []
    comparator = []

    arms = scraped_data.get("armsInterventionsModule", {}).get("armGroups", [])
    interventions_by_name = {}

    # Index interventions by name
    for iv in scraped_data.get("armsInterventionsModule", {}).get("interventions", []):
        name = iv.get("name", "").strip()
        if name:
            interventions_by_name[name.lower()] = name

    for arm in arms:
        arm_type = arm.get("type", "").upper()
        drug_names = arm.get("interventionNames", [])

        if arm_type == "EXPERIMENTAL":
            for d in drug_names:
                clean = d.strip()
                if clean and clean.lower() not in {iv.lower() for iv in comparator}:
                    investigational.append(clean)
        elif arm_type in ("ACTIVE_COMPARATOR", "PLACEBO_COMPARATOR", "NO_INTERVENTION"):
            for d in drug_names:
                clean = d.strip()
                if clean:
                    comparator.append(clean)

    return investigational, comparator, "arm_groups"


def _extract_from_interventions_json(interventions_json_str: str) -> Tuple[List[str], List[str], str]:
    """
    Heuristic fallback: parse interventions_json, classify by known comparator list.
    Anything not a known comparator is assumed investigational.
    """
    investigational = []
    comparator = []

    try:
        items = json.loads(interventions_json_str) if isinstance(interventions_json_str, str) else interventions_json_str
        if not isinstance(items, list):
            items = [items]

        for item in items:
            if isinstance(item, dict):
                name = item.get("name", item.get("intervention_name", "")).strip()
            elif isinstance(item, str):
                name = item.strip()
            else:
                continue

            if not name:
                continue

            name_lower = name.lower()
            is_comparator = any(comp in name_lower for comp in KNOWN_COMPARATORS)
            if is_comparator:
                comparator.append(name)
            else:
                investigational.append(name)

    except (json.JSONDecodeError, TypeError):
        pass

    return investigational, comparator, "heuristic"


def extract_arms(row: dict) -> Dict[str, str]:
    """
    Main entry point. Returns dict with arm_investigational, arm_comparator, arm_source.

    Priority:
    1. scraped_data_json → armsInterventionsModule → armGroups (most accurate)
    2. interventions_json with heuristic comparator classification
    3. Empty strings if nothing available
    """
    investigational = []
    comparator = []
    source = "none"

    # Try arm_groups first
    scraped_raw = row.get("scraped_data_json") or ""
    if scraped_raw:
        try:
            scraped = json.loads(scraped_raw) if isinstance(scraped_raw, str) else scraped_raw
            # Unwrap nested structure if needed
            if "protocolSection" in scraped:
                scraped = scraped["protocolSection"]
            inv, comp, src = _extract_from_arm_groups(scraped)
            if inv or comp:
                investigational, comparator, source = inv, comp, src
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass

    # Fallback to interventions_json heuristic
    if not investigational and not comparator:
        iv_json = row.get("interventions_json") or ""
        if iv_json:
            investigational, comparator, source = _extract_from_interventions_json(iv_json)

    # Last resort: parse flat interventions string
    if not investigational and not comparator:
        iv_text = row.get("interventions") or ""
        if iv_text:
            # Split on ; or , and heuristic-classify
            parts = [p.strip() for p in re.split(r"[;,]", iv_text) if p.strip()]
            for p in parts:
                p_lower = p.lower()
                if any(comp in p_lower for comp in KNOWN_COMPARATORS):
                    comparator.append(p)
                else:
                    investigational.append(p)
            source = "text_heuristic"

    return {
        "arm_investigational": ", ".join(investigational),
        "arm_comparator": ", ".join(comparator),
        "arm_source": source,
    }


def run_arm_extraction(view_only: bool = True, limit: int = 2000):
    """Extract arms for all VIEW trials. Writes to DB."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    if view_only:
        cur.execute(f"""
            SELECT t.id, t.title, t.interventions, t.interventions_json, t.scraped_data_json
            FROM trials t
            INNER JOIN v_discovery_all_active v ON t.id = v.id
            WHERE t.arm_investigational IS NULL OR t.arm_investigational = ''
            LIMIT {limit}
        """)
    else:
        cur.execute(f"""
            SELECT id, title, interventions, interventions_json, scraped_data_json
            FROM trials
            WHERE arm_investigational IS NULL OR arm_investigational = ''
            LIMIT {limit}
        """)

    rows = cur.fetchall()
    print(f"Processing {len(rows)} trials for arm extraction...")

    updated = 0
    for row in rows:
        row_dict = dict(row)
        arms = extract_arms(row_dict)
        cur.execute("""
            UPDATE trials
            SET arm_investigational = ?, arm_comparator = ?
            WHERE id = ?
        """, (arms["arm_investigational"], arms["arm_comparator"], row_dict["id"]))
        updated += 1

    conn.commit()
    conn.close()
    print(f"✅ Arm extraction complete. Updated {updated} trials.")
    return updated


if __name__ == "__main__":
    run_arm_extraction(view_only=True)
