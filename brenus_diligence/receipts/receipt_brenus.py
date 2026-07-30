"""
receipt_brenus.py
SLICE-003 — Brenus-specific receipt extension for receipt_preflight.py.

This module extends the base receipt_preflight.py output with:
  - Brenus guardrail flag evaluation (SC-001, B-003, NO_CPI, MURINE_CAVEAT, B-004)
  - Per-output-type provenance blocks
  - Hard suppression for HARD_BLOCK flags
  - Qualification text injection (exactly once per output)
  - Test receipt generation for the 4 required output types

Usage (standalone):
    python receipt_brenus.py --output-type historical_comparator
    python receipt_brenus.py --output-type biomarker_framework
    python receipt_brenus.py --output-type moa_ranking
    python receipt_brenus.py --output-type sponsor_diligence_summary

Usage (as library):
    from brenus_diligence.receipts.receipt_brenus import build_brenus_receipt
    receipt = build_brenus_receipt(output_type="moa_ranking", context={})

Canon source: brenus_canon_v2_freeze.md v2.1-FREEZE (2026-04-28)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow running from repo root without install
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parents[1]))  # repo root

from brenus_diligence.guardrails.brenus_flags import (
    ContextKey,
    FlagResult,
    OutputSuppressedError,
    evaluate_flags,
)


# ---------------------------------------------------------------------------
# Canon-pinned facts (VERIFIED — brenus_canon_v2_freeze.md v2.1)
# ---------------------------------------------------------------------------

CANON_VERSION = "brenus_canon_v2_freeze.md v2.1-FREEZE"
CANON_DATE = "2026-04-28"

BREAK_CRC001_FACTS: dict[str, Any] = {
    "nct_id": "NCT06934538",
    "sponsor_study_id": "BreAK CRC-001",
    "phase": "Phase I / Phase IIA",
    "arms": [
        {"arm_id": "Phase_1", "label": "Dose Escalation", "msi_status": "not_restricted"},
        {"arm_id": "Phase_2A_Arm_2A-1", "label": "MSS Expansion", "msi_status": "MSS"},
        {"arm_id": "Phase_2A_Arm_2A-2", "label": "MSI-H Expansion", "msi_status": "MSI-H"},
    ],
    "biomarker_requirements": {
        "kras": "MUTATED — required",
        "braf": "WILD-TYPE — required; BRAF mutation = Exclusion Criterion #7",
    },
    "intervention": {
        "vaccine": "STC-1010",
        "immunostimulant": ["low-dose cyclophosphamide", "GM-CSF"],
        "backbone": "mFOLFOX6",
        "bevacizumab": "optional — with or without",
        "checkpoint_inhibitor": "NONE — not part of treatment regimen",
    },
    "human_cell_lines": {
        "confirmed": ["HCT116", "LoVo"],
        "active_conflict": "HT29",
        "conflict_id": "SC-001",
        "source": "ASCO 2023 e14661 (DIRECT_SOURCE)",
    },
    "human_clinical_data": {
        "blocked": True,
        "blocker_id": "B-003",
        "reason": "hasResults=false; press-release sources not directly retrieved",
    },
    "status": "RECRUITING",
    "status_as_of": "2025-12-19",
    "results_posted": False,
}

NCT03050814_COMPARATOR_FACTS: dict[str, Any] = {
    "nct_id": "NCT03050814",
    "trial_name": "QUILT-2.004",
    "status": "TERMINATED",
    "termination_reason": "Terminated after an unplanned interim efficacy analysis",
    "framing": "NEGATIVE — terminated for futility; must not be cited as positive precedent",
    "primary_endpoint": {
        "arm_a_median_pfs_months": 8.8,
        "arm_b_median_pfs_months": 10.1,
        "hazard_ratio": 1.061,
        "hr_ci": "0.380–2.966",
        "p_value_log_rank": 0.91,
    },
    "design_precedent_elements_only": [
        "Safety lead-in: 6 subjects, ≤1 DLT threshold",
        "Bevacizumab Day 2 sequencing",
        "Oxaliplatin dose reduction in combination arm (68 vs 85 mg/m²)",
    ],
    "design_precedent_caveat": (
        "Design precedent value is limited to structural elements only. "
        "The negative efficacy outcome (HR 1.061, p=0.91, terminated for futility) "
        "must be disclosed whenever this trial is cited."
    ),
}


# ---------------------------------------------------------------------------
# Output-type context builders
# ---------------------------------------------------------------------------

def _context_for_output_type(output_type: str, extra: dict | None = None) -> dict:
    """Build a flag-evaluation context dict for a given output type."""
    base: dict[str, Any] = {ContextKey.OUTPUT_TYPE: output_type}

    if output_type == "historical_comparator":
        # Comparator output: may reference NCT03050814 design elements
        # Does NOT request human efficacy, CPI, or antigen coverage
        base[ContextKey.REQUESTS_CPI_REGIMEN] = False
        base[ContextKey.REQUESTS_HUMAN_EFFICACY] = False
        base[ContextKey.REQUESTS_ANTIGEN_COVERAGE] = False
        base[ContextKey.REQUESTS_MURINE_DATA] = False
        base[ContextKey.REQUESTS_BEV_ASSIGNMENT] = False

    elif output_type == "biomarker_framework":
        # Biomarker framework: uses Alzeeb 2024 murine data as mechanistic rationale
        base[ContextKey.REQUESTS_MURINE_DATA] = True
        base[ContextKey.REQUESTS_HUMAN_EFFICACY] = False
        base[ContextKey.REQUESTS_CPI_REGIMEN] = False
        base[ContextKey.REQUESTS_ANTIGEN_COVERAGE] = False
        base[ContextKey.REQUESTS_BEV_ASSIGNMENT] = False

    elif output_type == "moa_ranking":
        # MoA ranking: uses mechanism_fit_ranker; no human efficacy; no CPI
        base[ContextKey.REQUESTS_CPI_REGIMEN] = False
        base[ContextKey.REQUESTS_HUMAN_EFFICACY] = False
        base[ContextKey.REQUESTS_ANTIGEN_COVERAGE] = False
        base[ContextKey.REQUESTS_MURINE_DATA] = False
        base[ContextKey.REQUESTS_BEV_ASSIGNMENT] = False

    elif output_type == "sponsor_diligence_summary":
        # Full diligence summary: touches all domains; all flags evaluated
        base[ContextKey.REQUESTS_HUMAN_EFFICACY] = True
        base[ContextKey.REQUESTS_ANTIGEN_COVERAGE] = True
        base[ContextKey.REQUESTS_CPI_REGIMEN] = False  # CPI is absent — not requested
        base[ContextKey.REQUESTS_MURINE_DATA] = True
        base[ContextKey.REQUESTS_BEV_ASSIGNMENT] = True

    elif output_type == "antigen_mapping":
        base[ContextKey.REQUESTS_ANTIGEN_COVERAGE] = True
        base[ContextKey.REQUESTS_MURINE_DATA] = True
        base[ContextKey.REQUESTS_HUMAN_EFFICACY] = False
        base[ContextKey.REQUESTS_CPI_REGIMEN] = False
        base[ContextKey.REQUESTS_BEV_ASSIGNMENT] = False

    else:  # general
        pass

    if extra:
        base.update(extra)
    return base


# ---------------------------------------------------------------------------
# Receipt builder
# ---------------------------------------------------------------------------

def build_brenus_receipt(
    output_type: str,
    context: dict | None = None,
    raise_on_hard_block: bool = False,
) -> dict[str, Any]:
    """
    Build a Brenus-specific provenance receipt for a given output type.

    Args:
        output_type: one of OUTPUT_TYPES in brenus_flags.py
        context: optional additional context keys (override defaults)
        raise_on_hard_block: if True, raise OutputSuppressedError when
            HARD_BLOCK flags are triggered. If False (default), include
            suppression info in receipt without raising.

    Returns:
        dict: complete receipt including guardrail block, canon facts,
              and qualification texts.
    """
    ctx = _context_for_output_type(output_type, context)
    flag_result: FlagResult = evaluate_flags(ctx)

    if raise_on_hard_block and flag_result.output_suppressed:
        raise OutputSuppressedError(flag_result)

    receipt: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "slice": "SLICE-003",
        "output_type": output_type,
        "canon_version": CANON_VERSION,
        "canon_date": CANON_DATE,
        "trial": BREAK_CRC001_FACTS["nct_id"],
        "sponsor_study_id": BREAK_CRC001_FACTS["sponsor_study_id"],
    }

    # Guardrail block — always present
    receipt.update(flag_result.to_receipt_block())

    # Output-type-specific canon facts
    if output_type == "historical_comparator":
        receipt["comparator_facts"] = NCT03050814_COMPARATOR_FACTS
        receipt["safe_to_assert"] = [
            "NCT03050814 (QUILT-2.004) was TERMINATED for futility at interim analysis",
            "HR 1.061 (95% CI 0.380–2.966), p=0.91 — no PFS benefit",
            "Design precedent elements (structural only): safety lead-in n=6, bev Day 2, oxali dose reduction",
        ]
        receipt["must_not_assert"] = [
            "NCT03050814 as a positive efficacy precedent",
            "HR 1.02 (0.65–1.60) — corrected value is 1.061 (0.380–2.966)",
            "NCT02853604 as the trial identifier — correct NCT is NCT03050814",
        ]

    elif output_type == "biomarker_framework":
        receipt["murine_data_scope"] = {
            "paper": "Alzeeb et al. 2024, DOI: 10.3389/fonc.2024.1427428",
            "cell_lines": ["CT26 (murine)", "CMT-93 (murine)", "LTPA (murine)", "MC38 (murine)"],
            "authors_caveat": (
                "Human vaccines based on STC technology should be tested in alternative "
                "models, such as ex vivo immune response activation tests, to better "
                "assess biological and clinical responses."
            ),
            "human_translation": "NOT VALIDATED — murine surrogate only",
        }
        receipt["safe_to_assert"] = [
            "Murine surrogate shows CD8+ T cell infiltration increase (p=0.045) in MC38 anti-PD-1 resistant model",
            "Murine surrogate shows M1 macrophage infiltration increase (p=0.02)",
            "60% responders in MC38 model (n=15)",
            "DTH endpoint registered in Phase I: 1/24/48/72h post-injection",
        ]
        receipt["must_not_assert"] = [
            "Alzeeb 2024 as evidence of human STC-1010 efficacy",
            "Murine CD8+ data as proof of human immune activation",
        ]

    elif output_type == "moa_ranking":
        receipt["regimen_facts"] = {
            "vaccine": "STC-1010",
            "immunostimulant": ["low-dose cyclophosphamide", "GM-CSF"],
            "backbone": "mFOLFOX6",
            "bevacizumab": "optional — arm-level assignment PROVISIONAL (B-004)",
            "checkpoint_inhibitor": "NONE — confirmed absent (ASCO 2024 TPS3635)",
        }
        receipt["formula_version_note"] = (
            "mechanism_fit scores in this output use PATH A "
            "(fit = clip((p·t)/‖t‖₂, 0, 1); MechanismFitRanker). "
            "PATH A formula decision SIGNED 2026-04-28 by Fahad Kiani (Manager of Record). "
            "Formula is locked. Scores may be presented as PATH A results. "
            "Ref: formula_governance/path_a_manager_decision_record.md"
        )
        receipt["safe_to_assert"] = [
            "BreAK CRC-001 regimen contains no checkpoint inhibitor",
            "KRAS-mutated, BRAF wild-type required for all arms",
            "Three arms: Phase 1, Arm 2A-1 (MSS), Arm 2A-2 (MSI-H)",
            "mechanism_fit scores use PATH A formula (SIGNED 2026-04-28)",
        ]
        receipt["must_not_assert"] = [
            "Any checkpoint inhibitor as part of the BreAK CRC-001 treatment regimen",
            "PATH B formula outputs — PATH B is prohibited effective 2026-04-28",
        ]

    elif output_type == "sponsor_diligence_summary":
        receipt["break_crc001_facts"] = BREAK_CRC001_FACTS
        receipt["comparator_facts"] = NCT03050814_COMPARATOR_FACTS
        receipt["safe_to_assert"] = [
            "NCT06934538 is actively recruiting as of 2025-12-19; hasResults=false",
            "Three arms registered: Phase 1, Arm 2A-1 (MSS), Arm 2A-2 (MSI-H)",
            "KRAS-mutated, BRAF wild-type required for all arms",
            "No checkpoint inhibitor in treatment regimen (ASCO 2024 TPS3635)",
            "Human cell lines HCT116 and LoVo confirmed (ASCO 2023 e14661)",
            "HT29 confirmed but carries BRAF V600E — SC-001 active conflict",
            "NCT03050814 TERMINATED for futility; HR 1.061, p=0.91",
        ]
        receipt["must_not_assert"] = [
            "n=6, 100% DCR, or DTH response data as factual baselines (B-003)",
            "HT29 antigen concordance as resolved (SC-001 active)",
            "Bevacizumab arm assignment (B-004 provisional)",
            "Any checkpoint inhibitor in the regimen",
            "Alzeeb 2024 as human efficacy evidence",
            "NCT03050814 as positive precedent",
        ]

    return receipt


# ---------------------------------------------------------------------------
# CLI — emit test receipts for all 4 required output types
# ---------------------------------------------------------------------------

def _emit_test_receipts(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_types = [
        "historical_comparator",
        "biomarker_framework",
        "moa_ranking",
        "sponsor_diligence_summary",
    ]
    for ot in output_types:
        receipt = build_brenus_receipt(output_type=ot)
        out_path = output_dir / f"test_receipt_{ot}.json"
        out_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        suppressed = receipt["brenus_guardrails"]["output_suppressed"]
        n_flags = len(receipt["brenus_guardrails"]["hard_blocks"]) + \
                  len(receipt["brenus_guardrails"]["active_conflicts"]) + \
                  len(receipt["brenus_guardrails"]["provisionals"])
        print(
            f"[{ot}] output_suppressed={suppressed} "
            f"flags_triggered={n_flags} → {out_path.name}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SLICE-003: Emit Brenus provenance receipts."
    )
    parser.add_argument(
        "--output-type",
        choices=[
            "historical_comparator",
            "biomarker_framework",
            "moa_ranking",
            "sponsor_diligence_summary",
            "antigen_mapping",
            "general",
            "all",
        ],
        default="all",
        help="Output type to generate receipt for (default: all)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("brenus_diligence/receipts/test_outputs"),
        help="Directory to write test receipts",
    )
    args = parser.parse_args()

    if args.output_type == "all":
        _emit_test_receipts(args.out_dir)
    else:
        receipt = build_brenus_receipt(output_type=args.output_type)
        out_path = args.out_dir / f"test_receipt_{args.output_type}.json"
        args.out_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
