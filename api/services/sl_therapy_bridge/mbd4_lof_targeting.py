"""
MBD4-LOF Targeting (RUO) — base-excision-repair-defective state -> axis targeting.

Deterministic, non-ML. Reads the versioned MBD4-LOF SL evidence pack
(api/contracts/mbd4_sl/mbd4_sl_evidence.json) as the single source of truth
shared byte-identically with crispro-backend-v3.

Anchor: github.com/fjkiani/Synthetic-Lethality :: 00-mbd4-manuscript/mbd4_parp_response
Data: DepMap 24Q2, GDSC2 (release 8.5), published isogenic (Chabot et al. 2022).

Scientific spine (see evidence pack) — each axis carries its EARNED tier, not a
blanket cap (this is the key difference from the HGSOC CN-armor pack):

  GOLD_STANDARD_SL_RUO  cytidine analogs (gemcitabine/cytarabine): causal isogenic
                        MBD4-KO + rescue (~10x sensitisation). Calibration axis.
  PRECLINICAL_INVITRO_RUO  ATR inhibition (ceralasertib): MBD4 True-LOF lines are
                        significantly more sensitive (LN_IC50 Δ=-0.73, p=0.021,
                        d=-0.50), signal survives 4 orthogonal confound stress
                        tests (MSI-H purge, TP53 strat, leave-one-out, lineage).
                        In-vitro drug-response — NOT a clinical efficacy claim.
  MECHANISTIC_CANDIDATE_RUO  WEE1 inhibition (adavosertib): directional but
                        non-significant (Δ=-0.51, p=0.074). Candidate only.
  BIOMARKER_SELECTION_RUO  PARP inhibition: NOT an MBD4-specific SL target. The
                        transcriptional PARP1-upregulation mechanism is FALSIFIED
                        (p=0.605). PARP1 EXPRESSION (genetically independent of
                        MBD4) is retained as a patient-selection biomarker only.

Honest negatives locked in the pack (prevent over-claiming):
  * PARP1 transcriptional upregulation in MBD4-LOF: FALSIFIED (p=0.605).
  * Genome-wide CRISPR dependency scan: null after FDR (0/17453). The MBD4-LOF
    vulnerability is a DRUG-RESPONSE phenotype (ATRi), not a genetic dependency.

RUO — Research Use Only. Not cleared for clinical decision-making.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

MBD4_LOF_TARGETING_VERSION = "v1.0"
RUO_DISCLAIMER = "Research Use Only. Not cleared for clinical decision-making."

_CONTRACT = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "mbd4_sl"
    / "mbd4_sl_evidence.json"
)

# Archetype token
MBD4_LOF_BER_DEFECTIVE = "MBD4_LOF_BER_DEFECTIVE"

# The tier ladder, weakest -> strongest. Any drug-efficacy axis is capped at
# MAX_DRUG_EFFICACY_TIER unless it earns the causal isogenic gold standard.
TIER_LADDER = [
    "FALSIFIED",
    "MECHANISTIC_CANDIDATE_RUO",
    "HYPOTHESIS",
    "BIOMARKER_SELECTION_RUO",
    "PRECLINICAL_INVITRO_RUO",
    "GOLD_STANDARD_SL_RUO",
]
MAX_DRUG_EFFICACY_TIER = "PRECLINICAL_INVITRO_RUO"
GOLD_STANDARD_TIER = "GOLD_STANDARD_SL_RUO"

# PARP is NEVER an MBD4-specific SL target — its partner is PARP1 expression,
# never MBD4 status. Enforced by tests and by axis_targets_for_archetype().
PARP_AXIS = "parp_biomarker_selection"
PARP_SL_PARTNER = "PARP1_EXPRESSION_HIGH"


def _tier_rank(tier: str) -> int:
    try:
        return TIER_LADDER.index(tier)
    except ValueError:
        return -1


@lru_cache(maxsize=1)
def load_evidence_pack() -> Dict[str, Any]:
    """Load the versioned MBD4-LOF SL evidence pack (shared contract)."""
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
                if isinstance(m, str) and _norm_gene(m) == g:
                    return True
    germ = profile.get("germline") or {}
    if isinstance(germ, dict):
        for m in germ.get("mutations") or []:
            if isinstance(m, dict) and _norm_gene(m.get("gene")) == g:
                return True
    return False


def _mbd4_lof(profile: Dict[str, Any]) -> bool:
    """
    Detect an MBD4 loss-of-function state from auditable fields.

    Accepts: explicit LikelyLoF flags, an MBD4 LoF/hypermutator token, or an
    MBD4 mutation annotated as LoF/truncating/deleterious. A bare MBD4 missense
    of unknown significance does NOT qualify (conservative — mirrors the
    manuscript's True-LOF definition).
    """
    # explicit boolean/flags
    for k in ("mbd4_lof", "mbd4_likely_lof", "MBD4_LOF", "mbd4_deficient"):
        v = profile.get(k)
        if isinstance(v, bool) and v:
            return True
        if isinstance(v, str) and v.strip().lower() in ("lof", "true", "yes", "deficient", "likelylof"):
            return True
    # alteration tokens
    for t in profile.get("alterations", []) or []:
        if str(t).strip().upper() in ("MBD4_LOF", "MBD4 LOF", "MBD4_LIKELYLOF", "MBD4_HYPERMUTATOR"):
            return True
    # MBD4 mutation annotated as LoF-class
    for key in ("somatic_mutations", "mutations", "variant_genes", "germline_mutations"):
        arr = profile.get(key) or []
        if isinstance(arr, list):
            for m in arr:
                if isinstance(m, dict) and _norm_gene(m.get("gene")) == "MBD4":
                    cls = str(
                        m.get("effect") or m.get("consequence") or m.get("classification")
                        or m.get("variant_class") or ""
                    ).strip().lower()
                    lof_flag = m.get("likely_lof")
                    if isinstance(lof_flag, bool) and lof_flag:
                        return True
                    if any(tok in cls for tok in (
                        "lof", "loss", "truncat", "frameshift", "nonsense",
                        "stop_gain", "stopgain", "splice", "deleterious",
                    )):
                        return True
    return False


def classify_archetype(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deterministic MBD4-LOF archetype classification from the patient's molecular
    state. Independent of (and additive to) the HGSOC CN-armor archetype — a
    tumor can be BER-defective without being a CN-armor case and vice versa.

    Returns dict with archetype token, evidence, and RUO note. No efficacy claim.
    """
    lof = _mbd4_lof(profile)
    reasons: List[str] = []
    if lof:
        reasons.append("MBD4 loss-of-function (LikelyLoF / truncating / hypermutator)")

    archetype = MBD4_LOF_BER_DEFECTIVE if lof else "NOT_MBD4_LOF"

    pack = load_evidence_pack()
    arch_def = pack.get("archetype", {}) if archetype == MBD4_LOF_BER_DEFECTIVE else {}
    return {
        "archetype": archetype,
        "classified_from": reasons or ["no MBD4 loss-of-function signal"],
        "up_weight_axes": arch_def.get("up_weight_axes", []),
        "down_weight_axes": arch_def.get("down_weight_axes", []),
        "biomarker_only_axes": arch_def.get("biomarker_only_axes", []),
        "definition": arch_def.get("definition"),
        "framework_version": pack.get("framework_version"),
        "mbd4_lof_targeting_version": MBD4_LOF_TARGETING_VERSION,
        "ruo": True,
        "ruo_disclaimer": RUO_DISCLAIMER,
        "note": (
            "MBD4-LOF is a BER-defective molecular state. ATR dependency is a "
            "preclinical in-vitro drug-response finding; cytidine SL is causal "
            "(isogenic). PARP is a SELECTION biomarker (PARP1 expression), never "
            "an MBD4-specific SL target (transcriptional mechanism falsified)."
        ),
    }


@lru_cache(maxsize=1)
def _axis_map() -> List[Dict[str, Any]]:
    return load_evidence_pack().get("drug_axes", [])


def _guard_tier(axis: str, tier: str, sl_partner: str) -> str:
    """
    Enforce the framework's honesty guardrails on any axis tier we surface:

      * The PARP axis can never claim MBD4 as its SL partner and can never
        exceed BIOMARKER_SELECTION_RUO (it is a selection biomarker, not SL).
      * Any drug-efficacy axis is capped at MAX_DRUG_EFFICACY_TIER unless it
        earns the causal isogenic GOLD_STANDARD_SL_RUO.
    """
    if axis == PARP_AXIS:
        return "BIOMARKER_SELECTION_RUO"
    if tier == GOLD_STANDARD_TIER:
        return GOLD_STANDARD_TIER
    if _tier_rank(tier) > _tier_rank(MAX_DRUG_EFFICACY_TIER):
        return MAX_DRUG_EFFICACY_TIER
    return tier


def axis_targets_for_archetype(archetype: str) -> List[Dict[str, Any]]:
    """
    Return the SL-indicated axis drug entries for the MBD4-LOF archetype, each at
    its own EARNED tier. PARP is returned as a biomarker-selection axis (partner =
    PARP1 expression), never as an MBD4-SL target. Never an efficacy label.
    """
    if archetype != MBD4_LOF_BER_DEFECTIVE:
        return []
    out: List[Dict[str, Any]] = []
    for m in _axis_map():
        axis = m.get("axis")
        tier = _guard_tier(axis, m.get("tier", "HYPOTHESIS"), m.get("sl_partner", ""))
        is_parp = axis == PARP_AXIS
        out.append({
            "axis": axis,
            "therapy_class": m["therapy_class"],
            "drugs": list(m.get("drugs", [])),
            "actionability_tier": tier,
            "moa": m.get("moa"),
            "sl_partner": PARP_SL_PARTNER if is_parp else m.get("sl_partner"),
            "citations": list(m.get("citations", [])),
            "rationale": m.get("rationale"),
            # PARP is selection-only; the others are SL-mechanism axes at their
            # earned in-vitro / gold-standard tier. Nothing is a clinical efficacy claim.
            "label_scope": "BIOMARKER_SELECTION_ONLY" if is_parp else "SL_MECHANISM_EVIDENCE",
            "is_mbd4_sl_target": (not is_parp),
            "efficacy_claim": False,
            "ruo": True,
        })
    return out


def moa_for_therapy_class(therapy_class: str) -> Optional[str]:
    """Look up a curated MoA string for a therapy class from the MBD4 axis map."""
    tc = str(therapy_class or "").strip().upper()
    for m in _axis_map():
        if str(m.get("therapy_class", "")).upper() == tc:
            return m.get("moa")
    fallback = {
        "ATR_INHIBITOR": "ATR inhibition disables the replication-stress checkpoint; in BER-defective (MBD4-LOF) cells the resulting fork collapse is lethal.",
        "WEE1_INHIBITOR": "WEE1 inhibition abrogates the G2/M checkpoint, forcing replication-stressed MBD4-LOF cells into premature mitosis.",
        "CYTIDINE_ANALOG": "Cytidine analogs incorporate into DNA; without functional MBD4-dependent BER, the lesions cause lethal replication fork collapse (causal, isogenic).",
        "PARP_INHIBITOR": "PARP inhibition traps PARP on DNA; sensitivity tracks PARP1 EXPRESSION (a selection biomarker), NOT MBD4 status (MBD4-specific mechanism falsified).",
    }
    return fallback.get(tc)
