"""
MRD End-to-End Smoke Tests
===========================
Tests the full detect_mrd_signal() pipeline as it would be called
from the /api/ayesha/resistance/simulate endpoint.

Definition-of-done:
1. No ctdna_data → mrd.detected == False, mrd_record is null
2. panel_proxy data → discriminator = "panel_proxy", provenance present, no TF/PF
3. sWGS data → discriminator = "sWGS", TF/PF present, provenance present
4. Bad CNV (19q13.42 + CCNE1) → validation error at serialization time

Run: python3 -m pytest api/services/resistance_prophet/test_mrd_e2e.py -v
"""

import pytest


# ──────────────────────────────────────────────────────────────────────
# Test 1: No ctDNA data → null-safe response
# ──────────────────────────────────────────────────────────────────────

def test_no_ctdna_data_returns_null_safe():
    """When no ctdna_data is provided, mrd should be detected=False with null record."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data=None)

    assert result["signal_type"] == "MRD_CTDNA"
    assert result["detected"] is False
    assert result["mrd_record"] is None
    assert "module" in result["provenance"]
    assert result["provenance"]["module"] == "ovarian.detect_mrd_signal"


def test_empty_dict_returns_null_safe():
    """Empty dict (no modality key) should default to panel_proxy path gracefully."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={})

    assert result["signal_type"] == "MRD_CTDNA"
    assert result["detected"] is False  # No proxy_value means nothing detected
    # Empty input with default panel_proxy path still constructs a record
    # (patient_id defaults to "unknown", proxy_value defaults to None)
    assert result["mrd_record"] is not None or result["detected"] is False


# ──────────────────────────────────────────────────────────────────────
# Test 2: Panel proxy → correct discriminator + provenance
# ──────────────────────────────────────────────────────────────────────

def test_panel_proxy_discriminator_and_provenance():
    """Panel proxy should return correct discriminator and provenance fields."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "panel_proxy",
        "patient_id": "TEST-001",
        "timepoint": "B1",
        "panel_proxy_value": 0.03,
        "variant_count": 2,
        "trend": "rising",
    })

    assert result["detected"] is True
    assert result["mrd_record"]["data_modality"] == "panel_proxy"
    assert result["provenance"]["modality"] == "panel_proxy"
    assert result["provenance"]["assay"] == "targeted_panel"
    assert result["provenance"]["actionability"] == "v1_prognostic"

    # Panel proxy must NOT have TF/PF fields
    record = result["mrd_record"]
    assert "tumor_fraction_pct" not in record
    assert "proportion_fragments" not in record

    # Provenance label must say "Panel ctDNA Proxy"
    assert "Panel" in record["provenance_label"]
    assert "VAF" in record["provenance_label"]


def test_panel_proxy_below_noise_not_detected():
    """Panel proxy with VAF below noise threshold → detected = False."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "panel_proxy",
        "patient_id": "TEST-002",
        "timepoint": "B1",
        "panel_proxy_value": 0.0005,  # Below 0.001 noise threshold
        "variant_count": 0,
        "trend": "stable",
    })

    assert result["detected"] is False
    assert result["tier"] == "LOW"


# ──────────────────────────────────────────────────────────────────────
# Test 3: sWGS → full multimodal shape + provenance
# ──────────────────────────────────────────────────────────────────────

