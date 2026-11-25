"""
Generalized Evo2 S-P-E Routing & Calibration Regression Suite (Zero Hardcoding).

Verifies:
1. Upstream VEP HGVS -> GRCh38 resolution (including VCF left-padded 1bp deletions)
   reaches EfficacyOrchestrator and SyntheticLethality on equal footing.
2. Window-length log-likelihood shock calibration (total_delta_nats = L_eff * |delta_mean|)
   cleanly separates pathogenic frameshift/missense from passenger VUS without
   hardcoded gene or HGVS string overrides, and elevates Evo2 out of diagnostic_only.
3. PARP_GERMLINE checks actual germline gene membership in HRR_GERMLINE_GENES
   rather than firing on non-HRR germline genes (e.g., MBD4, PDGFRA).
"""
import pytest

from api.routers.evo import _enrich_evo2_window_metrics
from api.services.sequence_scorers.utils import calibrate_evo2_nats, classify_evo2_impact
from api.services.efficacy_orchestrator.parp_gates import apply_parp_gates, HRR_GERMLINE_GENES
from api.services.efficacy_orchestrator.sporadic_gates import apply_sporadic_gates
from api.services.efficacy_orchestrator.models import EfficacyRequest
from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.pathway.aggregation import aggregate_pathways
from api.services.pathway.drug_mapping import get_pathway_weights_for_gene
from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer
from api.services.synthetic_lethality.pathway_mapper import PathwayMapper
from api.services.synthetic_lethality.heuristic_controller import HeuristicController
from api.services.synthetic_lethality.models import (
    MutationInput,
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    SLOptions,
    EssentialityLevel,
    PathwayStatus,
)


def test_window_metrics_unify_indel_and_snv_nats_scale():
    """Indel flank_used=1024 (L_eff=2048) and multi-window SNVs map onto common total_delta_nats."""
    # MBD4 c.1293delA live H100 shape: mapped_score_delta_indel, flank_used=1024, min_delta=-0.02633476
    indel_payload = {
        "min_delta": -0.026334762573242188,
        "window_used": None,
        "deltas": [],
        "provenance": {
            "model": "evo2_1b",
            "method": "mapped_score_delta_indel",
            "flank_used": 1024,
        },
    }
    enriched_indel = _enrich_evo2_window_metrics(indel_payload)
    assert enriched_indel["window_used"] == 2048
    assert enriched_indel["total_delta_nats"] == pytest.approx(2048 * 0.026334762573242188, rel=1e-4)
    cal_indel = calibrate_evo2_nats(enriched_indel["total_delta_nats"])
    assert cal_indel > 0.95
    assert classify_evo2_impact(cal_indel, enriched_indel["total_delta_nats"]) == "catastrophic_impact"

    # TP53 p.R175H (GRCh38 chr17:7675088 C>T) live H100 multiscale shape
    tp53_payload = {
        "min_delta": -0.06368780136108398,
        "window_used": 128,
        "deltas": [
            {"window": 128, "delta": -0.06368780136108398},
            {"window": 256, "delta": -0.03693246841430664},
            {"window": 512, "delta": -0.022676467895507812},
            {"window": 1024, "delta": -0.014933109283447266},
            {"window": 2048, "delta": -0.010297775268554688},
        ],
        "provenance": {"model": "evo2_1b"},
    }
    enriched_tp53 = _enrich_evo2_window_metrics(tp53_payload)
    assert enriched_tp53["focal_delta"] == pytest.approx(0.0636878, rel=1e-4)
    assert enriched_tp53["total_delta_nats"] == pytest.approx(21.0898, rel=1e-3)
    cal_tp53 = calibrate_evo2_nats(enriched_tp53["total_delta_nats"])
    assert cal_tp53 > 0.85
    assert classify_evo2_impact(cal_tp53, enriched_tp53["total_delta_nats"]) == "major_impact"

    # PDGFRA p.S755P (GRCh38 chr4:54280422 T>C) live H100 VUS multiscale shape
    vus_payload = {
        "min_delta": -0.002930164337158203,
        "window_used": 128,
        "deltas": [
            {"window": 128, "delta": -0.002930164337158203},
            {"window": 256, "delta": -0.0023713111877441406},
            {"window": 512, "delta": -0.0023446083068847656},
            {"window": 1024, "delta": -0.0019159317016601562},
            {"window": 2048, "delta": -0.0011572837829589844},
        ],
        "provenance": {"model": "evo2_1b"},
    }
    enriched_vus = _enrich_evo2_window_metrics(vus_payload)
    assert enriched_vus["total_delta_nats"] == pytest.approx(2.3701, rel=1e-3)
    cal_vus = calibrate_evo2_nats(enriched_vus["total_delta_nats"])
    assert cal_vus < 0.12
    assert classify_evo2_impact(cal_vus, enriched_vus["total_delta_nats"]) == "no_impact"


