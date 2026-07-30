"""
🔱 Operation TRIAL-HARDEN — Acceptance Check Script
Rerunnable audit that prints a report and exits non-zero if any check fails.
Run: python3 scripts/audit_trial_db.py
"""
import sqlite3
import sys
import json

DB_PATH = "data/clinical_trials.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def run_checks():
    conn = get_conn()
    cur = conn.cursor()
    failures = []

    print("=" * 60)
    print("🔱 TRIAL DATABASE ACCEPTANCE AUDIT")
    print("=" * 60)

    # ── 1. Coverage: Total by Status ─────────────────────────
    print("\n📊 1. Coverage by Status")
    cur.execute("SELECT status, COUNT(*) AS cnt FROM trials GROUP BY status ORDER BY cnt DESC")
    rows = cur.fetchall()
    total = 0
    for r in rows:
        print(f"    {r['status']:30s} {r['cnt']:>5}")
        total += r['cnt']
    print(f"    {'TOTAL':30s} {total:>5}")

    recruiting = sum(r['cnt'] for r in rows if r['status'] == 'RECRUITING')
    if recruiting == 0:
        failures.append("No RECRUITING trials found")

    # ── 2. Coverage: Core Fields ─────────────────────────────
    print("\n📊 2. Core Field Coverage")
    checks = [
        ("summary IS NOT NULL AND summary != ''", "With summary", 95),
        ("interventions_json IS NOT NULL AND interventions_json != '' AND interventions_json != '[]'", "With interventions_json", 90),
        ("inclusion_criteria IS NOT NULL AND inclusion_criteria != ''", "With inclusion_criteria", 80),
        ("phases IS NOT NULL AND phases != ''", "With phases", 80),
    ]
    for condition, label, threshold in checks:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM trials WHERE {condition}")
        count = cur.fetchone()['cnt']
        pct = 100 * count / total if total > 0 else 0
        status = "✅" if pct >= threshold else "❌"
        print(f"    {status} {label:30s} {count:>5} ({pct:.1f}%, threshold: {threshold}%)")
        if pct < threshold:
            failures.append(f"{label}: {pct:.1f}% < {threshold}%")

    # ── 3. Freshness ─────────────────────────────────────────
    print("\n📊 3. Freshness")
    cur.execute("SELECT COUNT(*) AS cnt FROM trials WHERE last_refreshed_at IS NULL OR last_refreshed_at < date('now', '-30 day')")
    stale = cur.fetchone()['cnt']
    cur.execute("SELECT COUNT(*) AS cnt FROM trials WHERE last_refreshed_at >= date('now')")
    fresh_today = cur.fetchone()['cnt']
    cur.execute("SELECT MAX(last_refreshed_at) AS latest FROM trials")
    latest = cur.fetchone()['latest']
    print(f"    Stale (>30d or never):  {stale}")
    print(f"    Refreshed today:        {fresh_today}")
    print(f"    Most recent refresh:    {latest}")
    if stale > 500:
        failures.append(f"Stale trials: {stale} > 500 threshold")

    # ── 4. Dedup Correctness ─────────────────────────────────
    print("\n📊 4. Deduplication")
    cur.execute("SELECT COUNT(*) - COUNT(DISTINCT id) AS dupes FROM trials")
    dupes = cur.fetchone()['dupes']
    status = "✅" if dupes == 0 else "❌"
    print(f"    {status} Duplicate NCT IDs: {dupes}")
    if dupes > 0:
        failures.append(f"Duplicate NCT IDs: {dupes}")

    # ── 5. SQL VIEW Counts ───────────────────────────────────
    print("\n📊 5. Discovery VIEWs")
    for view in ["v_discovery_recruiting", "v_discovery_all_active", "v_ddr_eligible"]:
        try:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM {view}")
            cnt = cur.fetchone()['cnt']
            print(f"    {view:30s} {cnt:>5}")
        except Exception as e:
            print(f"    ❌ {view}: {e}")
            failures.append(f"VIEW {view} missing or broken")

    # ── 6. MoA Tag Distribution ──────────────────────────────
    print("\n📊 6. MoA Tag Distribution")
    cur.execute("SELECT moa_tags FROM trials WHERE moa_tags IS NOT NULL AND moa_tags != '[]' AND moa_tags != ''")
    tag_counts = {}
    tagged_count = 0
    for row in cur.fetchall():
        try:
            tags = json.loads(row['moa_tags'])
            if tags:
                tagged_count += 1
                for t in tags:
                    tag_counts[t] = tag_counts.get(t, 0) + 1
        except:
            pass

    for tag, count in sorted(tag_counts.items(), key=lambda x: -x[1]):
        print(f"    {tag:25s} {count:>5}")

    untagged = total - tagged_count
    untagged_pct = 100 * untagged / total if total > 0 else 0
    print(f"\n    Untagged: {untagged}/{total} ({untagged_pct:.1f}%)")

    # ── 7. MoA Tag Provenance ────────────────────────────────
    print("\n📊 7. MoA Tag Provenance")
    cur.execute("SELECT moa_tag_version, COUNT(*) AS cnt FROM trials WHERE moa_tag_version IS NOT NULL GROUP BY moa_tag_version")
    rows = cur.fetchall()
    if rows:
        for r in rows:
            print(f"    Version: {r['moa_tag_version']:20s} Count: {r['cnt']}")
    else:
        print(f"    ⚠️ No provenance data yet")

    cur.execute("SELECT moa_tag_ruleset_hash FROM trials WHERE moa_tag_ruleset_hash IS NOT NULL LIMIT 1")
    row = cur.fetchone()
    if row:
        print(f"    Ruleset hash: {row['moa_tag_ruleset_hash']}")

    conn.close()

    # ── VERDICT ──────────────────────────────────────────────
    print("\n" + "=" * 60)
    if failures:
        print(f"❌ AUDIT FAILED — {len(failures)} issue(s):")
        for f in failures:
            print(f"    • {f}")
        return 1
    else:
        print("✅ ALL CHECKS PASSED")
        return 0


if __name__ == "__main__":
    sys.exit(run_checks())
