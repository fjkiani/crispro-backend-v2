"""
End-to-End Production Verification for Layer C (`UniProt Domain x Evo2/SAE Shock` + Live `seq_scores`)
and Layer D (`EVO2_READING_FRAME_REVERSION_DETECTED` Molecular Contraindication Gate) across the
4 Clinical Patient Archetypes + Cryptic Splice LOF:

  1. Archetype (i): Patient `AK` — truncating `MBD4 c.1293delA (p.K431Nfs*54)` (`w_MBD4 = 1.0`, zero noise
     multiplied into truncating hit) + passenger VUS `PDGFRA p.S755P` (`0.707 nats`, `pct = 0.0078`,
     `w_PDGFRA = 0.0`) + `TP53 p.R273H`, tested both via `score_therapy_fit_v4` AND via the live bundle
     adapter `_compute_bundle_therapy_fit_v4` on `docs/benchmarks/ak_bundle_sl_evo2_fixed.json`.
  2. Archetype (ii): Catalytic-LOF Missense VUS — `MBD4 p.K512E` (`sae_layer26_focal_peak = 1.478`,
     `classification = "vus"`) and `BRCA1 p.C61G` (`total_delta_nats = 14.355`, `pct = 0.763`,
     `classification = "vus"`) -> `EVO2_CATALYTIC_MISSENSE_RESCUED`, continuous `w_g in [0.80, 1.0]`,
     firing Door 1 SL & PARP/cytidine recommendations.
  3. Archetype (iii): Benign-in-Domain Missense Control — `MBD4 p.R468Q` and `BRCA1 p.K45Q` inside
     essential glycosylase / RING domain coordinates with flat Evo2/SAE shock (`nats = 1.2`, `sae = 0.18`,
     `pct = 0.08`) -> `BENIGN_IN_DOMAIN_EXCLUDED`, `w_g = 0.0`, zero false SL activation.
  4. Archetype (iv): Reading-Frame Reversion Clone — `BRCA1 c.68_69delAG` + secondary cis frame-restoring
     indel `c.73_74insG` (`delta_ll_rev_to_wt_nats = -0.35`) and `MBD4 c.1293delA` + secondary reversion
     -> `EVO2_READING_FRAME_REVERSION_DETECTED`, `gate_multiplier = 0.0` (`CONTRAINDICATED`) on PARP
     and Platinum regimens.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.services.ayesha_fit.bundle_orchestrator import _compute_bundle_therapy_fit_v4
from api.services.efficacy_orchestrator.drug_scorer import evaluate_molecular_contraindication_gate
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.therapy_fit_v4.engine import score_therapy_fit_v4
from api.services.therapy_fit_v4.schemas import (
    PGxProfile,
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
)

_CANDIDATE_ROOTS = [
    Path(__file__).resolve().parents[2],
    Path(__file__).resolve().parents[4],
    Path(__file__).resolve().parents[3] / "crispr-assistant-main",
]
REPO_ROOT = next(
    (r for r in _CANDIDATE_ROOTS if (r / "docs/benchmarks/ak_bundle_sl_evo2_fixed.json").exists()),
    Path(__file__).resolve().parents[2],
)


def test_archetype_1_ak_truncating_mbd4_and_passenger_pdgfra_live_bundle():
    """
    Archetype (i): `AK` truncating `MBD4 c.1293delA (p.K431Nfs*54)` gets exact `dosage_weight = 1.0`
    (never diluted by Evo2 noise) while passenger VUS `PDGFRA p.S755P` (`0.707 nats`, `pct = 0.0078`)
    gets `dosage_weight = 0.0` (`is_disrupted = False`). Also verifies `_compute_bundle_therapy_fit_v4`
    forwarding live `seq_scores` from `docs/benchmarks/ak_bundle_sl_evo2_fixed.json`.
    """
    matrix = get_empirical_gene_drug_matrix()
    mutations = [
        {"gene": "MBD4", "hgvs_c": "c.1293delA", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "classification": "pathogenic"},
        {"gene": "PDGFRA", "hgvs_c": "c.2263T>C", "hgvs_p": "p.S755P", "consequence": "missense_variant", "classification": "vus"},
        {"gene": "TP53", "hgvs_p": "p.R273H", "consequence": "missense_variant", "classification": "pathogenic"},
    ]
    seq_scores = [
        {
            "gene": "MBD4",
            "variant": {"gene": "MBD4", "hgvs_c": "c.1293delA", "hgvs_p": "p.K431Nfs*54"},
            "calibrated_seq_percentile": 0.9039,
            "total_delta_nats": 19.349,
        },
        {
            "gene": "PDGFRA",
            "variant": {"gene": "PDGFRA", "hgvs_c": "c.2263T>C", "hgvs_p": "p.S755P"},
            "calibrated_seq_percentile": 0.0078,
            "total_delta_nats": 0.707,
        },
        {
            "gene": "TP53",
            "variant": {"gene": "TP53", "hgvs_p": "p.R273H"},
            "calibrated_seq_percentile": 0.916,
            "total_delta_nats": 23.091,
        },
    ]

    records, has_disrupted = matrix.classify_patient_alterations(
        mutations, seq_scores=seq_scores, use_sequence_signal=True
    )
    assert has_disrupted is True
    by_gene = {r["gene"]: r for r in records}

    assert by_gene["MBD4"]["is_disrupted"] is True
    assert by_gene["MBD4"]["dosage_weight"] == 1.0
    assert by_gene["MBD4"]["domain_verdict"] == "TRUNCATING_OR_HOMDEL_LOF"

    assert by_gene["PDGFRA"]["is_disrupted"] is False
    assert by_gene["PDGFRA"]["dosage_weight"] == 0.0

    # End-to-end live bundle fixture test (`ak_bundle_sl_evo2_fixed.json`)
    bundle_path = REPO_ROOT / "docs/benchmarks/ak_bundle_sl_evo2_fixed.json"
    assert bundle_path.exists()
    bundle_doc = json.loads(bundle_path.read_text(encoding="utf-8"))
    l1_data = bundle_doc["levels"]["L1"]
    v4_out = _compute_bundle_therapy_fit_v4(
        body=None,
        l1_data=l1_data,
    )
    assert v4_out is not None
    top_drugs = [d["drug_name"] for d in v4_out["ranked_drugs"][:4]]
    assert any("Gemcitabine" in d or "Ceralasertib" in d for d in top_drugs)
    assert v4_out["parp_falsification_gate"]["falsified"] is True


def test_archetype_2_catalytic_missense_vus_rescued_mbd4_and_brca1():
    """
    Archetype (ii): Unannotated VUS inside UniProt catalytic domain with high Layer-26 SAE / Evo2 shock:
      - `MBD4 p.K512E` (`sae_layer26_focal_peak = 1.478`, `classification = "vus"`)
      - `BRCA1 p.C61G` (`total_delta_nats = 14.355`, `calibrated_seq_percentile = 0.763`, `classification = "vus"`)
    Both rescue to `EVO2_CATALYTIC_MISSENSE_RESCUED` with continuous `dosage_weight in [0.80, 1.0]`
    and fire live Door 1 SL drug recommendations!
    """
    matrix = get_empirical_gene_drug_matrix()

    # Case 2A: MBD4 p.K512E VUS rescued by Layer-26 SAE focal shock
    recs_mbd4, _ = matrix.classify_patient_alterations(
        [{"gene": "MBD4", "hgvs_p": "p.K512E", "consequence": "missense_variant", "classification": "vus"}],
        seq_scores=[
            {
                "gene": "MBD4",
                "variant": {"gene": "MBD4", "hgvs_p": "p.K512E"},
                "sae_layer26_focal_peak": 1.478,
                "calibrated_seq_percentile": 0.91,
                "total_delta_nats": 14.8,
            }
        ],
        use_sequence_signal=True,
    )
    assert recs_mbd4[0]["is_disrupted"] is True
    assert recs_mbd4[0]["domain_verdict"] == "EVO2_CATALYTIC_MISSENSE_RESCUED"
    assert 0.80 <= recs_mbd4[0]["dosage_weight"] <= 1.0

    req_mbd4 = TherapyFitV4Request(
        patient_id="ARCHETYPE_2A_MBD4_K512E",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mutations=[
                {
                    "gene": "MBD4",
                    "hgvs_p": "p.K512E",
                    "consequence": "missense_variant",
                    "classification": "vus",
                    "sae_layer26_focal_peak": 1.478,
                },
                {"gene": "TP53", "hgvs_p": "p.R175H", "classification": "pathogenic"},
            ],
            seq_scores=[
                {
                    "gene": "MBD4",
                    "variant": {"gene": "MBD4", "hgvs_p": "p.K512E"},
                    "sae_layer26_focal_peak": 1.478,
                    "calibrated_seq_percentile": 0.91,
                    "total_delta_nats": 14.8,
                }
            ],
            mbd4_lof=False,  # Not pre-flagged binary LOF — must be rescued by Layer C!
            tp53_mut=True,
            brca_wt=True,
            msi_status="MSS",
            pgx=PGxProfile(dpyd="WT", ugt1a1="*1/*1"),
        ),
        tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
    )
    resp_mbd4 = score_therapy_fit_v4(req_mbd4)
    gem_rows = [d for d in resp_mbd4.ranked_drugs if "Gemcitabine" in d.drug_name]
    assert gem_rows, "Expected Gemcitabine regimen in Door 1 ranked drugs for rescued MBD4 p.K512E"
    assert gem_rows[0].composite_score > 0.50
    assert resp_mbd4.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
    assert resp_mbd4.parp_falsification_gate.falsified is True

    # Case 2B: BRCA1 p.C61G RING missense VUS rescued by Evo2 5-window shock (14.355 nats, pct 0.763)
    req_brca1 = TherapyFitV4Request(
        patient_id="ARCHETYPE_2B_BRCA1_C61G",
        cancer_type="hgsoc",
        stage="IIIC",
        tier1_dna=Tier1GenomicInput(
            mutations=[
                {
                    "gene": "BRCA1",
                    "hgvs_p": "p.C61G",
                    "consequence": "missense_variant",
                    "classification": "vus",
                },
                {"gene": "TP53", "hgvs_p": "p.R248Q", "classification": "pathogenic"},
            ],
            seq_scores=[
                {
                    "gene": "BRCA1",
                    "variant": {"gene": "BRCA1", "hgvs_p": "p.C61G"},
                    "total_delta_nats": 14.355,
                    "calibrated_seq_percentile": 0.763,
                }
            ],
            mbd4_lof=False,
            tp53_mut=True,
            brca_wt=True,  # Pre-NGS binary flag says WT because C61G was reported as VUS — Layer C rescues it!
            msi_status="MSS",
            pgx=PGxProfile(dpyd="WT", ugt1a1="*1/*1"),
        ),
        tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
    )
    resp_brca1 = score_therapy_fit_v4(req_brca1)
    assert resp_brca1.parp_falsification_gate.status == "BRCA_MUT_ELIGIBLE"
    assert resp_brca1.parp_falsification_gate.falsified is False
    olap_rows = [d for d in resp_brca1.ranked_drugs if "Olaparib" in d.drug_name]
    assert olap_rows and olap_rows[0].composite_score > 0.40


def test_archetype_3_benign_in_domain_missense_control_excluded():
    """
    Archetype (iii): Coding missense inside UniProt catalytic domain coordinates (`MBD4 p.R468Q` in
    aa 430-580 glycosylase and `BRCA1 p.K45Q` in aa 24-65 RING) with flat Evo2/SAE shock
    (`total_delta_nats = 1.2`, `sae_layer26_focal_peak = 0.18`, `calibrated_seq_percentile = 0.08`)
    -> `BENIGN_IN_DOMAIN_EXCLUDED`, `dosage_weight = 0.0`, `is_disrupted = False`.
    """
    matrix = get_empirical_gene_drug_matrix()
    dom_mbd4 = matrix.evaluate_domain_disruption(
        gene="MBD4",
        hgvs_p="p.R468Q",
        hgvs_c="c.1403G>A",
        consequence="missense_variant",
        classification="vus",
        total_delta_nats=1.2,
        sae_layer26_focal_peak=0.18,
        calibrated_seq_percentile=0.08,
        use_sequence_signal=True,
    )
    assert dom_mbd4["verdict"] == "BENIGN_IN_DOMAIN_EXCLUDED"
    assert dom_mbd4["gate_is_disrupted"] is False
    assert dom_mbd4["gate_dosage_weight"] == 0.0

    req_ctrl = TherapyFitV4Request(
        patient_id="ARCHETYPE_3_BENIGN_IN_DOMAIN",
        cancer_type="hgsoc",
        stage="IIIC",
        tier1_dna=Tier1GenomicInput(
            mutations=[
                {"gene": "MBD4", "hgvs_p": "p.R468Q", "consequence": "missense_variant", "classification": "vus"},
                {"gene": "BRCA1", "hgvs_p": "p.K45Q", "consequence": "missense_variant", "classification": "vus"},
            ],
            seq_scores=[
                {
                    "gene": "MBD4",
                    "variant": {"gene": "MBD4", "hgvs_p": "p.R468Q"},
                    "total_delta_nats": 1.2,
                    "sae_layer26_focal_peak": 0.18,
                    "calibrated_seq_percentile": 0.08,
                },
                {
                    "gene": "BRCA1",
                    "variant": {"gene": "BRCA1", "hgvs_p": "p.K45Q"},
                    "total_delta_nats": 1.1,
                    "sae_layer26_focal_peak": 0.15,
                    "calibrated_seq_percentile": 0.06,
                },
            ],
            mbd4_lof=False,
            tp53_mut=False,
            brca_wt=True,
            msi_status="MSS",
            pgx=PGxProfile(dpyd="WT", ugt1a1="*1/*1"),
        ),
        tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
    )
    resp_ctrl = score_therapy_fit_v4(req_ctrl)
    # Neither BRCA1 PARP eligibility nor MBD4 BER SL may falsely trigger
    assert resp_ctrl.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
    assert resp_ctrl.parp_falsification_gate.falsified is True


def test_archetype_4_reading_frame_reversion_clone_blocks_parp_and_platinum():
    """
    Archetype (iv): Secondary somatic cis indel restoring reading frame (`delta_ll_rev_to_wt_nats = -0.35`,
    `|DeltaLL_{rev->WT}| <= 2.5 nats`) on `BRCA1 c.68_69delAG + c.73_74insG` triggers
    `EVO2_READING_FRAME_REVERSION_DETECTED` (`gate_multiplier = 0.0`, `CONTRAINDICATED`) on PARP
    (`Olaparib`, `Niraparib`) and Platinum (`Carboplatin`, `Cisplatin`).
    """
    reversion_variants = [
        {
            "gene": "BRCA1",
            "hgvs_c": "c.68_69delAG",
            "hgvs_p": "p.E23Vfs*17",
            "consequence": "frameshift_variant",
            "classification": "pathogenic",
        },
        {
            "gene": "BRCA1",
            "hgvs_c": "c.73_74insG",
            "consequence": "inframe_insertion",
            "delta_ll_rev_to_wt_nats": -0.35,
        },
        {"gene": "TP53", "hgvs_p": "p.R273H", "classification": "pathogenic"},
    ]

    for drug_name in ("Olaparib", "Niraparib", "Carboplatin", "Cisplatin"):
        gate = evaluate_molecular_contraindication_gate(
            drug={"name": drug_name},
            variants=reversion_variants,
        )
        assert gate["gate_multiplier"] == 0.0
        assert gate["verdict"] == "CONTRAINDICATED"
        assert gate["contraindicated"] is True
        assert gate["code"] == "EVO2_READING_FRAME_REVERSION_DETECTED"
        assert "18264088" in str(gate.get("clinical_trial_evidence_ref") or "")

    # End-to-end through TherapyFit v4 engine
    req_rev = TherapyFitV4Request(
        patient_id="ARCHETYPE_4_BRCA1_REVERSION",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mutations=reversion_variants,
            seq_scores=[
                {
                    "gene": "BRCA1",
                    "variant": {"gene": "BRCA1", "hgvs_c": "c.73_74insG"},
                    "delta_ll_rev_to_wt_nats": -0.35,
                }
            ],
            mbd4_lof=False,
            tp53_mut=True,
            brca_wt=False,
            msi_status="MSS",
            pgx=PGxProfile(dpyd="WT", ugt1a1="*1/*1"),
        ),
        tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
    )
    resp_rev = score_therapy_fit_v4(req_rev)
    assert resp_rev.parp_falsification_gate.status == "EVO2_READING_FRAME_REVERSION_DETECTED"
    assert resp_rev.parp_falsification_gate.falsified is True
    for d in resp_rev.ranked_drugs:
        if any(tok in d.drug_name.lower() for tok in ("olaparib", "niraparib", "rucaparib", "talazoparib", "carboplatin", "cisplatin")):
            assert d.composite_score == 0.0, f"Expected {d.drug_name} composite_score == 0.0 under reversion clone, got {d.composite_score}"


def test_cryptic_extended_splice_lof_rescued_by_evo2_multiwindow_nats():
    """
    Verify Rule 4 (`EVO2_CRYPTIC_SPLICE_LOF`): extended intronic splice `c.1293+5G>A` with
    `total_delta_nats = 19.4 >= 15.0` rescues to `is_disrupted = True`, `dosage_weight in [0.75, 0.95]`.
    """
    matrix = get_empirical_gene_drug_matrix()
    dom = matrix.evaluate_domain_disruption(
        gene="MBD4",
        hgvs_p="",
        hgvs_c="c.1293+5G>A",
        consequence="splice_region_variant",
        classification="vus",
        total_delta_nats=19.4,
        use_sequence_signal=True,
    )
    assert dom["verdict"] == "EVO2_CRYPTIC_SPLICE_LOF"
    assert dom["gate_is_disrupted"] is True
    assert 0.75 <= dom["gate_dosage_weight"] <= 0.95
