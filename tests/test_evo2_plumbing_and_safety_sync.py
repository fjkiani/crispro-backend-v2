"""Step B verification for fix/evo2-plumbing-and-safety-sync (RUO).

Covers:
  (a) wrong-ref chr17:7577120 G>A declared as GRCh38 is rejected 422 REF_MISMATCH
  (b) MBD4 and PDGFRA survive ingress normalization (not in variants_excluded)
  (c) blasts_pct=14.0 trips the hematologic safety hold
  (d) the Evo tier resolver never labels a tier whose URL is unconfigured
"""
import time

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
        # AK's real PDGFRA VUS is p.Ser755Pro (c.2263T>C), GRCh38 4:54280422 T>C --
        # NOT the GIST hotspot p.Asp842Val, which belongs to a different patient class.
        {"gene": "PDGFRA", "hgvs_p": "p.Ser755Pro", "chrom": "4", "pos": 54280422,
         "ref": "T", "alt": "C", "build": "GRCh38"},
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
            {"gene": "PDGFRA", "hgvs_c": "c.2263T>C"},  # AK's real VUS (p.Ser755Pro)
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


# ---------------------------------------------------------------------------
# (e) Directional disruption: abs() sign erasure
# ---------------------------------------------------------------------------
def test_positive_delta_is_not_flipped_into_disruption():
    """
    delta = alt_ll - ref_ll. A POSITIVE delta means the alt allele is more likely
    than ref (stabilizing). abs() used to convert that into a damaging-looking
    shock, so a stabilizing variant scored like a pathogenic one.
    """
    from api.routers.evo import _enrich_evo2_window_metrics

    stabilizing = {"min_delta": 0.02, "provenance": {"deltas": [
        {"window": 1024, "delta": 0.02},
    ]}}
    out_pos = _enrich_evo2_window_metrics(dict(stabilizing), ref="C", alt="T")

    assert out_pos["total_delta_nats"] == 0.0
    prov_pos = out_pos["provenance"] or {}
    assert prov_pos["signed_min_delta"] == pytest.approx(0.02)
    assert prov_pos["positive_delta_no_disruption"] is True
    assert prov_pos["signed_deltas"] == [{"window": 1024, "delta": 0.02}]

    disruptive = {"min_delta": -0.02, "provenance": {"deltas": [
        {"window": 1024, "delta": -0.02},
    ]}}
    out_neg = _enrich_evo2_window_metrics(dict(disruptive), ref="C", alt="T")

    assert out_neg["total_delta_nats"] == pytest.approx(20.48, abs=1e-6)
    assert (out_neg["provenance"] or {})["signed_min_delta"] == pytest.approx(-0.02)
    assert "positive_delta_no_disruption" not in (out_neg["provenance"] or {})


@pytest.mark.asyncio
async def test_scorer_sequence_disruption_zero_for_positive_delta(monkeypatch):
    """EssentialityScorer must report 0.0 sequence_disruption for a stabilizing delta."""
    from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer
    from api.services.synthetic_lethality.models import MutationInput

    scorer = EssentialityScorer()

    async def _fake_pos(mutation, model_id=None):
        return 0.0, 1024, {
            "ok": True,
            "engine": "evo_proxy",
            "response": {
                "min_delta": 0.02,
                "signed_min_delta": 0.02,
                "total_delta_nats": 0.0,
                "window_used": 1024,
                "provenance": {"total_delta_nats": 0.0, "signed_min_delta": 0.02},
            },
        }

    async def _fake_neg(mutation, model_id=None):
        return 0.02, 1024, {
            "ok": True,
            "engine": "evo_proxy",
            "response": {
                "min_delta": -0.02,
                "signed_min_delta": -0.02,
                "total_delta_nats": 20.48,
                "window_used": 1024,
                "provenance": {"total_delta_nats": 20.48, "signed_min_delta": -0.02},
            },
        }

    mut = MutationInput(
        gene="TP53", chrom="17", pos=7675088, ref="C", alt="T", consequence="missense_variant"
    )

    monkeypatch.setattr(scorer, "_get_evo2_score", _fake_pos)
    pos = await scorer.score(mut, disease="ovarian_cancer")
    assert pos.sequence_disruption == 0.0

    monkeypatch.setattr(scorer, "_get_evo2_score", _fake_neg)
    neg = await scorer.score(mut, disease="ovarian_cancer")
    assert neg.sequence_disruption > pos.sequence_disruption


