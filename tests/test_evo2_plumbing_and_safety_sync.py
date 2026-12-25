"""Step B verification for fix/evo2-plumbing-and-safety-sync (RUO).

Covers:
  (a) wrong-ref chr17:7577120 G>A declared as GRCh38 is rejected 422 REF_MISMATCH
  (b) MBD4 and PDGFRA survive ingress normalization (not in variants_excluded)
  (c) blasts_pct=14.0 trips the hematologic safety hold
  (d) the Evo tier resolver never labels a tier whose URL is unconfigured
"""
import pytest

from api.routers.ayesha_trials.recruiting_safety import hematologic_safety_hold_active
from api.services.ayesha_fit.service import resolve_evo_tier


# ---------------------------------------------------------------------------
# (a) Strict fail-closed REF validation at the proxy boundary
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_wrong_ref_grch38_returns_422_ref_mismatch():
    """
    The real GRCh37-alleles-declared-as-GRCh38 bug the assembly flip used to hide.

    chr17:7577120 is the legacy GRCh37 TP53 R175H coordinate where GRCh37 REF is C.
    Declaring GRCh38 while passing that C must be refused, not silently re-scored
    against GRCh37. (Note: GRCh38 at this same numeric position is independently G,
    so ref="G" here is a genuine match and is covered by the companion test below.)
    """
    from fastapi import HTTPException

    from api.routers.evo import _assert_ref_matches_reference_base

    with pytest.raises(HTTPException) as exc:
        await _assert_ref_matches_reference_base(
            assembly="GRCh38", chrom="17", pos=7577120, ref="C"
        )

    assert exc.value.status_code == 422, exc.value.detail
    detail = exc.value.detail
    assert isinstance(detail, dict)
    assert detail["error"] == "REF_MISMATCH"
    assert detail["ref_provided"] == "C"
    assert detail["reference_base"] == "G"
    # No silent assembly flip may appear anywhere in the refusal.
    assert "assembly_fallback" not in detail


@pytest.mark.asyncio
async def test_grch38_7577120_g_is_a_true_match_not_a_mismatch():
    """Guards against over-rejecting: GRCh38 chr17:7577120 really is G."""
    from api.routers.evo import _assert_ref_matches_reference_base

    receipt = await _assert_ref_matches_reference_base(
        assembly="GRCh38", chrom="17", pos=7577120, ref="G"
    )
    assert receipt["reference_base"] == "G"


@pytest.mark.asyncio
async def test_correct_ref_grch38_validates():
    """TP53 R175H at GRCh38 chr17:7675088 really is REF=C."""
    from api.routers.evo import _assert_ref_matches_reference_base

    receipt = await _assert_ref_matches_reference_base(
        assembly="GRCh38", chrom="17", pos=7675088, ref="C"
    )
    assert receipt["ref_validated"] is True
    assert receipt["reference_base"] == "C"


