"""
Deterministic clinical-convergence law for the S.P.E efficacy engine.

PRINCIPLE (per manager directive, 2026-07):
    "We do not write text documents to prove our science; we write deterministic
     tests." This module encodes known clinical/mechanistic realities as immutable,
     failing-on-drift assertions against the REAL scoring engine (real drug weights,
     real aggregate_pathways, real DrugScorer.score_drug via the reaudit harness).

WHAT IS LOCKED HERE
    1. CONVERGENCE LAW (test_convergence_law_top3):
       For a TP53-mutant ovarian profile, the WEE1 inhibitor (adavosertib) AND the
       taxane (paclitaxel) MUST both appear in the top-3 by mechanism signal (s_path).
       These are the two agents whose MoA is licensed by a dominant TP53 pathway
       signal; if the ranking ever drifts them out of the top-3 the engine has
       regressed and this test fails.

    2. REGRESSION FLOOR (test_adavosertib_is_top1):
       The current, verified state is adavosertib #1. Kept separate from the top-3
       law so a #1<->#2 reorder is visible but does not mask the (stricter) law.

    3. IO BLACK HOLE CLOSED (test_io_black_hole_resolved):
       PD-L1-positive patients MUST receive a non-zero `io` base pathway score, so
       IO drugs (pembrolizumab, weight {io:0.8}) score above the insufficient-tier
       floor (efficacy 0.135). Historically `apply_io_boost` was a >=1.0 multiplier
       with no base, so 1.0 * 0.0 = 0.0 for every IO drug (the "black hole").

    4. IO GATE COMPOSES (test_io_base_is_cps_graded):
       The io base is CPS-graded (CPS>=10 -> 0.004 > CPS 1-9 -> 0.002 > CPS 0/neg -> 0),
       proving PD-L1 status actually modulates the base that multipliers then compose on.

    5. PRODUCTION-SOURCE GUARD (test_production_source_has_pdl1_io_block):
       The offline harness (reaudit_lib) mirrors the production biomarker block. This
       test greps the REAL production sequence_scorer.py to assert the PD-L1->io block
       exists there too, so the harness mirror can never silently diverge from prod.

DETERMINISM
    Ranking is a pure function of (mutations, tumor_context, fixed disruption/percentile);
    no RNG is involved, so these assertions are exact and reproducible offline
    (EVIDENCE_ENABLED=0, DepMap cache pinned).
"""
import os
import sys
import importlib
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Environment / harness bootstrap
# ---------------------------------------------------------------------------
# The repo under test = the crispro-backend-v2 checkout this test file lives in.
_REPO_ROOT = Path(__file__).resolve().parents[1]

# The validated offline ranking harness lives in the session shared workspace.
_SHARED = "/mnt/shared-workspace/shared"

# DepMap cache (only needed if a code path touches SL; ranking here does not, but
# reaudit_lib imports may reference it). Pin if present.
_DEPMAP = "/mnt/shared-workspace/depmap_cache/depmap"


def _bootstrap_env():
    os.environ.setdefault("CRISPRO_REPO", str(_REPO_ROOT))
    os.environ.setdefault("EVIDENCE_ENABLED", "0")
    if os.path.isdir(_DEPMAP):
        os.environ.setdefault("DEPMAP_CACHE_DIR", _DEPMAP)
    if _SHARED not in sys.path:
        sys.path.insert(0, _SHARED)


def _load_harness():
    _bootstrap_env()
    try:
        R = importlib.import_module("reaudit_lib")
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"reaudit_lib harness unavailable ({exc!r}); offline env not provisioned")
    return R


