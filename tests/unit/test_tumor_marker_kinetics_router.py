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


# ══════════════════════════════════════════════════════════════════════════════
# ZETA-CORE v4: the prostate prognostic surface at the endpoint boundary
#
# The index is additive on ONE axis. These nodes drive the real handlers to prove
# three things end to end: the prostate axis releases the relative index only when
# week-15 survival is explicitly attested, every non-attested shape fails closed
# while still releasing raw ``k_day``, and the CRC path is untouched — it carries
# no prognostic surface whatsoever.
# ══════════════════════════════════════════════════════════════════════════════
from api.services.tumor_marker_kinetics.models import (  # noqa: E402
    BAND_STATUS_UNSTABLE,
    FAIL_CLOSED_KEYS,
    FIT_PRECISION_RECEIPT_REDACTED_ON_INELIGIBLE,
    LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED,
    LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED,
    PROSTATE_PROGNOSTIC_BLOCK_KEYS,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
)
from api.services.tumor_marker_kinetics.prognostic_index import (  # noqa: E402
    exploratory_relative_prognostic_band,
)

#: Anchor produced by the canonical fitter input reused across this suite.
ANCHOR_K_DAY = 0.03833793027167849
ANCHOR_PERCENTILE = 0.9539617085054027
ANCHOR_Z_RANK = 1.6845440026314946
ANCHOR_MULTIPLIER = 0.7474689013570107

PROGNOSTIC_SURFACE_KEYS = (
    "relative_prognostic_index",
    "landmark_attestation",
    "prognostic_index_disclosure",
    "capability_separation",
    # D5: the individual fit-precision receipt is part of the prostate-only
    # surface and must stay disjoint from every other axis.
    "fit_precision_receipt",
)


def _psa_request(**overrides):
    """A prostate PSA request built on the same four-point canonical series."""
    kwargs = dict(
        axis_id="PROSTATE_PSA_KINETICS",
        marker_id="PSA",
        canonical_unit="NG/ML",
        unit_factors_to_canonical={"NG/ML": 1.0, "UG/L": 1.0},
        early_window_end_day=56.0,
        time_kind="day",
        observations=[
            MarkerObservationIn(time=0, value=100, unit="ng/mL", analyte="PSA"),
            MarkerObservationIn(time=14, value=60, unit="ng/mL", analyte="PSA"),
            MarkerObservationIn(time=28, value=35, unit="ng/mL", analyte="PSA"),
            MarkerObservationIn(time=42, value=20, unit="ng/mL", analyte="PSA"),
        ],
    )
    kwargs.update(overrides)
    return MarkerKineticsFitRequest(**kwargs)


def _attested_psa_request(**overrides):
    return _psa_request(
        landmark_confirmed=True, survived_through_landmark_day=140.0, **overrides
    )


# ── The two additive request fields ───────────────────────────────────────────
def test_the_fit_request_gained_exactly_two_optional_landmark_fields():
    fields = MarkerKineticsFitRequest.model_fields
    for name in ("landmark_confirmed", "survived_through_landmark_day"):
        assert name in fields, f"{name} missing from the fit request model"
        assert fields[name].default is None, f"{name} must default to None"
        assert not fields[name].is_required(), f"{name} must stay optional"
    landmark_fields = {n for n in fields if "landmark" in n and n != "early_window_end_day"}
    assert landmark_fields == {"landmark_confirmed", "survived_through_landmark_day"}


def test_omitting_the_landmark_fields_leaves_them_none_not_falsy_defaults():
    request = _psa_request()
    assert request.landmark_confirmed is None
    assert request.survived_through_landmark_day is None