@pytest.mark.asyncio
async def test_evo2_drives_essentiality_and_hc_without_string_tags(monkeypatch):
    """Even with consequence=None and hgvs_p=None, Evo2 nats alone separates pathogenic vs VUS."""
    scorer = EssentialityScorer(api_base="http://mock-evo")

    mock_responses = {
        ("17", 7675088): (-0.063688, 128, {
            "ok": True,
            "engine": "evo_proxy",
            "response": {
                "min_delta": -0.063688,
                "total_delta_nats": 21.0898,
                "focal_delta": -0.063688,
                "window_used": 128,
                "provenance": {"total_delta_nats": 21.0898},
            },
        }),
        ("4", 54280422): (-0.002930, 128, {
            "ok": True,
            "engine": "evo_proxy",
            "response": {
                "min_delta": -0.002930,
                "total_delta_nats": 2.3701,
                "focal_delta": -0.002930,
                "window_used": 128,
                "provenance": {"total_delta_nats": 2.3701},
            },
        }),
    }

    async def fake_get_evo2(mutation, model_id="evo2_1b"):
        delta, win, rec = mock_responses[(str(mutation.chrom), int(mutation.pos))]
        return abs(delta), win, rec

    monkeypatch.setattr(scorer, "_get_evo2_score", fake_get_evo2)

    # Strip consequence & hgvs_p completely to prove zero reliance on rules_lof_hotspot string tags
    mut_pathogenic = MutationInput(gene="TP53", chrom="17", pos=7675088, ref="C", alt="T", consequence=None, hgvs_p=None)
    mut_vus = MutationInput(gene="PDGFRA", chrom="4", pos=54280422, ref="T", alt="C", consequence=None, hgvs_p=None)

    s_pathogenic = await scorer.score(mut_pathogenic, "ovarian_cancer")
    s_vus = await scorer.score(mut_vus, "ovarian_cancer")

    assert s_pathogenic.essentiality_level == EssentialityLevel.HIGH
    assert s_pathogenic.essentiality_score >= 0.80
    assert s_vus.essentiality_level == EssentialityLevel.LOW
    assert s_vus.essentiality_score < 0.45

    mapper = PathwayMapper()
    broken = mapper.map_broken_pathways([s_pathogenic, s_vus])
    by_id = {p.pathway_id: p for p in broken}
    assert by_id["CHECKPOINT"].status == PathwayStatus.NON_FUNCTIONAL

    res = SyntheticLethalityResult(
        synthetic_lethality_detected=True,
        double_hit_description="Evo2 quantitative pathway disruption",
        essentiality_scores=[s_pathogenic, s_vus],
        broken_pathways=broken,
        essential_pathways=[],
        recommended_drugs=[],
        suggested_therapy=None,
        explanation=None,
        calculation_time_ms=10,
        evo2_used=True,
        provenance={},
    )
    res = HeuristicController().apply(
        result=res,
        essentiality_scores=[s_pathogenic, s_vus],
        broken_pathways=broken,
        essential_pathways=[],
        recommended_drugs=[],
    )
    assert res.provenance["detection_method"] == "evo2_sequence_disruption"
    assert res.provenance["delta_role"] == "primary_quantitative_driver"
    hc_flag_ids = {f["id"] for f in res.provenance["hc"]["flags"]}
    assert "EVO2_DELTA_DIAGNOSTIC_ONLY" not in hc_flag_ids


