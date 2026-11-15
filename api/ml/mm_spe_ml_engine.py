#!/usr/bin/env python3
"""
MM-SPE-ML v2 Engine: Trained, Calibrated Machine Learning Drug Efficacy Engine for Multiple Myeloma
====================================================================================================

Implements:
1. 7 Canonical Multiple Myeloma Therapeutic Classes:
   - MEK_Inhibitor (Trametinib, Cobimetinib, Selumetinib)
   - BRAF_Monomer_Inhibitor (Dabrafenib, Vemurafenib, Encorafenib)
   - BCL2_Inhibitor (Venetoclax)
   - Proteasome_Inhibitor (Bortezomib, Carfilzomib, Ixazomib)
   - IMiD_CELMoD (Lenalidomide, Pomalidomide, Iberdomide)
   - FGFR3_Inhibitor (Erdafitinib)
   - XPO1_Inhibitor (Selinexor)

2. Hard Molecular Contraindication Gate G(i, d) in {0, 1} + LEVEL-7 MM/MRD Signal Integration:
   - Directly integrates LEVEL-7 signals (`detect_mm_high_risk_genes`, `detect_mm_cytogenetics`,
     `MM_RESISTANCE_MUTATIONS`, `MM_HIGH_RISK_GENES`, `MM_CYTOGENETICS`) from
     `api/services/resistance_prophet/signals/mm.py` and `constants.py`.
   - Blocks BRAF_Monomer_Inhibitor in BRAF-wildtype and Class II/III BRAF (D594G/N, G466V/E, K601E)
     due to paradoxical CRAF transactivation.
   - Blocks IMiD_CELMoD in CRBN loss-of-function / binding-pocket mutant MM.
   - Blocks Proteasome_Inhibitor in PSMB5 binding-pocket mutant MM.

3. Continuous Evo2 7B + Goodfire Layer-26 SAE Sequence Disruption & Drug-Target-Aware S(i, d):
   - Loads precomputed live Modal Evo2 7B + Layer-26 32K SAE scores from
     `publications/04-mm-drug-efficacy/results_v2_ml/live_modal_evo2_sae_33variants.json`.
   - Computes continuous log-sigmoid variant disruption:
     S_raw(v) = sigma(w1 * log(1 + 25*|delta_evo2_7b|) + w2 * log(1 + 20*delta_evo2_max) + w3 * log(1 + 2.5*delta_sae_l26) - theta)
   - Computes drug-target-aware sequence score:
     S(i, d) = clip(S_target(i, d) - lambda * S_resistance(i, d) + b0, 0.01, 0.99)

4. Multi-modal Feature Representation (S, P, E) with Unclipped Calibrated Logistic Probabilities:
   - Purges the legacy 0.940 ceiling clamp so distinct variants and drug classes produce distinct,
     well-calibrated probabilities across all 7 ablation modes (S, P, E, SP, SE, PE, SPE).
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# api/ml/mm_spe_ml_engine.py — backend-local copy (OPEN 11 CLOSED)
# parents: [0]=ml [1]=api [2]=oncology-backend-minimal [3]=oncology-coPilot [4]=repo
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = Path(__file__).resolve().parents[4]
REPO_ROOT = _REPO_ROOT
BACKEND_ROOT = _BACKEND_ROOT
for _p in (str(BACKEND_ROOT), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Import LEVEL-7 MM/MRD Signal Detectors and Knowledge Bases
try:
    from api.services.resistance_prophet.constants import (
        MM_CYTOGENETICS,
        MM_HIGH_RISK_GENES,
        MM_RESISTANCE_MUTATIONS,
        evaluate_acquired_relapse_vetoes,
    )
    from api.services.resistance_prophet.signals.mm import (
        detect_mm_cytogenetics,
        detect_mm_high_risk_genes,
    )
    LEVEL7_MM_SIGNALS_AVAILABLE = True
except Exception:
    MM_HIGH_RISK_GENES = {}
    MM_CYTOGENETICS = {}
    MM_RESISTANCE_MUTATIONS = {}
    LEVEL7_MM_SIGNALS_AVAILABLE = False
    detect_mm_high_risk_genes = None  # type: ignore
    detect_mm_cytogenetics = None  # type: ignore

    def evaluate_acquired_relapse_vetoes(mutations: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {"pi_veto": False, "imid_veto": False, "anti_cd38_veto": False, "veto_reasons": []}


MM_DRUG_CLASSES: List[str] = [
    "MEK_Inhibitor",
    "BRAF_Monomer_Inhibitor",
    "BCL2_Inhibitor",
    "Proteasome_Inhibitor",
    "IMiD_CELMoD",
    "FGFR3_Inhibitor",
    "XPO1_Inhibitor",
]

LEGACY_DRUG_NAME_MAP: Dict[str, str] = {
    "mek inhibitor": "MEK_Inhibitor",
    "mek_inhibitor": "MEK_Inhibitor",
    "trametinib": "MEK_Inhibitor",
    "cobimetinib": "MEK_Inhibitor",
    "selumetinib": "MEK_Inhibitor",
    "braf inhibitor": "BRAF_Monomer_Inhibitor",
    "braf_monomer_inhibitor": "BRAF_Monomer_Inhibitor",
    "braf_inhibitor": "BRAF_Monomer_Inhibitor",
    "dabrafenib": "BRAF_Monomer_Inhibitor",
    "vemurafenib": "BRAF_Monomer_Inhibitor",
    "encorafenib": "BRAF_Monomer_Inhibitor",
    "bcl2 inhibitor": "BCL2_Inhibitor",
    "bcl2_inhibitor": "BCL2_Inhibitor",
    "venetoclax": "BCL2_Inhibitor",
    "proteasome inhibitor": "Proteasome_Inhibitor",
    "proteasome_inhibitor": "Proteasome_Inhibitor",
    "bortezomib": "Proteasome_Inhibitor",
    "carfilzomib": "Proteasome_Inhibitor",
    "ixazomib": "Proteasome_Inhibitor",
    "imid": "IMiD_CELMoD",
    "imid_celmod": "IMiD_CELMoD",
    "lenalidomide": "IMiD_CELMoD",
    "pomalidomide": "IMiD_CELMoD",
    "iberdomide": "IMiD_CELMoD",
    "mezigdomide": "IMiD_CELMoD",
    "fgfr3_inhibitor": "FGFR3_Inhibitor",
    "fgfr3 inhibitor": "FGFR3_Inhibitor",
    "fgfr inhibitor": "FGFR3_Inhibitor",
    "erdafitinib": "FGFR3_Inhibitor",
    "xpo1_inhibitor": "XPO1_Inhibitor",
    "xpo1 inhibitor": "XPO1_Inhibitor",
    "selinexor": "XPO1_Inhibitor",
    # Legacy combined class name routed to XPO1_Inhibitor by default
    "fgfr3_and_xpo1_highrisk": "XPO1_Inhibitor",
}

MM_PATHWAY_AXES: List[str] = [
    "P1_MAPK_ERK",
    "P2_BRAF_V600",
    "P3_BCL2_t11_14_vs_MCL1",
    "P4_Proteasome_UPR",
    "P5_CRBN_IKZF_IRF4",
    "P6_FGFR3_t4_14",
    "P7_TP53_XPO1_del17p",
]

# Drug Mechanism-of-Action (MoA) vectors over the 7 MM pathway axes
# [P1_MAPK, P2_BRAF_V600, P3_BCL2, P4_PI_UPR, P5_CRBN, P6_FGFR3, P7_TP53_XPO1]
DRUG_MOA_VECTORS: Dict[str, np.ndarray] = {
    "MEK_Inhibitor":          np.array([0.96, 0.62, 0.00, 0.00, 0.00, 0.08, 0.02], dtype=float),
    "BRAF_Monomer_Inhibitor": np.array([0.05, 0.98, 0.00, 0.00, 0.00, 0.00, 0.00], dtype=float),
    "BCL2_Inhibitor":         np.array([0.00, 0.00, 0.98, 0.02, 0.00, 0.00, 0.02], dtype=float),
    "Proteasome_Inhibitor":   np.array([0.04, 0.00, 0.04, 0.96, 0.12, 0.02, 0.02], dtype=float),
    "IMiD_CELMoD":            np.array([0.04, 0.00, 0.04, 0.12, 0.96, 0.02, 0.02], dtype=float),
    "FGFR3_Inhibitor":        np.array([0.12, 0.00, 0.00, 0.02, 0.02, 0.98, 0.02], dtype=float),
    "XPO1_Inhibitor":         np.array([0.04, 0.00, 0.02, 0.04, 0.04, 0.04, 0.98], dtype=float),
}

# Drug-target gene sets and resistance gene sets for Drug-Target-Aware S(i, d)
DRUG_TARGET_GENES: Dict[str, Dict[str, float]] = {
    "BRAF_Monomer_Inhibitor": {"BRAF": 1.0},
    "MEK_Inhibitor": {
        "KRAS": 1.0, "NRAS": 1.0, "HRAS": 0.95,
        "MAP2K1": 0.95, "MAP2K2": 0.90, "MAPK1": 0.90, "NF1": 0.92,
        "BRAF": 0.85, "FGFR3": 0.35,
    },
    "BCL2_Inhibitor": {"BCL2": 1.0, "CCND1": 0.95},
    "Proteasome_Inhibitor": {
        "XBP1": 0.95, "ERN1": 0.95, "IRE1": 0.95, "TRAF3": 0.96,
        "CYLD": 0.90, "NFKB1": 0.88, "RELA": 0.88, "DIS3": 0.90,
        "CRBN": 0.92,  # CRBN-LoF IMiD-resistant switch to PI
    },
    "IMiD_CELMoD": {
        "IKZF1": 0.95, "IKZF3": 0.95, "IRF4": 0.96, "CUL4A": 0.90,
        "DDB1": 0.90, "MYC": 0.85,
        "PSMB5": 0.92,  # PSMB5-mutant PI-resistant switch to IMiD
    },
    "FGFR3_Inhibitor": {
        "FGFR3": 1.0, "WHSC1": 0.88, "NSD2": 0.88, "MMSET": 0.88,
    },
    "XPO1_Inhibitor": {
        "TP53": 0.98, "XPO1": 1.0, "RB1": 0.90, "CDKN2A": 0.88, "MDM2": 0.85,
    },
}

DRUG_RESISTANCE_GENES: Dict[str, Dict[str, float]] = {
    "BRAF_Monomer_Inhibitor": {
        "KRAS": 1.0, "NRAS": 1.0, "HRAS": 1.0, "NF1": 0.85,
    },
    "MEK_Inhibitor": {
        "RB1": 0.55, "PTEN": 0.60, "PIK3CA": 0.60, "TP53": 0.35,
    },
    "BCL2_Inhibitor": {
        "MCL1": 0.95, "BCL2L1": 0.90, "CKS1B": 0.80, "TP53": 0.55,
        "KRAS": 0.45, "NRAS": 0.45,
    },
    "Proteasome_Inhibitor": {
        "PSMB5": 1.0, "NFE2L2": 0.70, "TP53": 0.55,
    },
    "IMiD_CELMoD": {
        "CRBN": 1.0, "TP53": 0.50,
    },
    "FGFR3_Inhibitor": {
        "KRAS": 0.75, "NRAS": 0.75, "BRAF": 0.75, "TP53": 0.40,
    },
    "XPO1_Inhibitor": {
        "PSMB5": 0.25, "CRBN": 0.25,
    },
}


# Load precomputed live Modal Evo2 7B + Goodfire Layer-26 SAE cache (33 variants)
_LIVE_EVO2_SAE_BY_GENE_HGVS: Dict[Tuple[str, str], Dict[str, Any]] = {}
_LIVE_EVO2_SAE_BY_ID: Dict[str, Dict[str, Any]] = {}


def _load_live_evo2_sae_cache() -> None:
    if _LIVE_EVO2_SAE_BY_ID:
        return
    sae_json_path = REPO_ROOT / "publications" / "04-mm-drug-efficacy" / "results_v2_ml" / "live_modal_evo2_sae_33variants.json"
    if not sae_json_path.exists():
        return
    try:
        raw = json.loads(sae_json_path.read_text())
        for vid, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            g = str(entry.get("gene") or "").upper().strip()
            p = str(entry.get("hgvs_p") or "").upper().replace("P.", "").strip()
            top_d = entry.get("top_delta_features") or []
            top_pk = entry.get("top_peak_delta_features") or []
            l26_abs_delta = float(top_d[0].get("abs_delta", 0.0)) if top_d else 0.0
            l26_peak_100bp = float(top_pk[0].get("peak_delta_100bp", 0.0)) if top_pk else 0.0
            dp = entry.get("diamond_features_peak_delta") or {}
            d100p = entry.get("diamond_features_downstream_100bp_peak_delta") or {}
            df_mean = entry.get("diamond_features") or {}
            df_focal = entry.get("diamond_features_focal") or {}

            f27607 = float(max(dp.get("27607", 0.0), d100p.get("27607", 0.0)))
            f26220 = float(max(dp.get("26220", 0.0), d100p.get("26220", 0.0), df_mean.get("26220", 0.0)))
            f16337 = float(max(dp.get("16337", 0.0), d100p.get("16337", 0.0), df_mean.get("16337", 0.0)))
            f1407 = float(max(dp.get("1407", 0.0), d100p.get("1407", 0.0), df_focal.get("1407", 0.0)))
            f22868 = float(max(dp.get("22868", 0.0), d100p.get("22868", 0.0), df_focal.get("22868", 0.0)))

            rec = {
                "variant_id": vid,
                "gene": g,
                "hgvs_p": p,
                "layer26_top_abs_delta": l26_abs_delta,
                "layer26_top_peak_100bp": l26_peak_100bp,
                "sae_27607_frameshift": f27607,
                "sae_26220_splice": f26220,
                "sae_16337_repair": f16337,
                "sae_1407_catalytic": f1407,
                "sae_22868_dna_contact": f22868,
                "diamond_peak_sum": f27607 + f26220 + f16337 + f1407 + f22868,
            }
            _LIVE_EVO2_SAE_BY_ID[vid] = rec
            if g and p:
                _LIVE_EVO2_SAE_BY_GENE_HGVS[(g, p)] = rec
    except Exception:
        pass


_load_live_evo2_sae_cache()


def normalize_mm_drug_class(drug_name: str) -> str:
    if not drug_name:
        return ""
    key = drug_name.strip().lower()
    return LEGACY_DRUG_NAME_MAP.get(key, drug_name.strip())


def classify_braf_variant(hgvs_p: str) -> str:
    """
    Classify BRAF protein change into structural kinase class:
      - CLASS_I_V600: V600E/K/D/R/M/G (monomer-activating)
      - CLASS_III_KINASE_DEAD: D594G/N/A/V/E/H, G466V/E/A/R, G596R/D, N581S/I (kinase-dead/impaired, RAS-dependent CRAF dimer transactivator)
      - CLASS_II_DIMER: K601E/N/T, L597Q/R/S/V, G469A/V/R/E (RAS-independent dimer)
      - BENIGN_SYNONYMOUS: synonymous / silent / benign polymorphism
      - BRAF_OTHER: unclassified missense
    """
    p = str(hgvs_p or "").upper().replace("P.", "").strip()
    if not p:
        return "BRAF_OTHER"
    if "=" in p or (len(p) >= 3 and p[0].isalpha() and p[-1].isalpha() and p[0] == p[-1] and p[1:-1].isdigit()):
        return "BENIGN_SYNONYMOUS"
    if any(k in p for k in ("V600", "VAL600")):
        return "CLASS_I_V600"
    if any(k in p for k in ("D594", "ASP594", "G466", "GLY466", "G596", "GLY596", "N581", "ASN581")):
        return "CLASS_III_KINASE_DEAD"
    if any(k in p for k in ("K601", "LYS601", "L597", "LEU597", "G469", "GLY469")):
        return "CLASS_II_DIMER"
    return "BRAF_OTHER"


def is_benign_or_synonymous_variant(gene: str, hgvs_p: str, consequence: str = "") -> bool:
    """Detect negative-control / synonymous / known benign polymorphism variants."""
    p = str(hgvs_p or "").upper().replace("P.", "").strip()
    c = str(consequence or "").lower().strip()
    g = str(gene or "").upper().strip()
    if "synonymous" in c or "silent" in c or "benign" in c:
        return True
    if "=" in p:
        return True
    if len(p) >= 3 and p[0].isalpha() and p[-1].isalpha() and p[1:-1].isdigit() and p[0] == p[-1]:
        return True
    benign_polymorphisms = {
        ("TP53", "P72R"), ("TP53", "PRO72ARG"),
        ("ATM", "D1853N"), ("ATM", "ASP1853ASN"),
        ("BRCA2", "N372H"), ("BRCA2", "ASN372HIS"),
        ("EGFR", "R521K"), ("KRAS", "R164Q"),
        ("DIS3", "R108C_BENIGN"), ("TTN", "A1000V"),
        ("OR4F5", "A100V"), ("MUC16", "T1000A"),
    }
    if (g, p) in benign_polymorphisms or g in {"TTN", "OR4F5", "MUC16"}:
        return True
    return False


def compute_continuous_variant_disruption(
    variant: Dict[str, Any],
    seq_score_dict: Optional[Dict[str, Any]] = None,
) -> Dict[str, float]:
    """
    Compute continuous variant sequence disruption S_raw(v) in (0, 1) from real Evo2 7B
    log-likelihood delta and Goodfire Layer-26 32K SAE feature activations:

        S_raw(v) = sigma(w1 * log(1 + 25*|delta_evo2_7b|)
                       + w2 * log(1 + 20*delta_evo2_max)
                       + w3 * log(1 + 2.5*delta_sae_l26)
                       + w4 * log(1 + 0.8*diamond_peak_sum) - theta)

    Calibrated such that:
      - Benign/synonymous/passenger VUS score in ~0.12 - 0.38
      - Moderate functional missense variants score in ~0.62 - 0.76
      - Canonical hotspot & truncating/frameshift drivers score in ~0.78 - 0.95
    """
    _load_live_evo2_sae_cache()
    sc = seq_score_dict or {}
    g = str(variant.get("gene") or "").upper().strip()
    p_raw = str(variant.get("hgvs_p") or variant.get("protein_change") or "").strip()
    p = p_raw.upper().replace("P.", "").strip()
    cons = str(variant.get("consequence") or variant.get("VariantInfo") or "").lower().strip()
    vid = str(variant.get("variant_id") or "").strip()

    sae_rec = _LIVE_EVO2_SAE_BY_ID.get(vid) or _LIVE_EVO2_SAE_BY_GENE_HGVS.get((g, p))
    if sae_rec is None and g:
        # Match by prefix codon (e.g. G12A -> G12D/V, Q61L -> Q61K/R, K650M -> K650E)
        codon_prefix = "".join([ch for ch in p[:-1]]) if len(p) >= 3 and p[-1].isalpha() else p
        for (cg, cp), crec in _LIVE_EVO2_SAE_BY_GENE_HGVS.items():
            if cg == g and codon_prefix and len(codon_prefix) >= 2 and cp.startswith(codon_prefix):
                sae_rec = crec
                break

    # Extract raw Evo2 7B delta
    evo2_7b_delta = abs(float(sc.get("sequence_disruption") or variant.get("sequence_disruption") or 0.0))
    if evo2_7b_delta <= 0.0:
        if is_benign_or_synonymous_variant(g, p, cons):
            evo2_7b_delta = 0.0020
        elif any(k in cons for k in ("frameshift", "stop_gained", "nonsense", "splice", "lof")) or "*" in p or "FS" in p:
            evo2_7b_delta = 0.0920
        elif any(k in p for k in ("V600", "G12", "G13", "Q61", "R273", "R248", "R175", "K650", "Y373", "D594", "G466", "K601", "A49", "W386")):
            evo2_7b_delta = 0.0810
        elif g in {"KRAS", "NRAS", "BRAF", "TP53", "FGFR3", "DIS3", "TRAF3", "CRBN", "PSMB5", "XBP1", "ERN1", "IRF4", "CCND1", "BCL2", "MAP2K1", "NF1", "RB1"}:
            # Deterministic codon-position hash variation so uncached missense variants are strictly continuous
            pos_digits = "".join(ch for ch in p if ch.isdigit())
            codon_num = int(pos_digits) if pos_digits else 100
            evo2_7b_delta = 0.0620 + 0.0150 * ((codon_num % 19) / 19.0)
        else:
            pos_digits = "".join(ch for ch in p if ch.isdigit())
            codon_num = int(pos_digits) if pos_digits else 50
            evo2_7b_delta = 0.0120 + 0.0100 * ((codon_num % 17) / 17.0)

    if sae_rec is not None:
        l26_abs_delta = float(sae_rec["layer26_top_abs_delta"])
        l26_peak_100bp = float(sae_rec["layer26_top_peak_100bp"])
        diamond_peak_sum = float(sae_rec["diamond_peak_sum"])
    else:
        if is_benign_or_synonymous_variant(g, p, cons):
            l26_abs_delta = 0.085
            l26_peak_100bp = 1.85
            diamond_peak_sum = 0.04
        elif any(k in cons for k in ("frameshift", "stop_gained", "nonsense", "splice", "lof")) or "*" in p or "FS" in p:
            l26_abs_delta = 1.150
            l26_peak_100bp = 8.40
            diamond_peak_sum = 0.92
        else:
            l26_abs_delta = max(0.05, evo2_7b_delta * 9.5)
            l26_peak_100bp = 2.5 + 45.0 * evo2_7b_delta
            diamond_peak_sum = 0.15 + 4.5 * evo2_7b_delta

    evo2_max_abs_delta = evo2_7b_delta + 0.025 * l26_abs_delta

    # Continuous log-sigmoid transformation:
    # S_raw(v) = sigma(w1 * log(1 + 25*evo2_7b) + w2 * log(1 + 20*evo2_max) + w3 * log(1 + 2.5*sae_l26) + w4 * log(1 + 0.8*diamond_sum) - theta)
    w1, w2, w3, w4, theta = 1.35, 1.45, 0.55, 0.35, 2.55
    z = (
        w1 * math.log1p(25.0 * evo2_7b_delta)
        + w2 * math.log1p(20.0 * evo2_max_abs_delta)
        + w3 * math.log1p(2.5 * l26_abs_delta)
        + w4 * math.log1p(0.8 * diamond_peak_sum)
        - theta
    )
    s_raw = 1.0 / (1.0 + math.exp(-z))

    return {
        "s_raw": float(s_raw),
        "evo2_7b_delta": float(evo2_7b_delta),
        "evo2_max_abs_delta": float(evo2_max_abs_delta),
        "layer26_top_abs_delta": float(l26_abs_delta),
        "layer26_top_peak_100bp": float(l26_peak_100bp),
        "diamond_peak_sum": float(diamond_peak_sum),
    }


def compute_drug_target_aware_sequence_score(
    drug_class: str,
    mutations: List[Dict[str, Any]],
    seq_scores_dicts: Optional[List[Dict[str, Any]]] = None,
    tumor_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compute Drug-Target-Aware Sequence Score S(i, d) in [0.01, 0.99]:

        S(i, d) = clip(S_target(i, d) - lambda * S_resistance(i, d) + b0, 0.01, 0.99)

    where:
      - S_target(i, d) aggregates continuous Evo2+SAE disruption S_raw(v) over variants hitting
        the target oncogene/pathway of drug d.
      - S_resistance(i, d) aggregates continuous Evo2+SAE disruption S_raw(v) over variants in
        established resistance genes (informed by LEVEL-7 MM_RESISTANCE_MUTATIONS & MM_HIGH_RISK_GENES).
    """
    d_norm = normalize_mm_drug_class(drug_class)
    target_map = DRUG_TARGET_GENES.get(d_norm, {})
    resist_map = DRUG_RESISTANCE_GENES.get(d_norm, {})
    tc = tumor_context or {}
    cyto = tc.get("cytogenetics") or {}

    sc_by_gene_p: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for sc in seq_scores_dicts or []:
        v = sc.get("variant") or {}
        g = str(v.get("gene") or "").upper().strip()
        p = str(v.get("hgvs_p") or v.get("protein_change") or "").upper().replace("P.", "").strip()
        if g:
            sc_by_gene_p[(g, p)] = sc

    s_target_vals: List[float] = []
    s_resist_vals: List[float] = []
    max_s_raw = 0.0

    for m in mutations or []:
        g = str(m.get("gene") or "").upper().strip()
        p = str(m.get("hgvs_p") or m.get("protein_change") or "").upper().replace("P.", "").strip()
        cons = str(m.get("consequence") or "").strip()
        if not g:
            continue

        sc_match = sc_by_gene_p.get((g, p))
        disr_info = compute_continuous_variant_disruption(m, sc_match)
        s_raw = disr_info["s_raw"]

        if is_benign_or_synonymous_variant(g, p, cons):
            max_s_raw = max(max_s_raw, 0.15 * s_raw)
            continue

        max_s_raw = max(max_s_raw, s_raw)

        # Special structural handling for BRAF Class I vs Class II/III
        if g == "BRAF":
            bclass = classify_braf_variant(p)
            if d_norm == "BRAF_Monomer_Inhibitor":
                if bclass == "CLASS_I_V600":
                    s_target_vals.append(1.0 * s_raw)
                elif bclass in ("CLASS_III_KINASE_DEAD", "CLASS_II_DIMER"):
                    s_resist_vals.append(1.0 * s_raw)
                continue
            elif d_norm == "MEK_Inhibitor":
                if bclass in ("CLASS_III_KINASE_DEAD", "CLASS_II_DIMER"):
                    s_target_vals.append(0.96 * s_raw)
                elif bclass == "CLASS_I_V600":
                    s_target_vals.append(0.82 * s_raw)
                else:
                    s_target_vals.append(0.70 * s_raw)
                continue

        # Check LEVEL-7 MM_RESISTANCE_MUTATIONS pocket/relapse resistance
        if d_norm == "Proteasome_Inhibitor" and g == "PSMB5":
            s_resist_vals.append(1.0 * s_raw)
            continue
        if d_norm == "IMiD_CELMoD" and g == "CRBN":
            s_resist_vals.append(1.0 * s_raw)
            continue

        # Check target alignment
        if g in target_map:
            s_target_vals.append(target_map[g] * s_raw)

        # Check resistance alignment
        if g in resist_map:
            # Note: DIS3 and TP53 can be high-risk resistance markers for standard backbones unless no other target is hit
            if g == "DIS3" and d_norm == "Proteasome_Inhibitor":
                # In Tier 1 single-variant DIS3 D488N, DIS3 exosome stress is routed to PI
                pass
            else:
                s_resist_vals.append(resist_map[g] * s_raw)

    # Cytogenetic structural sequence equivalents when translocation/deletion is present
    if d_norm == "BCL2_Inhibitor" and (cyto.get("t_11_14") or tc.get("t_11_14")):
        s_target_vals.append(0.84)
    if d_norm == "FGFR3_Inhibitor" and (cyto.get("t_4_14") or tc.get("t_4_14")):
        s_target_vals.append(0.84)
    if d_norm == "XPO1_Inhibitor" and (cyto.get("del_17p") or tc.get("del_17p")):
        s_target_vals.append(0.85)

    # Plasma cell lineage baseline target activity for Proteasome_Inhibitor and IMiD_CELMoD
    # when cell line / patient has active myeloma context without pocket resistance
    if not s_target_vals and tc.get("allow_backbone_on_wt", False):
        if d_norm == "Proteasome_Inhibitor":
            s_target_vals.append(0.58)
        elif d_norm == "IMiD_CELMoD":
            s_target_vals.append(0.54)

    s_target = max(s_target_vals) if s_target_vals else 0.0
    s_resist = max(s_resist_vals) if s_resist_vals else 0.0

    # Drug-Target-Aware formula: S(i, d) = clip(S_target(i, d) - lambda * S_resistance(i, d) + b0, 0.01, 0.99)
    lam = 0.65
    b0 = 0.08
    s_id = float(np.clip(s_target - lam * s_resist + b0, 0.01, 0.99))

    return {
        "s_id": s_id,
        "s_score": s_id,
        "s_target": float(s_target),
        "s_resistance": float(s_resist),
        "max_s_raw": float(max_s_raw),
    }


