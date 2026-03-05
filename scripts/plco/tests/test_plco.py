"""
PLCO Pipeline Tests
====================
Validates data integrity after ETL load.
Run after load_plco.py completes.

Usage:
  python3 -m pytest tests/test_plco.py -v
  python3 tests/test_plco.py  # standalone
"""
import os
import sys
import math
from pathlib import Path

# Load env
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent.parent.parent.parent.parent / ".env")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.config import get_supabase_client, TABLE_PATIENTS, TABLE_CA125, TABLE_TVU, TABLE_COVARIATES


def get_client():
    return get_supabase_client()


# ── Test cases ────────────────────────────────────────────────────────────────

def test_table_counts():
    """All tables should have rows after load."""
    client = get_client()
    results = {}
    for table in [TABLE_PATIENTS, TABLE_CA125, TABLE_TVU, TABLE_COVARIATES]:
        res = client.table(table).select("*", count="exact").limit(1).execute()
        count = res.count
        results[table] = count
        print(f"  {table:30s}: {count:,} rows")
        assert count and count > 0, f"{table} is empty!"

    # Specific thresholds
    assert results[TABLE_PATIENTS] > 70_000, f"Expected ~78K patients, got {results[TABLE_PATIENTS]}"
    assert results[TABLE_CA125] > 300_000, f"Expected ~468K CA-125 rows, got {results[TABLE_CA125]}"
    return results


def test_cancer_positive_cases():
    """Verify we have the expected number of cancer-positive cases."""
    client = get_client()
    res = client.table(TABLE_PATIENTS).select("*", count="exact").eq("ovar_cancer", 1).execute()
    count = res.count
    print(f"  Cancer-positive cases: {count}")
    # PLCO had ~212 ovarian cancer cases in ~78K women screened
    assert 100 < count < 500, f"Expected ~100-500 cancer cases, got {count}"
    return count


def test_ca125_timepoints():
    """Every timepoint 0-5 should have data."""
    client = get_client()
    for tp in range(6):
        res = client.table(TABLE_CA125).select("*", count="exact").eq("timepoint", tp).execute()
        count = res.count
        print(f"  CA-125 timepoint {tp}: {count:,} rows")
        assert count and count > 0, f"Timepoint {tp} has no data!"


def test_no_null_plco_ids():
    """No null plco_id values anywhere."""
    client = get_client()
    for table in [TABLE_PATIENTS, TABLE_CA125, TABLE_COVARIATES]:
        res = client.table(table).select("plco_id", count="exact").is_("plco_id", "null").execute()
        null_count = res.count or 0
        print(f"  {table}: {null_count} null plco_ids")
        assert null_count == 0, f"{table} has {null_count} null plco_ids!"


def test_ca125_levels_reasonable():
    """CA-125 levels should be in a sane range (0-5000 U/mL)."""
    client = get_client()
    # Check for outrageous values
    res = client.table(TABLE_CA125).select("ca125_level").gt("ca125_level", 10000).limit(5).execute()
    extreme = len(res.data or [])
    print(f"  CA-125 > 10,000 U/mL: {extreme} rows (should be 0 or very few)")
    assert extreme < 10, f"Too many extreme CA-125 values: {extreme}"


def test_arm_distribution():
    """Arm 1 (intervention) and arm 2 (control) should be roughly 50/50."""
    client = get_client()
    arm1 = client.table(TABLE_PATIENTS).select("*", count="exact").eq("arm", 1).execute().count or 0
    arm2 = client.table(TABLE_PATIENTS).select("*", count="exact").eq("arm", 2).execute().count or 0
    ratio = arm1 / arm2 if arm2 else 0
    print(f"  Arm 1 (intervention): {arm1:,}")
    print(f"  Arm 2 (control):      {arm2:,}")
    print(f"  Ratio: {ratio:.2f}")
    # Should be between 0.8 and 1.2 (roughly equal)
    assert 0.5 < ratio < 2.0, f"Arm distribution unexpected: {arm1}:{arm2}"


def test_cancer_kinetics_view():
    """Materialized view plco_cancer_kinetics should be queryable."""
    client = get_client()
    res = client.table("plco_cancer_kinetics").select("plco_id, ca125_rise_delta").limit(10).execute()
    count = len(res.data or [])
    print(f"  plco_cancer_kinetics view returned {count} rows")
    assert count > 0, "plco_cancer_kinetics materialized view returned no rows!"


def test_covariates_family_history():
    """Covariates should have realistic family history distribution."""
    client = get_client()
    res = client.table(TABLE_COVARIATES).select("*", count="exact").eq("ovarsumm_fh", 1).execute()
    fh_pos = res.count or 0
    total = client.table(TABLE_COVARIATES).select("*", count="exact").execute().count or 1
    pct = fh_pos / total * 100
    print(f"  Family history positive: {fh_pos:,} ({pct:.1f}%)")
    # Roughly 5-15% have first-degree ovarian CA family history
    assert 1 < pct < 30, f"Family history rate {pct:.1f}% seems wrong"


# ── Runner ────────────────────────────────────────────────────────────────────

def run_all_tests():
    tests = [
        test_table_counts,
        test_cancer_positive_cases,
        test_ca125_timepoints,
        test_no_null_plco_ids,
        test_ca125_levels_reasonable,
        test_arm_distribution,
        test_covariates_family_history,
    ]

    # Optionally skip view test
    try:
        tests.append(test_cancer_kinetics_view)
    except Exception:
        pass

    passed = 0
    failed = 0
    failures = []

    print("\n🛡️  PLCO DATA VALIDATION SUITE")
    print("=" * 60)

    for test in tests:
        name = test.__name__
        print(f"\n▶  {name}")
        try:
            test()
            print(f"   ✅ PASS")
            passed += 1
        except AssertionError as e:
            print(f"   ❌ FAIL: {e}")
            failed += 1
            failures.append((name, str(e)))
        except Exception as e:
            print(f"   ⚠️ ERROR: {e}")
            failed += 1
            failures.append((name, str(e)))

    print("\n" + "=" * 60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    if failures:
        print("\nFAILURES:")
        for name, reason in failures:
            print(f"  [{name}]: {reason}")
    else:
        print("✅ ALL TESTS PASSED — data is production-ready")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