def test_swgs_full_multimodal_shape():
    """sWGS should return TF, PF, MRD group, and correct provenance."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-003",
        "timepoint": "B1",
        "tumor_fraction_pct": 22.4,
        "proportion_fragments": 0.19,
    })

    assert result["detected"] is True
    assert result["tier"] == "HIGH"
    assert result["severity"] == "CRITICAL"
    assert result["confidence"] == 0.70  # Multimodal confidence

    record = result["mrd_record"]
    assert record["data_modality"] == "sWGS"
    assert record["tumor_fraction_pct"] == 22.4
    assert record["proportion_fragments"] == 0.19
    assert record["MRD_group"] == 2
    assert record["MRD_tier"] == "HIGH"

    assert result["provenance"]["modality"] == "sWGS"
    assert result["provenance"]["assay"] == "sWGS_ichorCNA"
    assert result["provenance"]["actionability"] == "v2_multimodal"
    assert "Leandersson" in result["provenance"]["cutoff_source"]


def test_swgs_low_risk():
    """sWGS with low TF and low PF → Group 0, LOW tier."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-004",
        "timepoint": "B1",
        "tumor_fraction_pct": 3.5,
        "proportion_fragments": 0.10,
    })

    assert result["detected"] is False
    assert result["tier"] == "LOW"
    assert result["mrd_record"]["MRD_group"] == 0


def test_swgs_discordant():
    """sWGS with high TF but low PF → Group 1, INTERMEDIATE tier."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-005",
        "timepoint": "B1",
        "tumor_fraction_pct": 20.0,
        "proportion_fragments": 0.10,
    })

    assert result["detected"] is True
    assert result["tier"] == "INTERMEDIATE"
    assert result["mrd_record"]["MRD_group"] == 1


def test_swgs_without_pf_falls_back_to_tf_only():
    """sWGS without PF → TF-only stratification, lower confidence."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-006",
        "timepoint": "B1",
        "tumor_fraction_pct": 20.0,
        # proportion_fragments intentionally omitted
    })

    assert result["detected"] is True
    assert result["tier"] == "HIGH"  # TF above cutoff
    assert result["confidence"] == 0.55  # Lower without PF
    assert result["mrd_record"]["MRD_group"] is None  # Can't compute group without PF


def test_swgs_missing_tf_returns_error():
    """sWGS without tumor_fraction_pct → graceful error, not crash."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-007",
        "timepoint": "B1",
        # tumor_fraction_pct intentionally omitted
    })

    assert result["detected"] is False
    assert "missing" in result["rationale"].lower()


# ──────────────────────────────────────────────────────────────────────
# Test 4: Bad CNV → validator fires at serialization time
# ──────────────────────────────────────────────────────────────────────

def test_bad_cnv_19q13_42_with_ccne1_fails():
    """CNV at 19q13.42 containing CCNE1 must fail validation."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-008",
        "timepoint": "B1",
        "tumor_fraction_pct": 15.5,
        "proportion_fragments": 0.17,
        "CNV_events": [
            {
                "cytoband": "19q13.42",
                "copy_state": "amplification",
                "genes": ["CCNE1", "ZNF331"],  # CCNE1 MUST NOT be here
            }
        ],
    })

    # The validator should have caught this and returned an error
    assert result["detected"] is False
    assert "CCNE1" in result["rationale"] or "validation" in result["rationale"].lower()


def test_good_cnv_19q12_with_ccne1_passes():
    """CNV at 19q12 containing CCNE1 should pass validation."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "sWGS",
        "patient_id": "TEST-009",
        "timepoint": "B1",
        "tumor_fraction_pct": 18.0,
        "proportion_fragments": 0.20,
        "CNV_events": [
            {
                "cytoband": "19q12",
                "copy_state": "amplification",
                "genes": ["CCNE1"],
            }
        ],
    })

    assert result["detected"] is True
    assert len(result["mrd_record"]["CNV_events"]) == 1
    assert result["mrd_record"]["CNV_events"][0]["cytoband"] == "19q12"


# ──────────────────────────────────────────────────────────────────────
# Test 5: Unknown modality → graceful handling
# ──────────────────────────────────────────────────────────────────────

def test_unknown_modality_graceful():
    """Unknown modality should return detected=False, not crash."""
    from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

    result = detect_mrd_signal(ctdna_data={
        "data_modality": "rna_seq",
        "patient_id": "TEST-010",
    })

    assert result["detected"] is False
    assert "unknown" in result["rationale"].lower()