# ---------------------------------------------------------------------------
# Commit 3: an explicitly configured live endpoint must beat a dead default URL
# ---------------------------------------------------------------------------
def test_unspecified_model_prefers_env_configured_tier_over_hardcoded_default(monkeypatch):
    """
    EVO_URL_40B defaults to a host that no longer serves. When a caller names no
    model_id, the proxy used to substitute DEFAULT_EVO_MODEL (evo2_40b) and hit that
    dead host, returning fallback=no_signal with min_delta=None -- even though an
    operator had explicitly configured a live endpoint. The default must defer to the
    tier that was actually configured, and say so.
    """
    from api.config import evo_tier_url_source, resolve_default_evo_model

    monkeypatch.setenv("EVO_URL_1B", "https://testing-123--main-evoservicewrapper-api.modal.run")
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.delenv("EVO_URL_40B", raising=False)

    assert evo_tier_url_source("evo2_1b") == "env"
    assert evo_tier_url_source("evo2_40b") == "default"

    resolved = resolve_default_evo_model()
    assert resolved["model_id"] == "evo2_1b", resolved
    assert resolved["degraded_from_system_default"] is True, resolved
    assert resolved["reason"] == "SYSTEM_DEFAULT_URL_FROM_HARDCODED_DEFAULT", resolved


def test_explicit_model_id_is_never_overridden_by_default_resolution(monkeypatch):
    """Tier selection only applies when the caller named none; an explicit ask stands."""
    from api.config import _normalize_evo_model_id

    monkeypatch.setenv("EVO_URL_1B", "https://testing-123--main-evoservicewrapper-api.modal.run")
    assert _normalize_evo_model_id("evo2_40b") == "evo2_40b"
    assert _normalize_evo_model_id("evo2_7b") == "evo2_7b"


def test_resolve_evo_tier_skips_hardcoded_default_when_env_tier_exists(monkeypatch):
    """resolve_evo_tier must not hand back the dead 40B host while 1B is configured."""
    from api.services.ayesha_fit.service import resolve_evo_tier

    monkeypatch.setenv("EVO_URL_1B", "https://testing-123--main-evoservicewrapper-api.modal.run")
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.delenv("EVO_DEFAULT_MODEL", raising=False)
    monkeypatch.delenv("EVO_URL_40B", raising=False)

    tier = resolve_evo_tier()
    assert tier["model_id"] == "evo2_1b", tier
    assert tier["url_source"] == "env", tier
    # 7B is unverified, so the result must stay stamped degraded.
    assert tier["evo2_tier_degraded"] is True, tier
    assert tier["reason"] == "EVO_URL_7B_UNCONFIGURED", tier


# ---------------------------------------------------------------------------
# Directional disruption: a positive delta is NOT damage
# ---------------------------------------------------------------------------
def test_positive_delta_yields_zero_nats_and_zero_disruption():
    """
    delta_mean > 0 means the ALT allele is MORE likely than REF under Evo 2 --
    a stabilizing change. Taking abs() would convert that into a fake disruption
    score indistinguishable from a damaging variant.
    """
    from api.routers.evo import _enrich_evo2_window_metrics
    from api.services.sequence_scorers.utils import calibrate_evo2_nats

    out = _enrich_evo2_window_metrics(
        {"min_delta": 0.02, "deltas": [{"window": 1024, "delta": 0.02}], "window_used": 1024},
        ref="C", alt="T",
    )
    prov = out["provenance"]

    assert prov["total_delta_nats"] == 0.0, prov
    assert calibrate_evo2_nats(float(prov["total_delta_nats"])) == 0.0, prov
    assert prov["focal_delta"] == 0.0, prov
    # The measured window is still named, and the signed value survives for audit.
    assert prov["signed_deltas"] == [{"window": 1024, "delta": 0.02}], prov
    assert prov["disruption_direction_gate"] == "negative_delta_only", prov


