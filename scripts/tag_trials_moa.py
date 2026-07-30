"""
🔱 Operation TRIAL-HARDEN — MoA Auto-Tagging v2 (with provenance)
Deterministic regex-based MoA classification with version tracking,
ruleset hashing, and source field attribution.
"""
import sqlite3
import json
import re
import hashlib
from datetime import datetime

DB_PATH = "data/clinical_trials.db"
MOA_TAG_VERSION = "regex_v1.0.0"

# MoA classification rules: (regex_pattern, [tags])
MOA_RULES = [
    # PARP inhibitors
    (r"\b(olaparib|niraparib|rucaparib|talazoparib|veliparib|fuzuloparib|pamiparib)\b", ["parp_inhibitor", "ddr"]),
    # ATR inhibitors
    (r"\b(ceralasertib|berzosertib|elimusertib|camonsertib|gartisertib|m[- ]?4344)\b", ["atr_inhibitor", "ddr"]),
    # WEE1 inhibitors
    (r"\b(adavosertib|zn-c3|debio ?1347)\b", ["wee1_inhibitor", "ddr"]),
    # CHK1/2 inhibitors
    (r"\b(prexasertib|sra737)\b", ["chk_inhibitor", "ddr"]),
    # Checkpoint inhibitors (immunotherapy)
    (r"\b(pembrolizumab|nivolumab|atezolizumab|durvalumab|avelumab|ipilimumab|tremelimumab|dostarlimab|cemiplimab)\b", ["checkpoint_inhibitor", "immunotherapy"]),
    (r"\banti[- ]?pd[- ]?[l1]?\b", ["checkpoint_inhibitor", "immunotherapy"]),
    # Anti-angiogenic
    (r"\b(bevacizumab|avastin|cediranib|lenvatinib|pazopanib|sorafenib|sunitinib|ramucirumab)\b", ["anti_angiogenic"]),
    (r"\banti[- ]?vegf\b", ["anti_angiogenic"]),
    # Platinum-based
    (r"\b(carboplatin|cisplatin|oxaliplatin|nedaplatin)\b", ["platinum_based", "chemotherapy"]),
    # Taxanes
    (r"\b(paclitaxel|docetaxel|nab[- ]?paclitaxel|abraxane)\b", ["taxane", "chemotherapy"]),
    # Folate antagonists
    (r"\b(pemetrexed|methotrexate)\b", ["folate_antagonist", "chemotherapy"]),
    # PI3K/AKT/mTOR
    (r"\b(alpelisib|idelalisib|everolimus|temsirolimus|capivasertib)\b", ["pi3k_akt_mtor"]),
    # MEK inhibitors
    (r"\b(selumetinib|trametinib|cobimetinib|binimetinib)\b", ["mek_inhibitor"]),
    # Antibody-drug conjugates
    (r"\b(mirvetuximab|enfortumab|trastuzumab deruxtecan|sacituzumab)\b", ["adc"]),
    # CAR-T / Cell therapy
    (r"\bcar[- ]?t\b", ["cell_therapy"]),
    # Radiation
    (r"\b(radiation|radiotherapy|brachytherapy|proton therapy)\b", ["radiation"]),
]


def compute_ruleset_hash() -> str:
    """SHA256 of the rules list for reproducibility."""
    rules_str = json.dumps([(p, t) for p, t in MOA_RULES], sort_keys=True)
    return hashlib.sha256(rules_str.encode()).hexdigest()[:16]


def classify_moa(text: str) -> tuple:
    """Apply regex rules. Returns (sorted_tags, source_fields_that_matched)."""
    text_lower = text.lower()
    tags = set()
    for pattern, rule_tags in MOA_RULES:
        if re.search(pattern, text_lower):
            tags.update(rule_tags)
    return sorted(tags)


def main():
    print("🏷️  Operation TRIAL-HARDEN: MoA Tagging v2 (with provenance)")

    ruleset_hash = compute_ruleset_hash()
    print(f"  Version: {MOA_TAG_VERSION}")
    print(f"  Ruleset hash: {ruleset_hash}")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Ensure provenance columns exist
    for col in ["moa_tag_version", "moa_tag_ruleset_hash", "moa_tag_source_fields", "moa_tagged_at"]:
        try:
            cur.execute(f"ALTER TABLE trials ADD COLUMN {col} TEXT")
        except sqlite3.OperationalError:
            pass

    cur.execute("SELECT id, title, interventions_json FROM trials")
    rows = cur.fetchall()
    print(f"  Processing {len(rows)} trials...")

    tagged = 0
    tag_distribution = {}
    now = datetime.utcnow().isoformat()

    for row in rows:
        title_text = row['title'] or ''
        intv_text = ''
        source_fields = []

        if row['interventions_json']:
            try:
                intv = json.loads(row['interventions_json'])
                if isinstance(intv, list):
                    intv_text = " ".join([str(i) for i in intv])
            except:
                pass

        # Classify on each field separately to track source
        title_tags = classify_moa(title_text)
        intv_tags = classify_moa(intv_text)

        all_tags = sorted(set(title_tags + intv_tags))

        if title_tags:
            source_fields.append("title")
        if intv_tags:
            source_fields.append("interventions_json")

        source_str = "+".join(source_fields) if source_fields else "none"

        if all_tags:
            tagged += 1
            for tag in all_tags:
                tag_distribution[tag] = tag_distribution.get(tag, 0) + 1

        cur.execute("""
            UPDATE trials SET
                moa_tags = ?,
                moa_tag_version = ?,
                moa_tag_ruleset_hash = ?,
                moa_tag_source_fields = ?,
                moa_tagged_at = ?
            WHERE id = ?
        """, (json.dumps(all_tags), MOA_TAG_VERSION, ruleset_hash, source_str, now, row['id']))

    conn.commit()
    conn.close()

    print(f"\n  📊 Tagged {tagged}/{len(rows)} trials with MoA labels")
    print(f"\n  Tag distribution:")
    for tag, count in sorted(tag_distribution.items(), key=lambda x: -x[1]):
        print(f"    {tag:25s} {count:>5}")
    print(f"\n  Untagged: {len(rows) - tagged}/{len(rows)} ({100*(len(rows)-tagged)/len(rows):.1f}%)")


if __name__ == "__main__":
    main()