def test_parp_germline_checks_hrr_gene_identity():
    """PARP_GERMLINE must NOT fire when germline_status='positive' is driven by non-HRR MBD4."""
    assert "BRCA1" in HRR_GERMLINE_GENES
    assert "MBD4" not in HRR_GERMLINE_GENES
    assert "PDGFRA" not in HRR_GERMLINE_GENES

    # Non-HRR germline (MBD4 pathogenic + PDGFRA VUS), unknown somatic HRD -> 0.8x conservative, NOT PARP_GERMLINE
    penalty_ak, rat_ak = apply_parp_gates(
        drug_class="PARP inhibitor",
        moa="PARP1/2 inhibition",
        germline_status="positive",
        tumor_context={"completeness_score": 0.55},
        germline_mutations=[
            {"gene": "MBD4", "hgvs_c": "c.1293delA", "classification": "pathogenic"},
            {"gene": "PDGFRA", "hgvs_c": "c.2263T>C", "classification": "VUS"},
        ],
    )
    assert penalty_ak == pytest.approx(0.8)
    assert rat_ak["gate"] == "PARP_UNKNOWN_HRD"
    assert "MBD4" in rat_ak["reason"]

    # Non-HRR germline + somatic HRD >= 42 -> PARP_HRD_RESCUE (1.0x)
    penalty_rescue, rat_rescue = apply_parp_gates(
        drug_class="PARP inhibitor",
        moa="PARP1/2 inhibition",
        germline_status="positive",
        tumor_context={"hrd_score": 52.0, "completeness_score": 0.75},
        germline_mutations=[{"gene": "MBD4", "classification": "pathogenic"}],
    )
    assert penalty_rescue == pytest.approx(1.0)
    assert rat_rescue["gate"] == "PARP_HRD_RESCUE"

    # True HRR germline (BRCA1 pathogenic) -> PARP_GERMLINE (1.0x)
    penalty_brca, rat_brca = apply_parp_gates(
        drug_class="PARP inhibitor",
        moa="PARP1/2 inhibition",
        germline_status="positive",
        tumor_context={"completeness_score": 0.55},
        germline_mutations=[{"gene": "BRCA1", "classification": "pathogenic"}],
    )
    assert penalty_brca == pytest.approx(1.0)
    assert rat_brca["gate"] == "PARP_GERMLINE"
    assert "BRCA1" in rat_brca["reason"]

    # HRR gene with VUS classification -> NOT actionable germline HRR
    penalty_brca_vus, rat_brca_vus = apply_parp_gates(
        drug_class="PARP inhibitor",
        moa="PARP1/2 inhibition",
        germline_status="positive",
        tumor_context={"completeness_score": 0.55},
        germline_mutations=[{"gene": "BRCA2", "classification": "VUS"}],
    )
    assert penalty_brca_vus == pytest.approx(0.8)
    assert rat_brca_vus["gate"] == "PARP_UNKNOWN_HRD"


def test_pathway_aggregation_unbiased_across_non_hotspot_genes():
    """Any DDR gene (including MBD4) propagates calibrated Evo2 percentile into ddr without HOTSPOT_GENES bias."""
    scores = [
        {
            "variant": {"gene": "MBD4"},
            "pathway_weights": get_pathway_weights_for_gene("MBD4"),
            "sequence_disruption": 0.026335,
            "calibrated_seq_percentile": 0.9785,
        },
        {
            "variant": {"gene": "TP53"},
            "pathway_weights": get_pathway_weights_for_gene("TP53"),
            "sequence_disruption": 0.063688,
            "calibrated_seq_percentile": 0.8742,
        },
        {
            "variant": {"gene": "PDGFRA"},
            "pathway_weights": get_pathway_weights_for_gene("PDGFRA"),
            "sequence_disruption": 0.002930,
            "calibrated_seq_percentile": 0.0807,
        },
    ]
    pw = aggregate_pathways(scores)
    assert pw["ber"] == pytest.approx(0.9785 * 0.50, rel=1e-3)
    assert pw["tp53"] == pytest.approx(0.8742 * 0.50, rel=1e-3)
    assert pw["pi3k"] == pytest.approx(0.0807 * 0.50 * 0.50, rel=1e-3)
    assert pw["ber"] > pw["tp53"] > pw["pi3k"]
    # Coarse ddr is weighted ber/hrr/atr_rss blend, not a single-gene duplicate of ber
    assert 0.15 < pw["ddr"] < 0.35


