"""Evidence-matrix gating: axis normalization, tiers, pair→axis, combinatorial overrides."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from ..models import DrugRecommendation

from .constants import (
    MATRIX_POSITIVE_TIERS,
    MECHANISTIC_CANDIDATE_ONLY,
    NEGATIVE_TIER,
    STRONG_CANDIDATE_DEPENDENCY_AXIS,
    VALIDATED_SL_THERAPEUTIC_LEVER,
    _MULTIMODAL_TIER_TO_V2,
)


def normalize_axis_key(raw: Any) -> str:
    """
    Canonicalize evidence_matrix row axis keys so pair lookups match row keys
    (enum name vs value, casing) without changing engine semantics.
    """
    ax = raw
    if isinstance(ax, dict):
        ax = ax.get("value", ax.get("axis", ""))
    s = str(ax or "").strip()
    if not s:
        return ""
    sl = s.lower().replace(" ", "_")
    if sl.startswith("candidateaxis."):
        sl = sl.split(".", 1)[-1]
    try:
        from ..v3.multimodal.models import CandidateAxis

        for e in CandidateAxis:
            if sl == e.value:
                return e.value
            if sl == e.name.lower():
                return e.value
    except Exception:
        pass
    return sl


def tier_is_negative(tier: Optional[str]) -> bool:
    """True if recommendation_tier is a matrix-negative verdict (wire may vary spacing/casing)."""
    if tier is None:
        return False
    t = " ".join(str(tier).strip().split())
    if not t:
        return False
    tl = t.lower()
    if tl == NEGATIVE_TIER.lower():
        return True
    # Extended matrix strings (e.g. "Not supported / negative axis …") must still gate.
    if tl.startswith("not supported / negative"):
        return True
    collapsed = " ".join(tl.replace(" / ", " ").replace("/", " ").split())
    if collapsed == "not supported negative":
        return True
    if collapsed.startswith("not supported negative "):
        return True
    if tl == "negative":
        return True
    return False


def multimodal_tier_to_v2(tier: Optional[str]) -> Tuple[float, str]:
    if not tier:
        return (0.0, "")
    return _MULTIMODAL_TIER_TO_V2.get(tier, (0.0, ""))


def row_axis_key(row: Dict[str, Any]) -> str:
    return normalize_axis_key(row.get("axis"))


def matrix_axis_tiers(evidence_matrix: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for row in evidence_matrix.get("rows") or []:
        k = row_axis_key(row)
        if k:
            out[k] = row.get("recommendation_tier") or "Unknown"
    return out


def matrix_rows_by_axis(evidence_matrix: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Axis key → full matrix row dict (for mechanism / interpretation / label)."""
    out: Dict[str, Dict[str, Any]] = {}
    for row in evidence_matrix.get("rows") or []:
        k = row_axis_key(row)
        if k:
            out[k] = row if isinstance(row, dict) else {}
    return out


def pair_matrix_tier(axis_key: str, axis_tiers: Dict[str, str]) -> str:
    """
    Fuser dictatorship: tier for this pair comes only from the matching matrix axis.
    Never fall back to `custom` when the pair maps to parp_inhibitors (etc.) — that
    leaked positive tiers past a negative PARP row.
    """
    ak = normalize_axis_key(axis_key)
    if ak == "custom":
        return axis_tiers.get("custom", "Unknown")
    return axis_tiers.get(ak, "Unknown")


def rationale_from_matrix_row(
    row: Dict[str, Any],
    axis_key: str,
    eff_tier: str,
    ev_tier_str: str,
    override_rationale: Optional[str],
) -> List[str]:
    """Rationale bullets: matrix mechanism + interpretation only; v2 tier lives on DrugRecommendation fields."""
    mech = (row.get("mechanism") or "").strip()
    interp = (row.get("interpretation") or "").strip()
    label = (row.get("axis_label") or "").strip() or axis_key
    lines: List[str] = []
    if mech:
        lines.append(mech)
    if interp and interp != mech:
        lines.append(interp)
    if not lines:
        lines.append(
            f"Evidence matrix axis `{label}` (`{axis_key}`): no mechanism/interpretation text on row."
        )
    if override_rationale:
        lines.append(f"Combinatorial override (matrix): {override_rationale}")
    return lines


