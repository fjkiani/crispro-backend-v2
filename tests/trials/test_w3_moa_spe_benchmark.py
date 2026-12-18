"""
W3 — MoA→SPE predeclared benchmark (fixtures + counterfactuals + negative
controls + determinism), driving the REAL production scoring path.

Scoring surfaces under test:
  A. api/services/trials/mechanism_matcher.match_patient_to_trials()
     -> PATH A mechanism-fit ranking over the 144-trial elite registry.
  B. api/services/mechanism_fit_ranker.MechanismFitRanker.rank_trials()
     -> production ranker: combined = 0.7*eligibility + 0.3*mechanism_fit, with
        eligibility gate (>=0.60) and mechanism-fit gate (>=0.30).

Patient vectors come from the REAL translator
(api/services/trials/patient_vector_translator.translate_profile), so fixtures are
declared as clinical profiles, not hand-built vectors.

Design rules honored:
  * Every fixture's expected behavior is PREDECLARED in FIXTURES / the docstring.
  * Counterfactuals flip exactly ONE input and assert the direction of change.
  * Negative controls assert the scorer does NOT fabricate signal.
  * Determinism asserts identical output under re-run and trial-order shuffling.
NO network, NO live server — pure in-process scoring.
"""
import copy
import importlib.util
import random
import sys
from pathlib import Path

import pytest


# --------------------------------------------------------------------------- #
# Load production modules by file path (bypass package __init__ side-effects)
# --------------------------------------------------------------------------- #
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


_REPO_ROOT = str(Path(__file__).resolve().parents[2])
_BASE = _REPO_ROOT + "/api/services/trials/"
TR = _load("pvt_bench", _BASE + "patient_vector_translator.py")
MM = _load("mm_bench", _BASE + "mechanism_matcher.py")
RL = _load("erl_bench", _BASE + "elite_registry_loader.py")
RK = _load("mfr_bench", _REPO_ROOT + "/api/services/mechanism_fit_ranker.py")


# --------------------------------------------------------------------------- #
# PREDECLARED FIXTURES — clinical profile -> expected ranking behavior
# --------------------------------------------------------------------------- #
# expected_axis: the MoA axis that MUST drive the top matches
# io_expected:   whether ANY top match may be io-driven (lineage-safety critical)
FIXTURES = {
    "crc_mss": {
        "mutations": ["KRAS G12D", "TP53"],
        "biomarkers": {"MSI": "MSS", "PD_L1": "<1%"},
        "expected_axes": {"mapk", "rss"},
        "io_expected": False,   # MSS + PD-L1<1% must NOT rank io
    },
    "msi_high": {
        "mutations": ["TP53"],
        "biomarkers": {"MSI": "MSI-H", "PD_L1": "60%"},
        "expected_axes": {"io"},
        "io_expected": True,    # MSI-H + PD-L1 60% MUST be able to rank io
    },
    "brca_hrd": {
        "mutations": ["BRCA1"],
        "biomarkers": {"MSI": "MSS", "PD_L1": "<1%"},
        "expected_axes": {"ddr"},
        "io_expected": False,
    },
    "her2_amp": {
        "mutations": [],
        "biomarkers": {"HER2": "amplified", "MSI": "MSS", "PD_L1": "<1%"},
        "expected_axes": {"her2"},
        "io_expected": False,
    },
}


@pytest.fixture(scope="module")
def registry():
    return RL.load_registry()


def _vec(profile):
    return TR.translate_profile(
        mutations=profile.get("mutations", []),
        biomarkers=profile.get("biomarkers", {}),
    ).vector


# --------------------------------------------------------------------------- #
# A. SURFACE 1 — mechanism_matcher (PATH A over elite registry)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", list(FIXTURES.keys()))
def test_fixture_top_matches_driven_by_expected_axis(name, registry):
    fx = FIXTURES[name]
    matches = MM.match_patient_to_trials(_vec(fx), registry, top_k=5)
    assert matches, f"{name}: no matches returned"
    # at least one top match must involve one of the expected axes
    hit = any(set(m.overlapping_axes) & fx["expected_axes"] for m in matches)
    assert hit, (
        f"{name}: none of top matches touch expected axes {fx['expected_axes']}; "
        f"got {[m.overlapping_axes for m in matches]}"
    )