@pytest.mark.asyncio
async def test_upstream_vep_resolution_feeds_efficacy_orchestrator(monkeypatch):
    """EfficacyOrchestrator resolves HGVS-only indels & SNVs upstream so none drop as missing_chrom_or_pos."""
    async def fake_resolve_mutations(mutations):
        resolved = []
        for m in mutations:
            mc = dict(m)
            if mc.get("gene") == "MBD4":
                mc.update({"chrom": "3", "pos": 129433949, "ref": "AT", "alt": "A", "build": "GRCh38"})
            elif mc.get("gene") == "PDGFRA":
                mc.update({"chrom": "4", "pos": 54280422, "ref": "T", "alt": "C", "build": "GRCh38"})
            resolved.append(mc)
        return {"mutations": resolved, "provenance": {"resolved": 2, "unresolved": 0}}

    async def fake_evo_core(request_dict):
        pos = int(request_dict["pos"])
        if pos == 129433949:
            return {
                "min_delta": -0.026335,
                "window_used": 2048,
                "total_delta_nats": 53.9336,
                "focal_delta": -0.026335,
                "deltas": [],
                "provenance": {"model": "evo2_1b", "method": "mapped_score_delta_indel", "flank_used": 1024, "total_delta_nats": 53.9336},
            }
        if pos == 7675088:
            return {
                "min_delta": -0.063688,
                "window_used": 128,
                "total_delta_nats": 21.0898,
                "focal_delta": -0.063688,
                "deltas": [{"window": 128, "delta": -0.063688}],
                "provenance": {"model": "evo2_1b", "total_delta_nats": 21.0898},
            }
        return {
            "min_delta": -0.002930,
            "window_used": 128,
            "total_delta_nats": 2.3701,
            "focal_delta": -0.002930,
            "deltas": [{"window": 128, "delta": -0.002930}],
            "provenance": {"model": "evo2_1b", "total_delta_nats": 2.3701},
        }

    import api.services.variant_resolution as vr_mod
    import api.routers.evo as evo_mod

    monkeypatch.setattr(vr_mod, "resolve_mutations", fake_resolve_mutations)
    monkeypatch.setattr(evo_mod, "_score_variant_multi_core", fake_evo_core)

    orch = EfficacyOrchestrator()
    req = EfficacyRequest(
        model_id="evo2_1b",
        disease="ovarian_cancer_hgs",
        germline_status="positive",
        mutations=[
            {"gene": "MBD4", "hgvs_c": "c.1293delA", "hgvs_p": "p.K431Nfs*54", "classification": "pathogenic", "origin": "germline"},
            {"gene": "PDGFRA", "hgvs_c": "c.2263T>C", "hgvs_p": "p.S755P", "classification": "VUS", "origin": "germline"},
            {"gene": "TP53", "hgvs_c": "c.524G>A", "hgvs_p": "p.R175H", "chrom": "17", "pos": 7675088, "ref": "C", "alt": "T", "origin": "somatic"},
        ],
        tumor_context={"completeness_score": 0.55},
        options={"fast": True, "include_evidence": False, "include_insights": False, "include_low_confidence": True},
        ablation_mode="SPE",
    )

    resp = await orch.predict(req)
    seq_prov = resp.provenance["sequence_scoring"]
    assert seq_prov["count"] == 3
    assert seq_prov["variants_excluded"] == []
    assert resp.provenance["primary_variant_selection"]["primary_gene"] == "MBD4"
    pw = resp.provenance["confidence_breakdown"]["pathway_disruption"]
    assert pw["ber"] > 0.45
    assert pw["tp53"] > 0.40
    assert pw["ber"] > pw.get("hrr", 0.0)

    olaparib = next(d for d in resp.drugs if d["name"].lower() == "olaparib")
    # Non-HRR germline MBD4 must NOT trigger PARP_GERMLINE (gets 0.8x PARP_UNKNOWN_HRD instead)
    gates = (olaparib.get("sporadic_gates_provenance") or {}).get("gates_applied") or []
    assert "PARP_GERMLINE" not in gates
    assert "PARP_UNKNOWN_HRD" in gates