def infer_matrix_axis_from_drug(drug: DrugRecommendation) -> str:
    """
    Recover matrix axis for post-filter when upstream omitted matrix_axis (legacy / stale wire).
    Uses same heuristics as pair_candidate_axis.
    """
    mapped = axis_from_drug_class(drug.drug_class)
    if mapped:
        return normalize_axis_key(mapped)
    dc_l = drug_class_string(drug.drug_class).lower()
    tp = (drug.target_pathway or "").lower().replace(" / ", " ")
    drug_name = (drug.drug_name or "").lower()
    mech = (drug.mechanism or "").lower()
    blob = f"{dc_l} {tp} {drug_name} {mech}"
    if "parp" in blob:
        return "parp_inhibitors"
    if "wrn" in blob or "werner" in blob:
        return "wrn"
    if "pkmyt1" in blob:
        return "pkmyt1"
    if any(x in blob for x in ("atr", "wee1", "chk1", "atm")):
        return "atr_wee1"
    if any(x in blob for x in ("immuno", "pd-1", "pd-l1", "ctla", "checkpoint")):
        return "immunotherapy"
    if any(
        x in blob
        for x in (
            "gemcitabine",
            "cytarabine",
            "decitabine",
            "azacitidine",
            "antimetabolite",
            "cytidine",
            "capecitabine",
            "fluorouracil",
            "5-fu",
            "pemetrexed",
        )
    ):
        return "cytidine_analogs"
    return "custom"


def matrix_negative_blocks_drug(
    drug: DrugRecommendation,
    axis_tiers: Dict[str, str],
) -> bool:
    """True if this drug should be dropped (negative axis, no combinatorial override)."""
    ax = normalize_axis_key(drug.matrix_axis or "")
    if not ax:
        ax = infer_matrix_axis_from_drug(drug)
    if not tier_is_negative(axis_tiers.get(ax)):
        return False
    return not bool(drug.override_reason)


def all_evidence_matrix_rows_negative(evidence_matrix: Dict[str, Any]) -> bool:
    """True when every row with a resolvable axis is matrix-negative (defense vs custom-axis leaks)."""
    rows = [r for r in (evidence_matrix.get("rows") or []) if isinstance(r, dict) and row_axis_key(r)]
    if not rows:
        return False
    return all(tier_is_negative((r.get("recommendation_tier") or "").strip() or None) for r in rows)


def drug_class_string(dc_raw: Any) -> str:
    if hasattr(dc_raw, "value"):
        return str(dc_raw.value)
    return str(dc_raw or "")


def axis_from_drug_class(dc_raw: Any) -> Optional[str]:
    """Map v3 DrugClass enum / string → matrix CandidateAxis key."""
    dc_l = drug_class_string(dc_raw).lower()
    if "parp" in dc_l:
        return "parp_inhibitors"
    if "immunotherapy" in dc_l:
        return "immunotherapy"
    if "antimetabolite" in dc_l:
        return "cytidine_analogs"
    if any(x in dc_l for x in ("atr inhibitor", "wee1 inhibitor", "chk1 inhibitor", "atm inhibitor")):
        return "atr_wee1"
    if "kinase inhibitor" in dc_l:
        return None  # disambiguate via targets / name
    return None


def pair_candidate_axis(pair: Dict[str, Any]) -> str:
    """Map gene–drug pair → evidence-matrix CandidateAxis value (str)."""
    ext = pair.get("external_evidence") or {}
    dc_raw = pair.get("drug_class")
    mapped = axis_from_drug_class(dc_raw)
    if mapped:
        return normalize_axis_key(mapped)

    dc_l = drug_class_string(dc_raw).lower()
    targets = " ".join(ext.get("primary_targets") or []).lower()
    drug_name = (pair.get("drug_name") or "").lower()
    moa = (ext.get("mechanism_of_action") or "").lower()
    blob = f"{dc_l} {targets} {drug_name} {moa}"

    if "parp" in blob:
        return "parp_inhibitors"
    if "wrn" in blob or "werner" in blob:
        return "wrn"
    if "pkmyt1" in blob:
        return "pkmyt1"
    if any(x in blob for x in ("atr", "wee1", "chk1", "atm")):
        return "atr_wee1"
    if any(x in blob for x in ("immuno", "pd-1", "pd-l1", "ctla", "checkpoint")):
        return "immunotherapy"
    if any(
        x in blob
        for x in (
            "gemcitabine",
            "cytarabine",
            "decitabine",
            "azacitidine",
            "antimetabolite",
            "cytidine",
            "capecitabine",
            "fluorouracil",
            "5-fu",
            "pemetrexed",
        )
    ):
        return "cytidine_analogs"
    return "custom"


