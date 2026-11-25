"""
SL v3.1 + Evo2 multiscale verification (Bugs A–D, pathways, cache, focal windows).
"""
import pytest

from api.routers.evo import (
    _enrich_evo2_window_metrics,
    _get_cache_key,
    _multiscale_v3_cache_key,
    _resolve_model_context,
    _stamp_model_provenance,
)
from api.services.pathway.aggregation import aggregate_pathways
from api.services.pathway.drug_mapping import get_pathway_weights_for_gene, get_pathway_weights_for_drug
from api.services.synthetic_lethality.v3.multimodal import literature_receipts as lr
from api.services.synthetic_lethality.v3.multimodal.models import CandidateAxis, ModalityStatus
from api.services.synthetic_lethality.v3.multimodal.modality_fuser import _assign_recommendation_tier_meta
from api.services.synthetic_lethality.v3.multimodal.models import EvidenceRow, Modality, ModalityEvidence


def test_bug_a_no_wrong_pmid_in_v3_literature_receipts():
    src = open(lr.__file__, encoding="utf-8").read()
    assert "35428381" not in src
    assert "36323843" in src


def test_bug_b_cache_keys_differ_for_1b_vs_7b_and_multiscale_win_sig(monkeypatch: pytest.MonkeyPatch):
    k1 = _get_cache_key("17", 1, "A", "G", "evo2_1b", "score_variant_multi", base_url="http://a")
    k7 = _get_cache_key("17", 1, "A", "G", "evo2_7b", "score_variant_multi", base_url="http://a")
    assert k1 != k7
    ds1 = _multiscale_v3_cache_key("3", 129433949, "AT", "A", "evo2_1b", "128,256,512,1024,2048", "GRCh38", "http://b")
    ds7 = _multiscale_v3_cache_key("3", 129433949, "AT", "A", "evo2_7b", "128,256,512,1024,2048", "GRCh38", "http://b")
    assert ds1 != ds7
    monkeypatch.setenv("EVO_URL_1B", "https://crispro--evo-service-evoservice1b-api-1b.modal.run")
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.setenv("EVO_ALLOW_MODEL_FALLBACK", "1")
    mc = _resolve_model_context("evo2_7b")
    assert mc["requested_model"] == "evo2_7b"
    prov: dict = {}
    _stamp_model_provenance(prov, mc, base_url="http://x")
    assert prov["provenance"]["model"] == mc["actual_model"]
    assert prov["provenance"]["requested_model"] == "evo2_7b"
    assert "model_forced" in prov["provenance"]


def test_bug_c_zero_positive_modalities_is_negative_tier():
    neg_cell = ModalityEvidence(modality=Modality.CRISPR_DEPENDENCY, status=ModalityStatus.NEGATIVE, summary="neg")
    miss = ModalityEvidence(modality=Modality.GDSC_PHARMACOLOGIC, status=ModalityStatus.MISSING, summary="")
    row = EvidenceRow(
        axis=CandidateAxis.PARP_INHIBITORS,
        axis_label="PARP inhibitors",
        mechanism="synthetic lethality PARP",
        crispr=neg_cell,
        prism=miss,
        gdsc=ModalityEvidence(modality=Modality.GDSC_PHARMACOLOGIC, status=ModalityStatus.NEGATIVE, summary="gdsc neg"),
        expression=miss,
        in_vitro=miss,
        clinical=miss,
        in_vivo=miss,
    )
    tier, branch, _ = _assign_recommendation_tier_meta(row, score=-1.0, n_positive=0)
    assert tier == "Not supported / negative"
    assert "zero_positive" in branch


def test_bug_d_atr_wee1_gdsc_ceralasertib_positive_receipt():
    cells = lr.get_literature_receipts("MBD4", CandidateAxis.ATR_WEE1)
    gdsc = cells["gdsc"]
    assert gdsc.status == ModalityStatus.POSITIVE
    assert gdsc.n_mut == 14
    assert gdsc.n_wt == 942
    assert gdsc.p_value == pytest.approx(0.021)
    assert gdsc.delta_ic50_log2 == pytest.approx(-0.74)


