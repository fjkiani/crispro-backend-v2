"""
MBD4 Minimal Rule Engine (RUO)
=============================

This module encodes a **tiny, receipt-backed** 3-axis decision rule for patients
with MBD4 loss-of-function (LOF).

Receipts (PMIDs):
- Axis A (Cytidine analog synthetic lethality; gemcitabine/cytarabine): PMID 36323843
- Axis B (MBD4 hypermutator phenotype → PD-1 benefit in metastatic uveal melanoma): PMID 35863105
- Axis C (RNF144A ubiquitinates PARP1; RNF144A-low + PARP1-high → olaparib sensitivity): PMID 29212245

Research Use Only (RUO):
- This rule is a mechanistic routing heuristic, not a clinical guideline.
- It should be used for hypothesis generation, trial arm routing, and dossier drafting.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple


# ── Minimal controlled vocab ────────────────────────────────────────────────────

MBD4_LOF_STATUSES = frozenset({"GERMLINE_LOF", "SOMATIC_BIALLELIC_LOF"})
EXPR_LEVELS = frozenset({"LOW", "NORMAL", "HIGH"})


@dataclass(frozen=True)
class MBD4RuleResult:
    """Machine-readable output contract for downstream display + logging."""

    flags: List[str]
    recommendations: List[str]
    provenance: Dict[str, Any]


def mbd4_recommendations(
    mbd4_status: str,
    parp1_expression: str,
    rnf144a_expression: str,
    prior_gemcitabine_mtd: bool,
    prior_cytarabine_mtd: bool,
    io_eligible: bool,
    *,
    tumor_type: Optional[str] = None,
) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """
    Return (flags, recs, provenance) for the minimal MBD4 3-axis rule.

    Axis A — Cytidine analog synthetic lethality (primary)
      IF MBD4 is LOF and no prior gemcitabine/cytarabine at MTD → recommend cytidine analog window.

    Axis B — Immune checkpoint (parallel)
      IF Axis A fired and patient is IO-eligible → prioritize PD-1/PD-L1 ICI (hypermutator).

    Axis C — PARP (experimental branch)
      IF Axis A fired AND PARP1=HIGH AND RNF144A=LOW → label PARPi as experimental N-of-1 (RUO).

    Notes:
    - We intentionally require Axis A to fire before B/C to keep the rule small and conservative.
    - Expression inputs are categorical (LOW/NORMAL/HIGH) to make the simulation deterministic.
    """

    flags: List[str] = []
    recs: List[str] = []

    mbd4_status_norm = (mbd4_status or "").strip().upper()
    parp1_norm = (parp1_expression or "").strip().upper()
    rnf144a_norm = (rnf144a_expression or "").strip().upper()

    if parp1_norm and parp1_norm not in EXPR_LEVELS:
        raise ValueError(f"Invalid parp1_expression={parp1_expression!r}. Expected one of {sorted(EXPR_LEVELS)}")
    if rnf144a_norm and rnf144a_norm not in EXPR_LEVELS:
        raise ValueError(
            f"Invalid rnf144a_expression={rnf144a_expression!r}. Expected one of {sorted(EXPR_LEVELS)}"
        )

    provenance: Dict[str, Any] = {
        "ruo": True,
        "engine": "mbd4_minimal_rule_v1",
        "inputs": {
            "tumor_type": tumor_type,
            "mbd4_status": mbd4_status_norm,
            "parp1_expression": parp1_norm,
            "rnf144a_expression": rnf144a_norm,
            "prior_gemcitabine_mtd": bool(prior_gemcitabine_mtd),
            "prior_cytarabine_mtd": bool(prior_cytarabine_mtd),
            "io_eligible": bool(io_eligible),
        },
        "receipts": {
            "axis_A_cytidine_SL_pmid": "36323843",
            "axis_B_io_benefit_pmid": "35863105",
            "axis_C_rnf144a_parp1_pmid": "29212245",
        },
        "axes_fired": {"A": False, "B": False, "C": False},
        "notes": [],
    }

    # ── Gate: MBD4 deficiency ───────────────────────────────────────────────────
    if mbd4_status_norm in MBD4_LOF_STATUSES:
        flags.append("MBD4_DEFICIENT")
    else:
        # WT or unknown: do not mis-flag
        return flags, recs, provenance

    # ── Axis A: Cytidine analog synthetic lethality (primary) ──────────────────
    if not (prior_gemcitabine_mtd or prior_cytarabine_mtd):
        flags.append("MBD4_CYTIDINE_SL")
        provenance["axes_fired"]["A"] = True
        recs.append(
            "Cytidine analog synthetic-lethal window: gemcitabine or cytarabine (primary) "
            "[PMID:36323843] (RUO mechanistic routing)"
        )
    else:
        provenance["notes"].append("Axis A not fired: prior gemcitabine/cytarabine at MTD present.")

    # ── Axis B: IO (parallel; tied to A for minimal conservative rule) ─────────
    if provenance["axes_fired"]["A"]:
        if io_eligible:
            flags.append("MBD4_HYPERMUTATOR_IO")
            provenance["axes_fired"]["B"] = True
            recs.append(
                "PD-1 / PD-L1 ICI co-priority (MBD4 hypermutator phenotype; exceptional responses in metastatic UM) "
                "[PMID:35863105] (RUO mechanistic routing)"
            )
        else:
            provenance["notes"].append("Axis B not fired: io_eligible=False.")

    # ── Axis C: PARP (experimental; tied to A for minimal rule) ─────────────────
    if provenance["axes_fired"]["A"] and parp1_norm == "HIGH" and rnf144a_norm == "LOW":
        flags.append("MBD4_PARP_EXPERIMENTAL")
        provenance["axes_fired"]["C"] = True
        recs.append(
            "PARPi experimental branch: consider olaparib as N-of-1 only (PARP1 high + RNF144A low; BRCA-WT sensitization shown) "
            "[PMID:29212245] (RUO; not SoC)"
        )

    return flags, recs, provenance


def mbd4_recommendations_result(
    **kwargs: Any,
) -> MBD4RuleResult:
    """Convenience wrapper returning a typed result object."""

    flags, recs, prov = mbd4_recommendations(**kwargs)
    return MBD4RuleResult(flags=flags, recommendations=recs, provenance=prov)


def mbd4_rule_result_to_dict(result: MBD4RuleResult) -> Dict[str, Any]:
    """Serialize dataclass result to dict for JSON/logging."""

    return asdict(result)

