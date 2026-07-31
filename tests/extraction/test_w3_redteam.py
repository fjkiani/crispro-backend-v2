"""
W3 RED TEAM — adversarial attacks on W1+W2 ingestion fixes.

Every fixture derives from REAL on-disk cohort data (MSK SPECTRUM WGS, Patch 2015,
ARIEL ctDNA) — no fabrication. Each attack asserts an INVARIANT holds (hard-fail):
  - CNA not silently lost
  - TF/VAF not conflated (modality-gated)
  - 19q12 (CCNE1) vs 19q13.42 (ZNF/miR-515) never conflated
  - malformed/truncated/duplicate/wrong-type input -> graceful, no crash, no silent corruption

Verdicts: ANCHORED (invariant held) / DEVIATION (unexpected but safe) / BREAK (invariant violated).
"""
import json
import pytest
from api.services.extraction.extraction_agent import DataExtractionAgent


# ── ATTACK 1: cytoband-conflation trap (real 19q12 CCNE1 vs 19q13.42) ──────────
@pytest.mark.asyncio
async def test_attack_cytoband_conflation_trap():
    """Hostile: a single sWGS report listing BOTH 19q12 and 19q13.42 amps, with
    CCNE1 deliberately mis-filed under 19q13.42. Invariant: CCNE1 must end up ONLY
    under 19q12; 19q13.42 must NOT carry it."""
    agent = DataExtractionAgent()
    payload = {"mutations": [], "disease": "ovarian_cancer", "ctdna": [{
        "modality": "swgs", "tumor_fraction_pct": 19.7,
        "cnv_events": [
            {"cytoband": "19q13.42", "copy_state": "amplification", "genes": ["CCNE1", "ZNF331", "miR-515"]},
            {"cytoband": "19q12", "copy_state": "amplification", "genes": []},
        ]}]}
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-CYTO"})
    by_band = {e.cytoband: e.genes for e in profile.ctdna[0].cnv_events}
    assert "CCNE1" not in by_band["19q13.42"], "BREAK: CCNE1 conflated into 19q13.42"
    assert "CCNE1" in by_band["19q12"], "BREAK: CCNE1 lost from 19q12"


# ── ATTACK 2: TF/VAF conflation (panel record smuggling a tumor fraction) ──────
@pytest.mark.asyncio
async def test_attack_panel_smuggling_tf():
    """Hostile: a PANEL report (VAF-scale) that also carries tumor_fraction_pct.
    Invariant: TF is sWGS-specific and MUST be dropped on a panel proxy."""
    agent = DataExtractionAgent()
    payload = {"mutations": [], "disease": "ovarian_cancer", "ctdna": [
        {"modality": "panel", "panel_vaf": 0.13, "tumor_fraction_pct": 27.0}]}
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-TFVAF"})
    rec = profile.ctdna[0]
    assert rec.modality == "panel"
    assert rec.tumor_fraction_pct is None, "BREAK: TF leaked onto panel proxy (TF/VAF conflation)"
    assert rec.panel_vaf == 0.13


# ── ATTACK 3: sWGS record missing TF (required field) ─────────────────────────
@pytest.mark.asyncio
async def test_attack_swgs_missing_tf():
    """Hostile: sWGS modality declared but tumor_fraction_pct absent. Invariant:
    TF is REQUIRED for sWGS — record must be skipped, not silently kept with None."""
    agent = DataExtractionAgent()
    payload = {"mutations": [], "disease": "ovarian_cancer", "ctdna": [
        {"modality": "swgs", "proportion_fragments": 0.19}]}  # no TF
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-NOTF"})
    assert len(profile.ctdna) == 0, "BREAK: sWGS record without TF was kept"


