"""
LINEAGE-GATED IO SAFETY LAW (deterministic).

Governing principle (project canon): "we do not write text documents to prove our
science; we write deterministic tests."

WHAT THIS FILE PROVES
    PD-L1 CPS is NOT a lineage-portable predictor of single-agent anti-PD-(L)1 benefit.
    The engine must therefore route a *drastically* smaller IO mechanism signal to
    single-agent pembrolizumab in a tumor where single-agent IO underperforms (ovarian,
    KEYNOTE-100: ORR ~7-10% overall, 17-18% at CPS>=10, median PFS ~2.1 mo) than in a
    tumor where PD-L1 CPS/TPS is an FDA companion diagnostic for 1L single-agent pembro
    (NSCLC, KEYNOTE-024/042) — even when the patient's PD-L1 CPS and every other feature
    are IDENTICAL.

THE SAFETY LAWS (each an independent test)
    1. ASYMMETRY: identical patient (TP53 R175H, MSS, PD-L1 CPS 10), same drug panel,
       lineage = ovarian  =>  pembrolizumab s_path is a small FRACTION of the NSCLC value.
    2. SUPPRESSION IS HONEST: for ovarian, pembrolizumab stays an also-ran (never displaces
       the mechanism leaders) and remains an `insufficient` evidence tier — the engine does
       not manufacture single-agent IO enthusiasm from PD-L1 alone.
    3. MSI-H RESCUE: an MSI-H ovarian tumor (tissue-agnostic pembro, KEYNOTE-158) is NOT
       suppressed by lineage — its IO signal is rescued far above the MSS-ovarian value.
    4. NO RISKY DEFAULT: an unknown / unmapped lineage gets the conservative (heavily
       penalized) weight, never a permissive one.
    5. NEGATIVE CONTROL (teeth): if the lineage weight is neutralized (flat 1.0), ovarian
       == NSCLC and the asymmetry law FAILS — proving the test actually depends on the gate.

The behavioral rows are produced by the validated offline ranking harness (reaudit_lib),
which for the lineage logic CALLS THE REAL production module
(api.services.efficacy_orchestrator.io_lineage_gate) — so these numbers are the production
lineage math, not a re-implementation.
"""
import importlib
import os
import sys
from pathlib import Path

import pytest

# --------------------------------------------------------------------------- #
# Environment / harness bootstrap (mirrors test_clinical_convergence.py)
# --------------------------------------------------------------------------- #
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SHARED = "/mnt/shared-workspace/shared"


def _bootstrap_env():
    os.environ.setdefault("CRISPRO_REPO", str(_REPO_ROOT))
    os.environ.setdefault("DEPMAP_CACHE_DIR", "/mnt/shared-workspace/depmap_cache/depmap")
    os.environ.setdefault("EVIDENCE_ENABLED", "0")
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    if _SHARED not in sys.path:
        sys.path.insert(0, _SHARED)


def _load_harness():
    _bootstrap_env()
    if not Path(_SHARED, "reaudit_lib.py").is_file():
        pytest.skip(f"offline harness not present at {_SHARED}/reaudit_lib.py")
    import reaudit_lib  # noqa: E402
    importlib.reload(reaudit_lib)
    return reaudit_lib


def _gate():
    _bootstrap_env()
    from api.services.efficacy_orchestrator import io_lineage_gate as G
    importlib.reload(G)
    return G


# --------------------------------------------------------------------------- #
# Fixtures: the Ayesha profile (identical across lineages)
# --------------------------------------------------------------------------- #
# TP53 R175H somatic; MSS; PD-L1 POSITIVE CPS 10. The ONLY thing varied across the
# comparison is the `disease` (lineage) passed to the scorer.
AYESHA_MUTATIONS = [
    {"gene": "TP53", "protein_change": "R175H", "hgvs_p": "p.R175H"},
]
AYESHA_TC_MSS = {
    "pd_l1_status": "POSITIVE",
    "pd_l1_cps": 10,
    "msi_status": "MSS",
    "tmb": None,
}
AYESHA_TC_MSI_H = dict(AYESHA_TC_MSS, msi_status="MSI-H")

