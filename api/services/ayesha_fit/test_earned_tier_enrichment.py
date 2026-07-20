"""Test the AK / Ayesha demo earned-tier provenance enrichment.

Locks in that the demo surfaces real cohort-backed evidence grades for the patient's
genes, straight from the canonical provenance_registry (v3.0), with no overclaim.

v3.0: four markers (MFAP4, CCNE1, KRAS, BRCA2) are OUTCOME-VALIDATED via univariable OS
Cox (per-SD z-scored expression) with DerSimonian-Laird random-effects meta-analysis on
INDEPENDENT (non-TCGA) serous cohorts and BH-FDR correction (q<0.05); they carry
EXTERNALLY_VALIDATED_RUO and their surfaced evidence must LEAD with the survival channel.
Null / underpowered genes stay honestly labeled and never claim clinical validation.
"""
from api.services.ayesha_fit.service import enrich_with_earned_tier_provenance


def test_enrichment_returns_outcome_validated_evidence_for_ccne1():
    out = enrich_with_earned_tier_provenance([{"gene": "CCNE1"}])
    assert out["schema_version"] == "resistance_biomarker_provenance.v1"
    rows = {r["gene"]: r for r in out["genes"]}
    assert "CCNE1" in rows
    # v3.0: CCNE1 is outcome-validated -> EXTERNALLY_VALIDATED_RUO.
    assert rows["CCNE1"]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert rows["CCNE1"]["outcome_validated"] is True
    # Evidence leads with the survival OS Cox meta effect that earned the tier.
    assert "OS HR/SD 1.128" in rows["CCNE1"]["evidence"]
    assert "q(BH)=" in rows["CCNE1"]["evidence"]
    # The original single-cohort OS HR is still shown for transparency.
    assert "OS HR 1.508" in rows["CCNE1"]["evidence"]


def test_enrichment_shows_null_gene_honestly():
    out = enrich_with_earned_tier_provenance([{"gene": "NF1"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["NF1"]["earned_tier"] == "COHORT_TESTED_NULL"
    assert rows["NF1"]["outcome_validated"] is False
    # must show the actual null single-cohort HR, not hide it
    assert "1.013" in rows["NF1"]["evidence"]


def test_enrichment_mfap4_outcome_and_replication_channels():
    out = enrich_with_earned_tier_provenance([{"gene": "MFAP4"}])
    rows = {r["gene"]: r for r in out["genes"]}
    # v3.0: MFAP4 is outcome-validated AND externally replicated -> EXTERNALLY_VALIDATED_RUO.
    assert rows["MFAP4"]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert rows["MFAP4"]["outcome_validated"] is True
    # Leads with the survival outcome channel (OS Cox meta) that carries the strongest signal.
    assert "OS HR/SD 1.2263" in rows["MFAP4"]["evidence"]
    # The original single-cohort discovery AUROC is still shown for transparency,
    assert "AUROC 0.684" in rows["MFAP4"]["evidence"]
    # and the external-replication meta effect is still surfaced too.
    assert "meta pooled HR/SD 1.214" in rows["MFAP4"]["evidence"]
    assert "independent" in rows["MFAP4"]["cohort"]


def test_enrichment_kras_outcome_validated_matches_tier():
    # v3.0: KRAS is outcome-validated on the survival channel (univariable OS Cox per-SD,
    # DL meta, BH-FDR q<0.05) -> EXTERNALLY_VALIDATED_RUO. Its evidence must LEAD with the
    # survival effect, not the non-significant single-cohort TCGA OS HR.
    out = enrich_with_earned_tier_provenance([{"gene": "KRAS"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["KRAS"]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert rows["KRAS"]["outcome_validated"] is True
    assert "OS HR/SD 1.1202" in rows["KRAS"]["evidence"]
    # the pooled expression re-test channel is still surfaced for continuity
    assert "meta pooled HR/SD 1.124" in rows["KRAS"]["evidence"]


def test_enrichment_brca2_outcome_validated():
    # v3.0: BRCA2 crossed the outcome-validation bar (q<0.05) -> EXTERNALLY_VALIDATED_RUO.
    out = enrich_with_earned_tier_provenance([{"gene": "BRCA2"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["BRCA2"]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert rows["BRCA2"]["outcome_validated"] is True
    assert "OS HR/SD 1.0949" in rows["BRCA2"]["evidence"]


def test_enrichment_nominal_but_fdr_ns_gene_is_not_misleading():
    # NF1 is nominally significant in the pooled re-test but does NOT survive BH-FDR, so it
    # stays COHORT_TESTED_NULL. Its surfaced evidence must explicitly carry the non-upgrade
    # verdict so a nominally-significant CI is never mistaken for validation.
    out = enrich_with_earned_tier_provenance([{"gene": "NF1"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["NF1"]["earned_tier"] == "COHORT_TESTED_NULL"
    assert rows["NF1"]["outcome_validated"] is False
    assert "pooled verdict:" in rows["NF1"]["evidence"]


def test_enrichment_mixed_patient_and_honesty_note():
    out = enrich_with_earned_tier_provenance(
        [{"gene": "CCNE1"}, {"gene": "NF1"}, {"gene": "MFAP4"}, {"gene": "PTEN"}]
    )
    # The note must NOT claim clinical validation; it explicitly disclaims it.
    assert "no component is labeled 'clinically validated'" in out["note"].lower()
    tiers = {r["gene"]: r["earned_tier"] for r in out["genes"]}
    assert tiers["CCNE1"] == "EXTERNALLY_VALIDATED_RUO"
    assert tiers["NF1"] == "COHORT_TESTED_NULL"
    assert tiers["PTEN"] == "BORDERLINE_RUO"


def test_enrichment_ignores_untracked_genes():
    out = enrich_with_earned_tier_provenance([{"gene": "ZZZ_NOT_A_GENE"}])
    # no tracked genes -> empty dict
    assert out == {}