def pair_target_tokens(pair: Dict[str, Any]) -> Set[str]:
    ext = pair.get("external_evidence") or {}
    toks: Set[str] = set()
    for t in ext.get("primary_targets") or []:
        toks.add(str(t).upper())
    moa = (ext.get("mechanism_of_action") or "").upper()
    for w in ("ATR", "WEE1", "CHK1", "PARP", "WRN", "PKMYT1", "PD-1", "PDL1", "PD-L1", "CTLA4"):
        if w.replace("-", "") in moa.replace("-", ""):
            toks.add(w.replace("-", ""))
    dc = str(pair.get("drug_class") or "").upper()
    if "PARP" in dc:
        toks.add("PARP")
    if "ATR" in dc:
        toks.add("ATR")
    if "WEE1" in dc:
        toks.add("WEE1")
    return toks


def combinatorial_override(
    axis_key: str,
    tier: str,
    combo_vulns: List[Dict[str, Any]],
    pair: Dict[str, Any],
) -> Optional[Tuple[str, str]]:
    """If negative axis tier is overridden by matrix combinatorial vulnerability, return (rationale, combined_tier)."""
    if not tier_is_negative(tier):
        return None
    tokens = pair_target_tokens(pair)
    for cv in combo_vulns or []:
        ct = cv.get("combined_tier") or ""
        if ct not in MATRIX_POSITIVE_TIERS:
            continue
        b_targets = {str(t).upper() for t in (cv.get("pathway_b_targets") or [])}
        if not b_targets:
            continue
        rationale = cv.get("rationale") or (
            "Combinatorial vulnerability (matrix): auditable override of negative axis tier."
        )
        if tokens & b_targets:
            return (rationale, ct)
        if normalize_axis_key(axis_key) == "atr_wee1" and b_targets & {"ATR", "WEE1", "CHK1", "CHK2"}:
            return (rationale, ct)
    return None


def tier_allows_drug_recommendation(tier: str) -> bool:
    return tier in MATRIX_POSITIVE_TIERS


def tier_is_validated_sl_lever(tier: Optional[str]) -> bool:
    return (tier or "").strip() == VALIDATED_SL_THERAPEUTIC_LEVER


def evidence_matrix_has_validated_lever(evidence_matrix: Dict[str, Any]) -> bool:
    for row in evidence_matrix.get("rows") or []:
        if not isinstance(row, dict):
            continue
        if tier_is_validated_sl_lever(row.get("recommendation_tier")):
            return True
    return False


def drug_matrix_tier(drug: DrugRecommendation, axis_tiers: Dict[str, str]) -> str:
    ax = normalize_axis_key(drug.matrix_axis or "")
    if not ax:
        ax = infer_matrix_axis_from_drug(drug)
    return axis_tiers.get(ax, "Unknown")


def select_suggested_therapy_validated_only(
    drugs: List[DrugRecommendation],
    axis_tiers: Dict[str, str],
) -> Optional[str]:
    """First recommended drug whose matrix axis is Validated SL therapeutic lever."""
    for drug in drugs or []:
        if tier_is_validated_sl_lever(drug_matrix_tier(drug, axis_tiers)):
            name = (drug.drug_name or "").strip()
            if name:
                return name
    return None


def format_matrix_verdict_lines(evidence_matrix: Dict[str, Any]) -> str:
    lines = []
    for row in evidence_matrix.get("rows") or []:
        label = row.get("axis_label") or row_axis_key(row)
        tier = row.get("recommendation_tier") or "Unknown"
        lines.append(f"- {label}: {tier}")
    return "\n".join(lines) if lines else "(no matrix rows)"
