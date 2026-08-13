"""The v4 kinetics surface must EXTEND the existing Therapy-Fit API, not fork it.

Two regressions would break the contract discipline and are tested here:

1. A parallel router / prefix appearing alongside the existing Therapy-Fit API.
2. The bundle envelope ``contract_version`` being bumped away from ``"v2.0"``.
   Consumers pin that value; the kinetics block carries its own ``"v4.0"``
   instead.

The endpoint handlers are coroutines but are driven directly with
``asyncio.run`` so this module needs no ``pytest-asyncio`` plugin.
"""
from __future__ import annotations

import asyncio
import inspect

import pytest

from api.routers.ayesha_therapy_fit import (
    MarkerKineticsFitRequest,
    MarkerObservationIn,
    router,
    tumor_marker_kinetics_contract,
    tumor_marker_kinetics_fit,
)

EXPECTED_PREFIX = "/api/ayesha/therapy-fit"
CONTRACT_PATH = f"{EXPECTED_PREFIX}/marker-kinetics/contract"
FIT_PATH = f"{EXPECTED_PREFIX}/marker-kinetics/fit"


def _paths():
    return {r.path for r in router.routes}


def _route(path):
    return next(r for r in router.routes if r.path == path)


def _get_contract():
    return asyncio.run(tumor_marker_kinetics_contract())


def _post_fit(request):
    return asyncio.run(tumor_marker_kinetics_fit(request))


def _request(**overrides):
    kwargs = dict(
        axis_id="CRC_CEA_KINETICS",
        marker_id="CEA",
        canonical_unit="UG/L",
        unit_factors_to_canonical={"UG/L": 1.0, "NG/ML": 1.0},
        early_window_end_day=56.0,
        time_kind="day",
        observations=[
            MarkerObservationIn(time=0, value=100, unit="ug/L", analyte="CEA"),
            MarkerObservationIn(time=14, value=60, unit="ug/L", analyte="CEA"),
            MarkerObservationIn(time=28, value=35, unit="ug/L", analyte="CEA"),
            MarkerObservationIn(time=42, value=20, unit="ug/L", analyte="CEA"),
        ],
    )
    kwargs.update(overrides)
    return MarkerKineticsFitRequest(**kwargs)


# ── Additive, not parallel ────────────────────────────────────────────────────
def test_kinetics_routes_live_on_the_existing_therapy_fit_router():
    assert router.prefix == EXPECTED_PREFIX
    assert CONTRACT_PATH in _paths()
    assert FIT_PATH in _paths()
    assert _route(CONTRACT_PATH).methods == {"GET"}
    assert _route(FIT_PATH).methods == {"POST"}


def test_pre_existing_therapy_fit_routes_are_untouched():
    for path in (
        f"{EXPECTED_PREFIX}/analyze",
        f"{EXPECTED_PREFIX}/bundle",
        f"{EXPECTED_PREFIX}/completeness",
        f"{EXPECTED_PREFIX}/health",
        f"{EXPECTED_PREFIX}/scenarios",
        f"{EXPECTED_PREFIX}/panel_catalog",
        f"{EXPECTED_PREFIX}/targeted-brief",
        f"{EXPECTED_PREFIX}/drug/{{drugname}}",
    ):
        assert path in _paths(), f"pre-existing route {path} disappeared"


def test_module_declares_exactly_one_router():
    import api.routers.ayesha_therapy_fit as mod
    from fastapi import APIRouter

    routers = [name for name, obj in vars(mod).items() if isinstance(obj, APIRouter)]
    assert routers == ["router"], f"a parallel router was introduced: {routers}"


# ── Contract endpoint ─────────────────────────────────────────────────────────
def test_contract_endpoint_returns_the_fail_closed_four_axis_contract():
    payload = _get_contract()
    assert payload["contract_version"] == "v4.0"
    assert payload["calibrated_axis_statuses"] == []
    assert set(payload["axes"]) == {
        "CRC_CEA_KINETICS",
        "PROSTATE_PSA_KINETICS",
        "BREAST_CA153_KINETICS",
        "LUNG_CYFRA_KINETICS",
    }
    for axis in payload["axes"].values():
        assert axis["score"] is None
        assert axis["ruo"] is True


# ── Fit endpoint ──────────────────────────────────────────────────────────────
def test_fit_endpoint_releases_k_day_and_never_a_score():
    payload = _post_fit(_request())
    assert payload["axis_id"] == "CRC_CEA_KINETICS"
    assert payload["axis_status"] == "MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED"
    assert payload["kinetics"]["k_day"] == pytest.approx(0.03833793027167849, rel=1e-12)
    assert payload["kinetics"]["k_day_unit"] == "day^-1"
    assert payload["score"] is None
    assert payload["probability"] is None
    assert payload["calibrated_survival_probability"] is None
    assert payload["qc"]["normalization_receipt"]["n_rows_input"] == 4
    assert payload["ruo"] is True


def test_fit_endpoint_scales_week_times_by_seven():
    day_payload = _post_fit(_request())
    week_payload = _post_fit(
        _request(
            time_kind="week",
            observations=[
                MarkerObservationIn(time=0, value=100, unit="ug/L", analyte="CEA"),
                MarkerObservationIn(time=2, value=60, unit="ug/L", analyte="CEA"),
                MarkerObservationIn(time=4, value=35, unit="ug/L", analyte="CEA"),
                MarkerObservationIn(time=6, value=20, unit="ug/L", analyte="CEA"),
            ],
        )
    )
    assert week_payload["kinetics"]["k_day"] == pytest.approx(
        day_payload["kinetics"]["k_day"], rel=1e-12
    )


def test_fit_endpoint_rejects_an_unregistered_axis():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        _post_fit(_request(axis_id="OVARIAN_CA125_KINETICS"))
    assert excinfo.value.status_code == 404


def test_fit_endpoint_rejects_a_foreign_analyte_in_the_payload():
    payload = _post_fit(
        _request(
            observations=[
                MarkerObservationIn(time=0, value=100, unit="ug/L", analyte="CA125"),
                MarkerObservationIn(time=14, value=60, unit="ug/L", analyte="CA125"),
                MarkerObservationIn(time=28, value=35, unit="ug/L", analyte="CA125"),
            ]
        )
    )
    assert payload["eligibility"]["status"] == "INSUFFICIENT_OBSERVATIONS"
    assert payload["qc"]["normalization_receipt"]["rejections"]["analyte_mismatch"] == 3
    assert payload["kinetics"]["k_day"] is None
    assert payload["score"] is None


def test_fit_endpoint_rejects_an_unsupported_time_kind():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        _post_fit(_request(time_kind="cycle"))
    assert excinfo.value.status_code == 422


def test_fit_request_model_accepts_no_patient_identifier_field():
    denied = {"patient_id", "subject_id", "subjid", "usubjid", "mrn", "dob"}
    for model in (MarkerKineticsFitRequest, MarkerObservationIn):
        assert not denied & set(model.model_fields), model.__name__


# ── Bundle envelope ───────────────────────────────────────────────────────────
def test_bundle_attaches_kinetics_additively_without_bumping_contract_version():
    from api.routers.ayesha_therapy_fit import ayesha_analysis_bundle

    source = inspect.getsource(ayesha_analysis_bundle)
    assert '"contract_version": "v2.0"' in source, (
        "the bundle envelope contract_version must stay v2.0"
    )
    assert '"tumor_marker_kinetics"' in source
    assert '"tumor_marker_kinetics_contract_version"' in source
