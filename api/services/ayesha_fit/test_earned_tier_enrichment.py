"""Test the AK / Ayesha demo earned-tier provenance enrichment.

Locks in that the demo surfaces real cohort-backed evidence grades for the patient's
genes, straight from the canonical provenance_registry, with no overclaim.
"""
from api.services.ayesha_fit.service import enrich_with_earned_tier_provenance


def test_enrichment_returns_validated_evidence_for_ccne1():
    out = enrich_with_earned_tier_provenance([{"gene": "CCNE1"}])
    assert out["schema_version"] == "resistance_biomarker_provenance.v1"
    rows = {r["gene"]: r for r in out["genes"]}
    assert "CCNE1" in rows
    assert rows["CCNE1"]["earned_tier"] == "COHORT_VALIDATED_RUO"
    assert "OS HR 1.508" in rows["CCNE1"]["evidence"]


def test_enrichment_shows_null_gene_honestly():
    out = enrich_with_earned_tier_provenance([{"gene": "NF1"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["NF1"]["earned_tier"] == "COHORT_TESTED_NULL"
    # must show the actual null HR, not hide it
    assert "1.013" in rows["NF1"]["evidence"]


def test_enrichment_mfap4_expression_channel():
    out = enrich_with_earned_tier_provenance([{"gene": "MFAP4"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["MFAP4"]["earned_tier"] == "COHORT_VALIDATED_RUO"
    assert "AUROC 0.684" in rows["MFAP4"]["evidence"]
    assert rows["MFAP4"]["cohort"] == "GSE63885 (n=75)"


def test_enrichment_mixed_patient_and_honesty_note():
    out = enrich_with_earned_tier_provenance(
        [{"gene": "CCNE1"}, {"gene": "NF1"}, {"gene": "MFAP4"}, {"gene": "PTEN"}]
    )
    # The note must NOT claim clinical validation; it explicitly disclaims it.
    assert "no component is labeled 'clinically validated'" in out["note"].lower()
    tiers = {r["gene"]: r["earned_tier"] for r in out["genes"]}
    assert tiers["CCNE1"] == "COHORT_VALIDATED_RUO"
    assert tiers["NF1"] == "COHORT_TESTED_NULL"
    assert tiers["PTEN"] == "BORDERLINE_RUO"


def test_enrichment_ignores_untracked_genes():
    out = enrich_with_earned_tier_provenance([{"gene": "ZZZ_NOT_A_GENE"}])
    # no tracked genes -> empty dict
    assert out == {}
