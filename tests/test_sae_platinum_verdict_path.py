"""Locked SAE platinum verdict path. Heuristic math is not the success-path number."""
from unittest.mock import AsyncMock, patch

import pytest

from api.services.resistance_prophet.schemas import (
    AlertLevel,
    ResistancePrediction,
    ResistanceRiskLevel,
    UrgencyLevel,
)
from api.services.resistance_prophet_service import ResistanceProphetService
from api.services.sae.platinum_aggregate import NATURE8_INDICES, patient_aggregate_from_variant_rows
from api.services.sae_model_service import SAEModelService, normalize_sae_feature_payload


def _nature_payload(value: float) -> dict:
    return normalize_sae_feature_payload({
        "top_features": [{"index": 27607, "value": 0.2}],
        "nature_features_downstream_100bp_abs_delta": {
            str(idx): value for idx in NATURE8_INDICES
        },
        "layer": "blocks.26",
        "weights_verified": True,
        "provenance": {"model": "Goodfire/Evo-2-Layer-26-Mixed (trained weights)"},
    })


def _heuristic_sentinel() -> ResistancePrediction:
    return ResistancePrediction(
        risk_level=ResistanceRiskLevel.HIGH,
        probability=0.91,
        confidence=0.5,
        signals_detected=[],
        signal_count=0,
        urgency=UrgencyLevel.CRITICAL,
        recommended_actions=[],
        next_line_options=[],
        rationale=["heuristic sentinel"],
        provenance={"sae_mode": "heuristic"},
        warnings=[],
        baseline_source="test",
        baseline_penalty_applied=False,
        alert_level=AlertLevel.NONE,
    )


@pytest.mark.asyncio
async def test_wt_identity_does_not_fire_and_does_not_post():
    prophet = ResistanceProphetService()
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        side_effect=AssertionError("WT ref==alt must not POST"),
    ):
        pred = await prophet.predict_resistance(
            patient_id="WT-1",
            disease_type="ovarian_cancer",
            current_sae_features={},
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class="platinum",
            mutations=[{
                "gene": "BRCA1",
                "chrom": "17",
                "pos": 43044295,
                "ref": "A",
                "alt": "A",
                "build": "GRCh38",
            }],
            return_object=True,
            mode="true_goodfire_32k_ruo",
        )
    assert pred.probability == 0.0
    assert pred.signal_count == 0
    assert pred.provenance["sae_verdict_source"] == "true_goodfire_32k_nested_formula"
    assert pred.provenance["sae_patient_aggregate"] == 0.0
    assert pred.provenance["engine"] == "Evo2SAEExtractor_RUO"


@pytest.mark.asyncio
async def test_successful_extract_sets_sae_verdict_and_skips_heuristic():
    payload = _nature_payload(0.05)
    expected = patient_aggregate_from_variant_rows([
        {"ref": "C", "alt": "T", "payload": payload},
        {"ref": "G", "alt": "A", "payload": payload},
    ])["aggregate"]
    prophet = ResistanceProphetService()
    prophet.heuristic_engine.run = AsyncMock(side_effect=AssertionError("heuristic must not verdict"))
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        return_value=payload,
    ):
        pred = await prophet.predict_resistance(
            patient_id="SAE-1",
            disease_type="ovarian_cancer",
            current_sae_features={},
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class="platinum",
            mutations=[
                {"gene": "BRCA2", "chrom": "13", "pos": 32339620, "ref": "C", "alt": "T", "build": "GRCh38"},
                {"gene": "ATM", "chrom": "11", "pos": 108267682, "ref": "G", "alt": "A", "build": "GRCh38"},
            ],
            return_object=True,
            mode="true_goodfire_32k_ruo",
        )
    assert pred.provenance["sae_verdict_source"] == "true_goodfire_32k_nested_formula"
    assert pred.provenance["sae_mode"] == "true_goodfire_32k_ruo"
    assert pred.probability == pytest.approx(expected)
    assert expected > 0
    prophet.heuristic_engine.run.assert_not_called()


@pytest.mark.asyncio
async def test_extract_failure_falls_back_to_heuristic():
    prophet = ResistanceProphetService()
    prophet.heuristic_engine.run = AsyncMock(return_value=_heuristic_sentinel())
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Modal service unreachable"),
    ):
        pred = await prophet.predict_resistance(
            patient_id="FB-1",
            disease_type="ovarian_cancer",
            current_sae_features={"features": {"27607": 0.2}},
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class="platinum",
            mutations=[{
                "gene": "BRCA1",
                "chrom": "17",
                "pos": 43044295,
                "ref": "A",
                "alt": "G",
                "build": "GRCh38",
            }],
            return_object=True,
            mode="true_goodfire_32k_ruo",
        )
    prophet.heuristic_engine.run.assert_awaited()
    assert pred.probability == pytest.approx(0.91)
    assert pred.provenance["sae_mode"] == "heuristic_fallback_only"
    assert pred.provenance["sae_verdict_source"] == "heuristic_fallback_only"
    assert "Modal service unreachable" in pred.provenance.get("fallback_reason", "")


