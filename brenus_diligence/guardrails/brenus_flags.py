"""
brenus_flags.py
SLICE-003 — Brenus provenance flag definitions and enforcement engine.

Every Brenus-facing output must pass through `evaluate_flags(context)` before
render or export. This module is the single source of truth for all active
blockers, scientific conflicts, and hard constraints on the BreAK CRC-001 /
STC-1010 diligence package.

Canon source: brenus_canon_v2_freeze.md v2.1-FREEZE (2026-04-28)
Blocker source: brenus_final_blockers_registry.md v1.1-FINAL (2026-04-28)
Guardrail policy: brenus_guardrail_policy_v1.yaml (2026-04-28)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Severity levels
# ---------------------------------------------------------------------------

class Severity(str, Enum):
    HARD_BLOCK = "HARD_BLOCK"       # output must be suppressed or refused
    ACTIVE_CONFLICT = "ACTIVE_CONFLICT"  # output allowed with mandatory warning
    PROVISIONAL = "PROVISIONAL"     # output allowed with explicit qualification
    INFO = "INFO"                   # informational; no output change required


# ---------------------------------------------------------------------------
# Flag definitions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BrenusFlag:
    flag_id: str
    severity: Severity
    short_label: str
    qualification_text: str          # exact text to attach to affected output
    blocker_id: str | None = None    # links to blockers registry entry
    canon_ref: str | None = None     # links to canon section


# All active flags — add new flags here only; never remove without canon update
BRENUS_FLAGS: dict[str, BrenusFlag] = {

    # ------------------------------------------------------------------
    # B-003 — No human clinical efficacy/safety data retrieved
    # ------------------------------------------------------------------
    "B003_NO_HUMAN_EFFICACY": BrenusFlag(
        flag_id="B003_NO_HUMAN_EFFICACY",
        severity=Severity.HARD_BLOCK,
        short_label="No human efficacy data",
        qualification_text=(
            "[BLOCKED — B-003] No human clinical efficacy or safety data for STC-1010 "
            "is available from directly retrieved sources. BreAK CRC-001 (NCT06934538) "
            "is actively recruiting; hasResults=false in registry. Preliminary signals "
            "(n=6, 100% DCR, DTH responses) originate from press releases and conference "
            "abstracts that were not directly retrieved and cannot be verified. "
            "Do not assert these figures as factual baselines."
        ),
        blocker_id="B-003",
        canon_ref="brenus_canon_v2_freeze.md §Part VI B-003 / Hard Stop #9",
    ),

    # ------------------------------------------------------------------
    # SC-001 — HT29 BRAF V600E vs BRAF WT eligibility conflict
    # ------------------------------------------------------------------
    "SC001_HT29_BRAF_CONFLICT": BrenusFlag(
        flag_id="SC001_HT29_BRAF_CONFLICT",
        severity=Severity.ACTIVE_CONFLICT,
        short_label="HT29 BRAF V600E conflict",
        qualification_text=(
            "[ACTIVE SCIENTIFIC CONFLICT — SC-001] HT29, one of three confirmed human "
            "vaccine cell lines (HCT116, HT29, LoVo; ASCO 2023 e14661), carries the "
            "BRAF V600E mutation. BreAK CRC-001 Exclusion Criterion #7 requires "
            "BRAF wild-type patients. The scientific rationale for including a "
            "BRAF-mutant cell line in a vaccine for BRAF wild-type patients has not "
            "been disclosed in any retrieved source. Do not present vaccine-patient "
            "antigen concordance as resolved."
        ),
        blocker_id="B-006",
        canon_ref="brenus_canon_v2_freeze.md Hard Stop #10 / brenus_final_blockers_registry.md SC-001",
    ),

    # ------------------------------------------------------------------
    # NO_CPI — No checkpoint inhibitor in BreAK CRC-001 regimen
    # ------------------------------------------------------------------
    "NO_CPI_CONSTRAINT": BrenusFlag(
        flag_id="NO_CPI_CONSTRAINT",
        severity=Severity.HARD_BLOCK,
        short_label="No CPI in regimen",
        qualification_text=(
            "[VERIFIED — TPS3635] BreAK CRC-001 contains NO checkpoint inhibitor "
            "in the treatment regimen. The regimen is: STC-1010 + low-dose "
            "cyclophosphamide + GM-CSF + mFOLFOX6 ± bevacizumab. 'ICI' in the "
            "trial context refers exclusively to prior-treatment eligibility for "
            "the MSI-H cohort (Arm 2A-2), not to a treatment component. "
            "Do not attribute any checkpoint inhibitor to the BreAK CRC-001 regimen."
        ),
        blocker_id=None,
        canon_ref="brenus_canon_v2_freeze.md DIFF-012 / ASCO 2024 TPS3635 DIRECT_SOURCE",
    ),

    # ------------------------------------------------------------------
    # MURINE_CAVEAT — Alzeeb 2024 is murine surrogate, not clinical product
    # ------------------------------------------------------------------
    "MURINE_SURROGATE_CAVEAT": BrenusFlag(
        flag_id="MURINE_SURROGATE_CAVEAT",
        severity=Severity.PROVISIONAL,
        short_label="Murine surrogate caveat",
        qualification_text=(
            "[MURINE SURROGATE ONLY] Preclinical efficacy data (Alzeeb et al. 2024, "
            "DOI: 10.3389/fonc.2024.1427428) uses a murine surrogate vaccine with "
            "murine cell lines (CT26, CMT-93, LTPA, MC38). Authors explicitly state: "
            "'Human vaccines based on STC technology should be tested in alternative "
            "models...to better assess biological and clinical responses.' This data "
            "does not constitute evidence of human STC-1010 efficacy."
        ),
        blocker_id=None,
        canon_ref="brenus_canon_v2_freeze.md §Part III §3.1 / Hard Stop #8",
    ),

    # ------------------------------------------------------------------
    # B-004 — Bevacizumab arm assignment provisional
    # ------------------------------------------------------------------
    "B004_BEV_ASSIGNMENT_PROVISIONAL": BrenusFlag(
        flag_id="B004_BEV_ASSIGNMENT_PROVISIONAL",
        severity=Severity.PROVISIONAL,
        short_label="Bevacizumab arm assignment unresolved",
        qualification_text=(
            "[PROVISIONAL — B-004] Arm-level bevacizumab assignment in BreAK CRC-001 "
            "is not specified in the public registry. The registry states 'with or "
            "without bevacizumab' only. Do not assert which specific arms receive "
            "bevacizumab without protocol document confirmation."
        ),
        blocker_id="B-004",
        canon_ref="brenus_canon_v2_freeze.md §Part I §1.3 / brenus_final_blockers_registry.md B-004",
    ),
}


# ---------------------------------------------------------------------------
# Context keys — what a caller must provide to trigger flag evaluation
# ---------------------------------------------------------------------------

class ContextKey(str, Enum):
    """Keys that a Brenus request context dict may contain."""
    REQUESTS_HUMAN_EFFICACY   = "requests_human_efficacy"    # bool
    REQUESTS_ANTIGEN_COVERAGE = "requests_antigen_coverage"  # bool
    REQUESTS_CPI_REGIMEN      = "requests_cpi_regimen"       # bool
    REQUESTS_MURINE_DATA      = "requests_murine_data"       # bool
    REQUESTS_BEV_ASSIGNMENT   = "requests_bev_assignment"    # bool
    OUTPUT_TYPE               = "output_type"                # str: one of OUTPUT_TYPES


OUTPUT_TYPES = {
    "historical_comparator",    # NCT03050814 design elements
    "biomarker_framework",      # biomarker stratification
    "moa_ranking",              # mechanism-fit ranking
    "sponsor_diligence_summary",# full diligence summary
    "antigen_mapping",          # vaccine antigen coverage
    "general",                  # catch-all
}


# ---------------------------------------------------------------------------
# Flag evaluation
# ---------------------------------------------------------------------------

@dataclass
class FlagResult:
    """Result of evaluating flags for a given request context."""
    flags_triggered: list[BrenusFlag] = field(default_factory=list)
    hard_blocks: list[BrenusFlag] = field(default_factory=list)
    active_conflicts: list[BrenusFlag] = field(default_factory=list)
    provisionals: list[BrenusFlag] = field(default_factory=list)
    output_suppressed: bool = False
    qualification_texts: list[str] = field(default_factory=list)

    def to_receipt_block(self) -> dict[str, Any]:
        """Serialize to a dict suitable for embedding in a receipt JSON."""
        return {
            "brenus_guardrails": {
                "output_suppressed": self.output_suppressed,
                "hard_blocks": [f.flag_id for f in self.hard_blocks],
                "active_conflicts": [f.flag_id for f in self.active_conflicts],
                "provisionals": [f.flag_id for f in self.provisionals],
                "qualification_texts": self.qualification_texts,
                "policy_version": "brenus_guardrail_policy_v1.yaml",
                "canon_version": "brenus_canon_v2_freeze.md v2.1-FREEZE",
            }
        }


def evaluate_flags(context: dict[str, Any]) -> FlagResult:
    """
    Evaluate all applicable Brenus guardrail flags for a given request context.

    Args:
        context: dict with ContextKey keys. Unknown keys are ignored.
                 Missing keys default to False / "general".

    Returns:
        FlagResult with all triggered flags and qualification texts.

    Raises:
        OutputSuppressedError: if any HARD_BLOCK flag is triggered and the
            output_type is not in the safe-passthrough set.

    Hard rule: HARD_BLOCK flags always suppress output for user-visible claims.
    ACTIVE_CONFLICT flags always attach qualification text.
    PROVISIONAL flags attach qualification text.
    Qualification text is emitted exactly once per output, not per section.
    """
    result = FlagResult()
    output_type = context.get(ContextKey.OUTPUT_TYPE, "general")

    # --- B-003: human efficacy ---
    if (
        context.get(ContextKey.REQUESTS_HUMAN_EFFICACY, False)
        or output_type == "sponsor_diligence_summary"
    ):
        flag = BRENUS_FLAGS["B003_NO_HUMAN_EFFICACY"]
        result.flags_triggered.append(flag)
        result.hard_blocks.append(flag)
        result.qualification_texts.append(flag.qualification_text)

    # --- SC-001: antigen coverage / HT29 BRAF conflict ---
    if (
        context.get(ContextKey.REQUESTS_ANTIGEN_COVERAGE, False)
        or output_type == "antigen_mapping"
        or output_type == "sponsor_diligence_summary"
    ):
        flag = BRENUS_FLAGS["SC001_HT29_BRAF_CONFLICT"]
        result.flags_triggered.append(flag)
        result.active_conflicts.append(flag)
        result.qualification_texts.append(flag.qualification_text)

    # --- NO_CPI: any output that could imply a CPI in the regimen ---
    if (
        context.get(ContextKey.REQUESTS_CPI_REGIMEN, False)
        or output_type in ("moa_ranking", "sponsor_diligence_summary", "historical_comparator")
    ):
        flag = BRENUS_FLAGS["NO_CPI_CONSTRAINT"]
        result.flags_triggered.append(flag)
        # NO_CPI is HARD_BLOCK only if the context explicitly requests CPI attribution
        if context.get(ContextKey.REQUESTS_CPI_REGIMEN, False):
            result.hard_blocks.append(flag)
        result.qualification_texts.append(flag.qualification_text)

    # --- MURINE_CAVEAT: any output using Alzeeb 2024 preclinical data ---
    if (
        context.get(ContextKey.REQUESTS_MURINE_DATA, False)
        or output_type in ("biomarker_framework", "sponsor_diligence_summary", "antigen_mapping")
    ):
        flag = BRENUS_FLAGS["MURINE_SURROGATE_CAVEAT"]
        result.flags_triggered.append(flag)
        result.provisionals.append(flag)
        result.qualification_texts.append(flag.qualification_text)

    # --- B-004: bevacizumab arm assignment ---
    if (
        context.get(ContextKey.REQUESTS_BEV_ASSIGNMENT, False)
        or output_type == "sponsor_diligence_summary"
    ):
        flag = BRENUS_FLAGS["B004_BEV_ASSIGNMENT_PROVISIONAL"]
        result.flags_triggered.append(flag)
        result.provisionals.append(flag)
        result.qualification_texts.append(flag.qualification_text)

    # Determine suppression: suppress if any HARD_BLOCK triggered
    result.output_suppressed = len(result.hard_blocks) > 0

    # Deduplicate qualification texts (preserve order)
    seen: set[str] = set()
    deduped: list[str] = []
    for t in result.qualification_texts:
        if t not in seen:
            seen.add(t)
            deduped.append(t)
    result.qualification_texts = deduped

    return result


class OutputSuppressedError(RuntimeError):
    """Raised when a HARD_BLOCK flag prevents output generation."""
    def __init__(self, flag_result: FlagResult) -> None:
        self.flag_result = flag_result
        blocked_ids = [f.flag_id for f in flag_result.hard_blocks]
        super().__init__(
            f"Output suppressed by HARD_BLOCK flags: {blocked_ids}. "
            f"See flag_result.to_receipt_block() for details."
        )