def test_negative_delta_of_same_magnitude_yields_full_nats():
    """Non-vacuity companion: the identical magnitude, negated, must score 20.48 nats."""
    from api.routers.evo import _enrich_evo2_window_metrics

    out = _enrich_evo2_window_metrics(
        {"min_delta": -0.02, "deltas": [{"window": 1024, "delta": -0.02}], "window_used": 1024},
        ref="C", alt="T",
    )
    prov = out["provenance"]

    assert prov["total_delta_nats"] == pytest.approx(20.48, abs=1e-6), prov
    assert prov["focal_delta"] == pytest.approx(0.02, abs=1e-9), prov
    assert prov["effective_length_bp"] == 1024, prov


@pytest.mark.asyncio
async def test_scorer_reports_zero_disruption_for_stabilizing_variant(monkeypatch):
    """
    The same direction gate must hold in EssentialityScorer: a +delta upstream
    response has to come back as 0.0 disruption, not abs(+delta).
    """
    import httpx

    from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer
    from api.services.synthetic_lethality.models import MutationInput

    class _Resp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    def _make_post(payload):
        async def _post(self, url, **kwargs):
            return _Resp(payload)
        return _post

    mutation = MutationInput(gene="TP53", hgvs_c="c.639A>G", chrom="17",
                             pos=7674892, ref="T", alt="C")

    monkeypatch.setattr(httpx.AsyncClient, "post",
                        _make_post({"min_delta": 0.02, "total_delta_nats": 0.0,
                                    "window_used": 1024}))
    disruption, window, receipt = await EssentialityScorer("http://evo-proxy.test")._get_evo2_score(
        mutation, model_id="evo2_1b")

    assert receipt["ok"] is True, receipt            # non-vacuous: the call succeeded
    assert window == 1024, receipt
    assert disruption == 0.0, receipt
    # Signed value preserved so a stabilizing variant is auditable, not erased.
    assert receipt["response"]["signed_min_delta"] == 0.02, receipt

    monkeypatch.setattr(httpx.AsyncClient, "post",
                        _make_post({"min_delta": -0.02, "total_delta_nats": 20.48,
                                    "window_used": 1024}))
    disruption_neg, _, receipt_neg = await EssentialityScorer("http://evo-proxy.test")._get_evo2_score(
        mutation, model_id="evo2_1b")

    assert disruption_neg == pytest.approx(0.02, abs=1e-9), receipt_neg
    assert disruption_neg > disruption, "damaging must outrank stabilizing"


# ---------------------------------------------------------------------------
# Decision 1+2: evo2_7b @ 4096bp window selection, self-consistent provenance,
# and the provisional 3-band gate.
#
# Ladders below are the VERBATIM per-window deltas returned by the live H100
# endpoint https://testing-123--evo-service-7b-evo7bservice-api.us-east.modal.run
# during the 15-variant Ensembl-verified calibration run.
# ---------------------------------------------------------------------------

# PDGFRA p.S755P, GRCh38 4:54280422 T>C (AK's real VUS)
_PDGFRA_7B_LADDER = {
    1024: -0.0009520053863525391,
    2048: -0.001478433609008789,
    4096: -0.0020366907119750977,
    8192: -0.0011217594146728516,
}

# TP53 p.R213R, GRCh38 17:7674892 T>C (gnomAD AF 0.0146, synonymous benign).
# Note 1024 is POSITIVE (alt more likely than ref) while 4096 is negative.
_TP53_R213R_7B_LADDER = {
    1024: 0.0012272000312805176,
    2048: 0.00028705596923828125,
    4096: -8.821487426757812e-05,
    8192: 0.00015091896057128906,
}


def _ladder_result(ladder, min_delta=None):
    """Shape a result the way the upstream multiscale endpoint returns it."""
    md = min_delta if min_delta is not None else min(ladder.values())
    return {
        "min_delta": md,
        "window_used": next(w for w, d in ladder.items() if d == md),
        "provenance": {"deltas": [{"window": w, "delta": d} for w, d in ladder.items()]},
    }


def _assert_provenance_invariants(out):
    """
    Invariant 1: effective_length_bp * max(0, -selected_window_signed_delta)
                 == total_delta_nats (the reported pair is arithmetically closed).
    Invariant 2: positive_delta_no_disruption => selected delta is NEVER negative.
    """
    prov = out.get("provenance") or {}
    eff = prov["effective_length_bp"]
    sel = prov["selected_window_signed_delta"]
    assert round(eff * max(0.0, -sel), 6) == pytest.approx(
        round(prov["total_delta_nats"], 6), abs=1e-4
    ), prov
    assert prov["signed_min_delta"] == sel, "signed_min_delta must alias the selected window"
    if prov.get("positive_delta_no_disruption"):
        assert sel >= 0.0, f"no-disruption verdict stamped with negative delta: {prov}"


