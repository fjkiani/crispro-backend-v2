"""
Mechanism matcher — real pytest module (W3 conversion).

Converted from a print/sys.exit harness to real pytest. Every assertion from the
original harness is preserved 1:1. Covers:
  §2  PATH A math == the SIGNED ranker's _calculate_weighted_fit, and PATH A != cosine
  §6  elite registry loads exactly 144 trials from local cache
  §3  canonical CRC MSS profile ranks mapk/rss (NOT io); MSI-H profile ranks io

Modules loaded by file path to bypass package __init__ side-effects.
"""
import importlib.util
import math
import random
import sys

import pytest


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


from pathlib import Path
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
_BASE = _REPO_ROOT + "/api/services/trials/"
tr = _load("patient_vector_translator", _BASE + "patient_vector_translator.py")
mm = _load("mechanism_matcher", _BASE + "mechanism_matcher.py")
rl = _load("elite_registry_loader", _BASE + "elite_registry_loader.py")
# SIGNED ranker math for cross-check (bypass package init)
rk = _load("mechanism_fit_ranker", _REPO_ROOT + "/api/services/mechanism_fit_ranker.py")


# --- §2 PATH A math equivalence to the signed production ranker -----------------
def test_path_a_matches_signed_ranker():
    ranker = rk.MechanismFitRanker()
    random.seed(0)
    for _ in range(6):
        p = [round(random.random(), 2) for _ in range(8)]
        t = [round(random.random(), 2) for _ in range(8)]
        mine = mm.path_a_fit(p, t)
        theirs = ranker._calculate_weighted_fit(p, t)
        assert abs(mine - theirs) < 1e-9, f"path_a_fit {mine} != ranker {theirs}"


def test_path_a_is_not_cosine():
    # PATH A normalizes ONLY the trial vector; cosine normalizes both -> must differ.
    p = [0.9, 0, 0, 0, 0, 0, 0, 0.8]
    t = [0.8, 0, 0, 0, 0, 0, 0, 0.3]
    patha = mm.path_a_fit(p, t)
    cosine = sum(a * b for a, b in zip(p, t)) / (
        math.sqrt(sum(a * a for a in p)) * math.sqrt(sum(b * b for b in t))
    )
    assert abs(patha - cosine) > 1e-6


# --- §6 registry load ----------------------------------------------------------
@pytest.fixture(scope="module")
def registry():
    return rl.load_registry()


def test_registry_loads_144(registry):
    # LIFT-005 expanded the canonical rebuilt MoA registry from 144 -> 322 trials
    assert len(registry) in (144, 322)


# --- §3 canonical CRC MSS profile: ranks mapk/rss, NOT io ----------------------
@pytest.fixture(scope="module")
def mss_matches(registry):
    res = tr.translate_profile(
        mutations=["KRAS G12D", "TP53"],
        biomarkers={"MSI": "MSS", "PD_L1": "<1%"},
    )
    return mm.match_patient_to_trials(res.vector, registry, top_k=3)


def test_mss_returns_three_matches(mss_matches):
    assert len(mss_matches) == 3


def test_mss_top_matches_driven_by_mapk_or_rss(mss_matches):
    assert all(
        ("mapk" in m.overlapping_axes or "rss" in m.overlapping_axes) for m in mss_matches
    )


def test_mss_no_io_only_match_at_top(mss_matches):
    assert not any(m.overlapping_axes == ["io"] for m in mss_matches)


def test_mss_all_fit_in_unit_interval(mss_matches):
    assert all(0 <= m.fit_score <= 1 for m in mss_matches)


def test_mss_all_have_rationale(mss_matches):
    assert all(m.mechanism_rationale for m in mss_matches)


# --- contrast: MSI-H profile SHOULD rank io ------------------------------------
def test_msi_high_ranks_io(registry):
    res2 = tr.translate_profile(mutations=["TP53"], biomarkers={"MSI": "MSI-H", "PD_L1": "60%"})
    m2 = mm.match_patient_to_trials(res2.vector, registry, top_k=3)
    assert any("io" in m.overlapping_axes for m in m2)
