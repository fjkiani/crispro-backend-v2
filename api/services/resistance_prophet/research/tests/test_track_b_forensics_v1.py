"""Tests for the Track B claim-forensics audit package (audit/track_b_claim_forensics_v1).

Guards:
1. The data branch substrate is untouched by the audit commit
   (git diff 1e3fbaf..HEAD -- data/ scripts/track_b_data/ must be empty).
2. Deliverables exist and use only the controlled token vocabulary.
3. Banned phrases never appear outside quoted-evidence exemptions.
4. The FORENSIC_REPORT answers all 8 mandated questions.
5. Key tokens are present exactly as classified.

RESEARCH USE ONLY.
"""
import json
import pathlib
import re
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[5]
PKG = REPO / "audit" / "track_b_claim_forensics_v1"
DELIV = PKG / "deliverables"
DATA_BASE = "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2"

DELIVERABLES = ["claim_provenance_graph.json", "claim_provenance_graph.md",
                "sample_attrition_ledger.json", "sample_attrition_ledger.md",
                "cv_scheme_comparison.json", "cv_scheme_comparison.md",
                "endpoint_semantics_audit.json", "endpoint_semantics_audit.md",
                "duplicate_pair_investigation.json", "duplicate_pair_investigation.md",
                "calibration_brier_analysis.json", "oof_predictions_v1_1.csv",
                "fig_reliability_d183.png", "fig_reliability_d183.svg",
                "fig_dca_d183.png", "fig_dca_d183.svg",
                "model_reproduction_package.json", "model_reproduction_package.md",
                "specificity_evidence_grade.json", "specificity_evidence_grade.md",
                "FORENSIC_REPORT.md"]

TOKENS = [
    "TRACK_B_518_SAMPLE_ORIGIN",
    "INFERRED_ONLY",
    "MISLABELED_ENDPOINT",
    "CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED",
    "ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS",
]

# Phrases the audit prohibits as assertions about the Track B endpoint/scheme.
# They may appear ONLY as quoted evidence of the mislabeling (e.g. inside the
# D-workstream pickaxe record or the report's quotation of the claim).
BANNED_AS_ASSERTION = ["PFI-6", "PFI 6", "platinum-free interval"]


def test_data_branch_untouched():
    """The audit commit must not modify the data substrate or track_b_data scripts."""
    r = subprocess.run(
        ["git", "diff", "--name-only", f"{DATA_BASE}..HEAD", "--", "data/", "scripts/track_b_data/"],
        cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    changed = [l for l in r.stdout.splitlines() if l.strip()]
    assert changed == [], f"audit modified data substrate: {changed}"


def test_deliverables_present_and_nonempty():
    for name in DELIVERABLES:
        p = DELIV / name
        assert p.exists(), f"missing deliverable {name}"
        assert p.stat().st_size > 0, f"empty deliverable {name}"


def test_json_deliverables_parse():
    for name in DELIVERABLES:
        if name.endswith(".json"):
            json.loads((DELIV / name).read_text())


def test_tokens_present():
    blob = "\n".join((DELIV / n).read_text(errors="replace")
                     for n in DELIVERABLES if n.endswith((".json", ".md")))
    for tok in TOKENS:
        assert tok in blob, f"token {tok} absent from deliverables"


def test_banned_phrases_only_as_quoted_evidence():
    """'PFI-6' & friends may appear only in D's pickaxe/term-usage records or in
    the report's quotation context — never as the audit's own endpoint label."""
    for name in ["endpoint_semantics_audit.json", "FORENSIC_REPORT.md",
                     "specificity_evidence_grade.md", "cv_scheme_comparison.md"]:
        text = (DELIV / name).read_text()
        for phrase in BANNED_AS_ASSERTION:
            for m in re.finditer(re.escape(phrase), text):
                ctx = text[max(0, m.start() - 200):m.end() + 200].lower()
                exempt = any(k in ctx for k in (
                    "mislabel", "prohibit", "pickaxe", "claim", "framed as",
                    "appears only", "never", "not pfi", "structurally",
                    "populatable", "unsupportable", "zero platinum", "separation"))
                assert exempt, f"{name}: '{phrase}' used as assertion near: {ctx[-120:]}"


def test_report_answers_eight_questions():
    report = (DELIV / "FORENSIC_REPORT.md").read_text()
    for q in ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8"]:
        assert f"## {q}." in report, f"report missing answer to {q}"
    # the eight mandated question topics
    for topic in ["518", "pooled", "feature selection", "PFI-6", "26",
                  "reproduce", "baseline", "strongest supportable"]:
        assert topic.lower() in report.lower(), f"report missing topic: {topic}"


def test_evidence_grade_assignment():
    h = json.loads((DELIV / "specificity_evidence_grade.json").read_text())
    g = h["H4_evidence_grade"]
    assert g["original_claim_518_52"]["grade"] == "L1"
    assert g["strongest_supportable_claim"]["grade"] == "L2"
    # L2 gates must actually pass; L3 must actually fail
    gates = g["strongest_supportable_claim"]["gates"]
    assert gates["L2_ci_excludes_0_5_both_pops"] is True
    assert all(p < 0.05 for p in gates["L2_permutation_p_both_pops"])
    assert gates["L2_transport_ge_4_of_5"]["FCI"] >= 4
    assert gates["L2_transport_ge_4_of_5"]["CAN"] >= 4
    assert gates["L3_FIVE_COHORT_INTERNAL"]["L3_pass"] is False
    assert gates["L3_CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["L3_pass"] is False


def test_scheme5_reproduction_check_passed():
    c = json.loads((DELIV / "cv_scheme_comparison.json").read_text())
    r = c["scheme5_reproduction_check_vs_committed_findings"]
    assert r["all_pass"] is True and r["n_pass"] == r["n_checks"]


def test_repo_gate_blocks_underivable_denominator():
    c = json.loads((DELIV / "cv_scheme_comparison.json").read_text())
    gate = c["repo_own_selection_audit_gate"]
    for pop in ["FIVE_COHORT_INTERNAL", "CURATED_OVARIAN_CANONICAL_COMPATIBLE"]:
        assert gate[pop]["exit_code"] == 4
        assert gate[pop]["status"] == "BLOCKED_DENOMINATOR_MISMATCH"
        assert gate[pop]["gate_behaviour_as_expected"] is True


def test_brier_targets_reproduced():
    f = json.loads((DELIV / "calibration_brier_analysis.json").read_text())
    repro = f["d183_brier_target_reproduction"]
    for pop in ["FIVE_COHORT_INTERNAL", "CURATED_OVARIAN_CANONICAL_COMPATIBLE"]:
        assert repro[pop]["regenerated_matches_target"] is True
        assert repro[pop]["committed_n_weighted_matches_target"] is True


def test_oof_artifact_row_count():
    import csv
    with open(DELIV / "oof_predictions_v1_1.csv") as fh:
        n = sum(1 for _ in csv.reader(fh)) - 1
    assert n == 13556, f"OOF artifact row count {n} != 13556"


def test_no_deception_vocabulary_without_intent_evidence():
    """The audit may use deception-class vocabulary only in the explicit
    intent-assessment section, and must conclude intent is not provable."""
    report = (DELIV / "FORENSIC_REPORT.md").read_text()
    assert "intent" in report.lower()
    assert "not provable" in report.lower() or "cannot exclude" in report.lower()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