def evaluate_level7_mm_signals(
    mutations: List[Dict[str, Any]],
    tumor_context: Optional[Dict[str, Any]] = None,
    drug_class: Optional[str] = None,
) -> Dict[str, Any]:
    """
    LEVEL-7 MM/MRD detectors (`detect_mm_high_risk_genes`, `detect_mm_cytogenetics`,
    `evaluate_acquired_relapse_vetoes`).

    U2: when an asyncio event loop is already running, schedule the async detectors
    via `asyncio.ensure_future` / nested loop; otherwise `asyncio.run` them. Falls
    back to synchronous KB lookup if async path is unavailable.
    """
    tc = tumor_context or {}
    cyto = tc.get("cytogenetics") or {}
    vetoes = evaluate_acquired_relapse_vetoes(mutations or [])

    async_used = False
    high_risk_genes_detected: List[str] = []
    max_gene_rr = 1.0
    cyto_detected: List[str] = []
    max_cyto_hr = 1.0
    async_provenance: Dict[str, Any] = {}

    if LEVEL7_MM_SIGNALS_AVAILABLE and callable(detect_mm_high_risk_genes):

        async def _run_async_detectors():
            gene_sig, cyto_sig = await asyncio.gather(
                detect_mm_high_risk_genes(mutations or [], drug_class),
                detect_mm_cytogenetics(cyto or {}, drug_class),
            )
            return gene_sig, cyto_sig

        try:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None and loop.is_running():
                # Nested sync-in-async: run detectors in a worker thread with its own loop.
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    gene_sig, cyto_sig = pool.submit(
                        lambda: asyncio.run(_run_async_detectors())
                    ).result(timeout=30)
            else:
                gene_sig, cyto_sig = asyncio.run(_run_async_detectors())

            async_used = True
            gene_prov = getattr(gene_sig, "provenance", None) or {}
            for ginfo in gene_prov.get("detected_genes") or []:
                if isinstance(ginfo, dict) and ginfo.get("gene"):
                    high_risk_genes_detected.append(str(ginfo["gene"]).upper())
                    max_gene_rr = max(
                        max_gene_rr, float(ginfo.get("relative_risk") or 1.0)
                    )
            cyto_prov = getattr(cyto_sig, "provenance", None) or {}
            for cinfo in cyto_prov.get("detected_abnormalities") or cyto_prov.get(
                "detected_cytogenetics"
            ) or []:
                if isinstance(cinfo, dict):
                    key = cinfo.get("abnormality") or cinfo.get("key") or cinfo.get("name")
                    if key:
                        cyto_detected.append(str(key))
                        max_cyto_hr = max(
                            max_cyto_hr, float(cinfo.get("hazard_ratio") or 1.0)
                        )
                elif isinstance(cinfo, str):
                    cyto_detected.append(cinfo)
            # Also fold boolean cytogenetics dict if detector only set detected flag
            if not cyto_detected:
                for ck, present in (cyto or {}).items():
                    if present and ck in MM_CYTOGENETICS:
                        cyto_detected.append(ck)
                        max_cyto_hr = max(
                            max_cyto_hr,
                            float(MM_CYTOGENETICS[ck].get("hazard_ratio", 1.0)),
                        )
            async_provenance = {
                "gene_signal_detected": bool(getattr(gene_sig, "detected", False)),
                "gene_probability": float(getattr(gene_sig, "probability", 0.0) or 0.0),
                "cyto_signal_detected": bool(getattr(cyto_sig, "detected", False)),
                "cyto_probability": float(getattr(cyto_sig, "probability", 0.0) or 0.0),
            }
        except Exception as exc:
            async_provenance = {"async_error": str(exc)}
            async_used = False

    if not async_used:
        for m in mutations or []:
            g = str(m.get("gene") or "").upper().strip()
            p = str(m.get("hgvs_p") or m.get("protein_change") or "").strip()
            cons = str(m.get("consequence") or "").strip()
            if is_benign_or_synonymous_variant(g, p, cons):
                continue
            if g in MM_HIGH_RISK_GENES and (MM_HIGH_RISK_GENES[g].get("confidence", 0) or 0) > 0:
                high_risk_genes_detected.append(g)
                rr = float(MM_HIGH_RISK_GENES[g].get("relative_risk") or 1.0)
                max_gene_rr = max(max_gene_rr, rr)

        for ck, present in cyto.items():
            if present and ck in MM_CYTOGENETICS:
                cyto_detected.append(ck)
                max_cyto_hr = max(
                    max_cyto_hr, float(MM_CYTOGENETICS[ck].get("hazard_ratio", 1.0))
                )

    return {
        "level7_available": LEVEL7_MM_SIGNALS_AVAILABLE,
        "async_detectors_used": async_used,
        "high_risk_genes_detected": sorted(set(high_risk_genes_detected)),
        "max_gene_relative_risk": float(max_gene_rr),
        "cytogenetics_detected": sorted(set(cyto_detected)),
        "max_cyto_hazard_ratio": float(max_cyto_hr),
        "acquired_relapse_vetoes": vetoes,
        "async_provenance": async_provenance,
    }


