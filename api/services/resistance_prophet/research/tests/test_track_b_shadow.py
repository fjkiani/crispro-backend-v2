"""Track B v3 shadow scorer: fail-closed behaviour, artifact integrity, feature order."""

import copy
import json
import math

import pytest

from api.services.resistance_prophet.research import track_b_v3 as tb
from api.services.resistance_prophet.research.evidence import EvidenceGrade

VALID_EXPR = {"MFAP4": 1.2, "KRAS": 0.4, "CCNE1": -0.3, "NF1": 0.1, "PTEN": -0.8}


def _write_artifact(tmp_path, payload, checksum=None):
    """Write an artifact file; checksum defaults to the correct one."""
    p = tmp_path / "artifact.json"
    doc = {
        "payload": payload,
        "payload_sha256": checksum if checksum is not None else tb.payload_checksum(payload),
    }
    p.write_text(json.dumps(doc, indent=2, sort_keys=True))
    return p


# ------------------------------------------------------------- feature contract

def test_feature_order_is_exactly_the_contracted_five():
    assert tuple(tb.FEATURE_ORDER) == ("MFAP4", "KRAS", "CCNE1", "NF1", "PTEN")


def test_feature_order_is_reported_in_the_shadow_block():
    block = tb.evaluate(VALID_EXPR)
    assert block["feature_order"] == ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]


def test_reordered_input_mapping_does_not_change_the_contract_order():
    """Dict order must never be able to redefine the model's feature order."""
    reversed_input = {k: VALID_EXPR[k] for k in reversed(list(VALID_EXPR))}
    assert tb.evaluate(reversed_input)["feature_order"] == list(tb.FEATURE_ORDER)


# ------------------------------------------------------------------ fail closed

def test_artifact_has_no_deployable_parameters_and_scorer_fails_closed():
    doc = tb.load_artifact()
    comp = tb.artifact_completeness(doc)
    assert comp["complete"] is False
    assert comp["missing_parameters"] == ["coefficients", "intercept", "normalization"]

    block = tb.evaluate(VALID_EXPR)
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    assert block["missing_parameters"] == ["coefficients", "intercept", "normalization"]
    assert block["discrimination_score"] is None
    assert block["research_probability"] is None
    assert block["threshold_result"] is None


def test_shadow_block_carries_the_corrected_grade_not_the_withdrawn_one():
    block = tb.evaluate(VALID_EXPR)
    assert block["evidence_grade"] == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    assert block["calibration_status"] == "FAILED"
    assert block["evidence_grade"] != "CALIBRATED_RUO"
    assert EvidenceGrade.claims_calibration(block["evidence_grade"]) is False


def test_shadow_block_never_influences_routing():
    assert tb.evaluate(VALID_EXPR)["influences_routing"] is False


def test_frozen_threshold_is_carried_but_never_applied():
    block = tb.evaluate(VALID_EXPR)
    assert block["frozen_research_threshold"] == 0.5
    assert block["threshold_result"] is None
    assert "NOT applied" in block["frozen_research_threshold_note"]


def test_feature_selection_audit_is_reported_pending():
    assert tb.evaluate(VALID_EXPR)["feature_selection_audit"] == "PENDING_SOURCE_COHORTS"


def test_published_evidence_is_preserved_verbatim():
    ev = tb.evaluate(VALID_EXPR)["published_evidence"]
    assert ev["oof_auc"] == 0.6438038705480565
    assert ev["oof_auc_ci95"] == [0.5577603325504418, 0.7206930708061199]
    assert ev["permutation_p"] == 0.004975124378109453
    assert ev["brier"] == 0.22715163413648767
    assert ev["n_events"] == 52
    assert ev["n_total_inferred"] == 518
    assert math.isclose(ev["prevalence"], 52 / 518, rel_tol=1e-15)
    assert ev["brier_prevalence_only"] == 0.09030873123537216
    assert ev["superseded_verdict"] == "CALIBRATED_RUO"
    assert "INFERRED" in ev["n_total_provenance"]


# -------------------------------------------------------------- input validation

def test_missing_expression_is_reported_distinctly():
    for empty in (None, {}):
        block = tb.evaluate(empty)
        assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION


