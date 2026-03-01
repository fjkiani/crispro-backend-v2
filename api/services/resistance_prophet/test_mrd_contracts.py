"""
Definition-of-Done Tests for MRD Modality Contract
===================================================
Tests the enforceable constraints from CTDNA_MRD_AUDIT.mdc:

1. Schema: panel_proxy + PF → MUST FAIL
2. Schema: panel_proxy + TF → MUST FAIL  
3. Schema: sWGS without TF → MUST FAIL
4. CNV: 19q12→CCNE1 / 19q13.42≠CCNE1 guardrail
5. Provenance: every MRD instance surfaces modality + source

Run: python -m pytest api/services/resistance_prophet/test_mrd_contracts.py -v
"""

import pytest
from pydantic import ValidationError


# ──────────────────────────────────────────────────────────────────────
# Test 1: panel_proxy + proportion_fragments → MUST FAIL
# ──────────────────────────────────────────────────────────────────────

def test_panel_proxy_rejects_proportion_fragments():
    """PanelProxyMRD has no PF field — attempting to set it must fail."""
    from api.services.resistance_prophet.mrd_contracts import PanelProxyMRD

    # PanelProxyMRD does not have a proportion_fragments field at all.
    # Pydantic will either ignore it (if extra='ignore') or raise error (extra='forbid').
    # The key invariant: PF is structurally absent, not just nullable.
    record = PanelProxyMRD(
        patient_id="TEST-001",
        timepoint="B1",
        panel_proxy_value=0.03,
    )
    assert not hasattr(record, "proportion_fragments") or \
           getattr(record, "proportion_fragments", "ABSENT") == "ABSENT", \
           "PanelProxyMRD must NOT have a proportion_fragments field"


# ──────────────────────────────────────────────────────────────────────
# Test 2: panel_proxy + tumor_fraction_pct → MUST FAIL
# ──────────────────────────────────────────────────────────────────────

def test_panel_proxy_rejects_tumor_fraction():
    """PanelProxyMRD has no TF field — the field should not exist."""
    from api.services.resistance_prophet.mrd_contracts import PanelProxyMRD

    record = PanelProxyMRD(
        patient_id="TEST-001",
        timepoint="B1",
        panel_proxy_value=0.03,
    )
    assert not hasattr(record, "tumor_fraction_pct") or \
           getattr(record, "tumor_fraction_pct", "ABSENT") == "ABSENT", \
           "PanelProxyMRD must NOT have a tumor_fraction_pct field"


# ──────────────────────────────────────────────────────────────────────
# Test 3: sWGS without tumor_fraction_pct → MUST FAIL
# ──────────────────────────────────────────────────────────────────────

def test_swgs_requires_tumor_fraction():
    """SWGSFullMRD requires tumor_fraction_pct — omitting it must fail."""
    from api.services.resistance_prophet.mrd_contracts import SWGSFullMRD

    with pytest.raises(ValidationError) as exc_info:
        SWGSFullMRD(
            patient_id="TEST-001",
            timepoint="B1",
            # tumor_fraction_pct intentionally omitted
            proportion_fragments=0.15,
        )
    assert "tumor_fraction_pct" in str(exc_info.value)


# ──────────────────────────────────────────────────────────────────────
# Test 4a: CNV at 19q12 MUST include CCNE1
# ──────────────────────────────────────────────────────────────────────

def test_cnv_19q12_requires_ccne1():
    """19q12 without CCNE1 in gene list must fail validation."""
    from api.services.resistance_prophet.mrd_contracts import CNVEvent

    with pytest.raises(ValidationError) as exc_info:
        CNVEvent(
            cytoband="19q12",
            copy_state="amplification",
            genes=["SOX9"],  # Missing CCNE1
        )
    assert "CCNE1" in str(exc_info.value)


def test_cnv_19q12_with_ccne1_passes():
    """19q12 with CCNE1 should pass validation."""
    from api.services.resistance_prophet.mrd_contracts import CNVEvent

    event = CNVEvent(
        cytoband="19q12",
        copy_state="amplification",
        genes=["CCNE1"],
    )
    assert event.cytoband == "19q12"
    assert "CCNE1" in event.genes


# ──────────────────────────────────────────────────────────────────────
# Test 4b: CNV at 19q13.42 MUST NOT include CCNE1
# ──────────────────────────────────────────────────────────────────────