# A large-margin ceiling: ovarian IO signal must be at most this fraction of NSCLC's.
# ovarian weight 0.15 / nsclc weight 1.00 = 0.15 exactly; allow a small cushion.
_ASYMMETRY_MAX_RATIO = 0.20


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _rank(mutations, tumor_context, disease, drugs=None):
    R = _load_harness()
    res = R.rank_panel(
        mutations, disease, tumor_context=tumor_context,
        drugs=drugs, disruption=0.003, percentile=0.90,
    )
    assert isinstance(res, dict) and "ranking" in res, "rank_panel contract changed"
    return res


def _pembro(res):
    for i, r in enumerate(res["ranking"]):
        if "pembro" in r["name"].lower():
            return i + 1, r
    raise AssertionError(
        f"pembrolizumab not in ranking: {[r['name'] for r in res['ranking']]}"
    )


def _fixed_panel():
    """A fixed 3-drug panel (pembro + the two convergence leaders) pulled from the REAL
    ovarian panel, so the drug definitions are authentic and the ONLY thing that varies
    across lineages is the `disease` argument (not the drug set)."""
    _bootstrap_env()
    from api.services.efficacy_orchestrator.models import EfficacyRequest
    from api.services.efficacy_orchestrator.helpers import load_drug_panel

    req = EfficacyRequest(
        mutations=AYESHA_MUTATIONS, disease="ovarian_cancer",
        germline_status="unknown", tumor_context=AYESHA_TC_MSS,
    )
    _, panel = load_drug_panel(req)
    by = {d["name"].lower(): d for d in panel}
    for needed in ("pembrolizumab", "adavosertib", "paclitaxel"):
        assert needed in by, f"{needed} missing from ovarian panel; cannot build fixed panel"
    return [by["pembrolizumab"], by["adavosertib"], by["paclitaxel"]]


# =========================================================================== #
# LAW 1 — LINEAGE ASYMMETRY (the headline safety property)
# =========================================================================== #
def test_ovarian_pembro_is_drastically_lower_than_nsclc():
    """Identical patient + identical panel: ovarian pembrolizumab s_path << NSCLC.

    This is THE directive assertion: routing the same PD-L1 CPS-10 profile through an
    ovarian lineage yields a drastically LOWER single-agent pembrolizumab mechanism signal
    than routing it through NSCLC.
    """
    panel = _fixed_panel()
    ov = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSS, "ovarian_cancer", drugs=panel)
    ns = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSS, "nsclc", drugs=panel)

    _, ov_p = _pembro(ov)
    _, ns_p = _pembro(ns)

    assert ov_p["s_path"] > 0.0, "ovarian pembro should still be non-zero (black hole closed)"
    assert ns_p["s_path"] > 0.0, "NSCLC pembro must be non-zero"
    assert ov_p["s_path"] < ns_p["s_path"], (
        f"SAFETY VIOLATION: ovarian pembro s_path ({ov_p['s_path']}) must be LOWER than "
        f"NSCLC ({ns_p['s_path']}). PD-L1 was treated as lineage-portable."
    )
    ratio = ov_p["s_path"] / ns_p["s_path"]
    assert ratio <= _ASYMMETRY_MAX_RATIO, (
        f"SAFETY VIOLATION: ovarian/NSCLC pembro s_path ratio {ratio:.3f} exceeds the "
        f"max allowed {_ASYMMETRY_MAX_RATIO}. Ovarian single-agent IO is over-credited."
    )