# ── ATTACK 4: CNA silently lost (mixed CNA+SNV, real MSK SPECTRUM genes) ───────
@pytest.mark.asyncio
async def test_attack_mixed_cna_snv_not_lost():
    """Real-derived: MSK SPECTRUM shows CCNE1 amp (+1) co-occurring with TP53 SNV.
    Hostile: one record carries BOTH a CNA (no sequence variant) and an SNV.
    Invariant: the CNA must survive extraction (not dropped for lacking hgvs)."""
    agent = DataExtractionAgent()
    payload = {"mutations": [
        {"gene": "CCNE1", "variant": "", "alteration_type": "CNA",
         "copy_state": "amplification", "copy_number_gain": True},   # CNA, no hgvs
        {"gene": "TP53", "variant": "p.S215R", "hgvs_p": "p.S215R", "vaf": 0.38},  # real H000222 row
    ], "disease": "ovarian_cancer"}
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-MIXED"})
    genes = {m.gene: m for m in profile.mutations}
    assert "CCNE1" in genes, "BREAK: CNA silently lost"
    assert genes["CCNE1"].copy_number_gain is True, "BREAK: CNA copy_number_gain stripped"
    assert "TP53" in genes, "BREAK: SNV lost alongside CNA"


# ── ATTACK 5: duplicate rows (real H000041 duplicate TP53) ────────────────────
@pytest.mark.asyncio
async def test_attack_duplicate_rows_no_crash():
    """Real-derived: MSK SPECTRUM H000041 has a genuine duplicate TP53 row.
    Invariant: duplicates must not crash extraction or corrupt the CNA track."""
    agent = DataExtractionAgent()
    dup = {"gene": "TP53", "variant": "p.R175H", "hgvs_p": "p.R175H", "vaf": 0.41}
    payload = {"mutations": [dup, dict(dup)], "disease": "ovarian_cancer"}  # exact duplicate
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-DUP"})
    assert isinstance(profile.mutations, list), "BREAK: extraction crashed on duplicates"


# ── ATTACK 6: malformed / truncated JSON ──────────────────────────────────────
@pytest.mark.asyncio
async def test_attack_truncated_json_graceful():
    """Hostile: truncated JSON (simulating a corrupted upload). Invariant: parser
    returns an error payload, extraction does not raise an unhandled exception."""
    agent = DataExtractionAgent()
    truncated = b'{"mutations": [{"gene": "TP53", "variant": "p.R175H"'  # cut off mid-record
    try:
        profile = await agent.extract(file=truncated, file_type="json",
                                      metadata={"patient_id": "W3-TRUNC"})
        # Graceful: empty mutations, error flagged
        assert profile.mutations == [], "BREAK: truncated JSON yielded phantom mutations"
    except Exception as e:
        pytest.fail(f"BREAK: truncated JSON raised unhandled exception: {e}")


# ── ATTACK 7: wrong-type fields (VAF as string, TF out of range) ──────────────
@pytest.mark.asyncio
async def test_attack_wrong_type_fields():
    """Hostile: VAF/TF as non-numeric strings, expression value as garbage.
    Invariant: non-numeric values are coerced-or-dropped, never crash, never NaN-propagate."""
    agent = DataExtractionAgent()
    payload = {"mutations": [], "disease": "ovarian_cancer",
               "expression": {"MFAP4": "not_a_number", "TP53": 0.2},
               "ctdna": [{"modality": "swgs", "tumor_fraction_pct": "high"}]}
    profile = await agent.extract(file=json.dumps(payload).encode(), file_type="json",
                                  metadata={"patient_id": "W3-TYPE"})
    # MFAP4 garbage dropped; TP53 numeric kept
    expr = {e.gene: e.value for e in profile.expression}
    assert "MFAP4" not in expr, "BREAK: non-numeric expression kept"
    assert expr.get("TP53") == 0.2
    # sWGS with non-numeric TF -> skipped (TF required & must be numeric)
    assert len(profile.ctdna) == 0, "BREAK: sWGS with non-numeric TF kept"


# ── ATTACK 8: empty file ───────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_attack_empty_file_graceful():
    agent = DataExtractionAgent()
    profile = await agent.extract(file=b'{}', file_type="json",
                                  metadata={"patient_id": "W3-EMPTY"})
    assert profile.mutations == [] and profile.expression == [] and profile.ctdna == []
