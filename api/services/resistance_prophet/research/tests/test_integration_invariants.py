"""Integration invariants for the research shadow block.

The single claim these tests defend: **turning the research flag on changes nothing a
clinician sees.** Everything else here supports that claim - flag default, protected-key
invariance, full-payload invariance, MRD/ctDNA zero contribution, aggregation isolation,
router schema, Ayesha serialization, and the absence of identifiers/secrets in the block.

Two known defects are *pinned* rather than repaired, because repairing either would
change clinical behaviour and is out of scope:

* the router's ovarian-SAE branch raises ``TypeError`` before it reaches this code
  (``ROUTER_OV_SAE_BRANCH_PRE_EXISTING_DEFECT``);
* ``predict_resistance`` raises ``AttributeError`` when ``current_sae_features`` is
  ``None`` inside the ovarian signal engine.

Pinning them means a future repair breaks a test loudly instead of silently changing
what this integration is allowed to assume.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import pathlib
import re

import pytest

from api.services.resistance_prophet.research import shadow as shadow_mod
from api.services.resistance_prophet.research import s3_precomputed, track_b_v3
from api.services.resistance_prophet_service import ResistanceProphetService

#: .../api/services/resistance_prophet/research/tests/<this file>
REPO_ROOT = pathlib.Path(__file__).resolve().parents[5]

VALID_EXPR = {"MFAP4": 1.2, "KRAS": 0.4, "CCNE1": 2.1, "NF1": -0.3, "PTEN": -1.1}

VALID_S3 = {
    "input_schema_version": "s3_precomputed_input.v1",
    "checksum_version": "sha256.v1",
    "sample_id": "BRITROC_SAMP_X",
    "value": 0.0243531972097147,
    "units": "exposure_fraction",
    "specimen_timing": "diagnosis",
    "assay": "sWGS_CN_signatures",
    "calculation_method": "macintyre_2018_cn_signature_exposure.v1",
    "source_artifact_sha256": "c4cfba4a8796af51" + "0" * 48,
}

#: Wall-clock only; excluded from payload-identity comparisons.
VOLATILE_PATHS = ("provenance.timestamp",)


def _predict(monkeypatch, flag_value=None, **kw):
    """Call the live service once, with the research flag set or unset."""
    if flag_value is None:
        monkeypatch.delenv(shadow_mod.FLAG_NAME, raising=False)
    else:
        monkeypatch.setenv(shadow_mod.FLAG_NAME, flag_value)
    svc = ResistanceProphetService()
    return asyncio.run(
        svc.predict_resistance(
            patient_id="TEST_PT_001",
            disease_type="ovarian",
            current_sae_features={},          # None crashes the ovarian engine (pinned below)
            baseline_sae_features={},
            treatment_history=[{"drug_class": "platinum", "response": "PR"}],
            current_drug_class="platinum",
            **kw,
        )
    )


def _strip_volatile(payload):
    d = copy.deepcopy(payload)
    for path in VOLATILE_PATHS:
        head, _, tail = path.partition(".")
        if isinstance(d.get(head), dict):
            d[head].pop(tail, None)
    return d


# ======================================================================================
# Flag semantics
# ======================================================================================

def test_flag_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv(shadow_mod.FLAG_NAME, raising=False)
    assert shadow_mod.is_research_enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "True", "yes", "on", " on "])
def test_flag_truthy_values_enable(value):
    assert shadow_mod.is_research_enabled({shadow_mod.FLAG_NAME: value}) is True


@pytest.mark.parametrize(
    "value",
    ["", "0", "false", "no", "off", "maybe", "junk", "2", "-1", "None", "null",
     "enabled", "y", "t", "TRUE_BUT_NOT_REALLY"],
)
def test_flag_bypass_attempts_stay_disabled(value):
    """Anything other than an explicit truthy token leaves the shadow path off."""
    assert shadow_mod.is_research_enabled({shadow_mod.FLAG_NAME: value}) is False


def test_disabled_flag_computes_no_model_output():
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR, precomputed_s3=VALID_S3, env={}
    )
    assert block["enabled"] is False
    assert block["status"] == "DISABLED_BY_DEFAULT"
    assert block["models"] == {}
    # No score of any kind leaks through the disabled path.
    assert "0.0243" not in json.dumps(block)


def test_enabled_flag_evaluates_both_models():
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR,
        precomputed_s3=VALID_S3,
        env={shadow_mod.FLAG_NAME: "1"},
    )
    assert block["status"] == "EVALUATED_SHADOW_RUO"
    assert set(block["models"]) == {"track_b_v3", "s3_resistance_oriented"}
    assert block["models"]["track_b_v3"]["status"] == (
        track_b_v3.TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    )
    assert block["models"]["s3_resistance_oriented"]["status"] == (
        s3_precomputed.S3Status.EVALUATED_SHADOW_RUO
    )


def test_enabled_without_s3_reports_the_precomputed_requirement():
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR, precomputed_s3=None, env={shadow_mod.FLAG_NAME: "1"}
    )
    m = block["models"]["s3_resistance_oriented"]
    assert m["status"] == "NOT_PROVIDED_PRECOMPUTED_S3_REQUIRED"
    assert m["raw_s3"] is None
    assert m["bam_scoring"]["supported"] is False
    assert m["bam_scoring"]["gate"] == "S3_BAM_SCORING_NOT_IMPLEMENTED"


def test_shadow_block_declares_no_routing_influence_everywhere():
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR, precomputed_s3=VALID_S3, env={shadow_mod.FLAG_NAME: "1"}
    )
    assert block["influences_routing"] is False
    assert block["influences_probability_aggregation"] is False
    assert block["clinical_use"] == "CLINICAL_DECISION_USE_NOT_AUTHORIZED"
    for name, m in block["models"].items():
        assert m["influences_routing"] is False, name


def test_all_four_terminal_states_are_reported():
    block = shadow_mod.build_research_shadow(env={})
    assert set(block["terminal_states"]) == {
        "RESISTANCE_PROPHET_SHADOW_INTEGRATION_COMPLETE",
        "TRACK_B_CLINICAL_DEFAULT_NOT_AUTHORIZED",
        "S3_RESEARCH_STRATIFICATION_OPERATIONAL",
        "CLINICAL_DECISION_USE_NOT_AUTHORIZED",
    }


# ======================================================================================
# Routing invariance through the live service
# ======================================================================================

def test_protected_clinical_fields_are_identical_flag_off_vs_on(monkeypatch):
    off = _predict(monkeypatch, None, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    on = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    diffs = {
        k: (off.get(k), on.get(k))
        for k in shadow_mod.PROTECTED_CLINICAL_KEYS
        if off.get(k) != on.get(k)
    }
    assert diffs == {}


def test_full_payload_is_identical_apart_from_the_shadow_block(monkeypatch):
    """The strongest available form of the routing-invariance claim."""
    off = _strip_volatile(
        _predict(monkeypatch, None, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    )
    on = _strip_volatile(
        _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    )
    off.pop(shadow_mod.SHADOW_KEY, None)
    on.pop(shadow_mod.SHADOW_KEY, None)
    assert json.dumps(off, sort_keys=True, default=str) == json.dumps(
        on, sort_keys=True, default=str
    )


def test_supplying_research_inputs_does_not_change_the_clinical_payload(monkeypatch):
    """Passing expression + s3 with the flag OFF must be a no-op."""
    bare = _strip_volatile(_predict(monkeypatch, None))
    fed = _strip_volatile(
        _predict(monkeypatch, None, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    )
    bare.pop(shadow_mod.SHADOW_KEY, None)
    fed.pop(shadow_mod.SHADOW_KEY, None)
    assert json.dumps(bare, sort_keys=True, default=str) == json.dumps(
        fed, sort_keys=True, default=str
    )


def test_extreme_research_inputs_cannot_move_the_clinical_probability(monkeypatch):
    """Sweep s3 across its whole legal range with the flag ON; probability must not move."""
    baseline = None
    for value in (0.0, 0.02, 0.176743, 0.44169, 1.0):
        payload = dict(VALID_S3, value=value)
        out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=payload)
        if baseline is None:
            baseline = (out.get("probability"), out.get("risk_level"), out.get("confidence"))
        assert (out.get("probability"), out.get("risk_level"), out.get("confidence")) == baseline
        # ...while the research stratum genuinely does move, proving the sweep was live.
        assert out[shadow_mod.SHADOW_KEY]["models"]["s3_resistance_oriented"]["raw_s3"] == value


def test_shadow_block_is_present_and_marked_in_both_flag_states(monkeypatch):
    for flag, expected in ((None, "DISABLED_BY_DEFAULT"), ("1", "EVALUATED_SHADOW_RUO")):
        out = _predict(monkeypatch, flag, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
        assert out[shadow_mod.SHADOW_KEY]["status"] == expected
        assert out[shadow_mod.SHADOW_KEY]["mode"] == "shadow"


def test_research_scores_never_enter_signal_aggregation(monkeypatch):
    """A research score in signals_detected would silently reach compute_probability()."""
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    for key in ("signals_detected", "signalsdetected", "signals"):
        blob = json.dumps(out.get(key, []), default=str)
        for token in ("research_shadow", "track_b_v3", "s3_resistance_oriented",
                      "resistance_oriented_score", "research_stratum"):
            assert token not in blob, "%s leaked into %s" % (token, key)


def test_research_scores_never_enter_recommendations_or_routing(monkeypatch):
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    for key in ("recommended_actions", "recommendedactions", "treatment_ranking",
                "eligibility", "kill_chain", "driver_alerts", "driveralerts"):
        blob = json.dumps(out.get(key, []), default=str)
        for token in ("track_b_v3", "s3_resistance_oriented", "research_stratum"):
            assert token not in blob, "%s leaked into %s" % (token, key)


def test_assert_no_routing_influence_catches_a_mutated_protected_key():
    before = {"probability": 0.3, "risk_level": "LOW"}
    after = {"probability": 0.9, "risk_level": "LOW"}
    with pytest.raises(AssertionError, match="protected clinical field"):
        shadow_mod.assert_no_routing_influence(before, after)


def test_every_protected_key_is_individually_guarded():
    for k in shadow_mod.PROTECTED_CLINICAL_KEYS:
        with pytest.raises(AssertionError, match=re.escape(repr(k))):
            shadow_mod.assert_no_routing_influence({k: "a"}, {k: "b"})


# ======================================================================================
# Preserved service invariants
# ======================================================================================

def test_mrd_contribution_is_exactly_zero_in_both_flag_states(monkeypatch):
    for flag in (None, "1"):
        out = _predict(monkeypatch, flag, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
        contrib = out["provenance"]["mrd_contribution_to_probability"]
        assert contrib == 0.0
        assert isinstance(contrib, float)


def test_ctdna_remains_prognostic_only_and_unwired(monkeypatch):
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    assert out["provenance"]["ctdna_status"] == "NOT_WIRED_INTO_PROPHET"
    assert "RES-OV-P0-006" in out["provenance"]["ctdna_note"]


def test_mrd_contract_declares_prognostic_relevance():
    from api.services.resistance_prophet import mrd_contracts

    src = pathlib.Path(mrd_contracts.__file__).read_text()
    assert 'V1_PROGNOSTIC = "v1_prognostic"' in src
    assert '"resistance_relevance": "prognostic"' in src


def test_legacy_compatibility_block_names_the_authoritative_score(monkeypatch):
    for flag in (None, "1"):
        out = _predict(monkeypatch, flag, expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
        lc = out["legacy_compatibility"]
        assert lc["label"] == "LEGACY_CLINICAL_SCORE__AUTHORITATIVE_FOR_THIS_ENDPOINT"
        assert lc["probability"] == out.get("probability")
        assert lc["risk_level"] == out.get("risk_level")
        assert lc["source_fields"] == ["probability", "risk_level", "confidence"]


def test_brca_sensitivity_direction_is_unchanged():
    """BRCA1/2 handling lives in the ovarian convergence model and is not touched."""
    src = (REPO_ROOT / "api/services/resistance_prophet/signals/ovarian.py").read_text()
    assert 'if "BRCA1" in patient_genes or "BRCA2" in patient_genes' in src
    assert "BRCA1/2 Mutant" in src
    assert "b_brca" in src


def test_ccne1_cna_provenance_warning_is_unchanged():
    src = (REPO_ROOT / "api/services/resistance_prophet/signals/ovarian.py").read_text()
    assert "19q12 (CCNE1)" in src
    assert "Never conflate" in src


def test_aggregation_still_filters_on_detected_signals_only():
    """compute_probability must remain the only probability path."""
    src = (REPO_ROOT / "api/services/resistance_prophet/aggregation.py").read_text()
    assert "def compute_probability" in src
    assert "def stratify_risk" in src
    assert "research_shadow" not in src
    assert "s3_" not in src


def test_service_never_reads_the_research_flag_outside_the_shadow_module():
    """Flag handling is centralised in shadow.py; the service must not branch on it.

    Documentation comments naming the flag are fine and expected. What must not exist is
    executable code in the service that reads it - that would create a second, divergent
    place where research behaviour is decided.
    """
    src = (REPO_ROOT / "api/services/resistance_prophet_service.py").read_text()
    code_lines = [
        ln for ln in src.splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    offenders = [ln for ln in code_lines if shadow_mod.FLAG_NAME in ln]
    assert offenders == [], offenders
    # And no environment reads at all in the service module.
    for pattern in ("os.environ", "os.getenv", "getenv("):
        assert not [ln for ln in code_lines if pattern in ln], pattern


# ======================================================================================
# Router and Ayesha surfaces
# ======================================================================================

def test_router_request_and_response_declare_the_new_fields():
    from api.routers import resistance_predict as rp

    req = rp.ResistancePredictRequest.model_fields
    assert "expression_features" in req
    assert "precomputed_s3" in req
    resp = rp.ResistancePredictResponse.model_fields
    assert "research_shadow" in resp
    assert "legacy_compatibility" in resp


def test_router_request_accepts_and_defaults_the_new_fields():
    from api.routers import resistance_predict as rp

    blank = rp.ResistancePredictRequest(disease="ovarian", patient_id="P1")
    assert blank.expression_features is None
    assert blank.precomputed_s3 is None
    filled = rp.ResistancePredictRequest(
        disease="ovarian",
        patient_id="P1",
        expression_features=VALID_EXPR,
        precomputed_s3=VALID_S3,
    )
    assert filled.expression_features["MFAP4"] == 1.2
    assert filled.precomputed_s3["specimen_timing"] == "diagnosis"


def test_router_response_treats_the_new_fields_as_optional_and_additive():
    """Additive, so every existing client that ignores them keeps validating."""
    from api.routers import resistance_predict as rp

    for name in ("research_shadow", "legacy_compatibility"):
        f = rp.ResistancePredictResponse.model_fields[name]
        assert f.is_required() is False, name
        assert f.default is None, name
    # And the new request fields are optional too.
    for name in ("expression_features", "precomputed_s3"):
        f = rp.ResistancePredictRequest.model_fields[name]
        assert f.is_required() is False, name
        assert f.default is None, name


def test_service_signature_carries_the_research_passthrough():
    sig = inspect.signature(ResistanceProphetService.predict_resistance)
    for name in ("expression_features", "precomputed_s3"):
        assert name in sig.parameters
        assert sig.parameters[name].default is None


def test_ayesha_resistance_service_forwards_the_research_inputs():
    from api.services.ayesha_care_plan import resistance_service as ay

    sig = inspect.signature(ay.AyeshaResistanceService.get_resistance_prediction)
    assert "expression_features" in sig.parameters
    assert "precomputed_s3" in sig.parameters
    src = pathlib.Path(ay.__file__).read_text()
    assert "expression_features=expression_features" in src
    assert "precomputed_s3=precomputed_s3" in src


def test_ayesha_scenario_serialization_carries_the_shadow_block():
    from api.services.ayesha_care_plan import resistance_service as ay

    src = pathlib.Path(ay.__file__).read_text()
    assert "research_shadow.attach(serialize_to_legacy(" in src


def test_router_ovarian_sae_branch_pre_existing_defect_is_pinned(monkeypatch):
    """ROUTER_OV_SAE_BRANCH_PRE_EXISTING_DEFECT.

    The baseline router calls predict_resistance() with only three keyword arguments and
    then reads ``.signals_detected`` off the result as if ``return_object=True``. It
    raises before reaching any research code. Repairing it means inventing patient_id /
    disease_type / treatment_history semantics and flipping return_object - a clinical
    behaviour change, deliberately not made here. This test pins the defect so a future
    repair is a loud, reviewed event.
    """
    svc = ResistanceProphetService()
    with pytest.raises(TypeError) as err:
        asyncio.run(
            svc.predict_resistance(
                current_sae_features={},
                baseline_sae_features={},
                current_drug_class="platinum",
            )
        )
    msg = str(err.value)
    for missing in ("patient_id", "disease_type", "treatment_history"):
        assert missing in msg


def test_none_sae_features_pre_existing_crash_is_pinned():
    """Pins why the helper passes {} rather than None."""
    svc = ResistanceProphetService()
    with pytest.raises(AttributeError, match="NoneType"):
        asyncio.run(
            svc.predict_resistance(
                patient_id="P1",
                disease_type="ovarian",
                current_sae_features=None,
                baseline_sae_features=None,
                treatment_history=[],
                current_drug_class="platinum",
            )
        )


# ======================================================================================
# Nothing sensitive in the research block
# ======================================================================================

def test_shadow_block_carries_no_patient_identifier(monkeypatch):
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    blob = json.dumps(out[shadow_mod.SHADOW_KEY], default=str)
    assert "TEST_PT_001" not in blob


@pytest.mark.parametrize(
    "pattern",
    [r"gh[pous]_[A-Za-z0-9]{16,}", r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY",
     r"(?i)authorization:\s*bearer\s+\S+", r"(?i)\bpassword\b\s*[:=]"],
)
def test_shadow_block_contains_no_secret_material(monkeypatch, pattern):
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    blob = json.dumps(out[shadow_mod.SHADOW_KEY], default=str)
    assert re.search(pattern, blob) is None


def test_no_absolute_risk_or_confidence_percentage_in_the_shadow_block(monkeypatch):
    """Guards the specific banned rendering: "88% confidence"."""
    out = _predict(monkeypatch, "1", expression_features=VALID_EXPR, precomputed_s3=VALID_S3)
    m = out[shadow_mod.SHADOW_KEY]["models"]["s3_resistance_oriented"]
    assert m["absolute_risk"] is None
    assert m["absolute_risk_suppressed_reason"]
    blob = json.dumps(out[shadow_mod.SHADOW_KEY], default=str)
    assert not re.search(r"\b\d{1,3}\s*%\s*(confiden|certain|probab|risk)", blob, re.I)
    assert "88%" not in blob