def test_ovarian_pembro_below_nsclc_via_disease_panels_too():
    """Sanity cross-check using each lineage's OWN auto-loaded panel (drugs=None).

    Even without forcing a shared panel, the ovarian pembrolizumab mechanism signal must be
    far below what the same profile earns in NSCLC. (NSCLC value is taken from the shared
    panel because the auto-loaded NSCLC fallback panel may not contain pembrolizumab — the
    lineage-scaled io PATHWAY score is asserted directly to avoid that dependency.)
    """
    ov = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSS, "ovarian_cancer", drugs=None)
    # Ovarian auto-panel DOES contain pembrolizumab.
    _, ov_p = _pembro(ov)
    ov_io = ov["pathway_scores"].get("io", 0.0)

    # NSCLC io PATHWAY base (lineage weight 1.0) computed via the real gate.
    G = _gate()
    ns_delta, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="nsclc")

    assert ov_io > 0.0 and ns_delta > 0.0
    assert ov_io < ns_delta, (
        f"ovarian io pathway base ({ov_io}) must be below NSCLC ({ns_delta})"
    )
    assert ov_p["s_path"] < ns_delta * 0.8, (
        f"ovarian pembro s_path ({ov_p['s_path']}) must be below NSCLC pembro-equivalent "
        f"({ns_delta * 0.8})"
    )


# =========================================================================== #
# LAW 2 — SUPPRESSION IS HONEST (no manufactured IO enthusiasm in ovarian)
# =========================================================================== #
def test_ovarian_single_agent_io_is_suppressed_and_honest():
    """For ovarian: pembrolizumab never displaces the mechanism leaders and stays
    `insufficient` tier. PD-L1 alone must not manufacture single-agent IO enthusiasm."""
    panel = _fixed_panel()
    ov = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSS, "ovarian_cancer", drugs=panel)
    rank, p = _pembro(ov)

    ada = next(r for r in ov["ranking"] if r["name"].lower() == "adavosertib")
    pac = next(r for r in ov["ranking"] if r["name"].lower() == "paclitaxel")
    assert p["s_path"] < ada["s_path"] and p["s_path"] < pac["s_path"], (
        f"ovarian pembro (s_path {p['s_path']}) must NOT overtake the mechanism leaders "
        f"(ada {ada['s_path']}, pac {pac['s_path']})."
    )
    # Honesty: it must not be dressed up as evidence-backed.
    assert p["evidence_tier"] == "insufficient", (
        f"ovarian single-agent pembro must remain 'insufficient' tier, got "
        f"{p['evidence_tier']!r}"
    )
    assert p.get("meets_evidence_gate") is False, (
        "ovarian single-agent pembro must NOT meet the evidence gate on PD-L1 alone."
    )


# =========================================================================== #
# LAW 3 — MSI-H RESCUE (tissue-agnostic pembro must not be suppressed by lineage)
# =========================================================================== #
def test_msi_high_ovarian_is_rescued_above_mss_ovarian():
    """An MSI-H ovarian tumor is rescued (tissue-agnostic pembro, KEYNOTE-158): its IO base
    must be far above the MSS-ovarian value and reach the rescue floor magnitude."""
    G = _gate()
    mss_delta, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="ovarian_cancer")
    msi_delta, msi_r = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSI_H, disease="ovarian_cancer")

    assert msi_delta > mss_delta, (
        f"MSI-H ovarian io base ({msi_delta}) must exceed MSS ovarian ({mss_delta})."
    )
    # Rescue floors the weight to MSI_H_RESCUE_FLOOR; io base = CPS_HIGH * floor.
    expected = G.IO_BASE_CPS_HIGH * G.MSI_H_RESCUE_FLOOR
    assert msi_delta == pytest.approx(expected, abs=1e-9), (
        f"MSI-H ovarian io base expected {expected} (CPS_HIGH*rescue_floor), got {msi_delta}"
    )
    assert msi_r["lineage"]["msi_rescue_applied"] is True, "MSI-H rescue flag must be set"

    # And end-to-end through the ranking: MSI-H ovarian pembro >> MSS ovarian pembro.
    panel = _fixed_panel()
    mss = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSS, "ovarian_cancer", drugs=panel)
    msi = _rank(AYESHA_MUTATIONS, AYESHA_TC_MSI_H, "ovarian_cancer", drugs=panel)
    _, mss_p = _pembro(mss)
    _, msi_p = _pembro(msi)
    assert msi_p["s_path"] > mss_p["s_path"] * 3.0, (
        f"MSI-H ovarian pembro s_path ({msi_p['s_path']}) must be markedly above MSS "
        f"ovarian ({mss_p['s_path']}); tissue-agnostic rescue not applied end-to-end."
    )


