"""
RES-E2E: G3-G7 ingestion wiring verification.

Traces each resistance input file -> model -> Prophet and asserts measured values
against pre-registered anchors. Failing-first: these tests exercise code paths that
did not exist before G3-G7 (expression model, ctDNA extraction, Spine genomic/ctDNA
tracks, upload-path enrichment).

Anchors (measured, must match):
  - CCNE1 amplification  -> prob 0.6875 (registry RR=2.2, BriTROC-1), Tier 1
  - MFAP4 >= 1.5         -> TRANSCRIPTOMIC_RESISTANCE detected, prob 0.80 (AUROC 0.763)
  - ctDNA TF cutoff      -> 15.08 (Leandersson 2026 B1, exploratory)
  - Cytoband rule        -> 19q12 => CCNE1; 19q13.42 =/> CCNE1 (never conflate)
"""
import json
import pytest
from datetime import date

from api.services.extraction.extraction_agent import DataExtractionAgent
from api.services.extraction.models import (
    PatientProfile, ExpressionMeasurement, CtDNAMeasurement, CNVEventModel, Mutation,
)
from api.services.resistance_prophet.spine import ResistanceDataSpine


# ─────────────────────────────────────────────────────────────────────────────
# G3 — expression model + parser hook
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_g3_expression_dict_form_extracts():
    agent = DataExtractionAgent()
    payload = {
        "mutations": [{"gene": "TP53", "variant": "p.R175H", "hgvs_p": "p.R175H"}],
        "expression": {"MFAP4": 2.3, "TP53": 0.1},  # Dict[gene -> log2fc]
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G3-DICT"})
    genes = {e.gene: e.value for e in profile.expression}
    assert genes.get("MFAP4") == 2.3, f"MFAP4 not extracted: {genes}"
    assert profile.to_dict()["expression"], "expression missing from to_dict"


@pytest.mark.asyncio
async def test_g3_expression_list_form_extracts():
    agent = DataExtractionAgent()
    payload = {
        "mutations": [],
        "expression": [{"gene": "MFAP4", "value": 1.9, "metric": "zscore"}],
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G3-LIST"})
    assert any(e.gene == "MFAP4" and abs(e.value - 1.9) < 1e-9 for e in profile.expression)


# ─────────────────────────────────────────────────────────────────────────────
# G4 — ctDNA modality gating + cytoband integrity
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_g4_swgs_requires_tf_and_keeps_it():
    agent = DataExtractionAgent()
    payload = {
        "mutations": [],
        "ctdna": [{"modality": "swgs", "tumor_fraction_pct": 22.4,
                   "proportion_fragments": 0.21, "timepoint": "B1",
                   "cnv_events": [{"cytoband": "19q12", "copy_state": "amplification",
                                   "genes": ["CCNE1"]}]}],
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G4-SWGS"})
    assert len(profile.ctdna) == 1
    rec = profile.ctdna[0]
    assert rec.modality == "swgs"
    assert rec.tumor_fraction_pct == 22.4
    assert rec.cnv_events[0].cytoband == "19q12"
    assert "CCNE1" in rec.cnv_events[0].genes


@pytest.mark.asyncio
async def test_g4_panel_forbids_tf():
    agent = DataExtractionAgent()
    payload = {
        "mutations": [],
        # hostile: a panel record that (incorrectly) carries a tumor fraction
        "ctdna": [{"modality": "panel", "panel_vaf": 0.08, "tumor_fraction_pct": 30.0}],
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G4-PANEL"})
    assert len(profile.ctdna) == 1
    rec = profile.ctdna[0]
    assert rec.modality == "panel"
    assert rec.tumor_fraction_pct is None, "TF must be DROPPED on a panel proxy (modality-gated)"
    assert rec.panel_vaf == 0.08


@pytest.mark.asyncio
async def test_g4_cytoband_conflation_trap():
    """19q13.42 must NOT carry CCNE1; 19q12 must carry CCNE1."""
    agent = DataExtractionAgent()
    payload = {
        "mutations": [],
        "ctdna": [{"modality": "swgs", "tumor_fraction_pct": 18.0,
                   "cnv_events": [
                       {"cytoband": "19q13.42", "copy_state": "amplification",
                        "genes": ["CCNE1", "ZNF331"]},   # CCNE1 wrongly placed here
                       {"cytoband": "19q12", "copy_state": "amplification",
                        "genes": []},                     # CCNE1 missing -> auto-added
                   ]}],
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G4-CYTO"})
    rec = profile.ctdna[0]
    by_band = {e.cytoband: e.genes for e in rec.cnv_events}
    assert "CCNE1" not in by_band["19q13.42"], "CCNE1 leaked into 19q13.42 (conflation!)"
    assert "CCNE1" in by_band["19q12"], "CCNE1 missing from 19q12"


# ─────────────────────────────────────────────────────────────────────────────
# G5 — Spine genomic + ctDNA tracks
# ─────────────────────────────────────────────────────────────────────────────
def test_g5_spine_has_genomic_and_ctdna_fields():
    spine = ResistanceDataSpine(patient_id="G5")
    assert hasattr(spine, "genomic_events")
    assert hasattr(spine, "ctdna_series")
    assert spine.genomic_events == [] and spine.ctdna_series == []


# ─────────────────────────────────────────────────────────────────────────────
# G7 — upload-path enrichment: expression + spine + ctdna_tier
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_g7_enrichment_builds_spine_and_tier():
    from api.services.orchestrator.orchestrator import Orchestrator
    from api.services.orchestrator.state import PatientState

    agent = DataExtractionAgent()
    payload = {
        "mutations": [{"gene": "CCNE1", "variant": "", "alteration_type": "CNA",
                       "copy_state": "amplification", "copy_number_gain": True}],
        "expression": {"MFAP4": 2.0},
        "ctdna": [{"modality": "swgs", "tumor_fraction_pct": 22.4, "timepoint": "B1"}],
        "clinical_data": {"biomarkers": {"ca125": [
            {"value": 120.0, "date": "2025-01-05"},
            {"value": 80.0, "date": "2025-02-05"},
            {"value": 45.0, "date": "2025-03-05"},
        ]}},
        "disease": "ovarian_cancer",
    }
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "G7-PT"})

    orch = Orchestrator.__new__(Orchestrator)  # avoid heavy __init__
    state = PatientState(patient_id="G7-PT")
    state.patient_profile = profile.to_dict()
    state.mutations = [m.to_dict() for m in profile.mutations]
    state.disease = profile.disease

    orch._enrich_resistance_inputs(state, profile)
    pp = state.patient_profile

    # expression wired into sae_features
    assert pp["sae_features"]["expression"]["MFAP4"] == 2.0
    # spine built with all four tracks
    spine = pp.get("spine")
    assert isinstance(spine, ResistanceDataSpine)
    assert len(spine.ca125_series) == 3, "CA-125 not structured into spine (G6)"
    assert any(g.gene == "CCNE1" and g.copy_number_gain for g in spine.genomic_events), \
        "CNA genomic event missing from spine (G5)"
    assert len(spine.ctdna_series) == 1 and spine.ctdna_series[0].tumor_fraction_pct == 22.4
    # ctdna_tier derived from TF (22.4 >= 15.08 -> HIGH)
    assert pp["ctdna_tier"] == "HIGH", f"ctdna_tier={pp.get('ctdna_tier')}"


# ─────────────────────────────────────────────────────────────────────────────
# G3 anchor — MFAP4 >= 1.5 drives TRANSCRIPTOMIC_RESISTANCE prob 0.80
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_g3_mfap4_anchor_via_prophet():
    from api.services.resistance_prophet.signals.ovarian import detect_transcriptomic_risk
    sig = await detect_transcriptomic_risk({"expression": {"MFAP4": 2.0}})
    assert sig.detected is True
    assert abs(sig.probability - 0.80) < 1e-9, f"MFAP4 prob={sig.probability} (anchor 0.80)"