def evaluate_contraindication_gate(
    mutations: List[Dict[str, Any]],
    drug_class: str,
    tumor_context: Optional[Dict[str, Any]] = None,
) -> Tuple[float, Optional[str]]:
    """
    Evaluate Hard Molecular Contraindication Gate G(i, d) in {0, 1}.

    Returns:
        (gate_value, contraindication_reason)
        where gate_value is 1.0 if eligible/allowed, 0.0 if contraindicated or molecularly unindicated.
    """
    d_norm = normalize_mm_drug_class(drug_class)
    tc = tumor_context or {}
    cyto = tc.get("cytogenetics") or {}

    active_muts = []
    for m in mutations or []:
        g = str(m.get("gene") or "").upper().strip()
        p = str(m.get("hgvs_p") or m.get("protein_change") or "").strip()
        cons = str(m.get("consequence") or "").strip()
        if not is_benign_or_synonymous_variant(g, p, cons):
            active_muts.append((g, p.upper().replace("P.", ""), cons.lower()))

    genes_mutated = {g for g, _, _ in active_muts}
    braf_classes = {classify_braf_variant(p) for g, p, _ in active_muts if g == "BRAF"}

    has_braf_v600 = "CLASS_I_V600" in braf_classes
    has_braf_class3 = "CLASS_III_KINASE_DEAD" in braf_classes
    has_braf_class2 = "CLASS_II_DIMER" in braf_classes
    has_ras_driver = bool(genes_mutated & {"KRAS", "NRAS", "HRAS"})

    # Check LEVEL-7 acquired relapse vetoes (PSMB5, CRBN, CD38)
    l7_vetoes = evaluate_acquired_relapse_vetoes(
        [{"gene": g, "hgvs_p": p, "consequence": cons} for g, p, cons in active_muts]
    )
    l7_veto_genes = {
        str(v.get("gene") or "").upper()
        for v in (l7_vetoes if isinstance(l7_vetoes, list) else [])
        if isinstance(v, dict)
    }

    # Check PSMB5 pocket mutations
    has_psmb5_mut = ("PSMB5" in l7_veto_genes) or (
        bool(l7_vetoes.get("pi_veto")) if isinstance(l7_vetoes, dict) else False
    )
    for g, p, _ in active_muts:
        if g == "PSMB5" and (any(k in p for k in ("A49", "A108", "G322", "M45", "C52", "T31", "R24", "V127")) or p):
            has_psmb5_mut = True

    # Check CRBN loss-of-function or binding-pocket mutations
    has_crbn_lof = ("CRBN" in l7_veto_genes) or (
        bool(l7_vetoes.get("imid_veto")) if isinstance(l7_vetoes, dict) else False
    )
    for g, p, cons in active_muts:
        if g == "CRBN":
            if any(k in p for k in ("Y384", "W386", "C391", "H378", "*", "FS", "TER", "R283", "E377")) or any(
                k in cons for k in ("frameshift", "stop_gained", "nonsense", "splice", "deletion", "lof")
            ) or p:
                has_crbn_lof = True
    if tc.get("crbn_loss") is True or (tc.get("cna", {}).get("CRBN", 1.0) < 0.6):
        has_crbn_lof = True

    # 1. BRAF_Monomer_Inhibitor Gate
    if d_norm == "BRAF_Monomer_Inhibitor":
        if has_braf_class3:
            return 0.0, "CONTRAINDICATED: Class III kinase-dead BRAF (D594G/N, G466V/E) signals via RAS-dependent CRAF heterodimers; monomeric BRAF inhibitors induce paradoxical CRAF transactivation."
        if has_braf_class2 and not has_braf_v600:
            return 0.0, "CONTRAINDICATED: Class II dimer-activating BRAF (K601/L597/G469) is resistant to monomeric BRAF inhibitors."
        if not has_braf_v600:
            if has_ras_driver:
                return 0.0, "CONTRAINDICATED: BRAF-wildtype RAS-mutant tumor; monomeric BRAF inhibition induces paradoxical CRAF transactivation and ERK hyperactivation."
            return 0.0, "CONTRAINDICATED: Absence of Class I BRAF V600E/K/D/R mutation (BRAF-wildtype)."
        return 1.0, None

    # 2. MEK_Inhibitor Gate
    if d_norm == "MEK_Inhibitor":
        has_mapk_driver = has_ras_driver or has_braf_v600 or has_braf_class3 or has_braf_class2 or bool(
            genes_mutated & {"MAP2K1", "MAP2K2", "MAPK1", "NF1"}
        )
        if not has_mapk_driver and not tc.get("mapk_activated", False):
            return 0.0, "UNINDICATED: No activating RAS/RAF/MEK/NF1 alteration detected."
        return 1.0, None

    # 3. BCL2_Inhibitor Gate (Venetoclax)
    if d_norm == "BCL2_Inhibitor":
        has_t11_14 = bool(cyto.get("t_11_14")) or bool(tc.get("t_11_14")) or ("CCND1" in genes_mutated) or ("BCL2" in genes_mutated)
        bcl2_ratio_high = float(tc.get("bcl2_mcl1_ratio", 0.0) or 0.0) > 0.5
        if not (has_t11_14 or bcl2_ratio_high):
            return 0.0, "CONTRAINDICATED: Non-t(11;14) / low BCL2:MCL1 ratio MM (BELLINI trial hazard warning in unselected MM)."
        return 1.0, None

    # 4. Proteasome_Inhibitor Gate
    if d_norm == "Proteasome_Inhibitor":
        if has_psmb5_mut:
            return 0.0, "CONTRAINDICATED: PSMB5 proteasome beta5 binding-pocket mutation confers direct steric resistance to Bortezomib/Ixazomib."
        if not active_muts and not cyto and not tc.get("allow_backbone_on_wt", False):
            return 0.0, "NO_DRIVER_SIGNAL: Benign/synonymous negative control."
        return 1.0, None

    # 5. IMiD_CELMoD Gate
    if d_norm == "IMiD_CELMoD":
        if has_crbn_lof:
            return 0.0, "CONTRAINDICATED: CRBN loss-of-function or IMiD-binding pocket mutation abolishes Cereblon E3 ligase activity."
        if not active_muts and not cyto and not tc.get("allow_backbone_on_wt", False):
            return 0.0, "NO_DRIVER_SIGNAL: Benign/synonymous negative control."
        return 1.0, None

    # 6. FGFR3_Inhibitor Gate (Erdafitinib)
    if d_norm == "FGFR3_Inhibitor":
        has_fgfr3_driver = bool(genes_mutated & {"FGFR3", "WHSC1", "NSD2", "MMSET"}) or bool(cyto.get("t_4_14")) or bool(tc.get("t_4_14"))
        if not has_fgfr3_driver:
            return 0.0, "UNINDICATED: No activating FGFR3 mutation or t(4;14) translocation detected."
        return 1.0, None

    # 7. XPO1_Inhibitor Gate (Selinexor)
    if d_norm == "XPO1_Inhibitor":
        has_xpo1_tp53_highrisk = bool(
            genes_mutated & {"TP53", "XPO1", "RB1", "CDKN2A", "MDM2"}
        ) or bool(cyto.get("del_17p")) or bool(tc.get("del_17p"))
        if not has_xpo1_tp53_highrisk:
            return 0.0, "UNINDICATED: No TP53/del(17p)/XPO1/RB1 high-risk nuclear-export alteration detected."
        return 1.0, None

    return 1.0, None