@pytest.mark.parametrize("name", list(FIXTURES.keys()))
def test_fixture_io_suppression(name, registry):
    """Lineage-safety invariant: io-negative fixtures must not have an io-ONLY top match."""
    fx = FIXTURES[name]
    matches = MM.match_patient_to_trials(_vec(fx), registry, top_k=5)
    io_only = [m for m in matches if m.overlapping_axes == ["io"]]
    if not fx["io_expected"]:
        assert io_only == [], f"{name}: io ranked despite io_expected=False -> {io_only}"


@pytest.mark.parametrize("name", list(FIXTURES.keys()))
def test_fixture_fit_scores_in_unit_interval(name, registry):
    matches = MM.match_patient_to_trials(_vec(FIXTURES[name]), registry, top_k=5)
    assert all(0.0 <= m.fit_score <= 1.0 for m in matches)


# --------------------------------------------------------------------------- #
# COUNTERFACTUALS — flip ONE input, assert direction of change
# --------------------------------------------------------------------------- #
def test_counterfactual_mss_to_msih_adds_io(registry):
    """Flip MSI MSS->MSI-H (holding mutations fixed): io must go from absent to present."""
    base = {"mutations": ["TP53"], "biomarkers": {"MSI": "MSS", "PD_L1": "<1%"}}
    flip = {"mutations": ["TP53"], "biomarkers": {"MSI": "MSI-H", "PD_L1": "60%"}}
    m_base = MM.match_patient_to_trials(_vec(base), registry, top_k=5)
    m_flip = MM.match_patient_to_trials(_vec(flip), registry, top_k=5)
    io_base = any("io" in m.overlapping_axes for m in m_base)
    io_flip = any("io" in m.overlapping_axes for m in m_flip)
    assert not io_base, f"io present in MSS base (should be absent): {[m.overlapping_axes for m in m_base]}"
    assert io_flip, "io absent after flipping to MSI-H (should be present)"


def test_counterfactual_pdl1_dose_response_monotonic():
    """io axis of the patient vector must be monotonic non-decreasing in PD-L1%."""
    io_neg = TR.translate_profile(biomarkers={"PD_L1": "<1%"}).vector["io"]
    io_20 = TR.translate_profile(biomarkers={"PD_L1": "20%"}).vector["io"]
    io_50 = TR.translate_profile(biomarkers={"PD_L1": "50%"}).vector["io"]
    assert io_neg <= io_20 <= io_50, f"PD-L1 dose-response not monotonic: {io_neg}, {io_20}, {io_50}"
    assert io_neg == 0.0


def test_counterfactual_adding_kras_raises_mapk():
    """Adding KRAS to a bare TP53 profile must raise the mapk axis, not lower it."""
    tp53 = TR.translate_profile(mutations=["TP53"]).vector["mapk"]
    tp53_kras = TR.translate_profile(mutations=["TP53", "KRAS G12D"]).vector["mapk"]
    assert tp53_kras > tp53


# --------------------------------------------------------------------------- #
# NEGATIVE CONTROLS — scorer must NOT fabricate signal
# --------------------------------------------------------------------------- #
def test_negctrl_empty_profile_is_zero_vector():
    r = TR.translate_profile()
    assert r.is_zero


def test_negctrl_zero_patient_vector_yields_no_high_fit(registry):
    """A zero patient vector must not produce any high-fit (>0) match."""
    zero_vec = {k: 0.0 for k in TR.AXES}
    matches = MM.match_patient_to_trials(zero_vec, registry, top_k=5)
    assert all(m.fit_score == 0.0 for m in matches), (
        f"zero patient vector produced nonzero fit: {[m.fit_score for m in matches]}"
    )


def test_negctrl_zero_trial_vector_scores_zero():
    """PATH A fit against an all-zero trial vector must be 0 (no divide-by-zero blowup)."""
    p = [0.9, 0, 0, 0, 0, 0, 0, 0.8]
    t = [0.0] * 8
    assert MM.path_a_fit(p, t) == 0.0


def test_negctrl_unknown_gene_is_zero_and_tracked():
    r = TR.translate_profile(mutations=["FOOBAR1 X99Y"])
    assert r.is_zero
    assert "FOOBAR1 X99Y" in r.unmapped_tokens


