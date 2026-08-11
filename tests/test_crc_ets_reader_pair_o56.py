"""
O49 / O56 regression test: the gold KRAS stratum must serve the reader PAIR and
must never serve the withdrawn single-reader rate.

WHY THIS TEST EXISTS
--------------------
crc_ets_strata.py line 169 read s["ets30_pct"] from GOLD_KRAS_STRATUM and
returned it as benchmark_ets30_pct. That value -- 21.25 pct on n = 80 -- is
Radiologist 1 alone on Radiologist 1's own evaluable denominator. It was
withdrawn under ORDER 5 + ORDER 6 because PRIME carries no adjudicated central
read, so no protocol lookup selects a reader. The withdrawal was recorded in the
data payload for two cycles while the API kept serving the number.

THESE TESTS CAN FAIL
--------------------
Every assertion below is false against the pre-fix module. test_pre_fix_defect_
is_actually_gone is the direct regression: it reproduces the exact expression
the old code evaluated and asserts the served payload no longer equals it.
"""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from api.services.efficacy_orchestrator.crc_ets_strata import (  # noqa: E402
    GOLD,
    SINGLE_READER_NEVER_SERVED,
    WithdrawnValueServedError,
    assert_no_single_reader_scalar,
    resolve_ets_benchmark,
)

WITHDRAWN_PCT = 21.25
WITHDRAWN_N = 80
PAIRED_N = 79
R1_PCT, R1_X = 21.519, 17
R2_PCT, R2_X = 26.5823, 21
DISCORDANT_N = 10


@pytest.fixture(scope="module")
def mut():
    return resolve_ets_benchmark(kras_status="MUTANT")


def test_stratum_routes_to_gold(mut):
    assert mut["stratum"] == GOLD
    assert mut["fallback_applied"] is False
    assert mut["pooled"] is False


def test_pre_fix_defect_is_actually_gone(mut):
    """The exact key the old line 169 emitted must no longer exist."""
    assert "benchmark_ets30_pct" not in mut, (
        "benchmark_ets30_pct is back. That key carried the withdrawn "
        "single-reader 21.25 pct.")
    assert mut.get("n") != WITHDRAWN_N
    assert mut.get("ets30_pct") is None
    assert mut.get("primary_reader") is None


def test_reader_pair_is_served_with_both_rates(mut):
    readers = {r["reader"]: r for r in mut["readers"]}
    assert set(readers) == {"Radiologist 1", "Radiologist 2"}

    r1, r2 = readers["Radiologist 1"], readers["Radiologist 2"]
    assert (r1["n"], r1["n_responders_ets30"]) == (PAIRED_N, R1_X)
    assert (r2["n"], r2["n_responders_ets30"]) == (PAIRED_N, R2_X)
    assert r1["ets30_pct"] == pytest.approx(R1_PCT, abs=1e-4)
    assert r2["ets30_pct"] == pytest.approx(R2_PCT, abs=1e-4)

    # Each rate must arrive with its own interval; neither may be bare.
    for r in (r1, r2):
        assert len(r["wilson_ci95_pct"]) == 2
        assert r["wilson_ci95_pct"][0] < r["ets30_pct"] < r["wilson_ci95_pct"][1]


def test_discordance_and_envelope_are_served(mut):
    agree = mut["reader_agreement"]
    assert agree["paired_n"] == PAIRED_N
    assert agree["per_patient_discordance_n"] == DISCORDANT_N
    assert agree["adjudicated_read_exists"] is False
    # 14 both-yes + 55 both-no + 10 discordant must exhaust the paired cohort.
    assert (agree["concordant_both_ets30_yes"]
            + agree["concordant_both_ets30_no"]
            + agree["per_patient_discordance_n"]) == PAIRED_N

    lo, hi = mut["envelope_ets30_pct"]
    assert lo == pytest.approx(R1_PCT, abs=1e-4)
    assert hi == pytest.approx(R2_PCT, abs=1e-4)
    assert mut["rate_spread_pp"] == pytest.approx(hi - lo, abs=1e-3)


def test_withdrawal_record_survives_and_names_the_number(mut):
    """The withdrawn value must remain visible AS withdrawn, not deleted."""
    w = mut["single_reader_value_withdrawn"]["value_withdrawn"]
    assert w["ets30_pct"] == WITHDRAWN_PCT
    assert w["n"] == WITHDRAWN_N
    assert "ORDER 5" in mut["single_reader_value_withdrawn"]["withdrawn_under"]
    assert "WITHDRAWN" in mut["parent_level_value_status"].upper()


def test_qualifiers_travel_with_the_rate(mut):
    """The quoting rule requires these in the same object as the rate."""
    assert mut["msi_matched"] is False
    assert mut["population_unselected_for_defining_variable"] is True
    assert mut["precision_warning"]
    assert mut["quoting_rule"]


def test_guard_rejects_a_reintroduced_scalar():
    bad = {"stratum": GOLD, "benchmark_ets30_pct": WITHDRAWN_PCT}
    with pytest.raises(WithdrawnValueServedError):
        assert_no_single_reader_scalar(bad)


def test_guard_rejects_the_bare_value_smuggled_under_another_key(mut):
    bad = dict(mut)
    bad["control_arm_summary"] = {"ets30_pct": WITHDRAWN_PCT}
    with pytest.raises(WithdrawnValueServedError):
        assert_no_single_reader_scalar(bad)


def test_guard_rejects_a_single_reader_pair(mut):
    bad = dict(mut)
    pair = dict(bad["reader_pair_benchmark"])
    pair["readers"] = pair["readers"][:1]
    bad["reader_pair_benchmark"] = pair
    with pytest.raises(WithdrawnValueServedError):
        assert_no_single_reader_scalar(bad)


def test_guard_rejects_a_pair_stripped_of_its_discordance(mut):
    bad = dict(mut)
    pair = dict(bad["reader_pair_benchmark"])
    agree = dict(pair["reader_agreement"])
    agree["per_patient_discordance_n"] = None
    pair["reader_agreement"] = agree
    bad["reader_pair_benchmark"] = pair
    with pytest.raises(WithdrawnValueServedError):
        assert_no_single_reader_scalar(bad)


def test_invariant_flag_is_on():
    assert SINGLE_READER_NEVER_SERVED is True


def test_other_routes_are_untouched():
    unk = resolve_ets_benchmark(kras_status="UNKNOWN")
    assert unk["fallback_applied"] is True
    assert "benchmark_ets30_per_deposit_rows" in unk

    wt = resolve_ets_benchmark(kras_status="WILDTYPE")
    assert wt["out_of_scope"] is True
    assert wt["stratum"] is None

    junk = resolve_ets_benchmark(kras_status="banana")
    assert junk["out_of_scope"] is True