# ── The attested prostate path ────────────────────────────────────────────────
def test_the_attested_prostate_fit_releases_the_relative_prognostic_index():
    payload = _post_fit(_attested_psa_request())
    assert payload["axis_id"] == "PROSTATE_PSA_KINETICS"
    assert payload["axis_status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert payload["kinetics"]["k_day"] == pytest.approx(ANCHOR_K_DAY, rel=1e-12)

    block = payload["relative_prognostic_index"]
    assert set(block) == set(PROSTATE_PROGNOSTIC_BLOCK_KEYS)
    assert block["eligible"] is True
    assert block["ineligible_reason"] is None
    assert block["k_day"] == pytest.approx(ANCHOR_K_DAY, rel=1e-12)
    assert block["reference_percentile"] == pytest.approx(ANCHOR_PERCENTILE, rel=1e-12)
    assert block["z_rank"] == pytest.approx(ANCHOR_Z_RANK, rel=1e-12)
    assert block["relative_hazard_multiplier"] == pytest.approx(ANCHOR_MULTIPLIER, rel=1e-12)
    # D2: through the real endpoint the band is null and the failed gate is
    # reported. Only the exploratory helper still evaluates the retired mapping,
    # which proves the UI has nothing to reconstruct a category from.
    assert block["relative_prognostic_band"] is None
    assert block["band_status"] == BAND_STATUS_UNSTABLE
    assert block["band_gate_pass"] is False
    assert block["band_gate_observed"] == 0.6662
    assert block["band_gate_required"] == 0.90
    assert (
        exploratory_relative_prognostic_band(block["reference_percentile"])
        == "LOWER_RELATIVE_HAZARD"
    )
    # D3: the coefficient-only interval is present under its corrected name.
    assert "relative_hazard_multiplier_ci" not in block
    interval = block["coefficient_conditional_relative_hazard_interval"]
    assert len(interval) == 2 and interval[0] < block["relative_hazard_multiplier"] < interval[1]
    # D8: dates were supplied, so the landmark scope is derived and verified.
    assert block["landmark_scope_source"] == "DERIVED_FROM_DATES" or (
        block["landmark_scope_source"] == LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED
        and block["landmark_scope_verified"] is False
    )
    # D5: the receipt rides alongside and is not redacted on an eligible path.
    receipt = payload["fit_precision_receipt"]
    assert receipt["receipt_redacted"] is False
    assert receipt["redacted_fields"] == []
    assert receipt["status"] == block["fit_precision_status"]
    assert block["beta"] == -0.17278419421744848
    assert block["evidence_status"] == "EXTERNALLY_OS_ASSOCIATED"
    assert block["reference_artifact_version"] == "v1"


def test_the_endpoint_direction_is_faster_decline_lower_relative_hazard():
    """A fast decliner and a slow decliner must land on opposite sides of unity."""
    fast = _post_fit(_attested_psa_request())["relative_prognostic_index"]
    slow = _post_fit(
        _attested_psa_request(
            observations=[
                MarkerObservationIn(time=0, value=100, unit="ng/mL", analyte="PSA"),
                MarkerObservationIn(time=14, value=98, unit="ng/mL", analyte="PSA"),
                MarkerObservationIn(time=28, value=96, unit="ng/mL", analyte="PSA"),
                MarkerObservationIn(time=42, value=94, unit="ng/mL", analyte="PSA"),
            ]
        )
    )["relative_prognostic_index"]

    assert slow["k_day"] < fast["k_day"]
    assert slow["reference_percentile"] < fast["reference_percentile"]
    assert slow["z_rank"] < fast["z_rank"]
    assert slow["relative_hazard_multiplier"] > 1.0 > fast["relative_hazard_multiplier"]
    # D2: neither payload carries a category, so the direction is proved on the
    # continuous fields plus the module-level exploratory mapping.
    assert slow["relative_prognostic_band"] is None
    assert fast["relative_prognostic_band"] is None
    assert (
        exploratory_relative_prognostic_band(slow["reference_percentile"])
        == "HIGHER_RELATIVE_HAZARD"
    )
    assert (
        exploratory_relative_prognostic_band(fast["reference_percentile"])
        == "LOWER_RELATIVE_HAZARD"
    )


def test_the_prostate_response_carries_the_landmark_attestation_record():
    attestation = _post_fit(_attested_psa_request())["landmark_attestation"]
    assert attestation["attested"] is True
    assert attestation["landmark_weeks"] == 15.0
    assert attestation["landmark_day"] == 105.0
    assert attestation["comparison"] == "strictly_greater_than"
    assert attestation["landmark_confirmed_input"] is True
    assert attestation["survived_through_landmark_day_input"] == 140.0
    assert attestation["not_attested_because"] is None
    # CONTRACT A: the advertised consequence is an annotation, not a refusal.
    assert attestation["consequence_if_not_attested_is_a_refusal"] is False
    assert "UNVERIFIED" in attestation["consequence_if_not_attested"]
    assert "not as a refusal" in attestation["consequence_if_not_attested"]


def test_the_prostate_response_still_nulls_every_fail_closed_key():
    payload = _post_fit(_attested_psa_request())
    for key in FAIL_CLOSED_KEYS:
        assert payload[key] is None, key
    assert payload["ruo"] is True


# ── Every non-attested shape is annotated, not refused (CONTRACT A) ───────────
@pytest.mark.parametrize(
    "overrides, note",
    [
        ({}, "silence"),
        ({"landmark_confirmed": False, "survived_through_landmark_day": 140.0}, "false"),
        ({"landmark_confirmed": True}, "confirmed but no day"),
        ({"landmark_confirmed": True, "survived_through_landmark_day": 105.0}, "day == 105"),
        ({"landmark_confirmed": True, "survived_through_landmark_day": 90.0}, "day < 105"),
    ],
)
def test_a_non_attested_prostate_request_is_annotated_not_refused(overrides, note):
    """CONTRACT A. This test previously asserted a refusal. That was withdrawn.

    Refusing ``reference_percentile`` while releasing ``k_day`` against a
    committed, checksummed reference CDF withheld nothing: the consumer can
    evaluate the CDF itself. The refusal was therefore incoherent rather than
    protective, and it is replaced by an explicit unverified-scope annotation.

    What is NOT reactivated by that reversal: the categorical band stays null
    because its stability gate failed, and every absolute-risk and
    treatment-prediction key stays null because neither capability exists.
    """
    payload = _post_fit(_psa_request(**overrides))
    block = payload["relative_prognostic_index"]

    assert block["eligible"] is True, note
    assert block["ineligible_reason"] is None, note
    assert block["release_contract"] == "CONTRACT_A_RUO_SCIENTIFIC_WITHHOLDING", note
    assert payload["landmark_attestation"]["attested"] is False, note
    assert payload["landmark_attestation"]["not_attested_because"], note
    assert (
        payload["landmark_attestation"]["consequence_if_not_attested_is_a_refusal"]
        is False
    ), note

    # The continuous research-use index is released, with its uncertainty.
    assert payload["kinetics"]["k_day"] == pytest.approx(ANCHOR_K_DAY, rel=1e-12), note
    assert block["k_day"] == pytest.approx(ANCHOR_K_DAY, rel=1e-12), note
    for released in (
        "reference_percentile",
        "z_rank",
        "prognostic_log_hazard_index",
        "relative_hazard_multiplier",
        "coefficient_conditional_relative_hazard_interval",
        "percentile_uncertainty_interval",
    ):
        assert block[released] is not None, (note, released)
    assert 0.0 < block["reference_percentile"] < 1.0, note

    # Suppressed and unavailable surfaces are untouched by the reclassification.
    assert block["relative_prognostic_band"] is None, note
    assert block["band_status"] == BAND_STATUS_UNSTABLE, note
    assert block["band_gate_pass"] is False, note
    for key in FAIL_CLOSED_KEYS:
        assert payload[key] is None, (note, key)
    assert "relative_hazard_multiplier_ci" not in block

    # D8 survives as an annotation: the scope must still be VISIBLY unverified.
    assert block["landmark_scope_verified"] is False, note
    assert block["landmark_scope_source"] in (
        LANDMARK_SCOPE_SOURCE_CALLER_ATTESTED,
        LANDMARK_SCOPE_SOURCE_NOT_ESTABLISHED,
    ), note
    assert payload["landmark_attestation"]["landmark_scope_verified"] is False, note
    assert "UNVERIFIED" in block["landmark_scope_annotation"], note
    assert "not as a refusal" in block["landmark_scope_annotation"], note

    # An eligible response carries an unredacted receipt.
    receipt = payload["fit_precision_receipt"]
    assert receipt["receipt_redacted"] is False, note
    assert receipt["redacted_fields"] == [], note


# ── The CRC path is untouched ─────────────────────────────────────────────────
@pytest.mark.parametrize("key", PROGNOSTIC_SURFACE_KEYS)
def test_the_crc_response_carries_no_prognostic_surface(key):
    assert key not in _post_fit(_request())


def test_the_contract_still_declares_crc_as_releasing_only_k_day_and_fit_qc():
    """``released_outputs`` is a contract-level declaration, not a fit field."""
    axes = _get_contract()["axes"]
    assert axes["CRC_CEA_KINETICS"]["released_outputs"] == ["k_day", "fit_qc"]
    assert axes["PROSTATE_PSA_KINETICS"]["released_outputs"] == list(
        PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    )
    for not_implemented in ("BREAST_CA153_KINETICS", "LUNG_CYFRA_KINETICS"):
        assert axes[not_implemented]["released_outputs"] == []


def test_the_crc_fit_payload_key_set_is_disjoint_from_the_prognostic_surface():
    crc_keys = set(_post_fit(_request()))
    prostate_keys = set(_post_fit(_attested_psa_request()))
    assert crc_keys & set(PROGNOSTIC_SURFACE_KEYS) == set()
    # the prostate payload is the CRC payload plus exactly the prognostic surface
    assert prostate_keys - crc_keys == set(PROGNOSTIC_SURFACE_KEYS)
    assert crc_keys - prostate_keys == set()


# ── The contract endpoint exposes the tiers ───────────────────────────────────
def test_the_contract_endpoint_exposes_the_three_capability_tiers():
    tiers = _get_contract()["capability_separation"]
    assert set(tiers) == {
        "relative_prognostic_index",
        "absolute_risk_calibrated",
        "treatment_predictive",
    }
    assert tiers["relative_prognostic_index"]["authorized_axis_statuses"] == [
        "EXTERNALLY_OS_ASSOCIATED"
    ]
    assert tiers["relative_prognostic_index"]["released_outputs_prostate_psa"] == list(
        PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS
    )
    for absent in ("absolute_risk_calibrated", "treatment_predictive"):
        assert tiers[absent]["status"] == "NOT_AVAILABLE_IN_THIS_RELEASE"
        assert tiers[absent]["authorized_axis_statuses"] == []
