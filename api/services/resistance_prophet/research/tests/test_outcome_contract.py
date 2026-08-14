"""Tests for PRIMARY_PLATINUM_RESISTANT_RESEARCH.

Two families:

* **Mechanics** - fully deterministic, committed synthetic rows. These run in a clean
  clone with no external data.
* **Denominator reconciliation** - runs against the real BriTROC master CSV when it is
  present on disk. Patient-level clinical data is deliberately NOT vendored into this
  repository, so these tests skip rather than fabricate a fixture. The expected numbers
  are pinned as literals so a silent upstream change is caught the moment the file is
  available again.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import pathlib

import pytest

from api.services.resistance_prophet.research import outcome_contract as oc
from api.services.resistance_prophet.research.outcome_contract import (
    OutcomeCategory,
    OutcomeContractViolation,
)

BRITROC_CSV = pathlib.Path(
    "/workspace/Brenus/clinical_validation/trackA/britroc_master_published.csv"
)

#: Synthetic cohort exercising every reachable classification branch.
SYNTHETIC = [
    {"resistant": 1, "pt_sensitivity_at_reg": "Pt resistant"},
    {"resistant": 1, "pt_sensitivity_at_reg": "Pt resistant"},
    {"resistant": 0, "pt_sensitivity_at_reg": "Pt sensitive"},
    {"resistant": 0, "pt_sensitivity_at_reg": "Pt sensitive"},
    {"resistant": 0, "pt_sensitivity_at_reg": "Pt sensitive"},
    {"resistant": "", "pt_sensitivity_at_reg": ""},          # missing -> INDETERMINATE
    {"resistant": None, "pt_sensitivity_at_reg": None},      # missing -> INDETERMINATE
]


# --------------------------------------------------------------------------------------
# Structural independence from S3
# --------------------------------------------------------------------------------------

def test_endpoint_identity_and_categories():
    assert oc.ENDPOINT_ID == "PRIMARY_PLATINUM_RESISTANT_RESEARCH"
    assert OutcomeCategory.ALL == (
        "PRIMARY_REFRACTORY",
        "PRIMARY_RESISTANT",
        "PLATINUM_SENSITIVE",
        "CENSORED_BEFORE_ASSESSMENT",
        "INDETERMINATE",
    )
    # Categories are encoded separately, not collapsed into a binary.
    assert len(set(OutcomeCategory.ALL)) == 5


@pytest.mark.parametrize("token", list(oc.FORBIDDEN_INPUT_TOKENS))
def test_every_forbidden_token_is_actually_rejected(token):
    """The forbidden-token list must be enforced, not merely declared."""
    with pytest.raises(OutcomeContractViolation):
        oc.assert_independent_of_s3([token])


@pytest.mark.parametrize(
    "field",
    ["s3_diag", "s3_relapse", "s3", "S3_DIAG", "cn_signature_3", "signature_exposure",
     "prophet_score", "exposure_fraction_s3", "copy_number_sig3"],
)
def test_realistic_s3_field_names_are_rejected(field):
    with pytest.raises(OutcomeContractViolation):
        oc.assert_independent_of_s3([field])


def test_permitted_clinical_fields_pass_independence_check():
    oc.assert_independent_of_s3(["resistant", "pt_sensitivity_at_reg", "os_time", "os_event"])


def test_every_registered_rule_is_independent_of_s3():
    for key, rule in oc.RULES.items():
        oc.assert_independent_of_s3(rule.input_fields)
        assert "s3" not in " ".join(rule.input_fields).lower(), key


def test_derive_declares_s3_independence_in_its_output():
    out = oc.derive(SYNTHETIC)
    assert out["derived_from_s3"] is False
    assert out["independence_enforced"] is True


def test_s3_value_in_a_row_cannot_change_the_label():
    """Even if an s3 column is present on the row, the classifier must ignore it."""
    base = {"resistant": 0, "pt_sensitivity_at_reg": "Pt sensitive"}
    assert oc.classify(base) == OutcomeCategory.PLATINUM_SENSITIVE
    for s3_value in (0.0, 0.02, 0.44169, 1.0):
        poisoned = dict(base, s3_diag=s3_value, s3=s3_value, cn_signature_3=s3_value)
        assert oc.classify(poisoned) == OutcomeCategory.PLATINUM_SENSITIVE


# --------------------------------------------------------------------------------------
# Rule versioning and classification mechanics
# --------------------------------------------------------------------------------------

def test_exactly_one_primary_rule():
    primaries = [k for k, r in oc.RULES.items() if r.is_primary]
    assert primaries == [oc.PRIMARY_RULE_KEY]


def test_primary_rule_preserves_the_existing_pipeline_field():
    """The pipeline used dropna(subset=[s3_diag, resistant]) + resistant.astype(int).
    The endpoint keeps the label half of that rule verbatim and leaves the s3 half to
    the caller's analysis-set selection, which is what keeps it s3-independent."""
    assert oc.RULES[oc.PRIMARY_RULE_KEY].input_fields == ("resistant",)


