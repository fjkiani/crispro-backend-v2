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
    disruption, window, receipt = await EssentialityScorer("http://127.0.0.1:1")._get_evo2_score(
        mutation, model_id="evo2_1b")

    assert receipt["ok"] is True, receipt            # non-vacuous: the call succeeded
    assert window == 1024, receipt
    assert disruption == 0.0, receipt
    # Signed value preserved so a stabilizing variant is auditable, not erased.
    assert receipt["response"]["signed_min_delta"] == 0.02, receipt

    monkeypatch.setattr(httpx.AsyncClient, "post",
                        _make_post({"min_delta": -0.02, "total_delta_nats": 20.48,
                                    "window_used": 1024}))
    disruption_neg, _, receipt_neg = await EssentialityScorer("http://127.0.0.1:1")._get_evo2_score(
        mutation, model_id="evo2_1b")

    assert disruption_neg == pytest.approx(0.02, abs=1e-9), receipt_neg
    assert disruption_neg > disruption, "damaging must outrank stabilizing"
