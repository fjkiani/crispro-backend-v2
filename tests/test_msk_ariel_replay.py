"""
Sprint 8 — MSK-SPECTRUM 40-Patient + ARIEL 10-Reversion Replay Validation.

Tests gene classification against real WGS data from MSK-SPECTRUM and
ARIEL2 datasets. No sandbagging — every assertion is deterministic.
"""
import csv
import json
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.models import ResistanceClass

DATA_BASE = os.path.join(
    os.path.dirname(__file__),
    "resistance_prophet", "kill-chain", "data",
)


# ═══════════════════════════════════════════════════════════════════════════════
# MSK-SPECTRUM REPLAY (40 patients, WGS-based)
# ═══════════════════════════════════════════════════════════════════════════════

MSK_DATA = os.path.join(DATA_BASE, "08-msk-spectrum", "msk_spectrum_wgs_patient_profiles.csv")


def _load_msk_profiles():
    rows = []
    with open(MSK_DATA, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def _build_msk_variants(row):
    """Build variant list from MSK-SPECTRUM boolean columns."""
    variants = []
    gene_cols = {
        "TP53": "TP53", "RB1": "RB1", "CDK12": "CDK12",
        "BRCA": "BRCA1", "CCNE1": "CCNE1",
    }
    for col, gene in gene_cols.items():
        if row.get(col, "").strip().lower() == "true":
            variants.append({"gene": gene, "variant_type": "somatic"})
    return variants


class TestMSKSpectrumReplay:
    """Replay 40 MSK-SPECTRUM HGSOC patients through Kill Chain classifier."""

    @pytest.fixture(scope="class")
    def profiles(self):
        return _load_msk_profiles()

    def test_msk_loaded(self, profiles):
        """Dataset must have ≥35 patients."""
        assert len(profiles) >= 35, f"Expected ≥35, got {len(profiles)}"

    def test_cdk12_patient_classified(self, profiles):
        """H000340 has CDK12=True → must classify as CDK12_TDP."""
        cdk12_rows = [r for r in profiles if r.get("cdk12_tdp", "").strip().lower() == "true"]
        assert len(cdk12_rows) >= 1, "No CDK12_TDP patients in MSK data"

        for row in cdk12_rows:
            variants = _build_msk_variants(row)
            kc = KillChainPolicy(patient_id=row["patient_id"])
            predicted = kc.get_resistance_class(variants)
            assert predicted == "CDK12_TDP", (
                f"Patient {row['patient_id']} has CDK12=True, expected CDK12_TDP, got {predicted}"
            )

    def test_brca_patient_classified(self, profiles):
        """H001753 has BRCA=True → must classify as BRCA_REVERSION."""
        brca_rows = [r for r in profiles if r.get("BRCA", "").strip().lower() == "true"]
        assert len(brca_rows) >= 1, "No BRCA patients in MSK data"

        for row in brca_rows:
            variants = _build_msk_variants(row)
            kc = KillChainPolicy(patient_id=row["patient_id"])
            predicted = kc.get_resistance_class(variants)
            assert predicted == "BRCA_REVERSION", (
                f"Patient {row['patient_id']} has BRCA=True, expected BRCA_REVERSION, got {predicted}"
            )

    def test_tp53_only_is_unknown(self, profiles):
        """Patients with only TP53 mutation should be UNKNOWN
        (TP53 alone is not a resistance mechanism)."""
        tp53_only = [
            r for r in profiles
            if (r.get("TP53", "").strip().lower() == "true"
                and r.get("RB1", "").strip().lower() != "true"
                and r.get("CDK12", "").strip().lower() != "true"
                and r.get("BRCA", "").strip().lower() != "true"
                and r.get("CCNE1", "").strip().lower() != "true")
        ]
        assert len(tp53_only) > 0, "Expected some TP53-only patients"

        for row in tp53_only:
            variants = _build_msk_variants(row)
            kc = KillChainPolicy(patient_id=row["patient_id"])
            predicted = kc.get_resistance_class(variants)
            assert predicted == "UNKNOWN", (
                f"TP53-only patient {row['patient_id']} should be UNKNOWN, got {predicted}"
            )

    def test_zero_false_positives(self, profiles):
        """Patients expected UNKNOWN should not get classified as anything else."""
        unknown_rows = [r for r in profiles if "UNKNOWN" in r.get("kill_chain_classes", "")
                        and "CDK12_TDP" not in r.get("kill_chain_classes", "")
                        and "BRCA_REVERSION" not in r.get("kill_chain_classes", "")
                        and "LINEAGE_PLASTICITY" not in r.get("kill_chain_classes", "")]

        false_positives = []
        for row in unknown_rows:
            variants = _build_msk_variants(row)
            kc = KillChainPolicy(patient_id=row["patient_id"])
            predicted = kc.get_resistance_class(variants)
            if predicted != "UNKNOWN":
                false_positives.append((row["patient_id"], predicted))

        assert len(false_positives) == 0, f"False positives: {false_positives}"


# ═══════════════════════════════════════════════════════════════════════════════
# ARIEL2 REVERSION REPLAY (10 confirmed reversion patients)
# ═══════════════════════════════════════════════════════════════════════════════

ARIEL_SUMMARY = os.path.join(
    DATA_BASE, "01-ariel-reversion-lin-2019", "ariel_reversion_summary.json",
)


def _load_ariel_summary():
    with open(ARIEL_SUMMARY, "r") as f:
        return json.load(f)


class TestARIELReversionReplay:
    """Validate that ARIEL2 reversion patients classify as BRCA_REVERSION."""

    @pytest.fixture(scope="class")
    def ariel_data(self):
        return _load_ariel_summary()

    def test_ariel_data_loaded(self, ariel_data):
        assert ariel_data["total_patients"] == 112
        assert ariel_data["reversion_patients"] == 10

    def test_all_reversion_patients_classify_brca(self, ariel_data):
        """All 10 reversion patients have BRCA1 or BRCA2 mutations.
        Our classifier must return BRCA_REVERSION for each."""
        for patient in ariel_data["reversion_details"]:
            brca_gene = patient["brca_gene"]  # "BRCA1" or "BRCA2"
            variants = [{"gene": brca_gene, "variant_type": "germline"}]

            kc = KillChainPolicy(patient_id=f"ARIEL-{patient['patient']}")
            predicted = kc.get_resistance_class(variants)

            assert predicted == "BRCA_REVERSION", (
                f"ARIEL patient {patient['patient']} with {brca_gene} "
                f"should be BRCA_REVERSION, got {predicted}"
            )

    def test_brca1_count(self, ariel_data):
        """Verify 7 BRCA1 and 3 BRCA2 reversions."""
        brca1 = [p for p in ariel_data["reversion_details"] if p["brca_gene"] == "BRCA1"]
        brca2 = [p for p in ariel_data["reversion_details"] if p["brca_gene"] == "BRCA2"]
        assert len(brca1) == 7
        assert len(brca2) == 3

    def test_resistant_patients_flag_correctly(self, ariel_data):
        """Resistant/refractory patients (bad prognosis) must still classify.
        The classifier should not discriminate based on response status."""
        resistant = [
            p for p in ariel_data["reversion_details"]
            if p["response"] in ("Resistant", "Refractory")
        ]
        assert len(resistant) >= 3, "Expected ≥3 resistant/refractory patients"

        for patient in resistant:
            variants = [{"gene": patient["brca_gene"], "variant_type": "germline"}]
            kc = KillChainPolicy(patient_id=f"ARIEL-{patient['patient']}")
            predicted = kc.get_resistance_class(variants)
            assert predicted == "BRCA_REVERSION"
