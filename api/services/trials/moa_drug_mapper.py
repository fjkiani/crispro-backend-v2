"""Deterministic trial title/drug → moa_15d_weights (never reverse-project command-r7b).

RUO. Extra slots (CDK4/6, FOLR1-DM4) live in moa_extra_weights so W_MoA 8×15 stays intact.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

MOA_15_CLASSES = [
    "FOLFOX_Oxaliplatin",
    "FOLFIRI_Irinotecan_TOP1",
    "Anti_VEGF_Bev",
    "Anti_EGFR",
    "Anti_PD1_PDL1",
    "Anti_CTLA4",
    "Vaccine_STC1010",
    "Pan_RAS_Daraxonrasib",
    "BRAF_Encorafenib",
    "MEK_Cobimetinib",
    "ATR_WEE1_Inhibitor",
    "PARP_Inhibitor",
    "BCLxL_Dasatinib_Senolytic",
    "CEACAM5_TOP1_ADC",
    "BACE1_GBM_Targeted",
]

# (pattern, moa_15_slot|None, extra_slot|None, weight)
# First match wins per drug family; multiple families can fire.
_DRUG_RULES: List[Tuple[str, Optional[str], Optional[str], float]] = [
    # CDK4/6 — NOT ATR
    (r"\babemaciclib\b|\bpalbociclib\b|\bribociclib\b", None, "CDK4_6_Inhibitor", 1.0),
    # FOLR1 DM4 ADC — NOT CEACAM5 TOP1
    (r"\bmirvetuximab\b|\bsoravtansine\b|\bfolv\b", None, "FOLR1_DM4_ADC", 1.0),
    # ATR / WEE1
    (r"\bceralasertib\b|\bazd6738\b|\bberzosertib\b|\bm6620\b|\batr\s*inhib", "ATR_WEE1_Inhibitor", None, 1.0),
    (r"\badavosertib\b|\bmk-?1775\b|\bwee1\b", "ATR_WEE1_Inhibitor", None, 1.0),
    # PARP
    (r"\bolaparib\b|\bniraparib\b|\brucaparib\b|\btalazoparib\b|\bparp\b", "PARP_Inhibitor", None, 1.0),
    # PD-1 / PD-L1
    (r"\bpembrolizumab\b|\bnivolumab\b|\bcemiplimab\b|\bdostarlimab\b|\bpembro\b", "Anti_PD1_PDL1", None, 1.0),
    (r"\bdurvalumab\b|\batezolizumab\b|\bavelumab\b|\bpd-?l1\b", "Anti_PD1_PDL1", None, 1.0),
    # CTLA-4
    (r"\bipilimumab\b|\btremelimumab\b|\bctla-?4\b", "Anti_CTLA4", None, 1.0),
    # EGFR
    (r"\bcetuximab\b|\bpanitumumab\b|\banti-?egfr\b", "Anti_EGFR", None, 1.0),
    # VEGF
    (r"\bbevacizumab\b|\bbev\b|\baflibercept\b|\bramuscirumab\b", "Anti_VEGF_Bev", None, 1.0),
    # RAS
    (r"\bdaraxonrasib\b|\brmc-?6236\b|\badagrasib\b|\bsotorasib\b|\bpan-?ras\b", "Pan_RAS_Daraxonrasib", None, 1.0),
    # BRAF / MEK
    (r"\bencorafenib\b|\bvemurafenib\b|\bdabrafenib\b", "BRAF_Encorafenib", None, 1.0),
    (r"\bcobimetinib\b|\btrametinib\b|\bbinimetinib\b|\bmek\b", "MEK_Cobimetinib", None, 0.9),
    # Chemo
    (r"\bfolfox\b|\boxaliplatin\b|\bcapox\b", "FOLFOX_Oxaliplatin", None, 0.9),
    (r"\bfolfiri\b|\birinotecan\b|\btopotecan\b", "FOLFIRI_Irinotecan_TOP1", None, 0.9),
    (r"\bcarboplatin\b|\bpaclitaxel\b|\btaxol\b", "FOLFOX_Oxaliplatin", None, 0.4),
    # CEACAM5 TOP1 ADC / TROP2 TOP1
    (r"\btusamitamab\b|\bsgn-?ceacam5\b|\bceacam5\b.*(?:adc|deruxtecan|top1)|(?:adc|deruxtecan).*ceacam5", "CEACAM5_TOP1_ADC", None, 1.0),
    (r"\btrastuzumab\s+deruxtecan\b|\bt-?dxd\b|\bdatopotamab\b|\bsacituzumab\b", "CEACAM5_TOP1_ADC", None, 0.7),
    # Vaccine / Brenus
    (r"\bstc-?1010\b|\bbrenus\b|\bvaccine\b", "Vaccine_STC1010", None, 1.0),
    # Senolytic
    (r"\bdasatinib\b|\bnavitoclax\b|\bbcl-?x?l\b|\bsenolytic\b", "BCLxL_Dasatinib_Senolytic", None, 1.0),
    # BACE1
    (r"\bbace1\b", "BACE1_GBM_Targeted", None, 1.0),
]

_CANCER_PATTERNS: List[Tuple[str, str]] = [
    (r"ovar(ian|y)|fallopian|primary peritoneal|peritoneal neoplasm|hgsoc|gynecolog|platinum[- ]resistant ovarian", "ovarian"),
    (r"colorectal|\bcrc\b|\bcolon\b|\brectal\b|\bmcrc\b|coadread", "colorectal"),
    (r"germ\s*cell|\bgct\b|testicular", "germ_cell"),
    (r"\bbreast\b|tnbc|her2\+?\s*breast", "breast"),
    (r"\blung\b|nsclc|sclc", "lung"),
    (r"melanoma", "melanoma"),
    (r"pancrea", "pancreatic"),
    (r"endometr", "endometrial"),
    (r"prostate", "prostate"),
    (r"glioblast|\bgbm\b|\bbrain\b", "brain"),
    (r"solid tumo(u)?r|solid malignan|advanced solid|advanced cancer|metastatic cancer|organ tumor", "solid_tumor"),
]

_DISEASE_ALIASES = {
    "colon": "colorectal",
    "crc": "colorectal",
    "colorectal cancer": "colorectal",
    "colon cancer": "colorectal",
    "rectal": "colorectal",
    "ovarian cancer": "ovarian",
    "ovary": "ovarian",
}


def empty_moa15() -> Dict[str, float]:
    return {k: 0.0 for k in MOA_15_CLASSES}


def infer_cancer_types(*texts: str) -> List[str]:
    blob = " ".join(t or "" for t in texts).lower()
    found: List[str] = []
    for pat, label in _CANCER_PATTERNS:
        if re.search(pat, blob, flags=re.I):
            if label not in found:
                found.append(label)
    return found or ["unknown"]


def normalize_disease_query(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    t = text.strip().lower()
    for alias, canon in _DISEASE_ALIASES.items():
        if alias in t:
            return canon
    for pat, label in _CANCER_PATTERNS:
        if re.search(pat, t, flags=re.I):
            return label
    return None


def map_drugs_to_moa15(text: str) -> Tuple[Dict[str, float], Dict[str, float], List[str]]:
    """Return (moa_15d_weights, moa_extra_weights, matched_rules)."""
    blob = text or ""
    weights = empty_moa15()
    extra: Dict[str, float] = {}
    matched: List[str] = []
    for pat, slot15, slot_extra, w in _DRUG_RULES:
        if re.search(pat, blob, flags=re.I):
            matched.append(pat)
            if slot15:
                weights[slot15] = max(weights[slot15], float(w))
            if slot_extra:
                extra[slot_extra] = max(extra.get(slot_extra, 0.0), float(w))
    return weights, extra, matched


def project_signed_8d(moa_15d: Dict[str, float], w_moa_matrix: List[List[float]]) -> Dict[str, float]:
    """learned_signed_8d = W_MoA @ m (W is 8×15)."""
    axes = [
        "d1_ddr_rs",
        "d2_hibernation_sen",
        "d3_rtk_egfr_addiction",
        "d4_ras_raf_oncogenic",
        "d5_io_effector",
        "d6_stroma_myeloid_barrier",
        "d7_surface_adc_payload",
        "d8_angio_metabolic_safety",
    ]
    m = [float(moa_15d.get(k, 0.0)) for k in MOA_15_CLASSES]
    out: Dict[str, float] = {}
    for i, axis in enumerate(axes):
        row = w_moa_matrix[i]
        out[axis] = float(sum(row[j] * m[j] for j in range(15)))
    return out


def narrative_patient_8d_priors(narrative: str) -> Dict[str, float]:
    """Disease-aware priors when no explicit patient_8d is supplied."""
    axes = {
        "d1_ddr_rs": 0.0,
        "d2_hibernation_sen": 0.0,
        "d3_rtk_egfr_addiction": 0.0,
        "d4_ras_raf_oncogenic": 0.0,
        "d5_io_effector": 0.0,
        "d6_stroma_myeloid_barrier": 0.0,
        "d7_surface_adc_payload": 0.0,
        "d8_angio_metabolic_safety": 0.0,
    }
    disease = normalize_disease_query(narrative)
    t = (narrative or "").lower()
    if disease == "colorectal" or any(k in t for k in ("colon", "crc", "colorectal", "rectal")):
        axes.update(
            {
                "d3_rtk_egfr_addiction": 0.35,
                "d4_ras_raf_oncogenic": 0.45,
                "d5_io_effector": 0.25,
                "d7_surface_adc_payload": 0.35,
                "d1_ddr_rs": 0.1,
            }
        )
    elif disease == "ovarian":
        axes.update({"d1_ddr_rs": 0.4, "d5_io_effector": 0.2, "d7_surface_adc_payload": 0.15})
    else:
        axes.update({"d5_io_effector": 0.2, "d1_ddr_rs": 0.2})
    if "kras" in t or "ras" in t:
        axes["d4_ras_raf_oncogenic"] = max(axes["d4_ras_raf_oncogenic"], 0.5)
    if "braf" in t:
        axes["d4_ras_raf_oncogenic"] = max(axes["d4_ras_raf_oncogenic"], 0.4)
    if "her2" in t or "egfr" in t:
        axes["d3_rtk_egfr_addiction"] = max(axes["d3_rtk_egfr_addiction"], 0.4)
    if "ceacam" in t or "adc" in t:
        axes["d7_surface_adc_payload"] = max(axes["d7_surface_adc_payload"], 0.4)
    if "msi" in t or "mmrd" in t or "dmmr" in t or "immunotherap" in t:
        axes["d5_io_effector"] = max(axes["d5_io_effector"], 0.45)
    return axes


def trial_eligible_for_disease(trial: Dict[str, Any], disease: Optional[str]) -> bool:
    if not disease:
        return True
    types = trial.get("cancer_types") or []
    if not types:
        types = infer_cancer_types(str(trial.get("title") or ""), str(trial.get("indication") or ""))
    types_l = {str(t).lower() for t in types}
    if disease == "colorectal":
        if "colorectal" in types_l:
            return True
        # allow solid_tumor ONLY if title also has CRC signal
        title = (trial.get("title") or "").lower()
        if any(k in title for k in ("colon", "colorectal", "crc", "rectal", "mcrc")):
            return True
        # reject ovarian-only / gct-only for CRC queries
        if types_l & {"ovarian", "germ_cell"} and "colorectal" not in types_l:
            return False
        if types_l == {"unknown"} or types_l == {"solid_tumor"}:
            # soft keep solid_tumor only if not clearly other disease
            if any(k in title for k in ("ovarian", "breast", "lung", "melanoma", "germ cell", "gct")):
                return False
            return False  # strict for CRC: require colorectal tag
        return "colorectal" in types_l
    if disease == "ovarian":
        if trial.get("hgsoc_eligible") is True:
            return True
        if trial.get("hgsoc_eligible") is False:
            return False
        if "germ_cell" in types_l and "ovarian" not in types_l:
            return False
        if "ovarian" in types_l or "solid_tumor" in types_l:
            return True
        return False
    if disease in types_l:
        return True
    if "solid_tumor" in types_l and disease not in {"germ_cell"}:
        return True
    return False