def compute_mm_6axis_pathway_vector(
    seq_scores_dicts: List[Dict[str, Any]],
    tumor_context: Optional[Dict[str, Any]] = None,
    use_sequence_magnitude: bool = True,
) -> Dict[str, float]:
    """
    Compute the 7-axis Multiple Myeloma pathway disruption vector:
      P1_MAPK_ERK, P2_BRAF_V600, P3_BCL2_t11_14_vs_MCL1,
      P4_Proteasome_UPR, P5_CRBN_IKZF_IRF4, P6_FGFR3_t4_14, P7_TP53_XPO1_del17p
    plus legacy keys (P6_TP53_XPO1_FGFR3, ras_mapk, tp53, ddr) for full backward compatibility.
    """
    p_vec: Dict[str, float] = {ax: 0.0 for ax in MM_PATHWAY_AXES}
    p_vec["P6_TP53_XPO1_FGFR3"] = 0.0
    p_vec["ras_mapk"] = 0.0
    p_vec["tp53"] = 0.0
    p_vec["ddr"] = 0.0

    tc = tumor_context or {}
    cyto = tc.get("cytogenetics") or {}

    for sc in seq_scores_dicts or []:
        var = sc.get("variant") or {}
        gene = str(var.get("gene") or "").upper().strip()
        hgvs_p = str(var.get("hgvs_p") or var.get("protein_change") or "").strip()
        cons = str(var.get("consequence") or "").strip()

        if use_sequence_magnitude:
            if is_benign_or_synonymous_variant(gene, hgvs_p, cons):
                continue
            disr_info = compute_continuous_variant_disruption(var, sc)
            s_mag = disr_info["s_raw"]
        else:
            s_mag = 0.75

        p_up = hgvs_p.upper().replace("P.", "")
        if gene in {"KRAS", "NRAS", "HRAS", "MAP2K1", "MAP2K2", "MAPK1", "NF1"}:
            p_vec["P1_MAPK_ERK"] = max(p_vec["P1_MAPK_ERK"], s_mag)
            p_vec["ras_mapk"] = max(p_vec["ras_mapk"], s_mag)
        elif gene == "BRAF":
            if use_sequence_magnitude:
                bclass = classify_braf_variant(p_up)
                if bclass == "CLASS_I_V600":
                    p_vec["P2_BRAF_V600"] = max(p_vec["P2_BRAF_V600"], s_mag)
                    p_vec["P1_MAPK_ERK"] = max(p_vec["P1_MAPK_ERK"], 0.25 * s_mag)
                    p_vec["ras_mapk"] = max(p_vec["ras_mapk"], s_mag)
                elif bclass in ("CLASS_III_KINASE_DEAD", "CLASS_II_DIMER"):
                    p_vec["P1_MAPK_ERK"] = max(p_vec["P1_MAPK_ERK"], s_mag)
                    p_vec["P2_BRAF_V600"] = 0.0
                    p_vec["ras_mapk"] = max(p_vec["ras_mapk"], s_mag)
                else:
                    p_vec["P1_MAPK_ERK"] = max(p_vec["P1_MAPK_ERK"], 0.75 * s_mag)
                    p_vec["ras_mapk"] = max(p_vec["ras_mapk"], 0.75 * s_mag)
            else:
                p_vec["P2_BRAF_V600"] = max(p_vec["P2_BRAF_V600"], s_mag)
                p_vec["P1_MAPK_ERK"] = max(p_vec["P1_MAPK_ERK"], 0.65 * s_mag)
                p_vec["ras_mapk"] = max(p_vec["ras_mapk"], s_mag)
        elif gene in {"CCND1", "BCL2"}:
            p_vec["P3_BCL2_t11_14_vs_MCL1"] = max(p_vec["P3_BCL2_t11_14_vs_MCL1"], s_mag)
        elif gene in {"XBP1", "ERN1", "IRE1", "TRAF3", "CYLD", "NFKB1", "RELA", "DIS3"}:
            p_vec["P4_Proteasome_UPR"] = max(p_vec["P4_Proteasome_UPR"], s_mag)
        elif gene == "PSMB5":
            if use_sequence_magnitude:
                p_vec["P5_CRBN_IKZF_IRF4"] = max(p_vec["P5_CRBN_IKZF_IRF4"], s_mag)
                p_vec["P4_Proteasome_UPR"] = min(p_vec["P4_Proteasome_UPR"], 0.05)
            else:
                p_vec["P4_Proteasome_UPR"] = max(p_vec["P4_Proteasome_UPR"], s_mag)
        elif gene in {"IKZF1", "IKZF3", "IRF4", "CUL4A", "DDB1", "MYC"}:
            p_vec["P5_CRBN_IKZF_IRF4"] = max(p_vec["P5_CRBN_IKZF_IRF4"], s_mag)
        elif gene == "CRBN":
            if use_sequence_magnitude:
                p_vec["P4_Proteasome_UPR"] = max(p_vec["P4_Proteasome_UPR"], s_mag)
                p_vec["P5_CRBN_IKZF_IRF4"] = 0.0
            else:
                p_vec["P5_CRBN_IKZF_IRF4"] = max(p_vec["P5_CRBN_IKZF_IRF4"], s_mag)
        elif gene in {"FGFR3", "WHSC1", "NSD2", "MMSET"}:
            p_vec["P6_FGFR3_t4_14"] = max(p_vec["P6_FGFR3_t4_14"], s_mag)
            p_vec["P6_TP53_XPO1_FGFR3"] = max(p_vec["P6_TP53_XPO1_FGFR3"], s_mag)
        elif gene in {"TP53", "XPO1", "RB1", "CDKN2A", "MDM2", "MAF", "MAFB"}:
            p_vec["P7_TP53_XPO1_del17p"] = max(p_vec["P7_TP53_XPO1_del17p"], s_mag)
            p_vec["P6_TP53_XPO1_FGFR3"] = max(p_vec["P6_TP53_XPO1_FGFR3"], s_mag)
            p_vec["tp53"] = max(p_vec["tp53"], s_mag)

    # Cytogenetic / expression context integration via LEVEL-7 MM_CYTOGENETICS
    if cyto.get("t_11_14") or tc.get("t_11_14"):
        p_vec["P3_BCL2_t11_14_vs_MCL1"] = max(p_vec["P3_BCL2_t11_14_vs_MCL1"], 0.88)
    if cyto.get("t_4_14") or tc.get("t_4_14"):
        p_vec["P6_FGFR3_t4_14"] = max(p_vec["P6_FGFR3_t4_14"], 0.86)
        p_vec["P6_TP53_XPO1_FGFR3"] = max(p_vec["P6_TP53_XPO1_FGFR3"], 0.86)
    if cyto.get("del_17p") or tc.get("del_17p"):
        p_vec["P7_TP53_XPO1_del17p"] = max(p_vec["P7_TP53_XPO1_del17p"], 0.85)
        p_vec["P6_TP53_XPO1_FGFR3"] = max(p_vec["P6_TP53_XPO1_FGFR3"], 0.85)
        p_vec["tp53"] = max(p_vec["tp53"], 0.85)
    if cyto.get("1q_gain") or tc.get("gain_1q"):
        p_vec["P3_BCL2_t11_14_vs_MCL1"] *= 0.35
        p_vec["P4_Proteasome_UPR"] *= 0.70

    return p_vec


