from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

from .models import PolicyOverlay

POLICY_ENGINE_VERSION = "v1.1"
SL_THERAPY_MAP_VERSION = "v1.2"


# Curated, versioned (non-ML) initial bridge map.
# Keys are vulnerability genes (or auditable alteration tokens like CCNE1_AMP).
SL_THERAPY_MAP: Dict[str, List[Dict[str, Any]]] = {
    "BRCA1": [
        {
            "therapy_class": "PARP_INHIBITOR",
            "drugs": ["olaparib", "niraparib", "rucaparib", "talazoparib"],
            "actionability": "VALIDATED",
            "route_around_targets": ["PARP1"],
        },
        {
            # GAP-8 FIX: BRCA1-deficient tumors are platinum-sensitive via HR deficiency.
            "therapy_class": "PLATINUM",
            "drugs": ["carboplatin", "cisplatin"],
            "actionability": "VALIDATED",
            "route_around_targets": ["HR_PATHWAY"],
        },
        {
            # GAP-8 FIX: BRCA1 protects stalled replication forks; ATRi exploits this.
            "therapy_class": "ATR_INHIBITOR",
            "drugs": ["ceralasertib", "elimusertib"],
            "actionability": "EMERGING",
            "route_around_targets": ["ATR"],
        },
    ],
    "BRCA2": [
        {
            "therapy_class": "PARP_INHIBITOR",
            "drugs": ["olaparib", "niraparib", "rucaparib", "talazoparib"],
            "actionability": "VALIDATED",
            "route_around_targets": ["PARP1"],
        },
        {
            # GAP-8 FIX: BRCA2-deficient tumors are platinum-sensitive via HR deficiency.
            "therapy_class": "PLATINUM",
            "drugs": ["carboplatin", "cisplatin"],
            "actionability": "VALIDATED",
            "route_around_targets": ["HR_PATHWAY"],
        },
    ],
    "ATM": [
        {
            "therapy_class": "ATR_INHIBITOR",
            "drugs": ["ceralasertib", "elimusertib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["ATR"],
        }
    ],
    "ARID1A": [
        {
            "therapy_class": "EZH2_INHIBITOR",
            "drugs": ["tazemetostat"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["EZH2"],
        }
    ],
    "SMARCA4": [
        {
            "therapy_class": "SMARCA2_INHIBITOR",
            "drugs": ["FHD-909"],
            "actionability": "PRECLINICAL_ONLY",
            "route_around_targets": ["SMARCA2"],
        }
    ],
    "CCNE1_AMP": [
        # Armor-targeting axes for the HR-proficient / CCNE1-amplified archetype.
        # ALL HYPOTHESIS tier: no authorized drug-response cohort (EGA is CN-only).
        # Mechanism + literature grounded (see contracts/armor_targeting).
        {
            "therapy_class": "CDK2_INHIBITOR",
            "drugs": ["BLU-222", "ECI830", "dinaciclib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["CDK2"],
            "moa": "CDK2 inhibition removes the CCNE1/CDK2 proliferative dependency and impairs CDK2-mediated collapsed-fork HR repair in CCNE1-amplified HGSOC.",
            "armor_axis": "ccne1_cdk2_axis",
        },
        {
            "therapy_class": "WEE1_INHIBITOR",
            "drugs": ["adavosertib", "azenosertib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["WEE1"],
            "moa": "WEE1 inhibition abrogates the G2/M checkpoint, forcing replication-stressed CCNE1-high cells into mitotic catastrophe.",
            "armor_axis": "wee1_g2m_checkpoint",
        },
        {
            "therapy_class": "ATR_INHIBITOR",
            "drugs": ["ceralasertib", "berzosertib", "elimusertib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["ATR"],
            "moa": "ATR inhibition disables the replication-stress checkpoint a replication-stress-tolerant, HR-proficient genome relies on, causing fork collapse and double-strand breaks.",
            "armor_axis": "atr_replication_stress",
        },
        {
            "therapy_class": "CHK1_INHIBITOR",
            "drugs": ["SRA737", "prexasertib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["CHEK1"],
            "moa": "CHK1 inhibition disables the intra-S/G2 checkpoint, converting endogenous replication stress in CCNE1-high tumors into lethal DNA damage.",
            "armor_axis": "chk1_replication_checkpoint",
        },
        {
            "therapy_class": "PKMYT1_INHIBITOR",
            "drugs": ["lunresertib"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["PKMYT1"],
            "moa": "PKMYT1 inhibition drives CCNE1-amplified cells into premature, catastrophic mitosis (synthetic lethal with CCNE1 amplification).",
            "armor_axis": "pkmyt1_mitotic_checkpoint",
        },
    ],
}


def _norm_gene(g: Any) -> str:
    return str(g or "").strip().upper()


def _norm_drug_name(name: Any) -> str:
    # stable internal normalizer
    s = str(name or "").strip().lower()
    return "".join(ch for ch in s if ch.isalnum())


def _profile_has_gene_mutation(profile: Dict[str, Any], gene: str) -> bool:
    g = _norm_gene(gene)
    for key in ("somatic_mutations", "mutations", "variant_genes"):
        arr = profile.get(key) or []
        if not isinstance(arr, list):
            continue
        for m in arr:
            if not isinstance(m, dict):
                continue
            if _norm_gene(m.get("gene")) == g:
                return True
    # germline nested
    germline = profile.get("germline") or {}
    if isinstance(germline, dict):
        gmut = germline.get("mutations") or []
        if isinstance(gmut, list):
            for m in gmut:
                if isinstance(m, dict) and _norm_gene(m.get("gene")) == g:
                    return True
    return False


def _infer_therapy_class(drug_name: str, drug_obj: Optional[Dict[str, Any]] = None) -> str:
    # Prefer explicit therapy_class if present.
    if isinstance(drug_obj, dict):
        tc = drug_obj.get("therapy_class")
        if isinstance(tc, str) and tc.strip():
            return tc.strip().upper()

    dn = _norm_drug_name(drug_name)

    # EGFR TKIs (false positive trap when KRAS-mut)
    if dn in ("erlotinib", "gefitinib", "osimertinib", "afatinib", "dacomitinib"):
        return "EGFR_TKI_CLASS"

    # mTOR / PI3K axis (feedback-loop trap in PTEN-null)
    if dn in ("everolimus", "temsirolimus", "sirolimus", "buparlisib", "bkm120", "alpelisib"):
        return "MTOR_PI3K_CLASS"

    # PARP inhibitors
    if dn in ("olaparib", "niraparib", "rucaparib", "talazoparib"):
        return "PARP_INHIBITOR"

    # Platinum (DNA crosslinkers) — HR-dependent efficacy
    if dn in ("carboplatin", "cisplatin", "oxaliplatin"):
        return "PLATINUM"

    # Armor-targeting replication-stress / checkpoint classes
    if dn in ("ceralasertib", "berzosertib", "elimusertib", "gartisertib", "camonsertib"):
        return "ATR_INHIBITOR"
    if dn in ("adavosertib", "azenosertib", "znc3", "zn_c3", "debio0123"):
        return "WEE1_INHIBITOR"
    if dn in ("prexasertib", "sra737", "rabusertib", "srainc"):
        return "CHK1_INHIBITOR"
    if dn in ("blu222", "eci830", "dinaciclib", "pf07104091", "thz531"):
        return "CDK2_INHIBITOR"
    if dn in ("lunresertib", "rp6306"):
        return "PKMYT1_INHIBITOR"

    # Cytidine analogs (MBD4-LOF gold-standard synthetic lethality)
    if dn in ("gemcitabine", "cytarabine", "ara_c", "arac", "decitabine", "azacitidine"):
        return "CYTIDINE_ANALOG"

    # fallback: preserve but keep explicit
    return "UNKNOWN"


# Therapy classes whose efficacy depends on an HR-deficient (platinum-tractable)
# genome. In the HR-proficient / CCNE1-amplified armor archetype these are
# mechanistically disfavored (a competent HR machine repairs the damage they make).
_HR_DEPENDENT_CLASSES = {"PLATINUM", "PARP_INHIBITOR"}


def _armor_archetype(profile: Dict[str, Any]) -> Optional[str]:
    """Thin wrapper around the armor classifier; returns the archetype token or None.

    Imported lazily to avoid any import cycle at module load.
    """
    try:
        from .armor_targeting import classify_archetype
    except Exception:
        return None
    try:
        return classify_archetype(profile or {}).get("archetype")
    except Exception:
        return None


# MBD4-LOF axis classes that the BER-defective archetype up-weights (RUO).
# ATR is a preclinical in-vitro drug-response finding; cytidine SL is causal
# (isogenic). Neither is a clinical efficacy claim.
_MBD4_LOF_UP_CLASSES = {"ATR_INHIBITOR", "CYTIDINE_ANALOG"}


def _is_mbd4_lof(profile: Dict[str, Any]) -> bool:
    """Thin wrapper around the MBD4-LOF classifier. Lazy import to avoid cycles."""
    try:
        from .mbd4_lof_targeting import classify_archetype, MBD4_LOF_BER_DEFECTIVE
    except Exception:
        return False
    try:
        return classify_archetype(profile or {}).get("archetype") == MBD4_LOF_BER_DEFECTIVE
    except Exception:
        return False


class SLPolicyEngine:
    """
    Deterministic, auditable policy overlay engine.
    No ML. No scoring changes. Pure post-processing.
    """

    def evaluate(
        self,
        *,
        drug_name: str,
        profile: Dict[str, Any],
        drug_obj: Optional[Dict[str, Any]] = None,
    ) -> PolicyOverlay:
        therapy_class = _infer_therapy_class(drug_name, drug_obj=drug_obj)

        # Known trap #1: KRAS-mut + EGFR TKI -> DISALLOW
        if therapy_class == "EGFR_TKI_CLASS" and _profile_has_gene_mutation(profile, "KRAS"):
            return PolicyOverlay(
                drug_name=drug_name,
                therapy_class=therapy_class,
                policy_decision="DISALLOW",
                policy_flags=["DOWNSTREAM_DRIVER_MISMATCH"],
                policy_rationale_short="KRAS is downstream of EGFR; EGFR TKIs do not suppress KRAS-driven MAPK signaling.",
                provenance={"policy_engine_version": POLICY_ENGINE_VERSION},
            )

        # Known trap #2: PTEN-null + mTOR/PI3K -> WARN
        if therapy_class == "MTOR_PI3K_CLASS" and _profile_has_gene_mutation(profile, "PTEN"):
            return PolicyOverlay(
                drug_name=drug_name,
                therapy_class=therapy_class,
                policy_decision="WARN",
                policy_flags=["FEEDBACK_LOOP_TRAP_AKT"],
                policy_rationale_short="PTEN-null tumors can reactivate AKT via feedback when mTOR/PI3K axis is inhibited.",
                provenance={"policy_engine_version": POLICY_ENGINE_VERSION},
            )

        # Known trap #3 (armor): HR-proficient / CCNE1-amplified archetype + an
        # HR-dependent agent (platinum / PARP) -> WARN + down-weight. Deterministic,
        # mirrors the KRAS+EGFR trap. RUO; not an efficacy claim. The association
        # that HR-proficient/CCNE1-amp tumors resist platinum is COHORT_VALIDATED_RUO
        # (BriTROC-1); the down-weight is the mechanism-rational consequence.
        if therapy_class in _HR_DEPENDENT_CLASSES and _armor_archetype(profile) == "HR_PROFICIENT_CCNE1_ARMOR":
            return PolicyOverlay(
                drug_name=drug_name,
                therapy_class=therapy_class,
                policy_decision="WARN",
                policy_flags=["HR_PROFICIENT_ARMOR_DOWNWEIGHT"],
                policy_rationale_short=(
                    "HR-proficient / CCNE1-amplified archetype: a competent HR machine repairs "
                    "platinum crosslinks / PARPi-induced breaks, so this agent is mechanistically "
                    "disfavored (RUO). Consider replication-stress / CCNE1-CDK2 axis (HYPOTHESIS)."
                ),
                provenance={"policy_engine_version": POLICY_ENGINE_VERSION,
                            "armor_archetype": "HR_PROFICIENT_CCNE1_ARMOR"},
            )

        # Trap #4 (MBD4-LOF): a PARP inhibitor in an MBD4-LOF (BER-defective)
        # tumor must NOT be read as an MBD4-specific synthetic-lethal target —
        # that transcriptional mechanism is FALSIFIED (p=0.605). PARP is a
        # PARP1-EXPRESSION selection biomarker only, genetically independent of
        # MBD4. Deterministic, RUO, not an efficacy claim.
        if therapy_class == "PARP_INHIBITOR" and _is_mbd4_lof(profile):
            return PolicyOverlay(
                drug_name=drug_name,
                therapy_class=therapy_class,
                policy_decision="WARN",
                policy_flags=["MBD4_LOF_PARP_NOT_SL_BIOMARKER_ONLY"],
                policy_rationale_short=(
                    "MBD4-LOF does NOT confer a PARP-specific synthetic lethality "
                    "(transcriptional PARP1-upregulation mechanism falsified, p=0.605). "
                    "Select PARP inhibitors on PARP1 EXPRESSION (an independent "
                    "biomarker), not on MBD4 status. Consider the receipt-backed "
                    "ATR / cytidine-analog axes for MBD4-LOF (RUO)."
                ),
                provenance={"policy_engine_version": POLICY_ENGINE_VERSION,
                            "mbd4_lof_archetype": "MBD4_LOF_BER_DEFECTIVE",
                            "parp_scope": "PARP1_EXPRESSION_SELECTION_BIOMARKER"},
            )

        # MBD4-LOF up-weighted axes (ATR / cytidine): surface an informational
        # PRIORITIZE flag. ATR is preclinical in-vitro drug-response; cytidine SL
        # is causal (isogenic). Still ALLOW (no efficacy claim, no scoring change).
        if therapy_class in _MBD4_LOF_UP_CLASSES and _is_mbd4_lof(profile):
            return PolicyOverlay(
                drug_name=drug_name,
                therapy_class=therapy_class,
                policy_decision="ALLOW",
                policy_flags=["MBD4_LOF_AXIS_PRIORITIZE"],
                policy_rationale_short=(
                    "MBD4-LOF (BER-defective) archetype: replication-stress / ATR "
                    "checkpoint dependency (preclinical in-vitro) and cytidine-analog "
                    "SL (causal, isogenic) are the receipt-backed axes (RUO)."
                ),
                provenance={"policy_engine_version": POLICY_ENGINE_VERSION,
                            "mbd4_lof_archetype": "MBD4_LOF_BER_DEFECTIVE"},
            )

        # Default: allow
        return PolicyOverlay(
            drug_name=drug_name,
            therapy_class=therapy_class,
            policy_decision="ALLOW",
            policy_flags=[],
            policy_rationale_short=None,
            provenance={"policy_engine_version": POLICY_ENGINE_VERSION},
        )


def engine_provenance() -> Dict[str, Any]:
    return {
        "policy_engine_version": POLICY_ENGINE_VERSION,
        "sl_therapy_map_version": SL_THERAPY_MAP_VERSION,
    }

