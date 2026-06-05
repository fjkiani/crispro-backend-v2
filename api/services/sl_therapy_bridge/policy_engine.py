from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

from .models import PolicyOverlay

POLICY_ENGINE_VERSION = "v1.0"
SL_THERAPY_MAP_VERSION = "v1.1"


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
    "MBD4": [
        {
            # PRIMARY SL AXIS: BER substrate accumulation → cytidine analog sensitivity
            # Source: Ohashi et al. npj Precis Oncol 2022 (PMID 35428381)
            # Validated: in vitro isogenic KO/WT + PDX + clinical (uveal melanoma index case)
            "therapy_class": "CYTIDINE_ANALOG",
            "drugs": ["gemcitabine", "decitabine", "cytarabine"],
            "actionability": "VALIDATED",
            "route_around_targets": ["DCTD", "DCK", "RRM1", "RRM2"],
        },
        {
            # EMERGING SL AXIS: BER stress → replication stress → ATR/WEE1 checkpoint dependency
            # Mechanistic chain: MBD4-LOF → BER overload → fork stalling → ssDNA → ATR-ATRIP
            # Evidence: pathway_mechanism POSITIVE (PMID 35428381); no in vitro/in vivo receipts yet
            "therapy_class": "ATR_INHIBITOR",
            "drugs": ["ceralasertib", "elimusertib", "adavosertib"],
            "actionability": "EMERGING",
            "route_around_targets": ["ATR", "WEE1", "CHEK1"],
        },
        {
            # IO AXIS: MBD4-LOF → CpG→TpG hypermutator → high TMB → IO response
            # Evidence: clinical MIXED (case reports, not controlled trial)
            "therapy_class": "IMMUNE_CHECKPOINT_BLOCKADE",
            "drugs": ["pembrolizumab", "nivolumab"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["PD1", "PDL1"],
        },
    ],
    "CCNE1_AMP": [
        {
            "therapy_class": "CDK2_INHIBITOR",
            "drugs": ["ECI830"],
            "actionability": "HYPOTHESIS",
            "route_around_targets": ["CDK2"],
        }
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

    # fallback: preserve but keep explicit
    return "UNKNOWN"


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

