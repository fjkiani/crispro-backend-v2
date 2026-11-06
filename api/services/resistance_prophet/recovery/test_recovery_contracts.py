import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECOVERY = Path(__file__).resolve().parent


def load(name):
    return json.loads((RECOVERY / name).read_text())


def test_original_track_b_v3_is_formally_retired():
    payload = load("TRACK_B_V3_RETIREMENT.json")
    assert payload["status"] == "TRACK_B_V3_RETIRED_IRREPRODUCIBLE"
    assert payload["denominator_finding"]["reported_518_origin"] == "INFERRED_ONLY_FROM_V2_COMPARATOR"
    assert "coefficients" in payload["missing_from_receipt_and_all_accessible_history"]
    assert "oof_predictions" in payload["missing_from_receipt_and_all_accessible_history"]


def test_no_successor_is_emitted_without_probability_skill():
    payload = load("V4_CANDIDATE_EVALUATION.json")
    assert payload["status"] == "SUCCESSOR_MODEL_NOT_EARNED"
    assert all(row["brier_skill"] <= 0 for row in payload["candidate_results"])
    assert payload["terminal_state"] == "NOT_EVALUABLE_UNSUPPORTED_ASSAY_OR_NORMALIZATION"


def test_pfi6_is_not_substituted_with_diagnosis_to_recurrence():
    payload = load("PFI6_ENDPOINT_CONTRACT.json")
    assert payload["status"] == "PFI6_VALIDATION_BLOCKED_TREATMENT_TIMING_UNAVAILABLE"
    assert payload["valid_time_origin"] == "last_platinum_administration_date"
    assert payload["proxy_label"] == "DIAGNOSIS_TO_RECURRENCE_183D_RESEARCH"


def test_s3_and_joint_validation_fail_closed():
    s3 = load("S3_ASSAY_REPRODUCTION.json")
    joint = load("TRACK_B_S3_JOINT_VALIDATION.json")
    assert s3["status"] == "S3_END_TO_END_ASSAY_REPRODUCTION_ESTABLISHED_AND_VERIFIED"
    assert joint["status"] == "JOINT_VALIDATION_BLOCKED_NO_SHARED_OUTCOME_COHORT"
    assert joint["shared_samples"] == 0


def test_router_supplies_required_service_arguments_and_shadow_output():
    source = (ROOT / "api/routers/resistance_predict.py").read_text()
    for token in [
        'patient_id=request.patient_id or "anonymous"',
        "disease_type=normalized_disease",
        "treatment_history=treatment_history",
        "return_object=True",
        "research_shadow=research_shadow.build_research_shadow",
    ]:
        assert token in source


def test_production_router_module_is_not_pytest_named():
    assert not (ROOT / "api/services/resistance_prophet/test_router.py").exists()
    assert (ROOT / "api/services/resistance_prophet/clinical_test_router.py").exists()
    source = (ROOT / "api/services/ayesha_care_plan/resistance_service.py").read_text()
    assert "resistance_prophet.clinical_test_router import TestRouter" in source


def test_comprehensive_audit_rejects_frozen_five_reproduction_and_deployment():
    payload = load("COMPREHENSIVE_VALIDATION_AUDIT.json")
    conclusions = payload["five_direct_conclusions"]
    assert conclusions["denominator_518_52"] == "NOT_REPRODUCED"
    assert conclusions["reported_auc_0_6438"].startswith("NOT_REPRODUCED_BY_FROZEN_FIVE")
    assert conclusions["single_patient_input_contract"] == "NOT_AVAILABLE_ACROSS_PLATFORMS"
    primary = [r for r in payload["primary_results"] if r["population"] == "FIVE_COHORT_INTERNAL" and r["model"] == "frozen_five" and r["normalization"] == "train_zscore"]
    assert len(primary) == 1
    assert primary[0]["auc_ci95_cluster_bootstrap"][0] < 0.5
    assert primary[0]["brier_skill"] < 0
