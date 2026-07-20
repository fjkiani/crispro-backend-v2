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
    # v2.0: MFAP4 reached EXTERNALLY_VALIDATED_RUO via meta-analytic external replication.
    assert rows["MFAP4"]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    # The original single-cohort discovery AUROC is still shown for transparency,
    assert "AUROC 0.684" in rows["MFAP4"]["evidence"]
    # and the surfaced evidence now also carries the external-replication meta effect
    # (channel that actually earned the upgrade) so tier and evidence never mismatch.
    assert "meta pooled HR/SD 1.214" in rows["MFAP4"]["evidence"]
    assert "independent cohorts" in rows["MFAP4"]["evidence"]
    assert "meta" in rows["MFAP4"]["cohort"]


def test_enrichment_kras_pooled_channel_matches_tier():
    # v2.0 honesty check: KRAS upgraded to COHORT_VALIDATED_RUO on the POOLED expression
    # channel, so its evidence must surface the pooled meta effect — not only the
    # non-significant single-cohort TCGA OS HR.
    out = enrich_with_earned_tier_provenance([{"gene": "KRAS"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["KRAS"]["earned_tier"] == "COHORT_VALIDATED_RUO"
    assert "meta pooled HR/SD 1.124" in rows["KRAS"]["evidence"]


def test_enrichment_nominal_but_fdr_ns_gene_is_not_misleading():
    # NF1 is nominally significant in the pooled re-test but does NOT survive BH-FDR, so it
    # stays COHORT_TESTED_NULL. Its surfaced evidence must explicitly carry the non-upgrade
    # verdict so a nominally-significant CI is never mistaken for validation.
    out = enrich_with_earned_tier_provenance([{"gene": "NF1"}])
    rows = {r["gene"]: r for r in out["genes"]}
    assert rows["NF1"]["earned_tier"] == "COHORT_TESTED_NULL"
    assert "pooled verdict:" in rows["NF1"]["evidence"]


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