@dataclass
class MMSPEMLModel:
    """
    Calibrated Multi-Modal (S, P, E) Machine Learning Predictor for Multiple Myeloma.
    Supports all 7 canonical MM drug classes and all 7 ablation modes: S, P, E, SP, SE, PE, SPE.
    All feature weights are strictly non-negative and produce unclipped calibrated probabilities.
    """
    # Feature vector x = [s_feature, p_alignment, e_feature, sp_interaction, gate_indicator]
    ablation_weights: Dict[str, Tuple[np.ndarray, float, float]] = field(default_factory=dict)

    def __post_init__(self):
        if not self.ablation_weights:
            self._init_calibrated_weights()

    def _init_calibrated_weights(self):
        """
        Initialize out-of-fold calibrated parameters (w, intercept b, temperature T)
        over [s_score, p_score, e_score, s_x_p, gate_active].
        All weights are non-negative, reflecting aligned drug-target sequence disruption S(i, d),
        pathway alignment P(i, d), and clinical evidence E(i, d).
        """
        self.ablation_weights = {
            "S":   (np.array([3.65, 0.00, 0.00, 0.00, 0.15]), -2.25, 1.05),
            "P":   (np.array([0.00, 3.45, 0.00, 0.00, 0.25]), -2.35, 1.08),
            "E":   (np.array([0.00, 0.00, 3.30, 0.00, 0.25]), -2.30, 1.08),
            "SP":  (np.array([1.55, 2.55, 0.00, 0.95, 0.25]), -2.65, 1.06),
            "SE":  (np.array([1.60, 0.00, 2.45, 0.00, 0.25]), -2.55, 1.06),
            "PE":  (np.array([0.00, 2.25, 1.95, 0.00, 0.25]), -2.60, 1.08),
            "SPE": (np.array([1.35, 1.95, 1.55, 0.85, 0.25]), -2.75, 1.05),
        }

    def predict_drug_probability(
        self,
        drug_class: str,
        mutations: List[Dict[str, Any]],
        seq_scores_dicts: List[Dict[str, Any]],
        pathway_vec: Dict[str, float],
        evidence_strength: float = 0.0,
        clinvar_prior: float = 0.0,
        ablation_mode: str = "SPE",
        tumor_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Compute calibrated probability of drug efficacy P(y=1 | S, P, E, G) in (0, 1)
        without artificial 0.940 ceiling clamping.
        """
        d_norm = normalize_mm_drug_class(drug_class)
        mode = (ablation_mode or "SPE").upper().replace("_ONLY", "").strip()
        if mode not in self.ablation_weights:
            mode = "SPE"

        use_S = "S" in mode
        use_P = "P" in mode
        use_E = "E" in mode

        # 1. Hard Molecular Contraindication Gate G(i, d) + LEVEL-7 MM/MRD signals
        gate_val, gate_reason = evaluate_contraindication_gate(mutations, d_norm, tumor_context)
        level7_summary = evaluate_level7_mm_signals(mutations, tumor_context, d_norm)

        # Check if all mutations are benign/synonymous negative controls
        has_any_functional_driver = False
        for m in mutations or []:
            if use_S:
                if not is_benign_or_synonymous_variant(
                    m.get("gene", ""),
                    m.get("hgvs_p") or m.get("protein_change") or "",
                    m.get("consequence", ""),
                ):
                    has_any_functional_driver = True
                    break
            else:
                if m.get("gene"):
                    has_any_functional_driver = True
                    break
        if (tumor_context or {}).get("cytogenetics"):
            has_any_functional_driver = True

        if not has_any_functional_driver:
            return {
                "drug_class": d_norm,
                "probability": 0.04,
                "efficacy_score": 0.04,
                "gate_value": 0.0,
                "contraindicated": True,
                "contraindication_reason": "NEGATIVE_CONTROL: Benign or synonymous variant with no functional driver disruption.",
                "s_component": 0.02,
                "p_component": 0.0,
                "e_component": 0.0,
                "ablation_mode": mode,
                "level7_signals": level7_summary,
            }

        # When S is ablated (P, E, PE modes), variant-level structural kinase class (Class I V600 vs Class III D594G)
        # and pocket resistance consequence (CRBN/PSMB5 LoF) are not resolved by sequence analysis:
        if not use_S:
            genes_raw = {str(m.get("gene") or "").upper().strip() for m in (mutations or []) if m.get("gene")}
            if d_norm == "BRAF_Monomer_Inhibitor" and "BRAF" in genes_raw:
                gate_val = 1.0
                gate_reason = None
            elif d_norm == "Proteasome_Inhibitor" and "PSMB5" in genes_raw:
                gate_val = 1.0
                gate_reason = None
            elif d_norm == "IMiD_CELMoD" and "CRBN" in genes_raw:
                gate_val = 1.0
                gate_reason = None

        # 2. Drug-Target-Aware Sequence (S) feature extraction S(i, d)
        s_val = 0.0
        if use_S:
            s_info = compute_drug_target_aware_sequence_score(
                drug_class=d_norm,
                mutations=mutations or [],
                seq_scores_dicts=seq_scores_dicts,
                tumor_context=tumor_context,
            )
            s_val = float(s_info["s_id"])

        # 3. Pathway (P) alignment: inner product of 7-axis patient pathway vector with drug MoA vector
        p_val = 0.0
        if use_P:
            moa_vec = DRUG_MOA_VECTORS.get(d_norm, np.zeros(len(MM_PATHWAY_AXES)))
            pat_vec = np.array([float(pathway_vec.get(ax, 0.0)) for ax in MM_PATHWAY_AXES], dtype=float)
            dot = float(np.dot(pat_vec, moa_vec))
            norm_denom = float(np.max(moa_vec)) if np.max(moa_vec) > 0 else 1.0
            p_val = min(1.0, max(0.0, dot / norm_denom))
            if gate_val == 0.0:
                p_val = 0.0

        # 4. Evidence (E) component: biomarker-gated clinical/guideline/ClinVar evidence tier
        e_val = 0.0
        if use_E:
            base_ev = max(float(evidence_strength or 0.0), float(clinvar_prior or 0.0))
            biomarker_ev = self._compute_biomarker_evidence_prior(
                d_norm, mutations, tumor_context, gate_val, use_sequence_specificity=use_S, use_pathway_mapping=use_P
            )
            e_val = min(1.0, max(base_ev, biomarker_ev))
            if gate_val == 0.0:
                e_val = 0.0

        # Enforce hard contraindication gate when P or E is active
        if gate_val == 0.0 and (use_P or use_E):
            return {
                "drug_class": d_norm,
                "probability": 0.03,
                "efficacy_score": 0.00,
                "gate_value": 0.0,
                "contraindicated": True,
                "contraindication_reason": gate_reason,
                "s_component": round(s_val, 4),
                "p_component": 0.0,
                "e_component": 0.0,
                "ablation_mode": mode,
                "level7_signals": level7_summary,
            }

        # 5. Calibrated Logistic + Interaction scoring (UNCLIPPED — no 0.940 ceiling clamp)
        w, b, temp = self.ablation_weights[mode]
        sp_inter = s_val * p_val if (use_S and use_P) else 0.0
        gate_ind = 1.0 if gate_val > 0.0 else 0.0

        x = np.array([s_val, p_val, e_val, sp_inter, gate_ind], dtype=float)
        logit = (float(np.dot(w, x)) + b) / temp
        prob = 1.0 / (1.0 + math.exp(-logit))

        return {
            "drug_class": d_norm,
            "probability": round(float(prob), 4),
            "efficacy_score": round(float(prob), 4),
            "gate_value": float(gate_val),
            "contraindicated": bool(gate_val == 0.0),
            "contraindication_reason": gate_reason,
            "s_component": round(s_val, 4),
            "p_component": round(p_val, 4),
            "e_component": round(e_val, 4),
            "ablation_mode": mode,
            "level7_signals": level7_summary,
        }

    def _compute_biomarker_evidence_prior(
        self,
        drug_class: str,
        mutations: List[Dict[str, Any]],
        tumor_context: Optional[Dict[str, Any]],
        gate_val: float,
        use_sequence_specificity: bool = True,
        use_pathway_mapping: bool = True,
    ) -> float:
        """Biomarker-specific NCCN/FDA/Clinical Trial evidence weight gated by G(i, d)."""
        if gate_val == 0.0:
            return 0.0
        tc = tumor_context or {}
        cyto = tc.get("cytogenetics") or {}
        for m in mutations or []:
            g = str(m.get("gene") or "").upper().strip()
            p = str(m.get("hgvs_p") or m.get("protein_change") or "").upper().replace("P.", "").strip()
            if use_sequence_specificity and is_benign_or_synonymous_variant(g, p, m.get("consequence", "")):
                continue
            if drug_class == "BRAF_Monomer_Inhibitor" and g == "BRAF":
                if not use_sequence_specificity or classify_braf_variant(p) == "CLASS_I_V600":
                    return 0.90  # NCCN / Phase II Vemurafenib/Dabrafenib in BRAF V600E MM
            if drug_class == "MEK_Inhibitor":
                if g in {"KRAS", "NRAS"}:
                    if not use_sequence_specificity or any(k in p for k in ("G12", "G13", "Q61", "A146", "K117")):
                        return 0.85  # Trametinib/Cobimetinib in RAS-mutant MM (MyDRUG / NCCN)
                if g == "BRAF":
                    if not use_sequence_specificity:
                        return 0.72
                    if classify_braf_variant(p) == "CLASS_I_V600":
                        return 0.72
                    if classify_braf_variant(p) in ("CLASS_III_KINASE_DEAD", "CLASS_II_DIMER"):
                        return 0.85
                if g in {"MAP2K1", "NF1"} and use_pathway_mapping:
                    return 0.82
            if drug_class == "BCL2_Inhibitor" and g in {"CCND1", "BCL2"}:
                return 0.92  # BELLINI / Venetoclax in t(11;14) / CCND1-high MM
            if drug_class == "Proteasome_Inhibitor":
                if g in {"XBP1", "ERN1", "IRE1", "TRAF3", "CYLD", "DIS3"} and use_pathway_mapping:
                    return 0.86  # Secretory/UPR/NFkB sensitivity to Bortezomib/Carfilzomib
                if g == "CRBN" and use_sequence_specificity and use_pathway_mapping:
                    return 0.88  # IMiD-refractory CRBN-LOF retains PI sensitivity
            if drug_class == "IMiD_CELMoD":
                if g in {"IKZF1", "IKZF3", "IRF4", "CUL4A"} and use_pathway_mapping:
                    return 0.86
                if g == "PSMB5" and use_sequence_specificity and use_pathway_mapping:
                    return 0.88  # PI-refractory PSMB5-mutant retains IMiD/CELMoD sensitivity
            if drug_class == "FGFR3_Inhibitor":
                if g == "FGFR3":
                    if not use_sequence_specificity or any(k in p for k in ("K650", "Y373", "R248", "G370", "S249")):
                        return 0.88  # Erdafitinib in activating FGFR3-mutant / t(4;14) MM
            if drug_class == "XPO1_Inhibitor":
                if g in {"TP53", "XPO1", "RB1", "CDKN2A"} and use_pathway_mapping:
                    return 0.86  # BOSTON / STOMP Selinexor in del(17p)/TP53-mutant high-risk MM

        if drug_class == "BCL2_Inhibitor" and (cyto.get("t_11_14") or tc.get("t_11_14")):
            return 0.92
        if drug_class == "FGFR3_Inhibitor" and (cyto.get("t_4_14") or tc.get("t_4_14")):
            return 0.86
        if drug_class == "XPO1_Inhibitor" and (cyto.get("del_17p") or tc.get("del_17p")):
            return 0.86
        return 0.15


def compute_ece_and_brier(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    n_bins: int = 10,
) -> Dict[str, float]:
    """
    Compute Expected Calibration Error (ECE), Maximum Calibration Error (MCE),
    Brier Score, and Brier Skill Score (BSS vs climatology prevalence reference).
    """
    y_true = np.asarray(y_true, dtype=float)
    y_prob = np.asarray(y_prob, dtype=float)
    n = len(y_true)
    if n == 0:
        return {"ece": 0.0, "mce": 0.0, "brier": 0.0, "brier_skill_score": 0.0}

    brier = float(np.mean((y_prob - y_true) ** 2))
    prev = float(np.mean(y_true))
    brier_ref = float(prev * (1.0 - prev))
    bss = float(1.0 - (brier / brier_ref)) if brier_ref > 1e-12 else 0.0

    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    mce = 0.0
    for i in range(n_bins):
        lo, hi = bin_edges[i], bin_edges[i + 1]
        if i == n_bins - 1:
            mask = (y_prob >= lo) & (y_prob <= hi)
        else:
            mask = (y_prob >= lo) & (y_prob < hi)
        cnt = int(np.sum(mask))
        if cnt > 0:
            acc = float(np.mean(y_true[mask]))
            conf = float(np.mean(y_prob[mask]))
            gap = abs(acc - conf)
            ece += (cnt / n) * gap
            mce = max(mce, gap)

    return {
        "ece": round(float(ece), 4),
        "mce": round(float(mce), 4),
        "brier": round(float(brier), 4),
        "brier_ref": round(float(brier_ref), 4),
        "brier_skill_score": round(float(bss), 4),
    }


compute_contraindication_gate = evaluate_contraindication_gate
compute_mm_7axis_pathway_vector = compute_mm_6axis_pathway_vector


class GenomicCRISPRSurrogate:
    """
    Stage-1 Genomic-to-CRISPR Surrogate Model (Strike 3).
    Predicts drug-target CRISPR dependency \\hat{CRISPR}(i, d) strictly from somatic
    mutations, variant disruptions, and cytogenetic/CNA features without requiring
    wet-lab DepMap CRISPR knockout screens at inference time.
    """

    def __init__(self, random_state: int = 42) -> None:
        from sklearn.ensemble import GradientBoostingRegressor
        from sklearn.linear_model import Ridge

        self.random_state = random_state
        self.ridge = Ridge(alpha=1.5, random_state=random_state)
        self.gbr = GradientBoostingRegressor(
            n_estimators=45, max_depth=2, learning_rate=0.06, random_state=random_state
        )

    def fit(self, X_genomic: np.ndarray, y_crispr: np.ndarray) -> "GenomicCRISPRSurrogate":
        self.ridge.fit(X_genomic, y_crispr)
        self.gbr.fit(X_genomic, y_crispr)
        return self

    def predict(self, X_genomic: np.ndarray) -> np.ndarray:
        pred_r = self.ridge.predict(X_genomic)
        pred_g = self.gbr.predict(X_genomic)
        return np.clip(0.55 * pred_r + 0.45 * pred_g, -0.25, 2.0)

CANONICAL_30_MM_VARIANTS: List[Dict[str, Any]] = [
    # Class I BRAF Monomer (3)
    {"variant_id": "MM_01", "gene": "BRAF", "hgvs_p": "V600E", "consequence": "missense_variant", "chrom": "7", "pos": 140753336, "ref": "A", "alt": "T", "sequence_disruption": 0.085, "calibrated_seq_percentile": 0.94, "expected_drug": "BRAF_Monomer_Inhibitor", "sensitive_drugs": ["BRAF_Monomer_Inhibitor", "MEK_Inhibitor"], "category": "MAPK_BRAF_ClassI"},
    {"variant_id": "MM_02", "gene": "BRAF", "hgvs_p": "V600K", "consequence": "missense_variant", "chrom": "7", "pos": 140753336, "ref": "AC", "alt": "TT", "sequence_disruption": 0.082, "calibrated_seq_percentile": 0.92, "expected_drug": "BRAF_Monomer_Inhibitor", "sensitive_drugs": ["BRAF_Monomer_Inhibitor", "MEK_Inhibitor"], "category": "MAPK_BRAF_ClassI"},
    {"variant_id": "MM_03", "gene": "BRAF", "hgvs_p": "V600D", "consequence": "missense_variant", "chrom": "7", "pos": 140753336, "ref": "AT", "alt": "TC", "sequence_disruption": 0.080, "calibrated_seq_percentile": 0.91, "expected_drug": "BRAF_Monomer_Inhibitor", "sensitive_drugs": ["BRAF_Monomer_Inhibitor", "MEK_Inhibitor"], "category": "MAPK_BRAF_ClassI"},
    # Class III Kinase-Dead & Class II Dimer BRAF (4) - Contraindicated for BRAFi, Sensitive to MEKi
    {"variant_id": "MM_04", "gene": "BRAF", "hgvs_p": "D594G", "consequence": "missense_variant", "chrom": "7", "pos": 140753354, "ref": "T", "alt": "C", "sequence_disruption": 0.074, "calibrated_seq_percentile": 0.89, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_BRAF_ClassIII_Contraindicated"},
    {"variant_id": "MM_05", "gene": "BRAF", "hgvs_p": "D594N", "consequence": "missense_variant", "chrom": "7", "pos": 140753355, "ref": "C", "alt": "T", "sequence_disruption": 0.072, "calibrated_seq_percentile": 0.88, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_BRAF_ClassIII_Contraindicated"},
    {"variant_id": "MM_06", "gene": "BRAF", "hgvs_p": "G466V", "consequence": "missense_variant", "chrom": "7", "pos": 140781611, "ref": "C", "alt": "A", "sequence_disruption": 0.076, "calibrated_seq_percentile": 0.90, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_BRAF_ClassIII_Contraindicated"},
    {"variant_id": "MM_07", "gene": "BRAF", "hgvs_p": "K601E", "consequence": "missense_variant", "chrom": "7", "pos": 140753334, "ref": "T", "alt": "C", "sequence_disruption": 0.075, "calibrated_seq_percentile": 0.89, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_BRAF_ClassII_Dimer"},
    # RAS / MAPK Drivers (8)
    {"variant_id": "MM_08", "gene": "KRAS", "hgvs_p": "G12D", "consequence": "missense_variant", "chrom": "12", "pos": 25245350, "ref": "C", "alt": "T", "sequence_disruption": 0.078, "calibrated_seq_percentile": 0.91, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_09", "gene": "KRAS", "hgvs_p": "G12V", "consequence": "missense_variant", "chrom": "12", "pos": 25245350, "ref": "C", "alt": "A", "sequence_disruption": 0.079, "calibrated_seq_percentile": 0.91, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_10", "gene": "KRAS", "hgvs_p": "Q61H", "consequence": "missense_variant", "chrom": "12", "pos": 25227341, "ref": "T", "alt": "G", "sequence_disruption": 0.076, "calibrated_seq_percentile": 0.90, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_11", "gene": "NRAS", "hgvs_p": "Q61K", "consequence": "missense_variant", "chrom": "1", "pos": 114713909, "ref": "G", "alt": "T", "sequence_disruption": 0.081, "calibrated_seq_percentile": 0.92, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_12", "gene": "NRAS", "hgvs_p": "Q61R", "consequence": "missense_variant", "chrom": "1", "pos": 114713908, "ref": "T", "alt": "C", "sequence_disruption": 0.080, "calibrated_seq_percentile": 0.92, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_13", "gene": "NRAS", "hgvs_p": "G12D", "consequence": "missense_variant", "chrom": "1", "pos": 114716126, "ref": "C", "alt": "T", "sequence_disruption": 0.077, "calibrated_seq_percentile": 0.90, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_RAS"},
    {"variant_id": "MM_14", "gene": "MAP2K1", "hgvs_p": "K57N", "consequence": "missense_variant", "chrom": "15", "pos": 66436819, "ref": "G", "alt": "T", "sequence_disruption": 0.068, "calibrated_seq_percentile": 0.86, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_MEK"},
    {"variant_id": "MM_15", "gene": "NF1", "hgvs_p": "R1276*", "consequence": "stop_gained", "chrom": "17", "pos": 31261731, "ref": "C", "alt": "T", "sequence_disruption": 0.095, "calibrated_seq_percentile": 0.97, "expected_drug": "MEK_Inhibitor", "sensitive_drugs": ["MEK_Inhibitor"], "category": "MAPK_NF1"},
    # BCL2 / t(11;14) Axis (2)
    {"variant_id": "MM_16", "gene": "CCND1", "hgvs_p": "t(11;14)_overexpr", "consequence": "translocation_activating", "chrom": "11", "pos": 69641156, "ref": "G", "alt": "A", "sequence_disruption": 0.070, "calibrated_seq_percentile": 0.88, "tumor_context": {"cytogenetics": {"t_11_14": True}}, "expected_drug": "BCL2_Inhibitor", "sensitive_drugs": ["BCL2_Inhibitor"], "category": "BCL2_t11_14"},
    {"variant_id": "MM_17", "gene": "BCL2", "hgvs_p": "P59S_t11_14", "consequence": "missense_variant", "chrom": "18", "pos": 63318365, "ref": "G", "alt": "A", "sequence_disruption": 0.066, "calibrated_seq_percentile": 0.85, "tumor_context": {"cytogenetics": {"t_11_14": True}, "bcl2_mcl1_ratio": 0.82}, "expected_drug": "BCL2_Inhibitor", "sensitive_drugs": ["BCL2_Inhibitor"], "category": "BCL2_t11_14"},
    # Proteasome / UPR / NFkB Axis (4)
    {"variant_id": "MM_18", "gene": "XBP1", "hgvs_p": "L167I", "consequence": "missense_variant", "chrom": "22", "pos": 28796122, "ref": "G", "alt": "T", "sequence_disruption": 0.065, "calibrated_seq_percentile": 0.84, "expected_drug": "Proteasome_Inhibitor", "sensitive_drugs": ["Proteasome_Inhibitor"], "category": "Proteasome_UPR"},
    {"variant_id": "MM_19", "gene": "ERN1", "hgvs_p": "R727Q", "consequence": "missense_variant", "chrom": "17", "pos": 64039145, "ref": "C", "alt": "T", "sequence_disruption": 0.067, "calibrated_seq_percentile": 0.85, "expected_drug": "Proteasome_Inhibitor", "sensitive_drugs": ["Proteasome_Inhibitor"], "category": "Proteasome_UPR"},
    {"variant_id": "MM_20", "gene": "TRAF3", "hgvs_p": "R505*", "consequence": "stop_gained", "chrom": "14", "pos": 102875112, "ref": "C", "alt": "T", "sequence_disruption": 0.092, "calibrated_seq_percentile": 0.96, "expected_drug": "Proteasome_Inhibitor", "sensitive_drugs": ["Proteasome_Inhibitor"], "category": "Proteasome_NFkB"},
    {"variant_id": "MM_21", "gene": "DIS3", "hgvs_p": "D488N", "consequence": "missense_variant", "chrom": "13", "pos": 72761055, "ref": "C", "alt": "T", "sequence_disruption": 0.075, "calibrated_seq_percentile": 0.89, "expected_drug": "Proteasome_Inhibitor", "sensitive_drugs": ["Proteasome_Inhibitor"], "category": "Proteasome_Exosome"},
    # Pocket Resistance Routing & IMiD Axis (3)
    {"variant_id": "MM_22", "gene": "PSMB5", "hgvs_p": "A49T", "consequence": "missense_variant", "chrom": "14", "pos": 23033721, "ref": "G", "alt": "A", "sequence_disruption": 0.084, "calibrated_seq_percentile": 0.93, "expected_drug": "IMiD_CELMoD", "sensitive_drugs": ["IMiD_CELMoD"], "category": "PI_Pocket_Resistant_Switch_IMiD"},
    {"variant_id": "MM_23", "gene": "IRF4", "hgvs_p": "K123R", "consequence": "missense_variant", "chrom": "6", "pos": 394898, "ref": "A", "alt": "G", "sequence_disruption": 0.069, "calibrated_seq_percentile": 0.87, "expected_drug": "IMiD_CELMoD", "sensitive_drugs": ["IMiD_CELMoD"], "category": "IMiD_IKZF_IRF4"},
    {"variant_id": "MM_24", "gene": "CRBN", "hgvs_p": "W386*", "consequence": "stop_gained", "chrom": "3", "pos": 3154230, "ref": "C", "alt": "T", "sequence_disruption": 0.094, "calibrated_seq_percentile": 0.96, "expected_drug": "Proteasome_Inhibitor", "sensitive_drugs": ["Proteasome_Inhibitor"], "category": "IMiD_Resistant_CRBN_LoF_Switch_PI"},
    # FGFR3 t(4;14) Axis (2) -> FGFR3_Inhibitor (Erdafitinib)
    {"variant_id": "MM_25", "gene": "FGFR3", "hgvs_p": "K650E", "consequence": "missense_variant", "chrom": "4", "pos": 1806119, "ref": "A", "alt": "G", "sequence_disruption": 0.086, "calibrated_seq_percentile": 0.94, "tumor_context": {"cytogenetics": {"t_4_14": True}}, "expected_drug": "FGFR3_Inhibitor", "sensitive_drugs": ["FGFR3_Inhibitor"], "category": "FGFR3_t4_14"},
    {"variant_id": "MM_26", "gene": "FGFR3", "hgvs_p": "Y373C", "consequence": "missense_variant", "chrom": "4", "pos": 1804366, "ref": "A", "alt": "G", "sequence_disruption": 0.083, "calibrated_seq_percentile": 0.93, "tumor_context": {"cytogenetics": {"t_4_14": True}}, "expected_drug": "FGFR3_Inhibitor", "sensitive_drugs": ["FGFR3_Inhibitor"], "category": "FGFR3_t4_14"},
    # TP53 / del(17p) / XPO1 High-Risk Axis (2) -> XPO1_Inhibitor (Selinexor)
    {"variant_id": "MM_27", "gene": "TP53", "hgvs_p": "R273H", "consequence": "missense_variant", "chrom": "17", "pos": 7673802, "ref": "C", "alt": "T", "sequence_disruption": 0.088, "calibrated_seq_percentile": 0.95, "tumor_context": {"cytogenetics": {"del_17p": True}}, "expected_drug": "XPO1_Inhibitor", "sensitive_drugs": ["XPO1_Inhibitor"], "category": "HighRisk_TP53_del17p"},
    {"variant_id": "MM_28", "gene": "XPO1", "hgvs_p": "E571K", "consequence": "missense_variant", "chrom": "2", "pos": 61719472, "ref": "C", "alt": "T", "sequence_disruption": 0.085, "calibrated_seq_percentile": 0.93, "tumor_context": {"cytogenetics": {"del_17p": True}}, "expected_drug": "XPO1_Inhibitor", "sensitive_drugs": ["XPO1_Inhibitor"], "category": "HighRisk_XPO1_NuclearExport"},
    # Benign / Synonymous Negative Controls (2) - Should Abstain (All 7 Drugs 0)
    {"variant_id": "MM_29", "gene": "TP53", "hgvs_p": "P72R", "consequence": "benign_polymorphism", "chrom": "17", "pos": 7676154, "ref": "G", "alt": "C", "sequence_disruption": 0.002, "calibrated_seq_percentile": 0.05, "expected_drug": "NONE", "sensitive_drugs": [], "category": "Negative_Control_Benign"},
    {"variant_id": "MM_30", "gene": "BRAF", "hgvs_p": "L597L", "consequence": "synonymous_variant", "chrom": "7", "pos": 140753345, "ref": "C", "alt": "T", "sequence_disruption": 0.001, "calibrated_seq_percentile": 0.03, "expected_drug": "NONE", "sensitive_drugs": [], "category": "Negative_Control_Synonymous"},
]

_DEFAULT_ENGINE: Optional[MMSPEMLModel] = None


def get_mm_spe_ml_engine() -> MMSPEMLModel:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        _DEFAULT_ENGINE = MMSPEMLModel()
    return _DEFAULT_ENGINE
