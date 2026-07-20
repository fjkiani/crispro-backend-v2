"""Tests for the shared bioinformatic provenance / validation registry.

These lock in the HONEST earned-tier contract so a future edit cannot silently
re-inflate a null gene to "validated" or drop the honesty boundary.
"""
from api.services.resistance_prophet import provenance_registry as PR
from api.services.resistance_prophet import constants as C


def test_registry_loads_and_has_all_genes():
    # v2.0: cohort-expansion + external-replication upgrade (backward-compatible schema).
    assert PR.REGISTRY.get("registry_version") == "2.0"
    genes = PR.REGISTRY["genes_52"]
    # 20 tracked components (19 somatic-channel genes + MFAP4 RNA-only)
    assert len(genes) == 20
    for g in ["CCNE1", "NF1", "TP53", "CDK12", "BRCA2", "MFAP4", "SHLD1", "SHLD2"]:
        assert g in genes


def test_honesty_boundary_no_clinically_validated_phrase():
    # The literal phrase must never appear as an earned tier or in the boundary as a claim.
    boundary = PR.REGISTRY.get("honesty_boundary", "")
    assert "No component labeled 'clinically validated'" in boundary
    for rec in PR.REGISTRY["genes_52"].values():
        assert rec.get("earned_tier") != "CLINICALLY_VALIDATED"


def test_genuinely_validated_gene_set_v2():
    # v2.0 validated set: the three original single-cohort-validated genes
    #   CCNE1 (CNA amp), BRCA2 (protective control), MFAP4 (expression)
    # PLUS KRAS, upgraded to COHORT_VALIDATED_RUO by the Stream B pooled expression-vs-OS
    # re-test across 16 independent cohorts (pooled HR/SD 1.124 [1.060,1.191], BH-FDR
    # q=0.0013). No other gene crosses the bar; this locks the set so nothing silently inflates.
    assert set(PR.validated_genes()) == {"CCNE1", "BRCA2", "MFAP4", "KRAS"}
    # MFAP4 specifically reaches the stronger external-replication tier.
    assert PR.get_gene_tier("MFAP4")["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    # KRAS validation is the pooled-expression channel, distinct from its (still-borderline)
    # mutation-resistance channel — its single-cohort TCGA OS HR remained non-significant.
    assert PR.get_gene_tier("KRAS")["earned_tier"] == "COHORT_VALIDATED_RUO"


def test_ccne1_amp_is_significant_and_validated():
    r = PR.get_gene_tier("CCNE1")
    assert r["earned_tier"] == "COHORT_VALIDATED_RUO"
    assert r["somatic_channel"] == "amp_CCNE1"  # CNA channel closes TF2-SLOP-004
    # OS HR CI must exclude 1.0 (significant)
    assert r["os_CI"][0] > 1.0
    assert abs(r["os_HR"] - 1.508) < 0.01


def test_null_genes_not_labeled_validated():
    # NF1/TP53/CDK12 were falsely auto-labeled COHORT_VALIDATED on EPV alone; must be NULL now.
    for g in ["NF1", "TP53", "CDK12"]:
        r = PR.get_gene_tier(g)
        assert r["earned_tier"] == "COHORT_TESTED_NULL", g
        # their CI must span 1.0 (i.e. not significant)
        if r.get("os_CI") and r["os_CI"][0] is not None:
            assert r["os_CI"][0] <= 1.0 <= r["os_CI"][1], g


def test_mfap4_auroc_corrected():
    # Legacy claim 0.763 must be replaced by measured 0.684 in constants.
    m = C.OV_TRANSCRIPTOMIC_MARKERS["MFAP4"]
    assert m["auroc"] == 0.684
    assert m["auroc_legacy_claim"] == 0.763


def test_literature_cohort_discordance_flagged():
    # Genes with a literature RESISTANCE relative_risk that the real cohort did NOT reproduce
    # must be flagged discordant.
    for g in ["NF1", "CDK12", "TP53BP1", "MAD2L2"]:
        assert C.OV_HIGH_RISK_GENES[g].get("literature_vs_cohort_discordant") is True, g
    # CCNE1 reproduced -> not discordant
    assert not C.OV_HIGH_RISK_GENES["CCNE1"].get("literature_vs_cohort_discordant", False)


def test_model_53_is_discovery_only_not_calibrated():
    v = PR.model_53_verdict()["logit_resistance_probability"]
    assert "DISCOVERY_ONLY" in v["verdict"]
    assert "NOT upgraded to CALIBRATED_RUO" in v["verdict"]
    # real refit coefficients recorded
    rc = v["refit_coefficients_real"]
    assert abs(rc["b_mapk"] - 0.8056) < 0.001
    assert abs(rc["b_brca"] - 0.092) < 0.001


def test_gaps_5_1_closed():
    g = PR.gap_5_1_status()
    assert "CLOSED" in g["RES-OV-P0-006_ctdna"]["status"]
    assert "WIRED_PROGNOSTIC_ONLY_V1" in g["RES-OV-P0-006_ctdna"]["status"]
    assert "CLOSED" in g["RES-OV-P0-009_kelim_signal6"]["status"]


def test_plco_anchor_rule_locked():
    r = PR.plco_anchor_rule()
    assert r["exam_completed_ca125"] == "level IS NOT NULL AND days IS NOT NULL"
    assert "8,9" in r["not_done_slot"]
    assert "NOT duplication" in r["series_inflation_verdict"]


def test_frontend_serialization_shape():
    fe = PR.serialize_for_frontend()
    assert fe["schema_version"] == PR.PROVENANCE_SCHEMA_VERSION
    assert len(fe["genes"]) == 20
    # sorted strongest-first
    ranks = [row["tier_rank"] for row in fe["genes"]]
    assert ranks == sorted(ranks, reverse=True)
    # v2.0: top row is now the externally-validated gene (MFAP4), the strongest earned tier.
    assert fe["genes"][0]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert fe["genes"][0]["gene"] == "MFAP4"
    assert fe["model_53"]["verdict"] is not None