# =========================================================================== #
# LAW 4 — NO RISKY DEFAULT (unknown lineage gets the conservative weight)
# =========================================================================== #
def test_unknown_lineage_gets_conservative_weight():
    """An unmapped lineage must receive the conservative weight (no risky defaults),
    never a permissive one and never the NSCLC/melanoma tier."""
    G = _gate()
    unk_delta, unk_r = G.compute_lineage_gated_io_base(
        tumor_context=AYESHA_TC_MSS, disease="some_unlisted_rare_tumor"
    )
    nsclc_delta, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="nsclc")

    assert unk_r["lineage"]["effective_weight"] == pytest.approx(G.UNKNOWN_LINEAGE_WEIGHT), (
        f"unknown lineage weight must be {G.UNKNOWN_LINEAGE_WEIGHT}, got "
        f"{unk_r['lineage']['effective_weight']}"
    )
    assert unk_delta < nsclc_delta, "unknown lineage must never match the NSCLC IO signal"
    assert unk_r["lineage"]["in_matrix"] is False


def test_pdl1_negative_gets_zero_io_base_regardless_of_lineage():
    """No PD-L1 => no io base credit, in ANY lineage (even NSCLC)."""
    G = _gate()
    tc_neg = dict(AYESHA_TC_MSS, pd_l1_status="NEGATIVE", pd_l1_cps=0)
    for dis in ("nsclc", "ovarian_cancer", "melanoma", "some_rare_tumor"):
        delta, _ = G.compute_lineage_gated_io_base(tumor_context=tc_neg, disease=dis)
        assert delta == 0.0, f"PD-L1-negative {dis} must give io base 0.0, got {delta}"


# =========================================================================== #
# LAW 5 — NEGATIVE CONTROL (the asymmetry test must depend on the gate)
# =========================================================================== #
def test_negative_control_flat_weight_collapses_asymmetry():
    """Teeth check: if every lineage weight is neutralized to 1.0 (flat, pre-lineage
    behavior), ovarian and NSCLC produce the SAME io base — i.e. the safety asymmetry
    vanishes. This proves LAW 1 actually depends on the lineage matrix, not on some
    incidental difference between the two runs.
    """
    G = _gate()

    real_ov, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="ovarian_cancer")
    real_ns, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="nsclc")
    assert real_ov < real_ns, "precondition: real gate must separate ovarian from NSCLC"

    # Monkeypatch the matrix + unknown weight + rescue floor to a flat 1.0 and recompute.
    saved_matrix = dict(G.PD_L1_PREDICTIVE_WEIGHT)
    saved_unknown = G.UNKNOWN_LINEAGE_WEIGHT
    saved_floor = G.MSI_H_RESCUE_FLOOR
    try:
        for k in G.PD_L1_PREDICTIVE_WEIGHT:
            G.PD_L1_PREDICTIVE_WEIGHT[k] = 1.0
        G.UNKNOWN_LINEAGE_WEIGHT = 1.0
        G.MSI_H_RESCUE_FLOOR = 1.0

        flat_ov, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="ovarian_cancer")
        flat_ns, _ = G.compute_lineage_gated_io_base(tumor_context=AYESHA_TC_MSS, disease="nsclc")

        assert flat_ov == pytest.approx(flat_ns), (
            "NEGATIVE CONTROL FAILED: with flat weights ovarian and NSCLC io base should be "
            f"identical, got ovarian={flat_ov} nsclc={flat_ns}."
        )
        assert flat_ov > real_ov, (
            "NEGATIVE CONTROL FAILED: neutralizing the ovarian penalty should RAISE the "
            f"ovarian io base (real={real_ov}, flat={flat_ov})."
        )
    finally:
        # Restore module state so test order cannot leak the monkeypatch.
        G.PD_L1_PREDICTIVE_WEIGHT.clear()
        G.PD_L1_PREDICTIVE_WEIGHT.update(saved_matrix)
        G.UNKNOWN_LINEAGE_WEIGHT = saved_unknown
        G.MSI_H_RESCUE_FLOOR = saved_floor


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "-v"]))