def test_five_window_snv_focal_max_512_indel_uses_2048():
    snv = {
        "min_delta": -0.01,
        "deltas": [
            {"window": 128, "delta": -0.05},
            {"window": 256, "delta": -0.04},
            {"window": 512, "delta": -0.03},
            {"window": 1024, "delta": -0.02},
            {"window": 2048, "delta": -0.01},
        ],
        "provenance": {"variant_class": "snv", "ref_len": 1, "alt_len": 1},
    }
    e_snv = _enrich_evo2_window_metrics(snv, ref="C", alt="T")
    assert e_snv["window_used"] <= 512
    assert e_snv["total_delta_nats"] == pytest.approx(512 * 0.03, rel=1e-3)

    indel = {
        "min_delta": -0.02,
        "deltas": [
            {"window": 128, "delta": -0.02},
            {"window": 256, "delta": -0.025},
            {"window": 512, "delta": -0.03},
            {"window": 1024, "delta": -0.028},
            {"window": 2048, "delta": -0.026},
        ],
        "provenance": {"variant_class": "indel", "ref_len": 2, "alt_len": 1},
    }
    e_indel = _enrich_evo2_window_metrics(indel, ref="AT", alt="A")
    assert e_indel["window_used"] == 2048


def test_ber_hrr_atr_pathways_separate_drug_path_alignment():
    from api.services.pathway.empirical_gene_drug_matrix import resolve_gene_drug_empirical_signal
    from api.services.sequence_scorers.models import SeqScore

    mbd4_var = {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant"}
    brca_var = {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "consequence": "frameshift_variant"}
    mbd4_scores = [
        {
            "variant": mbd4_var,
            "pathway_weights": get_pathway_weights_for_gene("MBD4"),
            "sequence_disruption": 0.5,
            "calibrated_seq_percentile": 0.95,
        },
    ]
    brca_scores = [
        {
            "variant": brca_var,
            "pathway_weights": get_pathway_weights_for_gene("BRCA1"),
            "sequence_disruption": 0.5,
            "calibrated_seq_percentile": 0.92,
        },
    ]
    pw_mbd4 = aggregate_pathways(mbd4_scores)
    pw_brca = aggregate_pathways(brca_scores)
    assert pw_mbd4["ber"] > pw_mbd4.get("hrr", 0.0)
    assert pw_brca["hrr"] > pw_brca.get("ber", 0.0)

    def ml_mech_score(var, pct, drug):
        ss = [SeqScore(variant=var, sequence_disruption=0.5, calibrated_seq_percentile=pct)]
        sig = resolve_gene_drug_empirical_signal(
            variants=[var],
            seq_scores=ss,
            drug={"name": drug, "moa": drug},
            tumor_context=None,
            use_sequence_signal=True,
        )
        return round(
            max(0.0, min(1.0, float(sig["support_score"]) * (1.0 - 0.85 * float(sig["contradiction_score"])))),
            4,
        )

    drugs = ["gemcitabine", "ceralasertib", "carboplatin", "olaparib"]
    mbd4_dots = {d: ml_mech_score(mbd4_var, 0.95, d) for d in drugs}
    brca_dots = {d: ml_mech_score(brca_var, 0.92, d) for d in drugs}
    assert len(set(mbd4_dots.values())) >= 3, mbd4_dots
    assert len(set(brca_dots.values())) >= 3, brca_dots
    assert mbd4_dots["gemcitabine"] > mbd4_dots["olaparib"]
    assert brca_dots["olaparib"] > brca_dots["gemcitabine"]


def test_matrix_evidence_helpers_in_drug_scoring_loop():
    from api.services.efficacy_orchestrator.helpers import drug_scoring_loop as dsl

    low = {"calibrated_seq_percentile": 0.1, "consequence": "missense_variant"}
    assert dsl._mutation_high_disruption_for_lof(low) is False
    high = {"calibrated_seq_percentile": 0.8, "gene": "MBD4"}
    assert dsl._mutation_high_disruption_for_lof(high) is True
    strength = dsl._matrix_row_positive_strength(
        {"recommendation_tier": "Strong candidate dependency axis", "n_positive_modalities": 2}
    )
    assert 0.0 < strength <= 1.0