# ---------------------------------------------------------------------------
# Canonical fixtures — the TP53-mutant ovarian profile (Ayesha Kapoor, RUO)
# ---------------------------------------------------------------------------
# TP53 R175H genomic coordinate is GRCh38 chr17:7675088 (ClinVar Variation ID 12374,
# NM_000546.6 c.524G>A). ref/alt use the coding-strand convention (matches hgvs_c).
TP53_MUTANT_MUTATIONS = [
    {"gene": "MBD4",   "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "homozygous"},
    {"gene": "TP53",   "hgvs_p": "p.R175H", "hgvs_c": "c.524G>A", "consequence": "missense_variant", "zygosity": "heterozygous"},
    {"gene": "PDGFRA", "hgvs_p": "p.S755P", "consequence": "missense_variant", "zygosity": "heterozygous"},
]

# MSS, PD-L1 POSITIVE CPS 10 — the exact clinically-relevant biomarker resolution.
TP53_MUTANT_TC = {
    "completeness_score": 0.55,
    "hrd_score": None, "hrd_status": None, "tmb": None,
    "msi_status": "MSS",
    "pd_l1_status": "POSITIVE", "pd_l1_cps": 10,
    "er_status": "WEAKLY_POSITIVE", "er_percent": 50, "pr_status": "NEGATIVE",
    "expression": None,
}

_DISEASE = "ovarian_cancer"
# The insufficient-evidence-tier floor efficacy for a zero-mechanism drug (offline):
#   raw_lob = 0.3*seq_pct + 0.4*path_pct(=0) + 0.3*s_evd(=0); lob = raw_lob*0.5.
# With seq_pct=0.9 -> 0.3*0.9=0.27 -> *0.5 = 0.135. Any real mechanism signal must beat it.
_INSUFFICIENT_FLOOR = 0.135


def _rank(mutations, tumor_context):
    """Run the real offline ranking and return the ranked list of dicts."""
    R = _load_harness()
    res = R.rank_panel(
        mutations, _DISEASE, tumor_context=tumor_context,
        drugs=None,  # auto-load the REAL ovarian disease panel
        germline_status="positive",
    )
    assert isinstance(res, dict) and "ranking" in res, "rank_panel contract changed"
    return res


def _names_in_order(ranking):
    return [d["name"] for d in ranking]


def _get(ranking, name):
    for d in ranking:
        if d["name"] == name:
            return d
    raise AssertionError(f"{name!r} not present in panel ranking: {_names_in_order(ranking)}")


# ---------------------------------------------------------------------------
# 1. CONVERGENCE LAW
# ---------------------------------------------------------------------------
def test_convergence_law_top3():
    """adavosertib AND paclitaxel MUST both be in the top-3 for a TP53-mutant tumor.

    Strengthened beyond bare membership: both agents must also carry a NON-ZERO
    mechanism signal (s_path > 0). This prevents a degenerate all-zero ranking (where
    they could occupy top-3 purely by panel tie-break order, as happens for a
    non-TP53 profile) from vacuously satisfying the law. For a TP53-mutant tumor the
    dominant TP53 pathway signal is what legitimately licenses both MoAs.
    """
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    top3 = _names_in_order(res["ranking"])[:3]
    assert "adavosertib" in top3, (
        f"CONVERGENCE VIOLATION: adavosertib (WEE1i) fell out of top-3. Top-3={top3}"
    )
    assert "paclitaxel" in top3, (
        f"CONVERGENCE VIOLATION: paclitaxel (taxane) fell out of top-3. Top-3={top3}"
    )
    ada = _get(res["ranking"], "adavosertib")
    pac = _get(res["ranking"], "paclitaxel")
    assert ada["s_path"] > 0.0, (
        f"adavosertib in top-3 but with ZERO mechanism signal (degenerate tie): "
        f"s_path={ada['s_path']}"
    )
    assert pac["s_path"] > 0.0, (
        f"paclitaxel in top-3 but with ZERO mechanism signal (degenerate tie): "
        f"s_path={pac['s_path']}"
    )


# ---------------------------------------------------------------------------
# 2. REGRESSION FLOOR
# ---------------------------------------------------------------------------
def test_adavosertib_is_top1():
    """Current verified state: adavosertib ranks #1 by s_path for this profile."""
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    top1 = _names_in_order(res["ranking"])[0]
    assert top1 == "adavosertib", f"Expected adavosertib #1, got {top1!r}"


def test_top2_ordering_adavosertib_over_paclitaxel():
    """The #1 vs #2 ordering lives ONLY in pre-clip s_path (both saturate path_pct=1.0)."""
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    ada = _get(res["ranking"], "adavosertib")
    pac = _get(res["ranking"], "paclitaxel")
    assert ada["s_path"] > pac["s_path"], (
        f"adavosertib s_path ({ada['s_path']}) must exceed paclitaxel ({pac['s_path']})"
    )


# ---------------------------------------------------------------------------
# 3. IO BLACK HOLE CLOSED
# ---------------------------------------------------------------------------
def test_io_pathway_base_is_populated_for_pdl1_positive():
    """A PD-L1-positive tumor MUST produce a non-zero `io` base pathway score.

    NOTE: the io base is now LINEAGE-GATED (io_lineage_gate). For the Ayesha profile the
    disease is ovarian (_DISEASE), so the base is the flat CPS>=10 magnitude (0.004)
    scaled by the ovarian predictive weight (0.15) = 0.0006. The invariant asserted here
    is (a) non-zero (black hole closed) and (b) equals the lineage-gated value, NOT the
    raw flat 0.004 (which would be the pre-lineage unsafe behavior).
    """
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    io_base = res["pathway_scores"].get("io", 0.0)
    assert io_base > 0.0, (
        "IO BLACK HOLE: PD-L1-positive patient still has io base == 0.0 "
        "(apply_io_boost is a multiplier; base must be set from PD-L1)."
    )
    # Lineage-gated: CPS>=10 flat base (0.004) * ovarian predictive weight (0.15) = 0.0006.
    from api.services.efficacy_orchestrator.io_lineage_gate import (
        IO_BASE_CPS_HIGH, PD_L1_PREDICTIVE_WEIGHT,
    )
    expected = IO_BASE_CPS_HIGH * PD_L1_PREDICTIVE_WEIGHT["ovarian_cancer_hgs"]
    assert io_base == pytest.approx(expected, abs=1e-9), (
        f"ovarian CPS>=10 lineage-gated io base expected {expected} "
        f"(={IO_BASE_CPS_HIGH}*{PD_L1_PREDICTIVE_WEIGHT['ovarian_cancer_hgs']}), got {io_base}"
    )


def test_io_black_hole_resolved():
    """Pembrolizumab MUST score above 0.0 once io base exists (black hole closed).

    LINEAGE-GATED: for ovarian (_DISEASE) the pembrolizumab s_path is the ovarian-scaled
    io base (0.0006) * pembrolizumab io weight (0.8) = 0.00048, NOT the pre-lineage 0.0032.
    The black hole is "resolved" = io reaches the drug (s_path > 0); the MAGNITUDE is
    deliberately suppressed for ovarian by the lineage gate (safety), which is asserted
    precisely in tests/test_io_lineage_safety.py.
    """
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    pembro = _get(res["ranking"], "pembrolizumab")
    assert pembro["s_path"] > 0.0, (
        f"IO BLACK HOLE: pembrolizumab s_path still 0.0 (io never reached the drug). "
        f"pathway io={res['pathway_scores'].get('io')}"
    )
    # ovarian lineage-gated io base (0.0006) * pembrolizumab weight {io:0.8} = 0.00048.
    from api.services.efficacy_orchestrator.io_lineage_gate import (
        IO_BASE_CPS_HIGH, PD_L1_PREDICTIVE_WEIGHT,
    )
    expected_sp = IO_BASE_CPS_HIGH * PD_L1_PREDICTIVE_WEIGHT["ovarian_cancer_hgs"] * 0.8
    assert pembro["s_path"] == pytest.approx(expected_sp, abs=1e-6), (
        f"ovarian pembrolizumab s_path expected {expected_sp} (lineage-gated), "
        f"got {pembro['s_path']}"
    )


def test_io_fix_does_not_dislodge_mechanism_leaders():
    """The IO base is calibrated to stay BELOW the strong TP53/WEE1 signal (MSS tumor)."""
    res = _rank(TP53_MUTANT_MUTATIONS, TP53_MUTANT_TC)
    pembro = _get(res["ranking"], "pembrolizumab")
    ada = _get(res["ranking"], "adavosertib")
    pac = _get(res["ranking"], "paclitaxel")
    assert pembro["s_path"] < ada["s_path"] and pembro["s_path"] < pac["s_path"], (
        "IO base miscalibrated: PD-L1 signal must not overtake the TP53/WEE1 "
        f"mechanism leaders for an MSS tumor. pembro={pembro['s_path']}, "
        f"ada={ada['s_path']}, pac={pac['s_path']}"
    )


# ---------------------------------------------------------------------------
# 4. IO GATE COMPOSES (CPS-graded base)
# ---------------------------------------------------------------------------
def test_io_base_is_cps_graded():
    """CPS grading MUST be preserved WITHIN a fixed lineage (monotonic in CPS).

    The absolute magnitudes are now lineage-scaled, so this fixes the lineage (ovarian,
    _DISEASE) and asserts the ORDERING CPS>=10 > CPS 1-9 > PD-L1 negative holds, and that
    each equals the flat CPS tier * the ovarian predictive weight. This composes the two
    orthogonal behaviours (CPS grading and lineage gating) explicitly.
    """
    R = _load_harness()
    from api.services.efficacy_orchestrator.io_lineage_gate import (
        IO_BASE_CPS_HIGH, IO_BASE_CPS_LOW, PD_L1_PREDICTIVE_WEIGHT,
    )
    w = PD_L1_PREDICTIVE_WEIGHT["ovarian_cancer_hgs"]  # ovarian, _DISEASE

    def io_for(tc):
        _seq, ps = R.compute_pathway_scores(TP53_MUTANT_MUTATIONS, tc, disease=_DISEASE)
        return ps.get("io", 0.0)

    tc_high = dict(TP53_MUTANT_TC, pd_l1_status="POSITIVE", pd_l1_cps=10)
    tc_low = dict(TP53_MUTANT_TC, pd_l1_status="POSITIVE", pd_l1_cps=5)
    tc_neg = dict(TP53_MUTANT_TC, pd_l1_status="NEGATIVE", pd_l1_cps=0)

    io_high, io_low, io_neg = io_for(tc_high), io_for(tc_low), io_for(tc_neg)
    assert io_neg == 0.0, f"PD-L1 negative must give io base 0.0, got {io_neg}"
    assert io_low == pytest.approx(IO_BASE_CPS_LOW * w, abs=1e-9), (
        f"ovarian CPS 1-9 io base expected {IO_BASE_CPS_LOW * w}, got {io_low}"
    )
    assert io_high == pytest.approx(IO_BASE_CPS_HIGH * w, abs=1e-9), (
        f"ovarian CPS>=10 io base expected {IO_BASE_CPS_HIGH * w}, got {io_high}"
    )
    assert io_high > io_low > io_neg, "io base must remain strictly CPS-graded within a lineage"


# ---------------------------------------------------------------------------
# 5. PRODUCTION-SOURCE GUARD (harness mirror must not diverge from prod)
# ---------------------------------------------------------------------------
def test_production_calls_shared_lineage_gate():
    """Production sequence_scorer.py must DELEGATE io base to the shared io_lineage_gate.

    Architecture guard. The PD-L1 -> io base logic (magnitudes + CPS thresholds + lineage
    weights) lives in exactly ONE module (io_lineage_gate). Production must import and call
    it rather than re-inlining literals, so there is a single source of truth. This is the
    structural precondition that makes harness/production numeric drift impossible for the
    lineage logic (see test_harness_and_production_share_lineage_gate).
    """
    src = _REPO_ROOT / "api" / "services" / "efficacy_orchestrator" / "helpers" / "sequence_scorer.py"
    assert src.is_file(), f"production sequence_scorer.py not found at {src}"
    text = src.read_text()
    # PD-L1 FIELD PARSING now lives inside io_lineage_gate (single owner); production
    # delegates. Assert the delegation + that production writes the io pathway from the
    # gate result, NOT that production re-reads the raw pd_l1_* fields.
    assert "compute_lineage_gated_io_base" in text and "io_lineage_gate" in text, (
        "Production sequence_scorer.py must delegate io base to "
        "io_lineage_gate.compute_lineage_gated_io_base (single source of truth for "
        "magnitudes/weights); the PD-L1->io base fix is missing or not delegated."
    )
    assert 'pathway_scores["io"]' in text or "pathway_scores['io']" in text, (
        "Production sequence_scorer.py never sets pathway_scores['io'] — io base fix absent."
    )
    # The gate result must be threaded with the tumor context AND the disease lineage.
    assert "tumor_context=" in text and "disease=" in text, (
        "Production must pass BOTH tumor_context and disease into the lineage gate "
        "(lineage gating requires the disease)."
    )


def test_harness_and_production_share_lineage_gate():
    """Harness and production MUST call the SAME io_lineage_gate module (no re-impl).

    Prior architecture had the harness RE-IMPLEMENT the io base block, so a source-regex
    parity check was needed to catch numeric drift. The lineage refactor removes that risk
    at the root: both call sites import
    api.services.efficacy_orchestrator.io_lineage_gate.compute_lineage_gated_io_base and the
    magnitudes/weights live only there. This test asserts BOTH sources delegate to that one
    module, so they cannot diverge on the lineage numbers by construction.
    """
    prod_src = _REPO_ROOT / "api" / "services" / "efficacy_orchestrator" / "helpers" / "sequence_scorer.py"
    harness_src = Path(_SHARED) / "reaudit_lib.py"
    assert prod_src.is_file(), f"production source missing: {prod_src}"
    if not harness_src.is_file():
        pytest.skip(f"offline harness not present at {harness_src}; cannot compare")

    prod_text = prod_src.read_text()
    harn_text = harness_src.read_text()
    for label, text in (("production", prod_text), ("harness", harn_text)):
        assert "compute_lineage_gated_io_base" in text and "io_lineage_gate" in text, (
            f"{label} does not delegate io base to the shared io_lineage_gate module; "
            "numeric parity is no longer guaranteed by construction."
        )


def test_lineage_gate_magnitudes_pinned():
    """Pin the single-source-of-truth io magnitudes + CPS thresholds in io_lineage_gate.

    A change to these flat magnitudes/thresholds (which now feed BOTH production and harness
    via the shared module) must trip review. Because there is exactly one definition, this
    single pin covers both call sites.
    """
    from api.services.efficacy_orchestrator import io_lineage_gate as G
    assert G.IO_BASE_CPS_HIGH == pytest.approx(0.004), (
        f"io high-tier (CPS>=10) magnitude expected 0.004, got {G.IO_BASE_CPS_HIGH}"
    )
    assert G.IO_BASE_CPS_LOW == pytest.approx(0.002), (
        f"io low-tier (CPS 1-9) magnitude expected 0.002, got {G.IO_BASE_CPS_LOW}"
    )
    assert G.CPS_HIGH_THRESHOLD == 10, f"CPS high threshold expected 10, got {G.CPS_HIGH_THRESHOLD}"
    assert G.CPS_MIN_THRESHOLD == 1, f"CPS min threshold expected 1, got {G.CPS_MIN_THRESHOLD}"


def test_tp53_coordinate_is_grch38():
    """Data-integrity: the live TP53 R175H `pos` must be the GRCh38 coordinate 7675088.

    Checks the *loaded* constant value (not raw text), so a historical reference to the
    old coordinate inside an explanatory comment does not trip the assertion — only the
    actual live `pos` field matters.
    """
    consts = _REPO_ROOT / "api" / "services" / "ayesha_fit" / "constants.py"
    if not consts.is_file():
        pytest.skip("ayesha_fit/constants.py not present in this checkout")
    _bootstrap_env()
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    try:
        mod = importlib.import_module("api.services.ayesha_fit.constants")
        importlib.reload(mod)
        profile = getattr(mod, "AYESHA_BASE_PROFILE")
        tp53 = next(m for m in profile["somatic_mutations"] if m["gene"] == "TP53")
    except Exception as exc:  # pragma: no cover - fall back to text-of-pos check
        text = consts.read_text()
        assert '"pos": 7675088' in text or "'pos': 7675088" in text, (
            f"TP53 GRCh38 pos 7675088 not found as the live coordinate ({exc!r})"
        )
        assert '"pos": 7577120' not in text and "'pos': 7577120" not in text, (
            "Stale TP53 pos 7577120 still set as the live coordinate"
        )
        return
    assert tp53.get("build") == "GRCh38", f"TP53 build must be GRCh38, got {tp53.get('build')}"
    assert tp53.get("pos") == 7675088, (
        f"TP53 R175H live pos must be GRCh38 7675088 (ClinVar VarID 12374), got {tp53.get('pos')}"
    )
    assert tp53.get("hgvs_p") == "p.R175H", "TP53 hgvs_p must remain p.R175H"


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "-v"]))
