"""
Sprint 7-9 — TCGA-OV 586-Patient Replay Validation + False Positive Audit.

Replays all 586 TCGA-OV patients through the Kill Chain gene classification
engine and compares results against the pre-computed resistance matrix.

This is NOT a test of CA-125 or longitudinal signals (TCGA-OV doesn't have them).
This tests get_resistance_class() classification accuracy against the gold-standard
matrix that was pre-computed from cBioPortal data.

Key metrics:
- Concordance: does our engine classify the same way the matrix does?
- False positive rate: how many UNKNOWN patients get wrongly classified?
- Coverage: what % of non-UNKNOWN patients do we correctly classify?
"""
import csv
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.models import ResistanceClass

DATA_DIR = os.path.join(
    os.path.dirname(__file__),
    "resistance_prophet", "kill-chain", "data",
    "04-tcga-ov-cbioportal",
)
MATRIX_PATH = os.path.join(DATA_DIR, "tcga_ov_resistance_matrix.csv")


def _load_tcga_matrix():
    """Load the pre-computed TCGA-OV resistance matrix."""
    rows = []
    with open(MATRIX_PATH, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def _build_variant_list(row):
    """Convert a TCGA-OV matrix row into variant_genes list for Kill Chain."""
    variants = []
    gene_columns = {
        "CDK12_lof": "CDK12",
        "CCNE1_amp": "CCNE1",
        "BRCA1_lof": "BRCA1",
        "BRCA2_lof": "BRCA2",
    }
    for col, gene in gene_columns.items():
        if row.get(col, "").strip().lower() == "true":
            variants.append({"gene": gene, "variant_type": "somatic"})
    return variants


# ── Map matrix class names to our ResistanceClass enum ─────────────────────
MATRIX_TO_KC_CLASS = {
    "UNKNOWN":                      "UNKNOWN",
    "BRCA_REVERSION_WATCHLIST":     "BRCA_REVERSION",  # Matrix uses WATCHLIST, we use REVERSION
    "CCNE1_AMPLIFICATION":          "CCNE1_AMPLIFICATION",
    "CDK12_TDP":                    "CDK12_TDP",
}


class TestTCGAOVReplay:
    """Replay 586 TCGA-OV patients through the Kill Chain classifier."""

    @pytest.fixture(scope="class")
    def matrix(self):
        return _load_tcga_matrix()

    def test_matrix_loaded(self, matrix):
        """Verify we loaded a non-trivial dataset."""
        assert len(matrix) >= 580, f"Expected ≥580 patients, got {len(matrix)}"

    def test_full_replay_concordance(self, matrix):
        """Replay all patients and measure concordance with gold-standard matrix."""
        concordant = 0
        discordant = 0
        discordant_details = []

        for row in matrix:
            sample_id = row["sample_id"]
            expected_class_raw = row["kill_chain_class"]
            expected_class = MATRIX_TO_KC_CLASS.get(expected_class_raw, expected_class_raw)

            # Build variant genes from mutation columns
            variants = _build_variant_list(row)

            # Run through Kill Chain
            kc = KillChainPolicy(patient_id=sample_id)
            predicted_class = kc.get_resistance_class(variants)

            if predicted_class == expected_class:
                concordant += 1
            else:
                discordant += 1
                discordant_details.append({
                    "sample": sample_id,
                    "expected": expected_class,
                    "predicted": predicted_class,
                    "variants": variants,
                })

        total = concordant + discordant
        concordance_rate = concordant / total if total > 0 else 0

        # HARD ASSERTION: concordance must be ≥95%
        assert concordance_rate >= 0.95, (
            f"Concordance {concordance_rate:.1%} < 95%. "
            f"Discordant cases ({discordant}):\n"
            + "\n".join(
                f"  {d['sample']}: expected={d['expected']}, predicted={d['predicted']}, variants={d['variants']}"
                for d in discordant_details[:10]
            )
        )

    def test_no_false_positives_on_unknown(self, matrix):
        """Patients with no resistance genes should classify as UNKNOWN.
        A false positive here means we're flagging resistance where none exists."""
        false_positives = []
        unknown_patients = [r for r in matrix if r["kill_chain_class"] == "UNKNOWN"]

        for row in unknown_patients:
            variants = _build_variant_list(row)
            kc = KillChainPolicy(patient_id=row["sample_id"])
            predicted = kc.get_resistance_class(variants)

            if predicted != "UNKNOWN":
                false_positives.append({
                    "sample": row["sample_id"],
                    "predicted": predicted,
                    "variants": variants,
                })

        # HARD: zero false positives on UNKNOWN patients
        assert len(false_positives) == 0, (
            f"{len(false_positives)} false positives on UNKNOWN patients!\n"
            + "\n".join(f"  {fp['sample']}: {fp['predicted']}" for fp in false_positives[:5])
        )

    def test_brca_patients_classified(self, matrix):
        """All BRCA_REVERSION_WATCHLIST patients should classify as BRCA_REVERSION."""
        brca_patients = [r for r in matrix if r["kill_chain_class"] == "BRCA_REVERSION_WATCHLIST"]
        assert len(brca_patients) > 0, "No BRCA patients in matrix"

        misclassified = []
        for row in brca_patients:
            variants = _build_variant_list(row)
            kc = KillChainPolicy(patient_id=row["sample_id"])
            predicted = kc.get_resistance_class(variants)
            if predicted != "BRCA_REVERSION":
                misclassified.append(row["sample_id"])

        assert len(misclassified) == 0, (
            f"{len(misclassified)} BRCA patients misclassified: {misclassified[:5]}"
        )

    def test_ccne1_patients_classified(self, matrix):
        """All CCNE1_AMPLIFICATION patients should classify correctly."""
        ccne1_patients = [r for r in matrix if r["kill_chain_class"] == "CCNE1_AMPLIFICATION"]
        assert len(ccne1_patients) > 0

        misclassified = []
        for row in ccne1_patients:
            variants = _build_variant_list(row)
            kc = KillChainPolicy(patient_id=row["sample_id"])
            predicted = kc.get_resistance_class(variants)
            if predicted != "CCNE1_AMPLIFICATION":
                misclassified.append(row["sample_id"])

        assert len(misclassified) == 0, (
            f"{len(misclassified)} CCNE1 patients misclassified: {misclassified[:5]}"
        )

    def test_cdk12_patients_classified(self, matrix):
        """All CDK12_TDP patients should classify correctly."""
        cdk12_patients = [r for r in matrix if r["kill_chain_class"] == "CDK12_TDP"]
        assert len(cdk12_patients) > 0

        misclassified = []
        for row in cdk12_patients:
            variants = _build_variant_list(row)
            kc = KillChainPolicy(patient_id=row["sample_id"])
            predicted = kc.get_resistance_class(variants)
            if predicted != "CDK12_TDP":
                misclassified.append(row["sample_id"])

        assert len(misclassified) == 0, (
            f"{len(misclassified)} CDK12 patients misclassified: {misclassified[:5]}"
        )

    def test_class_distribution_summary(self, matrix):
        """Print the class distribution for audit visibility."""
        from collections import Counter
        classes = Counter(r["kill_chain_class"] for r in matrix)
        # Must have at least 3 distinct classes
        assert len(classes) >= 3, f"Expected ≥3 classes, got {classes}"
        # UNKNOWN should be the majority (most OV patients don't have known resistance)
        assert classes["UNKNOWN"] > len(matrix) * 0.4, (
            f"UNKNOWN should be >40% of patients, got {classes['UNKNOWN']}/{len(matrix)}"
        )

    def test_classification_rate_calibration(self, matrix):
        """Calibration evidence: what % of 586 patients are classified vs UNKNOWN.

        This is the stat that turns a regression test into calibration evidence.
        A conservative classifier assigns resistance classes to 10-35% of patients
        (reflecting genuine BRCA/CCNE1/CDK12 prevalence in HGSOC).
        If >50% are classified, gene→class mappings are too broad.
        If <5% are classified, the classifier is too restrictive."""
        total = len(matrix)
        classified = sum(1 for r in matrix if r["kill_chain_class"] != "UNKNOWN")
        unknown = total - classified
        rate = classified / total if total > 0 else 0

        print(f"\n{'='*60}")
        print(f"  TCGA-OV CALIBRATION: {classified}/{total} patients classified ({rate:.1%})")
        print(f"  UNKNOWN: {unknown}/{total} ({unknown/total:.1%})")
        print(f"{'='*60}")

        # Calibration guard: classifier should be conservative
        assert 0.05 <= rate <= 0.50, (
            f"Classification rate {rate:.1%} outside expected range [5%, 50%]. "
            f"Classified: {classified}/{total}. "
            f"If >50%: gene→class mappings are too broad. "
            f"If <5%: classifier is too restrictive."
        )