def test_7b_pins_4096_window_and_closes_the_nats_arithmetic():
    """
    On evo2_1b this PDGFRA ladder tripped window_fallback (no window <=512) and
    reported 1024 * 0.000952 = 0.9749 nats while stamping signed_min_delta from the
    4096 window (-0.002037) -- so eff_len * |signed_min_delta| = 2.086 != 0.9749.
    On evo2_7b the 4096 window is eligible and pinned, and the pair must close.
    """
    from api.routers.evo import _enrich_evo2_window_metrics

    out = _enrich_evo2_window_metrics(
        _ladder_result(_PDGFRA_7B_LADDER), ref="T", alt="C", model_id="evo2_7b"
    )
    prov = out["provenance"]

    assert prov["effective_length_bp"] == 4096
    assert prov["window_selection"] == "pinned_4096_wide_tier"
    assert "window_fallback" not in prov, "4096 is eligible on 7B; fallback must not fire"
    assert prov["total_delta_nats"] == pytest.approx(8.342285, abs=1e-4)
    assert prov["selected_window_signed_delta"] == pytest.approx(-0.002037, abs=1e-6)
    _assert_provenance_invariants(out)


def test_1b_keeps_focal_cap_and_still_closes_the_arithmetic():
    """evo2_1b behaviour is unchanged (fallback to 1024), but no longer self-contradictory."""
    from api.routers.evo import _enrich_evo2_window_metrics

    out = _enrich_evo2_window_metrics(
        _ladder_result(_PDGFRA_7B_LADDER), ref="T", alt="C", model_id="evo2_1b"
    )
    prov = out["provenance"]

    assert prov["effective_length_bp"] == 1024, "1B must keep the focal cap"
    assert prov["window_fallback"]["max_w_for_total"] == 512
    assert prov["total_delta_nats"] == pytest.approx(0.974854, abs=1e-4)
    # The defect being fixed: this used to be -0.002037 (the 4096 window's delta).
    assert prov["selected_window_signed_delta"] == pytest.approx(-0.000952, abs=1e-6)
    assert prov["upstream_min_delta"] == pytest.approx(-0.002037, abs=1e-6)
    assert prov["upstream_min_delta_window"] == 4096
    _assert_provenance_invariants(out)


def test_benign_selected_delta_never_flips_sign_against_measured_window():
    """
    TP53 p.R213R measures POSITIVE at 1024 and negative at 4096. Whichever window is
    selected, the stamped delta must be that window's delta -- a no-disruption verdict
    must never carry a negative delta borrowed from a different window.
    """
    from api.routers.evo import _enrich_evo2_window_metrics

    # 1B: falls back to 1024, where the delta is POSITIVE -> 0 nats, positive stamp.
    out_1b = _enrich_evo2_window_metrics(
        _ladder_result(_TP53_R213R_7B_LADDER), ref="T", alt="C", model_id="evo2_1b"
    )
    prov_1b = out_1b["provenance"]
    assert prov_1b["effective_length_bp"] == 1024
    assert prov_1b["total_delta_nats"] == 0.0
    assert prov_1b["positive_delta_no_disruption"] is True
    assert prov_1b["selected_window_signed_delta"] == pytest.approx(0.001227, abs=1e-6)
    assert prov_1b["selected_window_signed_delta"] >= 0.0
    # The upstream cross-window minimum is still reported, under its own name.
    assert prov_1b["upstream_min_delta"] == pytest.approx(-0.000088, abs=1e-6)
    assert prov_1b["upstream_min_delta_window"] == 4096
    _assert_provenance_invariants(out_1b)

    # 7B: pins 4096, where the delta IS negative -> a small real shock.
    out_7b = _enrich_evo2_window_metrics(
        _ladder_result(_TP53_R213R_7B_LADDER), ref="T", alt="C", model_id="evo2_7b"
    )
    prov_7b = out_7b["provenance"]
    assert prov_7b["effective_length_bp"] == 4096
    assert prov_7b["selected_window_signed_delta"] == pytest.approx(-0.000088, abs=1e-6)
    assert prov_7b["total_delta_nats"] == pytest.approx(0.361328, abs=1e-3)
    _assert_provenance_invariants(out_7b)


