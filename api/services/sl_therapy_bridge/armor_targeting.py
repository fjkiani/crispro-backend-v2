"""
Armor Targeting (RUO) — HGSOC pre-treatment copy-number "armor" → axis targeting.

Deterministic, non-ML. Reads the versioned evidence pack contract
(api/contracts/armor_targeting/armor_targeting_evidence.json) as the single
source of truth shared with crispro-backend-v3.

Scientific spine (see evidence pack):
  PROVEN (earns COHORT_VALIDATED_RUO on BriTROC-1 n=98):
    low-s3 / HR-proficient / CCNE1-amplified state is associated with platinum
    resistance and worse OS, at diagnosis, before selection.
  HYPOTHESIS (never an efficacy claim from our data):
    which drug beats the armor. ATR/WEE1/CHK1/CDK2/PKMYT1 axis selection is
    mechanism- and literature-grounded, wired at HYPOTHESIS tier only.

The clonal bottleneck is real but does NOT select for an emergent armor state
(clean negative). The armor is pre-existing.

RUO — Research Use Only. Not cleared for clinical decision-making.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

ARMOR_TARGETING_VERSION = "v1.0"
RUO_DISCLAIMER = "Research Use Only. Not cleared for clinical decision-making."

_CONTRACT = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "armor_targeting"
    / "armor_targeting_evidence.json"
)

# Archetype tokens
HR_PROFICIENT_CCNE1_ARMOR = "HR_PROFICIENT_CCNE1_ARMOR"
HRD_PLATINUM_TRACTABLE = "HRD_PLATINUM_TRACTABLE"
INDETERMINATE = "INDETERMINATE"

# Drug-response armor targets can NEVER exceed this tier (enforced by tests).
MAX_ARMOR_DRUG_TIER = "HYPOTHESIS"


@lru_cache(maxsize=1)
def load_evidence_pack() -> Dict[str, Any]:
    """Load the versioned armor-targeting evidence pack (shared contract)."""
    with open(_CONTRACT) as fh:
        return json.load(fh)


def _norm_gene(g: Any) -> str:
    return str(g or "").strip().upper()


def _profile_has_gene(profile: Dict[str, Any], gene: str) -> bool:
    g = _norm_gene(gene)
    for key in ("somatic_mutations", "mutations", "variant_genes"):
        arr = profile.get(key) or []
        if isinstance(arr, list):
            for m in arr:
                if isinstance(m, dict) and _norm_gene(m.get("gene")) == g:
                    return True
    germ = profile.get("germline") or {}
    if isinstance(germ, dict):
        for m in germ.get("mutations") or []:
            if isinstance(m, dict) and _norm_gene(m.get("gene")) == g:
                return True
    return False


def _ccne1_amplified(profile: Dict[str, Any]) -> bool:
    """CCNE1 amplification from explicit CNA fields or an auditable token."""
    # explicit boolean/flags
    for k in ("ccne1_amp", "ccne1_amplified", "CCNE1_AMP"):
        v = profile.get(k)
        if isinstance(v, bool) and v:
            return True
        if isinstance(v, str) and v.strip().lower() in ("amp", "amplified", "true", "yes"):
            return True
    # CNA list of {gene, call}
    for key in ("copy_number", "cna", "cnv", "copy_number_alterations"):
        arr = profile.get(key) or []
        if isinstance(arr, list):
            for c in arr:
                if isinstance(c, dict) and _norm_gene(c.get("gene")) == "CCNE1":
                    call = str(c.get("call") or c.get("status") or "").strip().lower()
                    if call in ("amp", "amplification", "amplified", "gain_high"):
                        return True
    # alteration tokens
    for t in profile.get("alterations", []) or []:
        if str(t).strip().upper() in ("CCNE1_AMP", "CCNE1 AMPLIFICATION"):
            return True
    return False


def _hr_deficient(profile: Dict[str, Any]) -> bool:
    """HR deficiency proxy: BRCA1/2 or core HR-pathway gene loss, or explicit flags."""
    for k in ("hrd", "hrd_positive", "hr_deficient"):
        v = profile.get(k)
        if isinstance(v, bool) and v:
            return True
        if isinstance(v, str) and v.strip().lower() in ("positive", "deficient", "true", "yes", "high"):
            return True
    for gene in ("BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2", "BRIP1"):
        if _profile_has_gene(profile, gene):
            return True
    return False


def _s3_level(profile: Dict[str, Any]) -> Optional[str]:
    """Optional Macintyre s3 (HRD-axis) exposure, if supplied. LOW favors armor."""
    for k in ("s3", "hrd_axis_s3", "signature_s3"):
        v = profile.get(k)
        if isinstance(v, (int, float)):
            # discovery tertile split is cohort-specific; use a conservative midpoint proxy.
            return "LOW" if v < 0.12 else "HIGH"
        if isinstance(v, str) and v.strip().upper() in ("LOW", "HIGH"):
            return v.strip().upper()
    return None


def classify_archetype(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deterministic armor archetype classification from the patient's structural state.
    Returns dict with archetype token, evidence, and RUO note. No efficacy claim.
    """
    ccne1 = _ccne1_amplified(profile)
    hr_def = _hr_deficient(profile)
    s3 = _s3_level(profile)

    reasons: List[str] = []
    if ccne1:
        reasons.append("CCNE1 amplification (19q12)")
    if s3 == "LOW":
        reasons.append("low HRD-axis (s3) exposure")
    if s3 == "HIGH":
        reasons.append("high HRD-axis (s3) exposure")
    if hr_def:
        reasons.append("HR-deficiency signal (BRCA1/2 or core HR gene)")

    # HR-deficient dominates toward the tractable (sensitive) archetype.
    if hr_def and not ccne1:
        archetype = HRD_PLATINUM_TRACTABLE
    elif ccne1 or s3 == "LOW":
        # HR-proficient armor: CCNE1-amp and/or low HRD-axis, and NOT HR-deficient
        archetype = HR_PROFICIENT_CCNE1_ARMOR if not hr_def else INDETERMINATE
    else:
        archetype = INDETERMINATE

    pack = load_evidence_pack()
    arch_def = pack.get("archetypes", {}).get(archetype, {})
    return {
        "archetype": archetype,
        "classified_from": reasons or ["insufficient structural signal"],
        "up_weight_axes": arch_def.get("up_weight_axes", []),
        "down_weight_axes": arch_def.get("down_weight_axes", []),
        "rationale": arch_def.get("rationale"),
        "evidence_pack_version": pack.get("evidence_pack_version"),
        "armor_targeting_version": ARMOR_TARGETING_VERSION,
        "ruo": True,
        "ruo_disclaimer": RUO_DISCLAIMER,
        "note": (
            "Archetype is an association/structural read (PROVEN state ↔ resistance/OS). "
            "Drug-axis selection below is HYPOTHESIS only — no authorized drug-response cohort."
        ),
    }