def test_unknown_rule_key_is_refused():
    with pytest.raises(OutcomeContractViolation):
        oc.classify({"resistant": 1}, rule_key="v9_invented")


@pytest.mark.parametrize(
    "raw,expected",
    [
        (1, OutcomeCategory.PRIMARY_RESISTANT),
        (1.0, OutcomeCategory.PRIMARY_RESISTANT),
        ("1", OutcomeCategory.PRIMARY_RESISTANT),
        (0, OutcomeCategory.PLATINUM_SENSITIVE),
        (0.0, OutcomeCategory.PLATINUM_SENSITIVE),
        ("0", OutcomeCategory.PLATINUM_SENSITIVE),
        (None, OutcomeCategory.INDETERMINATE),
        ("", OutcomeCategory.INDETERMINATE),
        ("   ", OutcomeCategory.INDETERMINATE),
        (float("nan"), OutcomeCategory.INDETERMINATE),
        ("maybe", OutcomeCategory.INDETERMINATE),
        (2, OutcomeCategory.INDETERMINATE),
        (-1, OutcomeCategory.INDETERMINATE),
        (float("inf"), OutcomeCategory.INDETERMINATE),
    ],
)
def test_binary_rule_classification_matrix(raw, expected):
    assert oc.classify({"resistant": raw}) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Pt resistant", OutcomeCategory.PRIMARY_RESISTANT),
        ("pt resistant", OutcomeCategory.PRIMARY_RESISTANT),
        ("  Pt Resistant  ", OutcomeCategory.PRIMARY_RESISTANT),
        ("Pt sensitive", OutcomeCategory.PLATINUM_SENSITIVE),
        ("PT SENSITIVE", OutcomeCategory.PLATINUM_SENSITIVE),
        ("Pt refractory", OutcomeCategory.INDETERMINATE),
        ("", OutcomeCategory.INDETERMINATE),
        (None, OutcomeCategory.INDETERMINATE),
    ],
)
def test_categorical_rule_classification_matrix(raw, expected):
    got = oc.classify(
        {"pt_sensitivity_at_reg": raw}, rule_key="v1_sensitivity_categorical"
    )
    assert got == expected


def test_missing_is_never_silently_treated_as_sensitive():
    """The single most dangerous default: absent label read as 'not resistant'."""
    for missing in (None, "", float("nan")):
        assert oc.classify({"resistant": missing}) == OutcomeCategory.INDETERMINATE
        assert oc.classify({"resistant": missing}) != OutcomeCategory.PLATINUM_SENSITIVE


def test_indeterminate_rows_are_excluded_from_the_denominator_not_imputed():
    out = oc.derive(SYNTHETIC)
    d = out["denominator"]
    assert d["rows_total"] == 7
    assert d["evaluable_analysis_set"] == 5
    assert d["indeterminate_excluded"] == 2
    assert d["events_resistant"] == 2
    assert d["prevalence_in_evaluable"] == 2 / 5
    # The denominator chain must add up with nothing unaccounted for.
    assert d["evaluable_analysis_set"] + d["indeterminate_excluded"] == d["rows_total"]


def test_empty_cohort_reports_none_prevalence_not_zero_division():
    out = oc.derive([])
    assert out["denominator"]["evaluable_analysis_set"] == 0
    assert out["denominator"]["prevalence_in_evaluable"] is None


def test_unpopulatable_categories_are_declared_with_reasons():
    out = oc.derive(SYNTHETIC)
    up = out["unpopulatable_categories"]
    assert set(up) == {"PRIMARY_REFRACTORY", "CENSORED_BEFORE_ASSESSMENT"}
    for reason in up.values():
        assert reason.strip()
    # And they are genuinely never emitted by the v1 rules.
    assert out["counts"]["PRIMARY_REFRACTORY"] == 0
    assert out["counts"]["CENSORED_BEFORE_ASSESSMENT"] == 0