@pytest.mark.parametrize(
    "label,nats,expected_band",
    [
        # Measured on the live 7B endpoint at 4096bp during calibration:
        ("DNMT3A_p.R882H_ClinVar_pathogenic", 7.510010, "MODERATE_PROVISIONAL"),
        ("IDH2_p.R140Q_ClinVar_pathogenic", 11.843994, "MODERATE_PROVISIONAL"),
        ("TP53_p.R175H_AK", 12.192871, "HIGH_CONFIDENCE"),
        ("PDGFRA_p.S755P_AK_VUS", 8.342285, "MODERATE_PROVISIONAL"),
        ("TP53_p.P72R_benign_AF0.716", 6.573730, "LOW_OR_BENIGN_RANGE"),
        ("PDGFRA_p.S478P_benign_AF0.12", 0.0, "LOW_OR_BENIGN_RANGE"),
    ],
)
def test_7b_4096_three_band_promotion(label, nats, expected_band):
    """The whole pilot panel must land in its measured band at 4096bp on 7B."""
    from api.services.sequence_scorers.utils import evo2_disruption_band

    assert evo2_disruption_band(nats, model_id="evo2_7b", window_bp=4096) == expected_band, label


def test_moderate_band_is_7b_wide_window_only():
    """
    The 7.0 edge came from n=12 at 4096bp on 7B. It must not leak onto evo2_1b, nor
    onto a 7B score measured at a narrow window the pilot never covered.
    """
    from api.services.sequence_scorers.utils import evo2_disruption_band

    assert evo2_disruption_band(7.51, model_id="evo2_1b", window_bp=512) == "LOW_OR_BENIGN_RANGE"
    assert evo2_disruption_band(7.51, model_id="evo2_7b", window_bp=1024) == "LOW_OR_BENIGN_RANGE"
    assert evo2_disruption_band(7.51, model_id="evo2_7b", window_bp=4096) == "MODERATE_PROVISIONAL"
    # 12.0 remains a hard HIGH edge on every tier.
    assert evo2_disruption_band(12.0, model_id="evo2_1b", window_bp=512) == "HIGH_CONFIDENCE"


def test_moderate_band_is_stamped_provisional_in_provenance():
    """A 7-12 nat promotion must never look like a validated HIGH call."""
    from api.routers.evo import _enrich_evo2_window_metrics

    out = _enrich_evo2_window_metrics(
        _ladder_result({4096: -0.0020366907119750977}), ref="T", alt="C", model_id="evo2_7b"
    )
    prov = out["provenance"]
    assert prov["disruption_band"] == "MODERATE_PROVISIONAL"
    assert prov["calibration_status"] == "PROVISIONAL_PILOT_N12_4096BP_PENDING_LARGE_BENCHMARK"


def test_7b_4096_calibration_does_not_crush_weakest_pathogenic_or_inflate_benign():
    """
    Hill(delta_0=8.0) is a 1B curve. At 4096bp on 7B it must keep the weakest true
    pathogenic (7.51) above the strongest benign (6.57) with real separation, and must
    put the HIGH edge at the 0.70 the heuristic controller already acts on.
    """
    from api.services.sequence_scorers.utils import calibrate_evo2_nats_tiered

    def c(n):
        return calibrate_evo2_nats_tiered(n, model_id="evo2_7b", window_bp=4096)

    benign_max, path_min = c(6.573730), c(7.510010)
    assert path_min > benign_max, (path_min, benign_max)
    assert benign_max < 0.45, "the measured benign ceiling must stay below the MODERATE edge"
    assert c(12.0) == pytest.approx(0.70, abs=1e-6), "HIGH edge pinned to the 0.70 HC trigger"
    assert c(62.709473) > 0.98, "MBD4 frameshift must still saturate"
    assert c(0.0) == 0.0
    # Monotonic across the whole pilot range.
    xs = [0.0, 0.36, 2.29, 6.57, 7.51, 8.34, 11.84, 12.19, 29.94, 62.71]
    ys = [c(x) for x in xs]
    assert ys == sorted(ys), ys


