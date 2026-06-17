"""
Modality Fuser — reconciles CRISPR dependency with pharmacologic and literature
evidence to produce overall evidence levels and recommendation tiers.

Doctrine:
  1. CRISPR alone cannot move an axis from "mechanistic candidate" to "negative"
     if pharmacologic and clinical modalities have not been examined.
  2. Compound-level sensitivity in the absence of CRISPR dependency = "compound-
     level vulnerability without genetic dependency" (synthetic sickness, not
     necessarily lethality).
  3. The cytidine-analog axis is the gold-standard pattern; everything is graded
     relative to it.

Recommendation tiers (from the spec):
  - "Validated SL therapeutic lever":  multiple modalities positive
  - "Strong candidate dependency axis": CRISPR + compound screens + mechanism
  - "Mechanistic candidate only":       expression + mechanism, no CRISPR/compound
  - "Not supported / negative":         flat or conflicting, or MSI confounded
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

from .models import (
    CandidateAxis,
    EvidenceMatrix,
    EvidenceRow,
    Modality,
    ModalityAgreementReport,
    ModalityEvidence,
    ModalityStatus,
)
from .replication_stress import RSScore, rs_is_high, rs_is_moderate_or_higher

# RS-sensitive axes: ONLY these two can be modulated by RS score
_RS_SENSITIVE_AXES = {CandidateAxis.ATR_WEE1, CandidateAxis.PKMYT1}

logger = logging.getLogger(__name__)

# KEEP IN SYNC: synthetic_lethality/v3_contract/constants.py → MATRIX_POSITIVE_TIERS
# (sl_agent package root cannot import v3_contract; duplicate frozen here.)
_MATRIX_BRIDGE_POSITIVE_TIERS = frozenset(
    {
        "Validated SL therapeutic lever",
        "Strong candidate dependency axis",
        "Mechanistic candidate only",
    }
)

_BRIDGE_DRUG_GATE_EXPLAINER = (
    "Drug bridge: `recommended_drugs` is gated by "
    "`synthetic_lethality.v3_contract.matrix.tier_allows_drug_recommendation` "
    "(tier must be in `v3_contract.constants.MATRIX_POSITIVE_TIERS`). "
    "Mechanistic plausibility in `mechanism` or prose summaries is not sufficient."
)

# ── Evidence-level scoring ────────────────────────────────────────────────────

# Weight map: how much does each modality contribute to the overall score?
_MODALITY_WEIGHTS = {
    "clinical":    4,
    "in_vivo":     3,
    "in_vitro":    2,
    "prism":       2,
    "gdsc":        2,
    "expression":  1,
    "crispr":      1,   # intentionally not dominant
}

# Default weights for auxiliary-evidence cells (stress tests, axis partners,
# falsification arms). Conservative default of 1.0 per modality per locked
# PLAN.md decision — tier flip works at any weight ≥ 0.5 because n_positive
# alone clears the Strong threshold (≥ 3) under existing rubric.
_AUXILIARY_MODALITY_WEIGHTS = {
    Modality.STRESS_TEST:       1.0,
    Modality.AXIS_PARTNER:      1.0,
    Modality.FALSIFICATION_ARM: 1.0,
}

_STATUS_SCORES = {
    ModalityStatus.POSITIVE:   1.0,
    ModalityStatus.MIXED:      0.4,
    ModalityStatus.NEGATIVE:  -0.5,
    ModalityStatus.CONFOUNDED: 0.0,
    ModalityStatus.MISSING:    0.0,
}


def _weighted_score(row: EvidenceRow) -> float:
    """Weighted score across the 7 standard modalities PLUS the auxiliary cells.

    Auxiliary cells (stress_test / axis_partner / falsification_arm) ride on
    `row.auxiliary_evidence` and are scored with the same status-score map,
    using `_AUXILIARY_MODALITY_WEIGHTS` keyed by modality enum (default 1.0).
    """
    total = 0.0
    for mod_name, weight in _MODALITY_WEIGHTS.items():
        cell = row.cells().get(mod_name)
        if cell:
            total += weight * _STATUS_SCORES.get(cell.status, 0.0)
    for aux in row.auxiliary_evidence:
        weight = _AUXILIARY_MODALITY_WEIGHTS.get(aux.modality, 1.0)
        total += weight * _STATUS_SCORES.get(aux.status, 0.0)
    return total


def _n_positive_modalities_with_aux(row: EvidenceRow) -> int:
    """Total POSITIVE cell count across standard modalities + auxiliary list.

    Matches the same definition `row.positive_modalities()` uses for the
    standard 7 cells, extended with a parallel pass over auxiliary_evidence.
    """
    n = len(row.positive_modalities())
    for aux in row.auxiliary_evidence:
        if aux.status == ModalityStatus.POSITIVE:
            n += 1
    return n


def _assign_evidence_level(score: float, n_positive: int) -> str:
    if n_positive >= 3 and score >= 6:
        return "High"
    elif n_positive >= 2 and score >= 3:
        return "Moderate"
    elif score > 0:
        return "Mechanistic-only"
    else:
        return "Negative"


def _assign_recommendation_tier_meta(
    row: EvidenceRow,
    score: float,
    n_positive: int,
    rs_score: Optional[RSScore] = None,
) -> Tuple[str, str, str]:
    """
    Apply the 4-tier recommendation logic from the spec guardrails.
    Returns (tier, rule_id, detail) for wire consistency with interpretation + drug bridge.

    RS modulation is applied AFTER the base logic for ATR/WEE1 and PKMYT1 only.
    Constraints:
      - RS can NEVER promote directly to Validated.
      - RS can only promote Mechanistic → Strong, and ONLY when CRISPR or pharma
        evidence already exists. RS alone is not sufficient for promotion.
      - MBD4 alone gives RS=low (0.05). Cannot promote.
    """
    cells = row.cells()

    crispr_pos = cells["crispr"].status == ModalityStatus.POSITIVE
    crispr_neg = cells["crispr"].status == ModalityStatus.NEGATIVE
    crispr_miss = cells["crispr"].status == ModalityStatus.MISSING

    pharma_pos = (
        cells["prism"].status == ModalityStatus.POSITIVE
        or cells["gdsc"].status == ModalityStatus.POSITIVE
    )
    pharma_miss = (
        cells["prism"].status == ModalityStatus.MISSING
        and cells["gdsc"].status == ModalityStatus.MISSING
    )

    strong_clinical = (
        cells["clinical"].status == ModalityStatus.POSITIVE
        or cells["in_vivo"].status == ModalityStatus.POSITIVE
    )

    def _status_snapshot() -> str:
        parts = []
        for k in ("crispr", "prism", "gdsc", "expression", "in_vitro", "clinical", "in_vivo"):
            c = cells[k]
            parts.append(f"{k}={c.status.value}")
        return ", ".join(parts)

    detail_prefix = (
        f"n_positive_modalities={n_positive} (only ModalityStatus.POSITIVE counts; "
        f"MISSING/MIXED/NEGATIVE do not). weighted_modality_score={score:.2f}. "
        f"{_status_snapshot()}."
    )

    if strong_clinical and n_positive >= 3:
        return (
            "Validated SL therapeutic lever",
            "base_validated_strong_clinical_n_pos_ge_3",
            f"{detail_prefix} Branch: strong_clinical and n_positive≥3.",
        )

    if (crispr_pos or pharma_pos) and n_positive >= 2 and not crispr_neg:
        return (
            "Strong candidate dependency axis",
            "base_strong_crispr_or_pharma_multi_positive",
            f"{detail_prefix} Branch: (crispr_pos or pharma_pos) and n_positive≥2 and not crispr_neg.",
        )

    if pharma_pos and (crispr_neg or crispr_miss) and cells["expression"].status in (
        ModalityStatus.POSITIVE,
        ModalityStatus.MIXED,
    ):
        base_tier = "Mechanistic candidate only"
        rule_id = "base_mechanistic_pharma_pos_with_expression_crispr_neg_or_miss"
    elif (
        cells["expression"].status == ModalityStatus.POSITIVE
        and not pharma_pos
        and not crispr_pos
    ):
        base_tier = "Mechanistic candidate only"
        rule_id = "base_mechanistic_expression_only_no_crispr_pharma_pos"
    elif crispr_neg and pharma_miss:
        base_tier = "Mechanistic candidate only"
        rule_id = "base_guardrail_crispr_negative_pharma_unexamined"
    elif n_positive == 0 and score <= 0:
        base_tier = "Not supported / negative"
        rule_id = "base_zero_positive_modalities_and_non_positive_weighted_score"
    else:
        base_tier = "Mechanistic candidate only"
        rule_id = "base_fallback_mechanistic_candidate_else_branch"

    base_detail = f"{detail_prefix} Applied rule_id={rule_id} → base_tier={base_tier}."

    # ── Manuscript-claim escalation (additive, runs before RS modulation) ───
    # Locked decision (PLAN.md):
    #   If manuscript_claim_type == "primary_new_candidate_axis"
    #     AND auxiliary_stress_test_count() >= 3
    #     AND base_tier not in (Strong, Validated),
    #   THEN escalate to Strong candidate dependency axis with a typed rule id.
    # This makes the manuscript_claim_type field load-bearing rather than
    # decorative. It is a typed fallback for the case where the row carries
    # author-curated stress-test confirmation that the standard 7-modality
    # rubric cannot see (because stress tests are on auxiliary_evidence, not
    # the standard cells dict).
    manuscript_escalated = False
    if (
        row.manuscript_claim_type == "primary_new_candidate_axis"
        and row.auxiliary_stress_test_count() >= 3
        and base_tier not in (
            "Validated SL therapeutic lever",
            "Strong candidate dependency axis",
        )
    ):
        base_tier = "Strong candidate dependency axis"
        rule_id = "manuscript_primary_candidate_with_stress_test_confirmation"
        base_detail += (
            f" Manuscript escalation: manuscript_claim_type="
            f"'primary_new_candidate_axis' + auxiliary_stress_test_count="
            f"{row.auxiliary_stress_test_count()} → promote to Strong "
            f"candidate dependency axis."
        )
        manuscript_escalated = True

    if (
        rs_score is not None
        and row.axis in _RS_SENSITIVE_AXES
        and base_tier == "Mechanistic candidate only"
    ):
        has_independent_evidence = crispr_pos or pharma_pos
        if rs_is_high(rs_score) and has_independent_evidence:
            return (
                "Strong candidate dependency axis",
                "rs_high_promote_mechanistic_to_strong_atr_pkmyt",
                base_detail
                + " RS modulation: high replication stress + independent CRISPR/pharmacologic screen evidence → promote to Strong.",
            )
        base_detail += (
            f" RS modulation (ATR_WEE1/PKMYT1): no promotion — "
            f"rs_high={rs_is_high(rs_score)}, has_independent_crispr_or_pharma={has_independent_evidence}."
        )

    return (base_tier, rule_id, base_detail)


def _assign_recommendation_tier(
    row: EvidenceRow,
    score: float,
    n_positive: int,
    rs_score: Optional[RSScore] = None,
) -> str:
    return _assign_recommendation_tier_meta(row, score, n_positive, rs_score)[0]


def _mechanistic_hypothesis_note(row: EvidenceRow) -> str:
    parts = [
        "Differentiation: `mechanism` and narrative `summary` fields describe biology or literature; "
        "they do not imply ModalityStatus.POSITIVE unless the corresponding modality cell is `positive`."
    ]
    iv = row.in_vitro
    if iv.summary and iv.status == ModalityStatus.MISSING:
        parts.append(
            "`in_vitro.summary` may read as mechanistically plausible while status is `missing` — "
            "it does not increment n_positive_modalities."
        )
    return " ".join(parts)


def _crispr_pharma_agreement(row: EvidenceRow) -> str:
    cells = row.cells()
    crispr_status = cells["crispr"].status
    pharma_positive = (
        cells["prism"].status == ModalityStatus.POSITIVE
        or cells["gdsc"].status == ModalityStatus.POSITIVE
    )
    pharma_negative = (
        cells["prism"].status == ModalityStatus.NEGATIVE
        and cells["gdsc"].status == ModalityStatus.NEGATIVE
    )
    pharma_missing = (
        cells["prism"].status == ModalityStatus.MISSING
        and cells["gdsc"].status == ModalityStatus.MISSING
    )

    if pharma_missing or crispr_status == ModalityStatus.MISSING:
        return "insufficient_data"
    if crispr_status == ModalityStatus.POSITIVE and pharma_positive:
        return "agree_positive"
    if crispr_status == ModalityStatus.NEGATIVE and pharma_negative:
        return "agree_negative"
    if crispr_status == ModalityStatus.NEGATIVE and pharma_positive:
        return "disagree_crispr_neg_pharma_pos"
    if crispr_status == ModalityStatus.POSITIVE and pharma_negative:
        return "disagree_crispr_pos_pharma_neg"
    return "insufficient_data"


def fuse_matrix(
    matrix: EvidenceMatrix,
    rs_score: Optional[RSScore] = None,
) -> EvidenceMatrix:
    """
    Compute overall_evidence_level, recommendation_tier, and
    crispr_pharmacologic_agreement for every row in the matrix.

    rs_score: Optional RSScore. When provided, used to modulate tier assignment
    for ATR/WEE1 and PKMYT1 axes only (Mechanistic → Strong with high RS + evidence).
    Returns the updated matrix (in-place mutation + return).
    """
    for row in matrix.rows:
        score = _weighted_score(row)
        n_pos = _n_positive_modalities_with_aux(row)
        tier, rule_id, rule_detail = _assign_recommendation_tier_meta(
            row, score, n_pos, rs_score
        )

        row.overall_evidence_level = _assign_evidence_level(score, n_pos)
        row.recommendation_tier = tier
        row.tier_fusion_rule_id = rule_id
        row.tier_fusion_rule_detail = rule_detail
        row.bridge_recommended_drugs_policy = (
            "eligible_matrix_positive_tier"
            if tier in _MATRIX_BRIDGE_POSITIVE_TIERS
            else "excluded_negative_tier"
        )
        row.mechanistic_hypothesis_note = _mechanistic_hypothesis_note(row)
        row.crispr_pharmacologic_agreement = _crispr_pharma_agreement(row)
        row.interpretation = _build_interpretation(row, rs_score)

    return matrix


def _format_aux_line(aux: ModalityEvidence) -> str:
    """One compact line per auxiliary-evidence cell for interpretation rendering.

    Output shape (one line, no trailing period):
      <prefix>: n=<n_mut>/<n_wt>, Δ=<delta>, p=<p>, d=<d>

    where <prefix> is a short human label derived from `aux.summary[:60]` if no
    structured label is available. Numbers are formatted defensively: None →
    "n/a", small p-values → scientific notation, others → 3 decimals.
    """
    def _fmt_num(x, sig=3) -> str:
        if x is None:
            return "n/a"
        if isinstance(x, float):
            if abs(x) < 1e-4 and x != 0.0:
                return f"{x:.2e}"
            return f"{x:.{sig}f}"
        return str(x)

    # Build a substantive label. Receipt summaries use the convention
    #   "<Category> — <descriptor>. <rationale>. <result>."
    # so we want the *descriptor* after the em-dash, not the bare category.
    # If no em-dash is present, fall back to the leading sentence; if no
    # summary at all, use the modality enum value.
    if aux.summary:
        if " — " in aux.summary:
            head, tail = aux.summary.split(" — ", 1)
            # descriptor is whatever sits before the first period in `tail`
            descriptor = tail.split(".", 1)[0].strip()
            label = f"{head.strip()} — {descriptor}" if descriptor else head.strip()
        else:
            label = aux.summary.split(".", 1)[0].split(",", 1)[0].strip()
        if len(label) > 100:
            label = label[:97] + "..."
    else:
        label = aux.modality.value

    parts = [label]
    n_m = aux.n_mut if aux.n_mut is not None else "?"
    n_w = aux.n_wt if aux.n_wt is not None else "?"
    parts.append(f"n={n_m}/{n_w}")
    if aux.delta_ln_ic50 is not None:
        parts.append(f"Δln_IC50={_fmt_num(aux.delta_ln_ic50)}")
    elif aux.delta_dep is not None:
        parts.append(f"Δdep={_fmt_num(aux.delta_dep)}")
    if aux.p_value is not None:
        parts.append(f"p={_fmt_num(aux.p_value)}")
    if aux.effect_size is not None:
        parts.append(f"d={_fmt_num(aux.effect_size)}")
    return parts[0] + ": " + ", ".join(parts[1:])


def _build_manuscript_primary_candidate_interpretation(row: EvidenceRow) -> str:
    """Tier C rendering — full evidence chain for a manuscript primary-new-candidate axis.

    Per locked PLAN.md: when manuscript_claim_type == 'primary_new_candidate_axis',
    the interpretation MUST explicitly render:
      (a) the GDSC2 primary endpoint with units (LN_IC50, AUC, Z_SCORE)
      (b) all 4 stress tests with n/Δ/p/d
      (c) the PARP1 falsification arm with n/p — explicitly, the
          "why we are NOT recommending PARP inhibitors" framing
      (d) the WEE1 axis-partner with honest sub-threshold status

    This string is the artifact the tumor board reads, so it cannot collapse
    the receipt into a one-liner.
    """
    cells = row.cells()
    tier = row.recommendation_tier or "Unknown"
    lines: List[str] = []

    # Header line — tier + rule id are already on the row for debugging,
    # but tumor board needs the labelled tier and an explicit framing.
    lines.append(
        f"{row.axis_label}: {tier} (manuscript-confirmed primary new candidate axis)."
    )

    # (a) GDSC2 primary endpoint
    gdsc = cells["gdsc"]
    if gdsc.status == ModalityStatus.POSITIVE and gdsc.drug_screen_dataset:
        primary_parts = [
            f"Primary endpoint ({gdsc.drug_screen_dataset}, "
            f"{gdsc.metric or 'LN_IC50'})"
        ]
        if gdsc.n_mut is not None and gdsc.n_wt is not None:
            primary_parts.append(f"n={gdsc.n_mut}/{gdsc.n_wt}")
        if gdsc.delta_ln_ic50 is not None:
            primary_parts.append(f"Δln_IC50={gdsc.delta_ln_ic50:.3f}")
        if gdsc.delta_auc is not None:
            primary_parts.append(f"ΔAUC={gdsc.delta_auc:.3f}")
        if gdsc.p_value is not None:
            primary_parts.append(f"p={gdsc.p_value:.4f}")
        if gdsc.effect_size is not None:
            primary_parts.append(f"d={gdsc.effect_size:.3f}")
        lines.append(primary_parts[0] + ": " + ", ".join(primary_parts[1:]) + ".")

    # (b) Stress tests, (c) falsification arm, (d) axis partner — render all
    # auxiliary cells in their stored order, with section labels per modality
    # category. PARP1 falsification line carries the explicit "NOT recommending
    # PARP inhibitors" framing required by user directive.
    stress_cells = [
        aux for aux in row.auxiliary_evidence
        if aux.modality == Modality.STRESS_TEST
    ]
    axis_partner_cells = [
        aux for aux in row.auxiliary_evidence
        if aux.modality == Modality.AXIS_PARTNER
    ]
    falsification_cells = [
        aux for aux in row.auxiliary_evidence
        if aux.modality == Modality.FALSIFICATION_ARM
    ]

    if stress_cells:
        n_pos_st = sum(1 for c in stress_cells if c.status == ModalityStatus.POSITIVE)
        lines.append(
            f"Stress tests ({n_pos_st}/{len(stress_cells)} positive):"
        )
        for st in stress_cells:
            lines.append(f"  - {_format_aux_line(st)}")

    if axis_partner_cells:
        lines.append("Axis-partner confirmation:")
        for ap in axis_partner_cells:
            # Honest sub-threshold framing: include the status label so a
            # reader sees MIXED/p=0.074 rather than treating it as confirmed.
            lines.append(
                f"  - {_format_aux_line(ap)} [status={ap.status.value}]"
            )

    if falsification_cells:
        # Explicit framing per user directive: this is WHY we are NOT
        # recommending PARP inhibitors on a transcriptional-upregulation basis.
        lines.append(
            "Falsification arm — why we are NOT recommending PARP "
            "inhibitors on a transcriptional-upregulation basis:"
        )
        for fa in falsification_cells:
            lines.append(f"  - {_format_aux_line(fa)}")

    # Closing one-liner gives the tumor board the actionable summary.
    lines.append(
        "Recommendation: prioritize the ATR/WEE1 axis (ceralasertib lead, "
        "adavosertib partner); PARP inhibitor selection cannot rest on "
        "MBD4-LOF-driven PARP1 transcriptional upregulation because that "
        "mechanism is falsified by the data above."
    )

    return "\n".join(lines)


def _build_interpretation(row: EvidenceRow, rs_score: Optional[RSScore] = None) -> str:
    """
    Generate a clean, user-facing interpretation statement for one axis.

    Rules:
    - Never embed tier_fusion_rule_detail or tier_fusion_rule_id here — those fields
      already exist on the row for debugging. Duplicating them into interpretation
      causes raw engine internals to appear verbatim in the UI.
    - Never embed _BRIDGE_DRUG_GATE_EXPLAINER — that is internal policy text.
    - Keep copy concise: tier label + key evidence signal + epistemic caveat where needed.

    Special branch (locked PLAN.md decision, Tier C):
      When manuscript_claim_type == "primary_new_candidate_axis", render the
      full evidence chain (primary endpoint with units + all stress tests +
      falsification arm with the explicit "why we are NOT recommending
      PARP inhibitors" framing + axis partner with sub-threshold status).
      This is the artifact a tumor board reads.
    """
    # Tier C: manuscript primary-new-candidate axes get the full evidence chain.
    # Returns early — the tier label, stress tests, falsification arm, and axis
    # partner are all rendered in one cohesive block.
    if row.manuscript_claim_type == "primary_new_candidate_axis":
        return _build_manuscript_primary_candidate_interpretation(row)

    # Tier C parallel: falsified_mechanism rows render the manuscript-attached
    # falsification narrative verbatim (e.g., the PARP row points the reader
    # to ceralasertib and names which standard-of-care drugs are disqualified).
    # Guarded on the narrative also being non-None so any future
    # falsified_mechanism row without a narrative attached falls through to
    # the generic branch without a crash.
    if (
        row.manuscript_claim_type == "falsified_mechanism"
        and row.falsification_narrative
    ):
        tier = row.recommendation_tier or "Mechanistic candidate only"
        return (
            f"{row.axis_label}: {tier} (manuscript-falsified). "
            f"{row.falsification_narrative}"
        )

    cells = row.cells()
    crispr_cell = cells["crispr"]
    crispr_neg = crispr_cell.status == ModalityStatus.NEGATIVE
    pharma_pos = (
        cells["prism"].status == ModalityStatus.POSITIVE
        or cells["gdsc"].status == ModalityStatus.POSITIVE
    )
    pharma_missing = (
        cells["prism"].status == ModalityStatus.MISSING
        and cells["gdsc"].status == ModalityStatus.MISSING
    )
    tier = row.recommendation_tier or "Unknown"

    rs_atr_note = ""
    if rs_score is not None and row.axis in _RS_SENSITIVE_AXES:
        rs_atr_note = (
            " RS promotion requires base tier Mechanistic + high RS score"
            " + at least one POSITIVE CRISPR or pharmacologic screen modality."
        )

    # ── Not supported / negative ─────────────────────────────────────────────
    if tier == "Not supported / negative":
        if crispr_neg and not pharma_pos:
            dep_msg = (
                f"flat (\u0394dep={crispr_cell.delta_dep:+.2f})"
                if crispr_cell.delta_dep is not None
                else "negative"
            )
            return (
                f"CRISPR dependency is {dep_msg} and pharmacologic screens show no"
                f" sensitization. No evidence supports this axis for {row.axis_label}."
                f"{rs_atr_note}"
            )
        if crispr_cell.status == ModalityStatus.MISSING and not pharma_missing and not pharma_pos:
            prs, gds = cells["prism"].status.value, cells["gdsc"].status.value
            return (
                f"Pharmacologic screens examined (PRISM={prs}, GDSC={gds}) but no"
                f" sensitizing signal found. CRISPR not evaluated."
                f" No evidence supports this axis for {row.axis_label}.{rs_atr_note}"
            )
        return (
            f"No functional screen data available for {row.axis_label}."
            f" Insufficient evidence to support this axis.{rs_atr_note}"
        )

    # ── CRISPR neg, pharma positive (synthetic sickness) ────────────────────
    if crispr_neg and pharma_pos:
        return (
            f"Compound-level sensitivity detected in pharmacologic screens, but no CRISPR"
            f" genetic dependency for {row.axis_label}. May represent synthetic sickness"
            f" rather than strict synthetic lethality. Classified as Mechanistic candidate only."
        )

    # ── CRISPR missing, pharma not run (expression/mechanism-only) ──────────
    if crispr_cell.status == ModalityStatus.MISSING and pharma_missing:
        if tier == "Validated SL therapeutic lever":
            pos_mods = ", ".join(row.positive_modalities()) or "clinical, in vivo, in vitro"
            return (
                f"Validated across multiple modalities ({pos_mods})."
                f" No CRISPR or pharmacologic screen data — validation rests on"
                f" clinical, in vivo, and in vitro evidence."
            )
        if tier == "Mechanistic candidate only":
            return (
                f"Mechanistic hypothesis for {row.axis_label}."
                f" No CRISPR or pharmacologic screen data available."
                f" Tier reflects literature-derived inference only — not a functional screen result."
                f"{rs_atr_note}"
            )
        pos_mods = ", ".join(row.positive_modalities()) or "available modalities"
        return (
            f"{row.axis_label}: {tier}. Evidence from {pos_mods}."
            f" CRISPR and pharmacologic screens not evaluated.{rs_atr_note}"
        )

    # ── CRISPR neg, pharma not examined ─────────────────────────────────────
    if crispr_neg and pharma_missing:
        return (
            f"CRISPR dependency is negative for {row.axis_label}."
            f" Pharmacologic screens not evaluated."
            f" CRISPR alone cannot rule out compound-level vulnerability."
        )

    # ── Validated ────────────────────────────────────────────────────────────
    if tier == "Validated SL therapeutic lever":
        pos_mods = ", ".join(row.positive_modalities()) or "multiple modalities"
        return f"Validated SL axis. Positive evidence from: {pos_mods}."

    # ── Strong ───────────────────────────────────────────────────────────────
    if tier == "Strong candidate dependency axis":
        pos_mods = ", ".join(row.positive_modalities()) or "CRISPR and/or compound screens"
        return (
            f"Strong candidate. Positive evidence from: {pos_mods}."
            f" Warrants experimental prioritization.{rs_atr_note}"
        )

    # ── Fallback ─────────────────────────────────────────────────────────────
    n_pos = len(row.positive_modalities())
    return (
        f"{row.axis_label}: {n_pos} positive modalities."
        f" Evidence level: {row.overall_evidence_level}. Tier: {tier}.{rs_atr_note}"
    )


def build_agreement_report(matrix: EvidenceMatrix) -> List[ModalityAgreementReport]:
    """
    Build the CRISPR vs pharmacologic agreement report from the fused matrix.
    Surfaces all disagreements and flags those that change the interpretation.
    """
    reports = []
    for row in matrix.rows:
        agreement = row.crispr_pharmacologic_agreement or "insufficient_data"
        cells = row.cells()

        crispr_summ = (
            cells["crispr"].summary
            or f"Δdep={cells['crispr'].delta_dep}, p={cells['crispr'].p_value}"
            if cells["crispr"].delta_dep is not None
            else cells["crispr"].status.value
        )

        prism_summ = cells["prism"].summary or cells["prism"].status.value
        gdsc_summ  = cells["gdsc"].summary  or cells["gdsc"].status.value
        pharma_summ = f"PRISM: {prism_summ} | GDSC: {gdsc_summ}"

        # A disagreement changes interpretation when CRISPR is negative but pharma is positive
        interpretation_change = agreement == "disagree_crispr_neg_pharma_pos"

        if interpretation_change:
            conclusion = (
                "CRISPR and pharmacologic evidence disagree. A compound-level sensitivity "
                "signal is present despite no genetic dependency. This cannot be dismissed as "
                "'no effect' — classified as 'compound-level vulnerability without genetic "
                "dependency.' Functional validation recommended."
            )
        elif agreement == "agree_positive":
            conclusion = (
                "CRISPR and pharmacologic data are concordant (both positive). "
                "Strengthens SL hypothesis."
            )
        elif agreement == "agree_negative":
            conclusion = (
                "Both CRISPR and pharmacologic screens are negative. Low priority axis "
                "unless strong in vitro/in vivo literature receipts exist."
            )
        elif agreement == "disagree_crispr_pos_pharma_neg":
            conclusion = (
                "CRISPR shows dependency but compound screens are flat. May reflect "
                "genetic essentiality without druggable pharmacology, or assay mismatch. "
                "Prioritize in vitro drug testing."
            )
        else:
            conclusion = (
                "Insufficient data to compare modalities. Pharmacologic interrogation needed "
                "before drawing any conclusions about this axis."
            )

        reports.append(ModalityAgreementReport(
            axis_label=row.axis_label,
            agreement_category=agreement,
            crispr_summary=crispr_summ,
            pharmacologic_summary=pharma_summ,
            interpretation_change=interpretation_change,
            conclusion=conclusion,
        ))

    return reports


def build_updated_narrative(
    gene: str,
    cancer_type: Optional[str],
    matrix: EvidenceMatrix,
    guardrails: List[str],
) -> str:
    """
    Build a tumor-board-grade narrative that explicitly references all modalities.
    Never says "CRISPR is negative therefore no vulnerability."
    """
    lines = []
    lines.append(f"=== MULTI-MODAL EVIDENCE NARRATIVE: {gene} ===")
    if cancer_type:
        lines.append(f"Context: {cancer_type}")
    lines.append("")

    # Gold standard first
    cal_row = matrix.get_row(CandidateAxis.CYTIDINE_ANALOGS)
    if cal_row:
        lines.append("── CALIBRATION GOLD STANDARD: Cytidine Analogs ──")
        lines.append(
            f"Evidence level: {cal_row.overall_evidence_level}  |  "
            f"Tier: {cal_row.recommendation_tier}"
        )
        lines.append(
            f"Positive modalities: {', '.join(cal_row.positive_modalities()) or 'none yet evaluated'}"
        )
        if cal_row.interpretation:
            lines.append(cal_row.interpretation)
        lines.append("")

    # All other axes
    lines.append("── CANDIDATE AXES ──")
    for row in matrix.rows:
        if row.axis == CandidateAxis.CYTIDINE_ANALOGS:
            continue
        lines.append(f"\n{row.axis_label}")
        lines.append(f"  Evidence: {row.overall_evidence_level}  |  Tier: {row.recommendation_tier}")
        missing = row.missing_modalities()
        if missing:
            lines.append(f"  Missing modalities (not yet interrogated): {', '.join(missing)}")
        lines.append(f"  CRISPR ↔ Pharmacologic agreement: {row.crispr_pharmacologic_agreement}")
        if row.interpretation:
            lines.append(f"  {row.interpretation}")

    if guardrails:
        lines.append("\n── GUARDRAILS APPLIED ──")
        for g in guardrails:
            lines.append(f"  ⚠ {g}")

    lines.append("\n── DOCTRINE REMINDER ──")
    lines.append(
        "CRISPR dependency is one axis of evidence. A negative CRISPR result does NOT "
        "mean no vulnerability exists, especially when pharmacologic or clinical data "
        "have not been fully interrogated."
    )

    return "\n".join(lines)