def test_no_assembly_flip_helper_remains():
    """The silent GRCh38<->GRCh37 flip must be gone from the proxy."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "api" / "routers" / "evo.py"
    text = src.read_text(encoding="utf-8")
    assert "_flip_assembly" not in text
    assert "assembly_fallback" not in text


# ---------------------------------------------------------------------------
# (b) MBD4 / PDGFRA survive ingress normalization
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_mbd4_and_pdgfra_not_dropped_by_sequence_processor(monkeypatch):
    """Allele-complete MBD4 + PDGFRA must reach the engine, not variants_excluded."""
    monkeypatch.setenv("MYVARIANT_RESOLVE_ENABLED", "0")  # exercise the filter, not the resolver

    from api.services.efficacy_orchestrator.models import EfficacyRequest
    from api.services.efficacy_orchestrator.sequence_processor import SequenceProcessor

    mutations = [
        {"gene": "MBD4", "hgvs_p": "p.Glu359Ter", "chrom": "3", "pos": 129430000,
         "ref": "G", "alt": "T", "build": "GRCh38"},
        {"gene": "PDGFRA", "hgvs_p": "p.Asp842Val", "chrom": "4", "pos": 54733155,
         "ref": "A", "alt": "T", "build": "GRCh38"},
    ]
    assert len(mutations) == 2  # non-vacuous input

    request = EfficacyRequest(
        model_id="evo2_1b",
        mutations=mutations,
        disease="ovarian_cancer",
        germline_status="unknown",
        tumor_context={},
        options={"fast": True, "allow_heuristic_sequence": True},
    )
    _scores, receipts = await SequenceProcessor().score_sequences(
        request, {"evo_max_flanks": 1}
    )

    excluded = receipts.get("variants_excluded") or []
    excluded_genes = {
        str((e.get("variant") or {}).get("gene", "")).upper() for e in excluded
    }
    assert "MBD4" not in excluded_genes, excluded
    assert "PDGFRA" not in excluded_genes, excluded


# ---------------------------------------------------------------------------
# (c) Hematologic safety hold
# ---------------------------------------------------------------------------
def test_blasts_pct_14_triggers_hematologic_hold():
    assert hematologic_safety_hold_active(blasts_pct=14.0) is True


def test_blasts_pct_below_threshold_does_not_hold():
    assert hematologic_safety_hold_active(blasts_pct=1.0) is False


# ---------------------------------------------------------------------------
# (d) Evo tier honesty
# ---------------------------------------------------------------------------
def test_tier_resolver_marks_degraded_when_7b_unconfigured(monkeypatch):
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.delenv("EVO_DEFAULT_MODEL", raising=False)
    out = resolve_evo_tier()
    assert out["model_id"] != "evo2_7b"
    assert out["evo2_tier_degraded"] is True
    assert out["reason"] in {"EVO_URL_7B_UNCONFIGURED", "NO_EVO_TIER_CONFIGURED"}


def test_tier_resolver_uses_7b_when_configured(monkeypatch):
    monkeypatch.setenv("EVO_URL_7B", "https://example-7b.modal.run")
    monkeypatch.delenv("EVO_DEFAULT_MODEL", raising=False)
    out = resolve_evo_tier()
    assert out["model_id"] == "evo2_7b"
    assert out["evo2_tier_degraded"] is False


# ---------------------------------------------------------------------------
# Commit 2 (a): gene-locus guard
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tp53_at_legacy_grch37_locus_triggers_422_locus_mismatch():
    """
    TP53 R175H supplied with the legacy GRCh37 coordinate chr17:7577120 must be
    refused. GRCh38 at that position independently reads G, so a REF check alone
    cannot catch it — only the gene-locus guard can.
    """
    from fastapi import HTTPException

    from api.services.ayesha_fit.bundle_orchestrator import (
        normalize_profile_variants_grch38,
    )

    profile = {
        "somatic_mutations": [
            {"gene": "TP53", "hgvs_c": "c.524G>A", "chrom": "17", "pos": 7577120,
             "ref": "G", "alt": "A"}
        ]
    }
    with pytest.raises(HTTPException) as exc:
        await normalize_profile_variants_grch38(profile)

    assert exc.value.status_code == 422, exc.value.detail
    detail = exc.value.detail
    assert detail["error"] == "LOCUS_MISMATCH"
    assert detail["supplied"]["pos"] == 7577120
    assert detail["resolved_grch38"]["pos"] == 7675088


@pytest.mark.asyncio
async def test_tp53_at_correct_grch38_locus_passes_guard():
    """The same variant at its true GRCh38 locus must pass (no over-rejection)."""
    from api.services.ayesha_fit.bundle_orchestrator import (
        normalize_profile_variants_grch38,
    )

    profile = {
        "somatic_mutations": [
            {"gene": "TP53", "hgvs_c": "c.524G>A", "chrom": "17", "pos": 7675088,
             "ref": "C", "alt": "T"}
        ]
    }
    receipt = await normalize_profile_variants_grch38(profile)
    assert receipt["resolved_count"] >= 1, receipt
    assert receipt["receipts"][0]["locus_guard"] == "verified"


# ---------------------------------------------------------------------------
# Commit 2 (b): HGVS-only MBD4 / PDGFRA acquire GRCh38 coords at ingress
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_hgvs_only_mbd4_and_pdgfra_get_grch38_coords_at_ingress():
    from api.services.ayesha_fit.bundle_orchestrator import (
        normalize_profile_variants_grch38,
    )

    profile = {
        "somatic_mutations": [
            {"gene": "MBD4", "hgvs_c": "c.1293delA"},
            {"gene": "PDGFRA", "hgvs_c": "c.2525A>T"},
        ]
    }
    receipt = await normalize_profile_variants_grch38(profile)

    assert receipt["attempted_count"] == 2, receipt
    assert receipt["resolved_count"] == 2, receipt

    by_gene = {m["gene"]: m for m in profile["somatic_mutations"]}
    for gene in ("MBD4", "PDGFRA"):
        m = by_gene[gene]
        assert m.get("chrom"), f"{gene} missing chrom: {m}"
        assert m.get("pos"), f"{gene} missing pos: {m}"
        assert m.get("ref") and m.get("alt"), f"{gene} missing alleles: {m}"
        assert m.get("build") == "GRCh38", m


# ---------------------------------------------------------------------------
# Commit 2 (c): the 512-window trap
# ---------------------------------------------------------------------------
def test_window_metrics_recovers_nats_from_1024_ladder():
    """
    The live testing-123 ladder is [1024, 2048, 4096, 8192]. Under the old
    max_w_for_total=512 filter every window was discarded and total_delta_nats
    came back None, so the 12.0-nat primary_quantitative_driver gate could never fire.
    """
    from api.routers.evo import _enrich_evo2_window_metrics

    resp = {
        "min_delta": -0.017968595027923584,
        "window_used": 1024,
        "provenance": {"deltas": [
            {"window": 1024, "delta": -0.017968595027923584},
            {"window": 2048, "delta": -0.009419918060302734},
            {"window": 4096, "delta": -0.004197180271148682},
            {"window": 8192, "delta": -0.001961648464202881},
        ]},
    }
    out = _enrich_evo2_window_metrics(dict(resp), ref="C", alt="T")

    assert out["total_delta_nats"] == pytest.approx(18.40, abs=0.05)
    assert out["total_delta_nats"] > 12.0  # clears primary_quantitative_driver
    assert out["window_used"] == 1024
    assert out["focal_delta"] == pytest.approx(0.017969, abs=1e-5)
    assert (out["provenance"] or {})["window_fallback"]["window_used_for_total"] == 1024


def test_window_metrics_unchanged_when_focal_window_present():
    """Ladders that do contain a <=512 window must keep their calibrated behavior."""
    from api.routers.evo import _enrich_evo2_window_metrics

    resp = {"min_delta": -0.02, "provenance": {"deltas": [
        {"window": 128, "delta": -0.05},
        {"window": 512, "delta": -0.02},
        {"window": 2048, "delta": -0.001},
    ]}}
    out = _enrich_evo2_window_metrics(dict(resp), ref="C", alt="T")

    assert out["total_delta_nats"] == pytest.approx(10.24, abs=0.01)  # 512 * 0.02
    assert out["window_used"] == 512
    assert "window_fallback" not in (out.get("provenance") or {})