def test_1b_calibration_curve_is_byte_identical():
    """Legacy tier must be untouched by the 7B work."""
    from api.services.sequence_scorers.utils import (
        calibrate_evo2_nats,
        calibrate_evo2_nats_tiered,
    )

    for n in (0.0, 1.0, 6.57, 7.51, 12.0, 18.4, 62.7):
        assert calibrate_evo2_nats_tiered(n, model_id="evo2_1b", window_bp=512) == calibrate_evo2_nats(n)
        assert calibrate_evo2_nats_tiered(n, model_id=None, window_bp=None) == calibrate_evo2_nats(n)


# ---------------------------------------------------------------------------
# Decision 3: the 300s synchronous DepMap download must not fire in a request
# ---------------------------------------------------------------------------
def test_depmap_never_downloads_at_runtime_when_disabled(tmp_path, monkeypatch):
    """
    depmap_loader.py called a SYNCHRONOUS httpx.get(timeout=300) on a cold cache,
    which blocks the event loop long enough for the platform to 502. With runtime
    download disabled it must fail closed immediately and never touch the network.
    """
    from api.services.synthetic_lethality.v3.data import depmap_loader

    monkeypatch.setenv("DEPMAP_ALLOW_RUNTIME_DOWNLOAD", "false")

    calls = []

    def _boom(*a, **k):
        calls.append(a)
        raise AssertionError("httpx.get must NEVER be called when runtime download is disabled")

    monkeypatch.setattr(depmap_loader.httpx, "get", _boom)
    monkeypatch.setattr(depmap_loader, "_cache_path", lambda name: tmp_path / f"{name}.parquet")
    assert not (tmp_path / "mutations.parquet").exists()  # non-vacuous: cache really is cold

    t0 = time.time()
    with pytest.raises(depmap_loader.DepMapDataUnavailableError) as ei:
        depmap_loader._load_or_download("mutations", "https://example.invalid/mutations.csv")
    elapsed_ms = (time.time() - t0) * 1000.0

    assert calls == [], "network was touched despite the gate"
    assert ei.value.code == "cache_missing_runtime_download_disabled"
    assert elapsed_ms < 1000.0, f"fail-closed took {elapsed_ms:.1f}ms; must be immediate"


def test_depmap_runtime_download_is_opt_in(monkeypatch):
    """Default is OFF; only an explicit opt-in re-enables the blocking download."""
    from api.services.synthetic_lethality.v3.data import depmap_loader

    monkeypatch.delenv("DEPMAP_ALLOW_RUNTIME_DOWNLOAD", raising=False)
    assert depmap_loader.runtime_download_allowed() is False
    for truthy in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv("DEPMAP_ALLOW_RUNTIME_DOWNLOAD", truthy)
        assert depmap_loader.runtime_download_allowed() is True, truthy
    for falsy in ("0", "false", "no", ""):
        monkeypatch.setenv("DEPMAP_ALLOW_RUNTIME_DOWNLOAD", falsy)
        assert depmap_loader.runtime_download_allowed() is False, falsy


@pytest.mark.asyncio
async def test_provisional_band_disclosed_even_when_another_gene_is_high_confidence():
    """
    AK's real case: MBD4 at 62.71 nats (HIGH) alongside PDGFRA at 8.34 (PROVISIONAL).
    The top band is HIGH, but the provisional basis of PDGFRA must still be disclosed
    -- otherwise one strong gene silently launders an n=12 pilot promotion.
    """
    from api.services.synthetic_lethality.heuristic_controller import HeuristicController
    from api.services.synthetic_lethality.models import SyntheticLethalityResult

    class _Score:
        def __init__(self, gene, nats, band):
            self.gene = gene
            self.sequence_disruption = 0.9 if band == "HIGH_CONFIDENCE" else 0.5
            self.evo2_raw_delta = 0.01
            self.flags = {
                "evo2_called": True,
                "evo2_delta_nats": nats,
                "evo2_model": "evo2_7b",
                "evo2_window_used": 4096,
                "evo2_disruption_band": band,
            }

    scores = [
        _Score("MBD4", 62.709473, "HIGH_CONFIDENCE"),
        _Score("PDGFRA", 8.342285, "MODERATE_PROVISIONAL"),
    ]
    assert len(scores) == 2  # non-vacuous

    result = SyntheticLethalityResult(disease="ovarian_cancer")
    HeuristicController().apply(
        result=result,
        essentiality_scores=scores,
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=[],
    )

    prov = result.provenance or {}
    assert prov["disruption_band"] == "HIGH_CONFIDENCE"
    assert prov["calibration_status"] == "PROVISIONAL_PILOT_N12_4096BP_PENDING_LARGE_BENCHMARK"
    assert prov["provisional_band_genes"] == ["PDGFRA"]