def test_all_features_absent_is_missing_not_invalid():
    block = tb.evaluate({"UNRELATED": 1.0})
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION


def test_partially_missing_features_are_invalid_input():
    block = tb.evaluate({"MFAP4": 1.0, "KRAS": 0.2})
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID
    assert any("missing_features" in r for r in block["input_validation"]["reasons"])


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_expression_is_rejected(bad):
    expr = dict(VALID_EXPR, MFAP4=bad)
    block = tb.evaluate(expr)
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID
    assert "non_finite:MFAP4" in block["input_validation"]["reasons"]


@pytest.mark.parametrize("bad", ["1.2", None, True, [1.2], {"v": 1.2}])
def test_non_numeric_expression_is_rejected(bad):
    block = tb.evaluate(dict(VALID_EXPR, KRAS=bad))
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID


def test_unexpected_extra_features_are_rejected_not_silently_dropped():
    block = tb.evaluate(dict(VALID_EXPR, TP53=0.5))
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID
    assert any("unexpected_features:TP53" in r for r in block["input_validation"]["reasons"])


def test_non_mapping_input_is_rejected():
    assert tb.evaluate([1, 2, 3, 4, 5])["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID


def test_input_errors_take_precedence_over_artifact_incompleteness():
    """A caller-fixable problem is reported before the terminal blocker."""
    assert tb.evaluate({"MFAP4": 1.0})["status"] == tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID


# ------------------------------------------------------------ artifact integrity

def test_artifact_self_checksum_is_valid_on_disk():
    doc = tb.load_artifact(verify=True)
    assert doc["payload_sha256"] == tb.payload_checksum(doc["payload"])


def test_tampered_payload_without_checksum_update_is_rejected(tmp_path):
    doc = tb.load_artifact()
    payload = copy.deepcopy(doc["payload"])
    payload["published_evidence"]["brier"] = 0.01  # forge a good Brier
    p = _write_artifact(tmp_path, payload, checksum=doc["payload_sha256"])
    with pytest.raises(tb.ArtifactError) as exc:
        tb.load_artifact(p)
    assert "checksum mismatch" in str(exc.value)


def test_tampering_surfaces_as_a_typed_status_not_a_score(tmp_path):
    doc = tb.load_artifact()
    payload = copy.deepcopy(doc["payload"])
    payload["published_evidence"]["brier"] = 0.01
    p = _write_artifact(tmp_path, payload, checksum=doc["payload_sha256"])
    block = tb.evaluate(VALID_EXPR, artifact_path=p)
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_CHECKSUM_MISMATCH
    assert block["discrimination_score"] is None
    assert block["influences_routing"] is False


def test_absent_artifact_fails_closed(tmp_path):
    block = tb.evaluate(VALID_EXPR, artifact_path=tmp_path / "nope.json")
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    assert block["discrimination_score"] is None


def test_forged_brier_with_a_valid_recomputed_checksum_is_refused_not_served(tmp_path):
    """Defence in depth, layer 3.

    An attacker who edits the Brier *and* recomputes the payload checksum defeats the
    integrity layer: ``load_artifact`` accepts the file, and the derived calibration
    arithmetic legitimately PASSES on the forged number. The Track B module therefore
    carries a final structural refusal - it must never emit a calibration-claiming
    grade for this frozen receipt - so the forgery raises instead of being served.

    This is deliberately stricter than ``guard_serialization``: the v3 receipt is
    generated from upstream sources by ``build_artifacts.py``, so any Brier other than
    the published 0.22715 is tampering by definition. A genuinely recalibrated model
    would be a new versioned artifact, not an edit to this one.
    """
    doc = tb.load_artifact()
    payload = copy.deepcopy(doc["payload"])
    payload["published_evidence"]["brier"] = 0.01  # better than the 0.0903 baseline
    p = _write_artifact(tmp_path, payload)  # correct checksum for the forged payload
    with pytest.raises(AssertionError, match="never emit a calibration-claiming grade"):
        tb.evaluate(VALID_EXPR, artifact_path=p)


def test_forged_brier_cannot_reach_a_client_through_the_shadow_attach_path(tmp_path):
    """The structural refusal must not become a clinical outage.

    ``shadow.attach`` fails open: the raise is converted to a SHADOW_ERROR marker and
    the clinical response is preserved, so a tampered research artifact can neither
    publish a calibrated claim nor break the clinical path.
    """
    from api.services.resistance_prophet.research import shadow as shadow_mod

    clinical = {"resistance_probability": 0.42, "risk_level": "MODERATE", "signals_detected": []}
    before = dict(clinical)

    def _boom(*_a, **_k):
        raise AssertionError("Track B must never emit a calibration-claiming grade")

    monkey = shadow_mod.build_research_shadow
    shadow_mod.build_research_shadow = _boom
    try:
        out = shadow_mod.attach(clinical)
    finally:
        shadow_mod.build_research_shadow = monkey

    assert out[shadow_mod.SHADOW_KEY]["status"] == "SHADOW_ERROR"
    assert out[shadow_mod.SHADOW_KEY]["influences_routing"] is False
    for k in ("resistance_probability", "risk_level", "signals_detected"):
        assert out[k] == before[k]


def test_stored_verdict_string_cannot_override_the_derived_grade(tmp_path):
    """Putting CALIBRATED_RUO back into the artifact must not resurrect the claim."""
    doc = tb.load_artifact()
    payload = copy.deepcopy(doc["payload"])
    payload["published_evidence"]["corrected_evidence_grade"] = "CALIBRATED_RUO"
    payload["published_evidence"]["superseded_verdict"] = "CALIBRATED_RUO"
    p = _write_artifact(tmp_path, payload)
    block = tb.evaluate(VALID_EXPR, artifact_path=p)
    assert block["evidence_grade"] == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED


def test_deployable_parameters_are_null_and_not_borrowed_from_v2():
    """The v2 14-feature coefficients must not appear anywhere in the artifact."""
    doc = tb.load_artifact()
    params = doc["payload"]["deployable_parameters"]
    assert params == {"coefficients": None, "intercept": None, "normalization": None}

    # A v2 coefficient must never appear as a NUMERIC value anywhere in the artifact.
    # A whole-blob string scan would be wrong: the artifact deliberately documents in
    # prose that KRAS ranked 8th at 0.0866 in v2, which is the selection-trace evidence
    # the audit gate depends on. Leakage means a usable number, not a cited one.
    v2_numbers = {0.4037, 0.3663, 0.3418, 0.3034, 0.1743, 0.1672, 0.1298, 0.0866,
                  0.0051, -0.0392, -0.0575, -0.1288, -0.1766, -0.1962, -0.2679}

    def _numbers(node):
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            yield float(node)
        elif isinstance(node, dict):
            for v in node.values():
                yield from _numbers(v)
        elif isinstance(node, list):
            for v in node:
                yield from _numbers(v)

    leaked = sorted({n for n in _numbers(doc) if n in v2_numbers})
    assert not leaked, "v2 comparator coefficient leaked as a numeric value: %r" % (leaked,)

    # And the only place a v2 coefficient may be *mentioned* is documentation prose.
    allowed_prose_holders = ("feature_selection_concern", "feature_selection_note",
                             "provenance", "known_limitations", "selection_trace",
                             "notes", "note")
    for key, value in doc["payload"].items():
        if key in allowed_prose_holders:
            continue
        assert "0.0866" not in json.dumps(value), (
            "v2 coefficient string appeared outside a documented prose field: %r" % (key,)
        )


def test_evaluated_shadow_path_requires_all_three_parameter_groups(tmp_path):
    """Partial parameters must not unlock scoring."""
    doc = tb.load_artifact()
    for present in ("coefficients", "intercept", "normalization"):
        payload = copy.deepcopy(doc["payload"])
        payload["deployable_parameters"][present] = {"stub": 1}
        p = _write_artifact(tmp_path, payload)
        block = tb.evaluate(VALID_EXPR, artifact_path=p)
        assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
        assert present not in block["missing_parameters"]
        assert len(block["missing_parameters"]) == 2
