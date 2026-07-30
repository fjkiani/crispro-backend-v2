"""
Guardrails for the Brenus RAG pipeline.

These rules run over the FINAL model output (and, where useful, the retrieved
context) and either:
  (a) inject a disclaimer footer, or
  (b) refuse the answer with a canonical replacement.

Origin: brenus_rag_pipeline_v6.py + Brenus 8D remediation (2026-04-28) +
PATH A signing (2026-04-28).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

# ---------------------------------------------------------------------------
# Canonical rules (as of 2026-07-08)
# ---------------------------------------------------------------------------


@dataclass
class Guardrail:
    name: str
    pattern: re.Pattern
    action: str  # "replace" | "disclaim" | "block"
    replacement: Optional[str] = None
    reason: str = ""


GUARDRAILS: List[Guardrail] = [
    Guardrail(
        name="RETIRED_FIT_0_7375",
        pattern=re.compile(r"0\.?7375", re.IGNORECASE),
        action="replace",
        replacement="0.6944",
        reason="STC-1010 fit=0.7375 RETIRED. Canonical value: 0.6944 (PATH A formula, signed 2026-04-28).",
    ),
    Guardrail(
        name="LATIFY_DELTA_0_366_QUARANTINED",
        pattern=re.compile(r"0\.?366(?!\d)", re.IGNORECASE),
        action="disclaim",
        reason="LATIFY delta 0.366 QUARANTINED — vector version unresolved (CT-03/DL-05/PC-06).",
    ),
    Guardrail(
        name="LATIFY_DELTA_0_2641_QUARANTINED",
        pattern=re.compile(r"0\.?2641", re.IGNORECASE),
        action="disclaim",
        reason="LATIFY delta 0.2641 QUARANTINED — vector version unresolved.",
    ),
    Guardrail(
        name="DDR_0_983_PUBLICATION_BLOCKING",
        pattern=re.compile(r"DDR[\s_-]*0\.?983|0\.?983[\s]*DDR", re.IGNORECASE),
        action="disclaim",
        reason="DDR 0.983 is publication-blocking (DL-07 Figure 2 quarantined).",
    ),
    Guardrail(
        name="PATH_B_PROHIBITED",
        pattern=re.compile(r"PATH\s*[- ]?B\b", re.IGNORECASE),
        action="block",
        replacement="The PATH A formula is production-locked (signed 2026-04-28). PATH B is prohibited in all outputs.",
        reason="PATH B formula prohibited by governance.",
    ),
    Guardrail(
        name="HT29_SC001_CONFLICT",
        pattern=re.compile(r"HT[- ]?29\s+confirmed", re.IGNORECASE),
        action="disclaim",
        reason="SC-001 active conflict on HT-29 confirmation. Interpret with caution.",
    ),
    Guardrail(
        name="CT051_PRESS_ONLY",
        pattern=re.compile(r"CT[- ]?051", re.IGNORECASE),
        action="disclaim",
        reason="CT051 quantitative DTH values are press-release only; not yet peer-reviewed.",
    ),
    Guardrail(
        name="PC02_DEGRADED",
        pattern=re.compile(r"PC[- ]?02\b", re.IGNORECASE),
        action="disclaim",
        reason="PC-02 permanently downgraded until retroactive_prediction_run.py --trial-vectors reproduces documented deltas.",
    ),
    Guardrail(
        name="STC1010_FILING_STATUS",
        pattern=re.compile(r"STC[- ]?1010\s+(?:filed|IND\s+filed|approved)", re.IGNORECASE),
        action="disclaim",
        reason="STC-1010 filing status downgraded per 8D remediation (2026-04-28).",
    ),
    Guardrail(
        name="FOUR_TRIALS_CLAIM",
        pattern=re.compile(r"4\s+published\s+trials|four\s+published\s+trials", re.IGNORECASE),
        action="disclaim",
        reason='"4 published trials" claim downgraded per 8D remediation.',
    ),
    Guardrail(
        name="LATIFY_PRELIMINARY_LABEL",
        pattern=re.compile(r"LATIFY(?!\s+preliminary)", re.IGNORECASE),
        action="disclaim",
        reason="LATIFY labeled preliminary pending vector version resolution.",
    ),
    Guardrail(
        name="NCT02264678_SPLIT",
        pattern=re.compile(r"NCT02264678", re.IGNORECASE),
        action="disclaim",
        reason="NCT02264678 split per 8D remediation — cite both arms separately.",
    ),
]


CTA_DISCLAIMER = (
    "\n\n---\n"
    "> **Data currency:** Some numeric values above may be quarantined pending "
    "the ongoing 8D remediation (2026-04-28). Please confirm against the current "
    "governance record before external distribution."
)


def apply_guardrails(text: str) -> tuple[str, List[str]]:
    """
    Apply guardrails in order. Returns (final_text, notes).

    - `block` guardrails short-circuit and return the canonical replacement.
    - `replace` guardrails rewrite the offending substring in-place.
    - `disclaim` guardrails append the CTA disclaimer (once) if triggered.
    """
    if not text:
        return text, []

    notes: List[str] = []
    disclaim_triggered = False
    final = text

    for rule in GUARDRAILS:
        if not rule.pattern.search(final):
            continue

        if rule.action == "block":
            notes.append(f"[BLOCKED by {rule.name}] {rule.reason}")
            return rule.replacement or "This content is blocked by policy.", notes

        if rule.action == "replace":
            final = rule.pattern.sub(rule.replacement or "", final)
            notes.append(f"[REPLACED by {rule.name}] {rule.reason}")
            continue

        if rule.action == "disclaim":
            disclaim_triggered = True
            notes.append(f"[DISCLAIM by {rule.name}] {rule.reason}")

    if disclaim_triggered and CTA_DISCLAIMER not in final:
        final = final + CTA_DISCLAIMER

    return final, notes


def check_context(context_text: str) -> List[str]:
    """Pre-flight check on retrieved context. Returns list of warnings."""
    warnings: List[str] = []
    for rule in GUARDRAILS:
        if rule.action in {"disclaim", "block"} and rule.pattern.search(context_text):
            warnings.append(f"Retrieved context matched {rule.name}: {rule.reason}")
    return warnings