# ---------------------------------------------------------------------------
# Loopback 404 trap: in-process scoring + explicit remote 404
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_default_local_scorer_calls_core_in_process_not_loopback_http(monkeypatch):
    """
    Default api_base is http://127.0.0.1:8000. On this host that port can be a
    foreign listener that 404s without raising ConnectError, which used to make
    Evo2 silently score 0.0. Default/loopback execution must call
    _score_variant_multi_core directly and never POST to 127.0.0.1:8000.
    """
    import httpx

    from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer
    from api.services.synthetic_lethality.models import MutationInput

    core_calls = []
    http_calls = []

    async def _fake_core(request):
        core_calls.append(dict(request))
        return {
            "min_delta": -0.02,
            "total_delta_nats": 20.48,
            "window_used": 1024,
            "provenance": {
                "model": "evo2_1b",
                "selected_window_signed_delta": -0.02,
                "total_delta_nats": 20.48,
                "effective_length_bp": 1024,
            },
        }

    async def _http_must_not_run(self, url, **kwargs):
        http_calls.append(url)
        raise AssertionError(f"loopback HTTP must not be called, got {url}")

    monkeypatch.setattr("api.routers.evo._score_variant_multi_core", _fake_core)
    monkeypatch.setattr(httpx.AsyncClient, "post", _http_must_not_run)

    mutation = MutationInput(
        gene="TP53", hgvs_c="c.524G>A", chrom="17", pos=7675088, ref="C", alt="T"
    )
    # Unset-style default AND explicit loopback must both stay in-process.
    for api_base in (None, "http://127.0.0.1:8000", "http://localhost:8000"):
        core_calls.clear()
        http_calls.clear()
        scorer = EssentialityScorer() if api_base is None else EssentialityScorer(api_base)
        disruption, window, receipt = await scorer._get_evo2_score(mutation, model_id="evo2_1b")
        assert http_calls == [], (api_base, http_calls)
        assert len(core_calls) == 1, (api_base, core_calls)
        assert receipt["ok"] is True, receipt
        assert receipt["engine"] == "evo_in_process", receipt
        assert window == 1024, receipt
        assert disruption == pytest.approx(0.02, abs=1e-9), receipt


@pytest.mark.asyncio
async def test_explicit_remote_404_stamps_evo2_error_instead_of_silent_zero(monkeypatch):
    """A remote api_base that 404s must surface evo2_error; never a silent 0.0."""
    import httpx

    from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer
    from api.services.synthetic_lethality.models import MutationInput

    class _Resp:
        status_code = 404
        text = '{"detail":"Not Found"}'

        def json(self):
            return {"detail": "Not Found"}

    async def _post_404(self, url, **kwargs):
        return _Resp()

    monkeypatch.setattr(httpx.AsyncClient, "post", _post_404)

    mutation = MutationInput(
        gene="TP53", hgvs_c="c.524G>A", chrom="17", pos=7675088, ref="C", alt="T"
    )
    scorer = EssentialityScorer("https://evo.example.invalid")
    disruption, window, receipt = await scorer._get_evo2_score(mutation, model_id="evo2_1b")

    assert disruption == 0.0, receipt
    assert receipt["ok"] is False, receipt
    assert receipt["http_status"] == 404, receipt
    assert receipt.get("error"), "404 must carry an explicit error, not error=None"
    assert "404" in str(receipt.get("evo2_error") or receipt.get("error"))
    prov = receipt.get("provenance") or {}
    assert prov.get("evo2_error"), receipt

    # score() must copy that error onto flags so a caller cannot miss it.
    scored = await scorer.score(mutation, disease="ovarian_cancer", model_id="evo2_1b")
    assert scored.flags.get("evo2_called") is False
    assert scored.flags.get("evo2_error"), scored.flags
    assert "404" in str(scored.flags["evo2_error"])