@pytest.mark.asyncio
async def test_simulate_uses_live_sae_when_grch38_coords_exist():
    from api.services.ayesha_care_plan.resistance_service import AyeshaResistanceService

    svc = AyeshaResistanceService()
    sentinel = _heuristic_sentinel()
    sentinel.provenance = {"sae_mode": "true_goodfire_32k_ruo"}
    fake = AsyncMock(return_value=sentinel)
    svc._prophet_service = type("Prophet", (), {"predict_resistance": fake})()
    svc._test_router.route_tests = lambda prediction: ([], [])

    out = await svc.simulate_resistance_scenarios({
        "mutations": [{
            "gene": "TP53",
            "chrom": "17",
            "pos": 7674220,
            "ref": "C",
            "alt": "T",
            "build": "GRCh38",
            "assembly": "GRCh38",
        }]
    })

    kwargs = fake.await_args.kwargs
    assert kwargs["mode"] == "true_goodfire_32k_ruo"
    assert kwargs["sae_mode"] == "true_goodfire_32k_ruo"
    assert kwargs["mutations"][0]["assembly"] == "GRCh38"
    assert kwargs["tumor_context"]["genome_build"] == "GRCh38"
    assert out["sae_mode"] == "true_goodfire_32k_ruo"


@pytest.mark.asyncio
async def test_simulate_stays_heuristic_without_coordinates():
    from api.services.ayesha_care_plan.resistance_service import AyeshaResistanceService

    svc = AyeshaResistanceService()
    sentinel = _heuristic_sentinel()
    sentinel.provenance = {"sae_mode": "heuristic_fallback_only"}
    fake = AsyncMock(return_value=sentinel)
    svc._prophet_service = type("Prophet", (), {"predict_resistance": fake})()
    svc._test_router.route_tests = lambda prediction: ([], [])

    out = await svc.simulate_resistance_scenarios({"simulate_hrd": 42})

    kwargs = fake.await_args.kwargs
    assert kwargs["mode"] == "heuristic"
    assert kwargs["mutations"] is None
    assert kwargs["tumor_context"] is None
    assert out["sae_mode"] == "heuristic_fallback_only"


@pytest.mark.asyncio
async def test_simulate_cache_hit_upgrades_without_build(tmp_path, monkeypatch):
    from api.services.ayesha_care_plan import resistance_service as resistance_mod
    from api.services.ayesha_care_plan.resistance_service import AyeshaResistanceService

    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "17_7674220_C_T.json").write_text("{}")
    monkeypatch.setattr(resistance_mod, "SAE_PLATINUM_PROOF_CACHE", cache)

    svc = AyeshaResistanceService()
    sentinel = _heuristic_sentinel()
    sentinel.provenance = {"sae_mode": "true_goodfire_32k_ruo"}
    fake = AsyncMock(return_value=sentinel)
    svc._prophet_service = type("Prophet", (), {"predict_resistance": fake})()
    svc._test_router.route_tests = lambda prediction: ([], [])

    await svc.simulate_resistance_scenarios({
        "variants": [{"chrom": "17", "pos": 7674220, "ref": "C", "alt": "T"}]
    })
    assert fake.await_args.kwargs["mode"] == "true_goodfire_32k_ruo"


@pytest.mark.asyncio
async def test_simulate_explicit_grch37_does_not_upgrade_even_with_cache(tmp_path, monkeypatch):
    from api.services.ayesha_care_plan import resistance_service as resistance_mod
    from api.services.ayesha_care_plan.resistance_service import AyeshaResistanceService

    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "13_32336488_C_A.json").write_text("{}")
    monkeypatch.setattr(resistance_mod, "SAE_PLATINUM_PROOF_CACHE", cache)

    svc = AyeshaResistanceService()
    sentinel = _heuristic_sentinel()
    sentinel.provenance = {"sae_mode": "heuristic_fallback_only"}
    fake = AsyncMock(return_value=sentinel)
    svc._prophet_service = type("Prophet", (), {"predict_resistance": fake})()
    svc._test_router.route_tests = lambda prediction: ([], [])

    await svc.simulate_resistance_scenarios({
        "mutations": [{
            "chrom": "13",
            "pos": 32336488,
            "ref": "C",
            "alt": "A",
            "build": "GRCh37",
            "assembly": "GRCh37",
        }]
    })
    assert fake.await_args.kwargs["mode"] == "heuristic"
    assert fake.await_args.kwargs["mutations"] is None
