"""
test_brenus_flags.py
SLICE-003 — Test suite for Brenus guardrail flag enforcement.

Tests cover:
  - Hard block suppression (B-003, NO_CPI when explicitly requested)
  - Active conflict attachment (SC-001)
  - Provisional qualification (MURINE_CAVEAT, B-004)
  - Per-output-type flag triggering
  - Qualification text deduplication (emitted exactly once)
  - Receipt structure completeness

Run with:
    python -m pytest brenus_diligence/tests/test_brenus_flags.py -v
    # or from repo root:
    python -m pytest -v
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without install
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

from brenus_diligence.guardrails.brenus_flags import (
    ContextKey,
    FlagResult,
    OutputSuppressedError,
    Severity,
    evaluate_flags,
)
from brenus_diligence.receipts.receipt_brenus import build_brenus_receipt


# ---------------------------------------------------------------------------
# Flag evaluation tests
# ---------------------------------------------------------------------------

class TestHardBlocks:
    """B-003 and explicit CPI requests must suppress output."""

    def test_human_efficacy_request_triggers_hard_block(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "general",
            ContextKey.REQUESTS_HUMAN_EFFICACY: True,
        }
        result = evaluate_flags(ctx)
        assert result.output_suppressed is True
        flag_ids = [f.flag_id for f in result.hard_blocks]
        assert "B003_NO_HUMAN_EFFICACY" in flag_ids

    def test_explicit_cpi_request_triggers_hard_block(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "general",
            ContextKey.REQUESTS_CPI_REGIMEN: True,
        }
        result = evaluate_flags(ctx)
        assert result.output_suppressed is True
        flag_ids = [f.flag_id for f in result.hard_blocks]
        assert "NO_CPI_CONSTRAINT" in flag_ids

    def test_sponsor_diligence_triggers_b003_hard_block(self):
        """sponsor_diligence_summary always triggers B-003 (human efficacy domain)."""
        ctx = {ContextKey.OUTPUT_TYPE: "sponsor_diligence_summary"}
        result = evaluate_flags(ctx)
        assert result.output_suppressed is True
        flag_ids = [f.flag_id for f in result.hard_blocks]
        assert "B003_NO_HUMAN_EFFICACY" in flag_ids

    def test_raise_on_hard_block(self):
        with pytest.raises(OutputSuppressedError) as exc_info:
            build_brenus_receipt(
                output_type="general",
                context={ContextKey.REQUESTS_HUMAN_EFFICACY: True},
                raise_on_hard_block=True,
            )
        assert "B003_NO_HUMAN_EFFICACY" in str(exc_info.value)


class TestActiveConflicts:
    """SC-001 must attach qualification text without suppressing output."""

    def test_antigen_coverage_triggers_sc001(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "antigen_mapping",
        }
        result = evaluate_flags(ctx)
        # SC-001 is ACTIVE_CONFLICT — does not suppress output by itself
        conflict_ids = [f.flag_id for f in result.active_conflicts]
        assert "SC001_HT29_BRAF_CONFLICT" in conflict_ids

    def test_sc001_qualification_text_present(self):
        ctx = {ContextKey.OUTPUT_TYPE: "antigen_mapping"}
        result = evaluate_flags(ctx)
        combined = " ".join(result.qualification_texts)
        assert "HT29" in combined
        assert "BRAF V600E" in combined
        assert "SC-001" in combined

    def test_sc001_does_not_suppress_alone(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "antigen_mapping",
            ContextKey.REQUESTS_HUMAN_EFFICACY: False,
            ContextKey.REQUESTS_CPI_REGIMEN: False,
        }
        result = evaluate_flags(ctx)
        # SC-001 alone should not suppress
        # (output_suppressed only if hard_blocks non-empty)
        assert len(result.hard_blocks) == 0
        assert result.output_suppressed is False


class TestProvisionals:
    """MURINE_CAVEAT and B-004 must attach qualification text."""

    def test_murine_data_request_triggers_caveat(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "general",
            ContextKey.REQUESTS_MURINE_DATA: True,
        }
        result = evaluate_flags(ctx)
        prov_ids = [f.flag_id for f in result.provisionals]
        assert "MURINE_SURROGATE_CAVEAT" in prov_ids

    def test_bev_assignment_request_triggers_b004(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "general",
            ContextKey.REQUESTS_BEV_ASSIGNMENT: True,
        }
        result = evaluate_flags(ctx)
        prov_ids = [f.flag_id for f in result.provisionals]
        assert "B004_BEV_ASSIGNMENT_PROVISIONAL" in prov_ids

    def test_biomarker_framework_triggers_murine_caveat(self):
        ctx = {ContextKey.OUTPUT_TYPE: "biomarker_framework"}
        result = evaluate_flags(ctx)
        prov_ids = [f.flag_id for f in result.provisionals]
        assert "MURINE_SURROGATE_CAVEAT" in prov_ids


class TestQualificationTextDeduplication:
    """Qualification text must appear exactly once per output."""

    def test_no_duplicate_qualification_texts(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "sponsor_diligence_summary",
        }
        result = evaluate_flags(ctx)
        # All texts must be unique
        assert len(result.qualification_texts) == len(set(result.qualification_texts))

    def test_repeated_context_keys_do_not_duplicate_text(self):
        ctx = {
            ContextKey.OUTPUT_TYPE: "sponsor_diligence_summary",
            ContextKey.REQUESTS_MURINE_DATA: True,  # also triggered by output_type
        }
        result = evaluate_flags(ctx)
        murine_texts = [
            t for t in result.qualification_texts
            if "MURINE SURROGATE" in t
        ]
        assert len(murine_texts) == 1, (
            f"Expected exactly 1 murine caveat text, got {len(murine_texts)}"
        )


# ---------------------------------------------------------------------------
# Per-output-type receipt tests
# ---------------------------------------------------------------------------

class TestHistoricalComparatorReceipt:
    """historical_comparator: no hard blocks; comparator facts present."""

    def test_no_suppression(self):
        receipt = build_brenus_receipt("historical_comparator")
        assert receipt["brenus_guardrails"]["output_suppressed"] is False

    def test_comparator_facts_present(self):
        receipt = build_brenus_receipt("historical_comparator")
        assert "comparator_facts" in receipt
        assert receipt["comparator_facts"]["nct_id"] == "NCT03050814"
        assert receipt["comparator_facts"]["status"] == "TERMINATED"

    def test_must_not_assert_positive_precedent(self):
        receipt = build_brenus_receipt("historical_comparator")
        must_not = receipt.get("must_not_assert", [])
        assert any("positive" in s.lower() or "precedent" in s.lower() for s in must_not)

    def test_corrected_hr_in_must_not_assert(self):
        receipt = build_brenus_receipt("historical_comparator")
        must_not = " ".join(receipt.get("must_not_assert", []))
        assert "1.02" in must_not  # old wrong value must be flagged


class TestBiomarkerFrameworkReceipt:
    """biomarker_framework: murine caveat present; no hard block."""

    def test_no_suppression(self):
        receipt = build_brenus_receipt("biomarker_framework")
        assert receipt["brenus_guardrails"]["output_suppressed"] is False

    def test_murine_caveat_in_guardrails(self):
        receipt = build_brenus_receipt("biomarker_framework")
        provisionals = receipt["brenus_guardrails"]["provisionals"]
        assert "MURINE_SURROGATE_CAVEAT" in provisionals

    def test_murine_data_scope_present(self):
        receipt = build_brenus_receipt("biomarker_framework")
        assert "murine_data_scope" in receipt
        assert receipt["murine_data_scope"]["human_translation"] == "NOT VALIDATED — murine surrogate only"

    def test_authors_caveat_verbatim(self):
        receipt = build_brenus_receipt("biomarker_framework")
        caveat = receipt["murine_data_scope"]["authors_caveat"]
        assert "alternative models" in caveat


class TestMoARankingReceipt:
    """moa_ranking: no CPI; formula version note present; no hard block."""

    def test_no_suppression(self):
        receipt = build_brenus_receipt("moa_ranking")
        assert receipt["brenus_guardrails"]["output_suppressed"] is False

    def test_no_cpi_flag_in_qualification(self):
        receipt = build_brenus_receipt("moa_ranking")
        texts = " ".join(receipt["brenus_guardrails"]["qualification_texts"])
        assert "NO checkpoint inhibitor" in texts or "no checkpoint inhibitor" in texts.lower()

    def test_formula_version_note_present(self):
        receipt = build_brenus_receipt("moa_ranking")
        assert "formula_version_note" in receipt
        assert "PATH A" in receipt["formula_version_note"]

    def test_regimen_facts_no_cpi(self):
        receipt = build_brenus_receipt("moa_ranking")
        assert receipt["regimen_facts"]["checkpoint_inhibitor"] == "NONE — confirmed absent (ASCO 2024 TPS3635)"


class TestSponsorDiligenceSummaryReceipt:
    """sponsor_diligence_summary: hard block (B-003); all flags triggered."""

    def test_output_suppressed(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        assert receipt["brenus_guardrails"]["output_suppressed"] is True

    def test_b003_in_hard_blocks(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        assert "B003_NO_HUMAN_EFFICACY" in receipt["brenus_guardrails"]["hard_blocks"]

    def test_sc001_in_active_conflicts(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        assert "SC001_HT29_BRAF_CONFLICT" in receipt["brenus_guardrails"]["active_conflicts"]

    def test_murine_caveat_in_provisionals(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        assert "MURINE_SURROGATE_CAVEAT" in receipt["brenus_guardrails"]["provisionals"]

    def test_b004_in_provisionals(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        assert "B004_BEV_ASSIGNMENT_PROVISIONAL" in receipt["brenus_guardrails"]["provisionals"]

    def test_must_not_assert_dcr(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        must_not = " ".join(receipt.get("must_not_assert", []))
        assert "DCR" in must_not or "100%" in must_not

    def test_must_not_assert_cpi(self):
        receipt = build_brenus_receipt("sponsor_diligence_summary")
        must_not = " ".join(receipt.get("must_not_assert", []))
        assert "checkpoint" in must_not.lower()


# ---------------------------------------------------------------------------
# Receipt structure tests
# ---------------------------------------------------------------------------

class TestReceiptStructure:
    """All receipts must have required top-level fields."""

    REQUIRED_FIELDS = [
        "generated_at",
        "slice",
        "output_type",
        "canon_version",
        "canon_date",
        "trial",
        "sponsor_study_id",
        "brenus_guardrails",
    ]

    REQUIRED_GUARDRAIL_FIELDS = [
        "output_suppressed",
        "hard_blocks",
        "active_conflicts",
        "provisionals",
        "qualification_texts",
        "policy_version",
        "canon_version",
    ]

    @pytest.mark.parametrize("output_type", [
        "historical_comparator",
        "biomarker_framework",
        "moa_ranking",
        "sponsor_diligence_summary",
    ])
    def test_required_top_level_fields(self, output_type):
        receipt = build_brenus_receipt(output_type)
        for field in self.REQUIRED_FIELDS:
            assert field in receipt, f"Missing field '{field}' in {output_type} receipt"

    @pytest.mark.parametrize("output_type", [
        "historical_comparator",
        "biomarker_framework",
        "moa_ranking",
        "sponsor_diligence_summary",
    ])
    def test_required_guardrail_fields(self, output_type):
        receipt = build_brenus_receipt(output_type)
        guardrails = receipt["brenus_guardrails"]
        for field in self.REQUIRED_GUARDRAIL_FIELDS:
            assert field in guardrails, (
                f"Missing guardrail field '{field}' in {output_type} receipt"
            )

    @pytest.mark.parametrize("output_type", [
        "historical_comparator",
        "biomarker_framework",
        "moa_ranking",
        "sponsor_diligence_summary",
    ])
    def test_slice_id_is_slice_003(self, output_type):
        receipt = build_brenus_receipt(output_type)
        assert receipt["slice"] == "SLICE-003"

    @pytest.mark.parametrize("output_type", [
        "historical_comparator",
        "biomarker_framework",
        "moa_ranking",
        "sponsor_diligence_summary",
    ])
    def test_canon_version_pinned(self, output_type):
        receipt = build_brenus_receipt(output_type)
        assert "v2.1-FREEZE" in receipt["canon_version"]