def test_semantic_caveat_is_carried_in_every_derivation():
    out = oc.derive(SYNTHETIC)
    caveat = out["semantic_caveat"]
    assert "AT REGISTRATION" in caveat.upper()
    assert "relapse" in caveat.lower()


def test_rules_agree_on_the_synthetic_cohort():
    cmp_ = oc.compare_rules(SYNTHETIC)
    assert cmp_["n"] == 7
    assert cmp_["n_disagreements"] == 0
    assert cmp_["agree"] is True


def test_encoding_drift_between_the_two_rules_is_detected():
    """The sensitivity variant exists to catch upstream re-encoding drift."""
    drifted = list(SYNTHETIC) + [
        {"resistant": 0, "pt_sensitivity_at_reg": "Pt resistant"},  # inconsistent
    ]
    cmp_ = oc.compare_rules(drifted)
    assert cmp_["n_disagreements"] == 1
    assert cmp_["disagreement_indices"] == [7]
    assert cmp_["agree"] is False


# --------------------------------------------------------------------------------------
# Denominator reconciliation against the real source (skips if absent)
# --------------------------------------------------------------------------------------

requires_britroc = pytest.mark.skipif(
    not BRITROC_CSV.exists(),
    reason="BriTROC master CSV not on disk; patient-level data is not vendored here",
)


@requires_britroc
def test_real_denominator_chain_is_pinned():
    out = oc.derive_from_csv(BRITROC_CSV)
    d = out["denominator"]
    assert d["rows_total"] == 159
    assert d["evaluable_analysis_set"] == 95
    assert d["indeterminate_excluded"] == 64
    assert d["events_resistant"] == 19
    assert d["prevalence_in_evaluable"] == pytest.approx(19 / 95)
    assert out["counts"]["PLATINUM_SENSITIVE"] == 76
    assert out["counts"]["PRIMARY_REFRACTORY"] == 0
    assert out["counts"]["CENSORED_BEFORE_ASSESSMENT"] == 0


@requires_britroc
def test_real_cohort_rules_agree_exactly():
    import csv

    with open(BRITROC_CSV, newline="") as fh:
        rows = list(csv.DictReader(fh))
    cmp_ = oc.compare_rules(rows)
    assert cmp_["n"] == 159
    assert cmp_["n_disagreements"] == 0, cmp_["disagreement_indices"]


@requires_britroc
def test_s3_analysis_set_is_a_caller_side_restriction_that_reconciles_to_67():
    """Reconciles the endpoint to the S3 validation receipt (n=67, 9 events, 58 controls).

    The restriction to rows with a non-null ``s3_diag`` is applied *here*, by the caller
    selecting an analysis set - never inside ``classify``. That is the whole point of the
    separation: S3 selects who is analysable, the clinical field decides the label.
    """
    import csv

    with open(BRITROC_CSV, newline="") as fh:
        rows = list(csv.DictReader(fh))
    with_s3 = [r for r in rows if str(r.get("s3_diag", "")).strip() != ""]
    assert len(with_s3) == 98

    out = oc.derive(with_s3)
    d = out["denominator"]
    assert d["evaluable_analysis_set"] == 67
    assert d["events_resistant"] == 9
    assert out["counts"]["PLATINUM_SENSITIVE"] == 58
    assert d["prevalence_in_evaluable"] == pytest.approx(9 / 67)
    assert d["prevalence_in_evaluable"] == pytest.approx(0.13432835820895522)
    # Still declared s3-independent: s3 chose the rows, not the labels.
    assert out["derived_from_s3"] is False


@requires_britroc
def test_endpoint_prevalence_differs_from_s3_analysis_set_prevalence():
    """Guards against quoting one prevalence for the other.

    Full evaluable set: 19/95 = 0.200. S3-analysable subset: 9/67 = 0.134. These are
    different denominators and must never be interchanged in a claim.
    """
    import csv

    with open(BRITROC_CSV, newline="") as fh:
        rows = list(csv.DictReader(fh))
    full = oc.derive(rows)["denominator"]["prevalence_in_evaluable"]
    subset = oc.derive(
        [r for r in rows if str(r.get("s3_diag", "")).strip() != ""]
    )["denominator"]["prevalence_in_evaluable"]
    assert full == pytest.approx(0.2)
    assert subset == pytest.approx(0.13432835820895522)
    assert full != pytest.approx(subset)
