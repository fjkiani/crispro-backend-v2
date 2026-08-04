"""
Step G — Foundation Tag Orchestrator
Runs the full A-Z tagging pipeline for Ayesha ovarian cancer trials.
Priority: manual_zo_v1 > deterministic_v1 > llm_arm_aware_v1

Usage:
  python3 run_foundation_tag.py                    # Full run (deterministic only)
  python3 run_foundation_tag.py --include-llm      # Also run LLM for unmatched trials
  python3 run_foundation_tag.py --report-only      # Show coverage stats only
  python3 run_foundation_tag.py --dry-run          # Preview counts without writing
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"
VECTORS_PATH = BACKEND_ROOT / "api" / "resources" / "trial_moa_vectors.REBUILT.json"

# Add scripts to path for imports
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from migrations.M001_add_mechanism_columns import migrate
from core.arm_extractor import run_arm_extraction
from core.mechanism_map import classify_by_drug_name, get_surface_antigen, get_moa_tags, MECHANISM_CLASS_TO_TAGS
from core.line_bucketer import run_line_bucketing
from core.hgsoc_relevance import run_hgsoc_relevance_tagging
from core.phase_tagger import run_phase_tagging


def load_vectors() -> dict:
    if VECTORS_PATH.exists():
        return json.loads(VECTORS_PATH.read_text())
    return {}


def save_vectors(vectors: dict):
    VECTORS_PATH.parent.mkdir(parents=True, exist_ok=True)
    VECTORS_PATH.write_text(json.dumps(vectors, indent=2))


def run_deterministic_tagging(dry_run: bool = False) -> dict:
    """
    Step C: Run deterministic mechanism map against arm_investigational for all VIEW trials.
    Never overwrites manual_zo_v1 entries.
    Returns stats dict.
    """
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Get all VIEW trials
    cur.execute("""
        SELECT t.id, t.title, t.arm_investigational, t.mechanism_class, t.tagged_by
        FROM trials t
        INNER JOIN v_discovery_all_active v ON t.id = v.id
        WHERE t.arm_investigational IS NOT NULL AND t.arm_investigational != ''
    """)
    rows = cur.fetchall()
    print(f"\n[Step C] Running deterministic tagging on {len(rows)} VIEW trials with arm_investigational...")

    existing_vectors = load_vectors()
    new_vectors = {}
    stats = {"matched": 0, "skipped_manual": 0, "unmatched": 0, "unmatched_ncts": []}
    now = datetime.utcnow().isoformat()

    for row in rows:
        nct = row["id"]

        # Never touch manual_zo_v1
        if (row["tagged_by"] or "").startswith("manual_zo"):
            stats["skipped_manual"] += 1
            continue
        existing_entry = existing_vectors.get(nct, {})
        if (existing_entry.get("source") or "").startswith("manual_zo"):
            stats["skipped_manual"] += 1
            continue

        result = classify_by_drug_name(row["arm_investigational"] or "")

        if result:
            mechanism_class, moa_vector, matched_drug = result
            surface_antigen = get_surface_antigen(mechanism_class)
            moa_tags = get_moa_tags(mechanism_class)

            if not dry_run:
                # Update DB
                cur.execute("""
                    UPDATE trials SET
                        mechanism_class = ?,
                        surface_antigen_target = ?,
                        moa_tags = ?,
                        moa_tag_version = ?,
                        tagged_by = ?,
                        tagged_at = ?
                    WHERE id = ?
                """, (
                    mechanism_class,
                    surface_antigen[0] if surface_antigen else None,
                    json.dumps(moa_tags),
                    "deterministic_v1",
                    "deterministic_v1",
                    now,
                    nct
                ))

                # Update vector store
                new_vectors[nct] = {
                    "moa_vector": moa_vector,
                    "mechanism_class": mechanism_class,
                    "confidence": 0.95,
                    "primary_moa": mechanism_class,
                    "source": "deterministic_v1",
                    "matched_drug": matched_drug,
                    "tagged_at": now,
                    "provenance": {
                        "source": "deterministic_v1",
                        "matched_drug": matched_drug,
                        "tagged_at": now,
                    }
                }
                if surface_antigen:
                    new_vectors[nct]["surface_antigen_target"] = surface_antigen[0]
                    new_vectors[nct]["surface_antigen_prevalence_hgsoc"] = surface_antigen[1]

            stats["matched"] += 1
        else:
            stats["unmatched"] += 1
            if len(stats["unmatched_ncts"]) < 50:
                stats["unmatched_ncts"].append({
                    "nct": nct,
                    "arm": (row["arm_investigational"] or "")[:80],
                })

    if not dry_run:
        conn.commit()
        # Merge into existing vectors (never overwrite manual_zo_v1)
        for nct, entry in new_vectors.items():
            existing = existing_vectors.get(nct, {})
            if not (existing.get("source") or "").startswith("manual_zo"):
                existing_vectors[nct] = entry
        save_vectors(existing_vectors)

    conn.close()
    print(f"  ✅ Deterministic: matched={stats['matched']}, skipped_manual={stats['skipped_manual']}, unmatched={stats['unmatched']}")
    return stats


def print_coverage_report():
    """Step J: Print DB coverage stats after tagging."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM v_discovery_all_active")
    total = cur.fetchone()[0]

    stats = {}
    for col in ["mechanism_class", "trial_line_bucket", "hgsoc_relevance",
                "arm_investigational", "surface_antigen_target", "tagged_by"]:
        cur.execute(f"SELECT COUNT(*) FROM trials t INNER JOIN v_discovery_all_active v ON t.id = v.id WHERE t.{col} IS NOT NULL AND t.{col} != ''")
        stats[col] = cur.fetchone()[0]

    print(f"\n{'='*60}")
    print(f"PIPELINE COVERAGE REPORT — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"{'='*60}")
    print(f"Total trials in HGSOC VIEW:          {total}")
    for col, count in stats.items():
        pct = (count / total * 100) if total else 0
        print(f"  {col:30s}: {count:4d} ({pct:.1f}%)")

    # Breakdown by mechanism_class
    print("\nMechanism class breakdown (top 15):")
    cur.execute("""
        SELECT t.mechanism_class, COUNT(*) as n 
        FROM trials t INNER JOIN v_discovery_all_active v ON t.id = v.id
        WHERE t.mechanism_class IS NOT NULL
        GROUP BY t.mechanism_class ORDER BY n DESC LIMIT 15
    """)
    for r in cur.fetchall():
        print(f"  {(r['mechanism_class'] or 'None'):25s}: {r['n']}")

    # Line bucket breakdown
    print("\nLine bucket breakdown:")
    cur.execute("""
        SELECT t.trial_line_bucket, COUNT(*) as n 
        FROM trials t INNER JOIN v_discovery_all_active v ON t.id = v.id
        GROUP BY t.trial_line_bucket ORDER BY n DESC
    """)
    for r in cur.fetchall():
        print(f"  {(r['trial_line_bucket'] or 'None'):25s}: {r['n']}")

    # HGSOC relevance breakdown
    print("\nHGSOC relevance breakdown:")
    cur.execute("""
        SELECT t.hgsoc_relevance, COUNT(*) as n 
        FROM trials t INNER JOIN v_discovery_all_active v ON t.id = v.id
        GROUP BY t.hgsoc_relevance ORDER BY n DESC
    """)
    for r in cur.fetchall():
        print(f"  {(r['hgsoc_relevance'] or 'None'):25s}: {r['n']}")

    # Tagged_by source
    print("\nTagging source breakdown:")
    cur.execute("""
        SELECT t.tagged_by, COUNT(*) as n 
        FROM trials t INNER JOIN v_discovery_all_active v ON t.id = v.id
        GROUP BY t.tagged_by ORDER BY n DESC
    """)
    for r in cur.fetchall():
        print(f"  {(r['tagged_by'] or 'untagged'):28s}: {r['n']}")

    conn.close()


def main():
    parser = argparse.ArgumentParser(description="Ayesha Trial Pipeline Foundation Tagger")
    parser.add_argument("--include-llm", action="store_true", help="Run LLM arm-aware tagger for unmatched trials")
    parser.add_argument("--report-only", action="store_true", help="Only show coverage report")
    parser.add_argument("--dry-run", action="store_true", help="Preview counts without writing to DB")
    args = parser.parse_args()

    if args.report_only:
        print_coverage_report()
        return

    print("🔱 AYESHA TRIAL PIPELINE — FOUNDATION TAG RUN")
    print("=" * 60)
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")

    # Step A: Schema migration
    print("\n[Step A] DB Schema Migration...")
    migrate()

    # Step B: Arm extraction
    print("\n[Step B] Arm Extraction...")
    if not args.dry_run:
        run_arm_extraction(view_only=True)
    else:
        print("  (skipped in dry-run)")

    # Step C: Deterministic mechanism tagging
    det_stats = run_deterministic_tagging(dry_run=args.dry_run)

    # Step D: Line bucketing
    print("\n[Step D] Line Bucketing...")
    if not args.dry_run:
        run_line_bucketing(view_only=True)
    else:
        print("  (skipped in dry-run)")

    # Step E: HGSOC relevance
    print("\n[Step E] HGSOC Relevance Tagging...")
    if not args.dry_run:
        run_hgsoc_relevance_tagging(view_only=True)
    else:
        print("  (skipped in dry-run)")

    # Step F: Phase numeric
    print("\n[Step F] Phase Numeric Tagging...")
    if not args.dry_run:
        run_phase_tagging()
    else:
        print("  (skipped in dry-run)")

    # Step G (optional): LLM arm-aware for unmatched
    if args.include_llm and not args.dry_run:
        print("\n[Step G] LLM Arm-Aware Tagging for unmatched trials...")
        print("  ⚠️ LLM module not yet integrated — run trial_tagger separately")
        print("  Unmatched trials from deterministic step:")
        for t in det_stats.get("unmatched_ncts", [])[:20]:
            print(f"    {t['nct']}: {t['arm']}")

    # Coverage report
    if not args.dry_run:
        print_coverage_report()

    print("\n✅ Foundation tag run complete.")


if __name__ == "__main__":
    main()