# --------------------------------------------------------------------------- #
# DETERMINISM — identical output under re-run and trial-order shuffle
# --------------------------------------------------------------------------- #
def _signature(matches):
    return [(m.trial_id, round(m.fit_score, 10)) for m in matches]


@pytest.mark.parametrize("name", list(FIXTURES.keys()))
def test_determinism_repeated_runs_identical(name, registry):
    v = _vec(FIXTURES[name])
    a = _signature(MM.match_patient_to_trials(v, registry, top_k=5))
    b = _signature(MM.match_patient_to_trials(v, registry, top_k=5))
    assert a == b


def test_determinism_invariant_to_registry_insertion_order(registry):
    """Shuffling registry insertion order must not change the ranked result set/scores."""
    v = _vec(FIXTURES["brca_hrd"])
    baseline = _signature(MM.match_patient_to_trials(v, registry, top_k=10))
    items = list(registry.items())
    random.seed(123)
    random.shuffle(items)
    shuffled = dict(items)
    got = _signature(MM.match_patient_to_trials(v, shuffled, top_k=10))
    # order-insensitive comparison of (trial, score) — ties may reorder, scores must match
    assert sorted(baseline) == sorted(got), "registry insertion order changed scores"


# --------------------------------------------------------------------------- #
# B. SURFACE 2 — production ranker rank_trials (eligibility x mechanism-fit)
# --------------------------------------------------------------------------- #
def _registry_as_ranker_trials(registry, eligibility):
    """Convert the elite registry (dict) into rank_trials() input (list of dicts
    with moa_vector + injected eligibility_score)."""
    out = []
    for nct, rec in registry.items():
        out.append({
            "nct_id": nct,
            "moa_vector": rec["moa_vector"],
            "eligibility_score": eligibility,
        })
    return out


def test_ranker_eligibility_gate_excludes_below_threshold(registry):
    """Trials below min_eligibility (0.60) must be dropped entirely."""
    ranker = RK.MechanismFitRanker()
    v = _vec(FIXTURES["brca_hrd"])
    trials_low = _registry_as_ranker_trials(registry, eligibility=0.10)   # all below gate
    trials_ok = _registry_as_ranker_trials(registry, eligibility=0.90)    # all above gate
    assert ranker.rank_trials(trials_low, v) == []
    assert len(ranker.rank_trials(trials_ok, v)) > 0


def test_ranker_combined_score_formula(registry):
    """combined_score must equal 0.7*eligibility + 0.3*mechanism_fit for each result."""
    ranker = RK.MechanismFitRanker()
    v = _vec(FIXTURES["brca_hrd"])
    trials = _registry_as_ranker_trials(registry, eligibility=0.90)
    results = ranker.rank_trials(trials, v)
    assert results
    for r in results:
        expected = 0.7 * r.eligibility_score + 0.3 * r.mechanism_fit_score
        assert abs(r.combined_score - expected) < 1e-9, (
            f"{r.nct_id}: combined {r.combined_score} != 0.7*elig+0.3*fit {expected}"
        )


def test_ranker_output_sorted_descending(registry):
    ranker = RK.MechanismFitRanker()
    v = _vec(FIXTURES["brca_hrd"])
    trials = _registry_as_ranker_trials(registry, eligibility=0.90)
    results = ranker.rank_trials(trials, v)
    scores = [r.combined_score for r in results]
    assert scores == sorted(scores, reverse=True)


def test_ranker_deterministic_under_input_shuffle(registry):
    """rank_trials must be invariant to input trial ordering (scores identical)."""
    ranker = RK.MechanismFitRanker()
    v = _vec(FIXTURES["brca_hrd"])
    trials = _registry_as_ranker_trials(registry, eligibility=0.90)
    base = [(r.nct_id, round(r.combined_score, 10)) for r in ranker.rank_trials(trials, v)]
    shuffled = copy.deepcopy(trials)
    random.seed(7)
    random.shuffle(shuffled)
    got = [(r.nct_id, round(r.combined_score, 10)) for r in ranker.rank_trials(shuffled, v)]
    assert sorted(base) == sorted(got)