@lru_cache(maxsize=1)
def _axis_map() -> List[Dict[str, Any]]:
    return load_evidence_pack().get("axis_drug_sl_map", [])


def axis_targets_for_archetype(archetype: str) -> List[Dict[str, Any]]:
    """
    Return the ranked SL-indicated axis drug entries for an armor archetype.
    Every entry is HYPOTHESIS tier and carries mechanism + citations, never an
    efficacy or resistant/sensitive label.
    """
    if archetype != HR_PROFICIENT_CCNE1_ARMOR:
        return []
    pack = load_evidence_pack()
    up = set(pack.get("archetypes", {}).get(archetype, {}).get("up_weight_axes", []))
    out: List[Dict[str, Any]] = []
    for m in _axis_map():
        if m.get("axis") in up:
            tier = m.get("tier", "HYPOTHESIS")
            # Hard guardrail: armor drug targets never exceed HYPOTHESIS.
            if tier != MAX_ARMOR_DRUG_TIER:
                tier = MAX_ARMOR_DRUG_TIER
            out.append({
                "axis": m["axis"],
                "therapy_class": m["therapy_class"],
                "drugs": list(m.get("drugs", [])),
                "actionability_tier": tier,
                "moa": m.get("moa"),
                "sl_partner": m.get("sl_partner"),
                "citations": list(m.get("citations", [])),
                "rationale": m.get("rationale"),
                "label_scope": "MECHANISM_HYPOTHESIS_ONLY",
                "efficacy_claim": False,
                "ruo": True,
            })
    return out


def moa_for_therapy_class(therapy_class: str) -> Optional[str]:
    """Look up a curated MoA string for a therapy class from the axis map."""
    tc = str(therapy_class or "").strip().upper()
    for m in _axis_map():
        if str(m.get("therapy_class", "")).upper() == tc:
            return m.get("moa")
    # Curated fallbacks for classes not in the armor axis map.
    fallback = {
        "PARP_INHIBITOR": "PARP inhibition traps PARP on DNA and creates single-ended breaks that require HR to repair (synthetic lethal with HR deficiency).",
        "PLATINUM": "Platinum agents form intra/inter-strand DNA crosslinks repaired by homologous recombination; efficacy depends on HR deficiency.",
        "CDK2_INHIBITOR": "CDK2 inhibition removes the CCNE1/CDK2 proliferative dependency and impairs CDK2-mediated collapsed-fork HR repair.",
        "ATR_INHIBITOR": "ATR inhibition disables the replication-stress checkpoint, causing fork collapse and double-strand breaks.",
        "WEE1_INHIBITOR": "WEE1 inhibition abrogates the G2/M checkpoint, forcing replication-stressed cells into mitotic catastrophe.",
        "CHK1_INHIBITOR": "CHK1 inhibition disables the intra-S/G2 checkpoint, converting endogenous replication stress into lethal damage.",
        "PKMYT1_INHIBITOR": "PKMYT1 inhibition drives CCNE1-amplified cells into premature, catastrophic mitosis.",
        "EZH2_INHIBITOR": "EZH2 inhibition is synthetic lethal with ARID1A loss via SWI/SNF–PRC2 antagonism.",
        "SMARCA2_INHIBITOR": "SMARCA2 (BRM) inhibition is synthetic lethal with SMARCA4 (BRG1) loss.",
    }
    return fallback.get(tc)