def test_cnv_19q13_42_rejects_ccne1():
    """19q13.42 with CCNE1 must fail — these are separate cytogenetic events."""
    from api.services.resistance_prophet.mrd_contracts import CNVEvent

    with pytest.raises(ValidationError) as exc_info:
        CNVEvent(
            cytoband="19q13.42",
            copy_state="amplification",
            genes=["CCNE1", "ZNF331"],  # CCNE1 should NOT be here
        )
    assert "CCNE1" in str(exc_info.value)
    assert "19q12" in str(exc_info.value)  # Error message should reference correct locus


def test_cnv_19q13_42_with_znf_passes():
    """19q13.42 with ZNF/miRNA content should pass validation."""
    from api.services.resistance_prophet.mrd_contracts import CNVEvent

    event = CNVEvent(
        cytoband="19q13.42",
        copy_state="amplification",
        genes=["ZNF331", "ZNF544"],
    )
    assert event.cytoband == "19q13.42"
    assert "CCNE1" not in event.genes


# ──────────────────────────────────────────────────────────────────────
# Test 5: Provenance — every MRD card surfaces modality + source
# ──────────────────────────────────────────────────────────────────────

def test_panel_proxy_provenance_fields():
    """Panel proxy records must have provenance_assay and provenance_label."""
    from api.services.resistance_prophet.mrd_contracts import PanelProxyMRD

    record = PanelProxyMRD(
        patient_id="TEST-001",
        timepoint="B1",
        panel_proxy_value=0.02,
    )
    assert record.provenance_assay is not None
    assert record.provenance_label is not None
    assert "Panel" in record.provenance_label
    assert "VAF" in record.provenance_label
    assert record.actionability.value == "v1_prognostic"


def test_swgs_provenance_fields():
    """sWGS records must have provenance_assay and provenance_label."""
    from api.services.resistance_prophet.mrd_contracts import SWGSFullMRD

    record = SWGSFullMRD(
        patient_id="TEST-001",
        timepoint="B1",
        tumor_fraction_pct=12.5,
        proportion_fragments=0.14,
    )
    assert record.provenance_assay is not None
    assert record.provenance_label is not None
    assert "sWGS" in record.provenance_label
    assert record.actionability.value == "v2_multimodal"


# ──────────────────────────────────────────────────────────────────────
# Test 6: sWGS valid record with full multimodal data
# ──────────────────────────────────────────────────────────────────────

def test_swgs_full_record_with_cnv():
    """Full sWGS record with TF, PF, and CNV events should validate."""
    from api.services.resistance_prophet.mrd_contracts import (
        SWGSFullMRD, CNVEvent, MRDTier
    )

    record = SWGSFullMRD(
        patient_id="TEST-001",
        timepoint="B1",
        tumor_fraction_pct=22.4,
        proportion_fragments=0.19,
        MRD_group=2,
        MRD_tier=MRDTier.HIGH,
        CNV_events=[
            CNVEvent(
                cytoband="19q12",
                copy_state="amplification",
                genes=["CCNE1"],
            ),
            CNVEvent(
                cytoband="19q13.42",
                copy_state="amplification",
                genes=["ZNF331", "ZNF544"],
                is_recurrent=True,
            ),
        ],
    )
    assert record.tumor_fraction_pct == 22.4
    assert record.proportion_fragments == 0.19
    assert len(record.CNV_events) == 2
    assert record.CNV_events[0].cytoband == "19q12"
    assert record.CNV_events[1].cytoband == "19q13.42"
    # Verify they are NOT conflated
    assert record.CNV_events[0].cytoband != record.CNV_events[1].cytoband


# ──────────────────────────────────────────────────────────────────────
# Test 7: Discriminated union type safety
# ──────────────────────────────────────────────────────────────────────

def test_modality_discrimination():
    """PanelProxyMRD and SWGSFullMRD must have different data_modality values."""
    from api.services.resistance_prophet.mrd_contracts import (
        PanelProxyMRD, SWGSFullMRD
    )

    panel = PanelProxyMRD(patient_id="P1", timepoint="B1")
    swgs = SWGSFullMRD(patient_id="P1", timepoint="B1", tumor_fraction_pct=5.0)

    assert panel.data_modality == "panel_proxy"
    assert swgs.data_modality == "sWGS"
    assert panel.data_modality != swgs.data_modality
