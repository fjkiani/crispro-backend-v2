"""Tests for the shared bioinformatic provenance / validation registry.

These lock in the HONEST earned-tier contract so a future edit cannot silently
re-inflate a null gene to "validated" or drop the honesty boundary.
"""
from api.services.resistance_prophet import provenance_registry as PR
from api.services.resistance_prophet import constants as C


def test_registry_loads_and_has_all_genes():
    # v3.0: survival outcome-validation + parsimonious recalibration (backward-compatible schema).
    assert PR.REGISTRY.get("registry_version") == "3.0"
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


def test_genuinely_validated_gene_set_v3():
    # v3.0 outcome-validated set: four markers cross the survival outcome-validation bar
    # (univariable OS Cox on per-SD z-scored expression, DerSimonian-Laird random-effects
    # meta across INDEPENDENT non-TCGA serous cohorts, BH-FDR q<0.05):
    #   MFAP4  (pooled HR/SD 1.226 [1.154,1.303], q=7.0e-10, I2=0%, 15 cohorts)
    #   CCNE1  (pooled HR/SD 1.128 [1.060,1.200], q=9.9e-4,  I2=0%, 16 cohorts)
    #   KRAS   (pooled HR/SD 1.120 [1.037,1.210], q=0.015,   I2=17.5%, 14 cohorts)
    #   BRCA2  (pooled HR/SD 1.095 [1.031,1.163], q=0.015,   I2=0%, 16 cohorts)
    # No other gene crosses the bar; this locks the set so nothing silently inflates.
    assert set(PR.validated_genes()) == {"CCNE1", "BRCA2", "MFAP4", "KRAS"}
    # All four reach EXTERNALLY_VALIDATED_RUO via the survival outcome channel.
    for g in ["MFAP4", "CCNE1", "KRAS", "BRCA2"]:
        assert PR.get_gene_tier(g)["earned_tier"] == "EXTERNALLY_VALIDATED_RUO", g
        so = PR.get_gene_tier(g).get("survival_outcome") or {}
        assert str(so.get("verdict", "")).startswith("OUTCOME_VALIDATED"), g
        # each outcome-validated gene's pooled OS-HR/SD CI must exclude 1.0
        ci = so.get("pooled_CI") or [None, None]
        assert ci[0] is not None and ci[0] > 1.0, g
        # BH-FDR q must be < 0.05
        assert so.get("p_bh_fdr") is not None and so["p_bh_fdr"] < 0.05, g


def test_ccne1_amp_is_significant_and_validated():
    r = PR.get_gene_tier("CCNE1")
    # v3.0: CCNE1 now reaches EXTERNALLY_VALIDATED_RUO via survival outcome-validation;
    # its CNA-amplification single-cohort channel (OS HR 1.508) remains significant.
    assert r["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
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
    # v3.0: top row is an externally-validated gene, the strongest earned tier.
    assert fe["genes"][0]["earned_tier"] == "EXTERNALLY_VALIDATED_RUO"
    assert fe["genes"][0]["gene"] in {"MFAP4", "CCNE1", "KRAS", "BRCA2"}
    assert fe["model_53"]["verdict"] is not None
    # v3.0: the serialized payload carries the new outcome blocks + per-gene survival_outcome.
    assert fe.get("model_53_v3") is not None
    assert fe.get("ctdna_outcome") is not None
    assert fe.get("plco_outcome_context") is not None
    assert fe.get("analytical_validation") is not None
    mfap4_row = [row for row in fe["genes"] if row["gene"] == "MFAP4"][0]
    assert mfap4_row.get("survival_outcome") is not None
    assert abs(mfap4_row["survival_outcome"]["pooled_HR_per_SD"] - 1.2263) < 0.01


def test_v3_model_53_track_b_is_honestly_calibrated():
    # v3.0: the parsimonious 5-gene classifier legitimately clears the internal calibration
    # bar (permutation p<0.05, OOF-AUC CI excludes 0.5) -> CALIBRATED_RUO. This is EARNED,
    # not an overclaim; the base 5.3 genomic-logit model stays DISCOVERY_ONLY.
    v3 = PR.REGISTRY.get("model_53_v3", {})
    tb = v3.get("track_B_parsimonious_resistance_classifier") or v3.get("track_B") or {}
    assert tb.get("verdict") == "CALIBRATED_RUO"
    assert tb.get("permutation_p") is not None and tb["permutation_p"] < 0.05
    ci = tb.get("oof_auc_ci") or [None, None]
    assert ci[0] is not None and ci[0] > 0.5  # OOF-AUC CI excludes chance
    # feature set is the parsimonious 5-gene panel
    assert set(tb.get("feature_set", [])) == {"MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"}
    # Track A held-out survival risk score: pooled C-index CI excludes 0.5.
    ta = v3.get("track_A_survival_risk_score", {})
    pc = ta.get("pooled_c_index", {})
    assert pc.get("ci") and pc["ci"][0] > 0.5


def test_v3_ctdna_is_prognostic_only_not_clinically_validated():
    # v3.0: ctDNA outcome channel is OUTCOME_VALIDATED as a PROGNOSTIC signal only, and is
    # structurally excluded from resistance / routing. It must never be clinically validated.
    co = PR.REGISTRY.get("ctdna_outcome", {})
    assert "PROGNOSTIC" in str(co.get("prognostic_channel_verdict", ""))
    assert "PROGNOSTIC ONLY" in str(co.get("decision_scope", "")).upper()
    # correct source attribution (MITO16a/MaNGO-OV2a reference cohort)
    assert "Paracchini" in str(co.get("source", ""))


def test_v3_plco_outcome_context_is_honest_null():
    # v3.0: PLCO is a SCREENING cohort. Directly testing pre-diagnosis CA-125 kinetics against
    # stage-at-diagnosis and post-diagnosis survival returns NULL — a screening early-signal
    # method does NOT transfer to a treatment-resistance / outcome predictor. The screening
    # anchor (incident-cancer AUROC) is preserved. This honest null must be recorded, not hidden.
    p = PR.REGISTRY.get("plco_outcome_context", {})
    assert p.get("analysis_1_stage", {}).get("tier") == "OUTCOME_CONTEXT_NULL_RUO"
    assert p.get("analysis_2_survival_after_dx", {}).get("tier") == "OUTCOME_CONTEXT_NULL_RUO"
    # screening anchor preserved
    anchor = p.get("screening_anchor_unchanged", {})
    assert anchor.get("log_slope_auroc_incident_cancer") is not None


def test_v3_analytical_validation_is_in_silico_only():
    # v3.0: analytical validation is IN-SILICO (precision/reproducibility/robustness analogs),
    # explicitly NOT wet-lab analytical validation under a quality system.
    av = PR.REGISTRY.get("analytical_validation", {})
    disc = str(av.get("disclaimer", ""))
    assert "IN-SILICO" in disc.upper()
    assert "NOT" in disc.upper() and "quality system" in disc.lower()
