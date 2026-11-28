"""Deterministic trial title/drug → MoA weights (15D v1 and 24D v2; never reverse-project command-r7b).

RUO. `map_drugs_to_moa24` covers all 24 columns of `crispro_8d_bilinear_decoder_v2.json`
(`MOA_15_CLASSES + MOA_9_EXT_CLASSES`), while `map_drugs_to_moa15` preserves backward-compatible
15D + `moa_extra_weights` slots (`CDK4_6_Inhibitor`, `FOLR1_DM4_ADC`).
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

MOA_9_EXT_CLASSES = [
    "VDR_Paricalcitol",
    "FAK_ROCK_Inhibitor",
    "mTORC2_Inhibitor",
    "PRMT5_MAT2A_MTAP",
    "EP300_CREBBP",
    "CDK2_PKMYT1",
    "MCL1_BCLxL_TW37",
    "FOLR1_ADC",
    "CDH6_ADC",
]

MOA_24_CLASSES = MOA_15_CLASSES + MOA_9_EXT_CLASSES

# (pattern, moa_15_slot|None, moa_24_slot|None, extra_slot|None, weight)
_DRUG_RULES_24: List[Tuple[str, Optional[str], Optional[str], Optional[str], float]] = [
    # CDK4/6 — NOT ATR, NOT CDK2/PKMYT1
    (r"\babemaciclib\b|\bpalbociclib\b|\bribociclib\b", None, None, "CDK4_6_Inhibitor", 1.0),
    # FOLR1 ADC: DM4/microtubule payload vs TOP1 exatecan payload (col 22 in 24D; extra in 15D)
    (
        r"\bsofetabart\b|\bly4170156\b|\brinatabart\b|\brina-?s\b|\bpro1184\b|\bazd5335\b",
        None,
        "FOLR1_ADC",
        "FOLR1_TOP1_ADC",
        1.0,
    ),
    (
        r"\bmirvetuximab\b|\bsoravtansine\b|\belahere\b|\bimgn853\b|\bluveltamab\b|\bstro-?002\b|"
        r"\bfarletuzumab\b|\bfolr1\b|folate\s+receptor\s+alpha|\bfr-?alpha\b|\bfolv\b",
        None,
        "FOLR1_ADC",
        "FOLR1_DM4_ADC",
        1.0,
    ),
    # CDH6 ADC (col 23 in 24D)
    (r"\braludotatug\b|\bds-?6000a?\b|\bcusp06\b|\bcdh6\b|cadherin-?6", None, "CDH6_ADC", "CDH6_TOP1_ADC", 1.0),
    # FAK / ROCK / Stromal-glucocorticoid-adhesion axis (col 16 in 24D)
    (
        r"\bdefactinib\b|\bvs-?6063\b|\bifebemtinib\b|\bin10018\b|\bavutometinib\b|\bvs-?6766\b|"
        r"\bfasudil\b|\bripasudil\b|\bbelumosudil\b|\brelacorilant\b|\bgsk2256098c?\b|\bcilengitide\b|"
        r"\bforetinib\b|\bintegrin\b|\bfak\b.*inhib|inhib.*\bfak\b|\bptk2\b|\brock\s*inhib|\bdefactinib\b",
        None,
        "FAK_ROCK_Inhibitor",
        None,
        1.0,
    ),
    (r"\bdefactinib\b|\bfak\b|\brock1\b|\brock2\b|\bgsk2256098c?\b", None, "FAK_ROCK_Inhibitor", None, 1.0),
    # VDR differentiation (col 15 in 24D)
    (r"\bparicalcitol\b|\bcalcitriol\b|\bdoxercalciferol\b|\binecalcitol\b|vitamin\s+d\s+receptor|\bvdr\b", None, "VDR_Paricalcitol", None, 1.0),
    # mTORC1/2 & RICTOR & BBB PI3K/mTOR (col 17 in 24D)
    (
        r"\bsapanisertib\b|\btak-?228\b|\bvistusertib\b|\bazd2014\b|\bazd8055\b|\bgne-?317\b|"
        r"\bpaxalisib\b|\bgdc-?0084\b|\bbuparlisib\b|\bbkm120\b|\beverolimus\b|\btemsirolimus\b|"
        r"\bgedatolisib\b|\bonatasertib\b|\bcc-?223\b|\biacs-?6274\b|\balpelisib\b|\bcapivasertib\b|"
        r"\balta2618\b|\bipatasertib\b|\binavolisib\b|\bmtorc2\b|\bmtorc1/2\b|\brictor\b|\bpi3k/mtor\b",
        None,
        "mTORC2_Inhibitor",
        None,
        1.0,
    ),
    # PRMT5 / MAT2A / MTAP (col 18 in 24D)
    (
        r"\bprmt5\b|\bmat2a\b|\bmtap\b|\bamg[\s-]*193\b|\bmrtx1719\b|\bbms-?986504\b|"
        r"\btng462\b|\btng908\b|\bide397\b|\bag-?270\b",
        None,
        "PRMT5_MAT2A_MTAP",
        None,
        1.0,
    ),
    # EP300 / CREBBP / EZH2 / TEAD chromatin remodeling (col 19 in 24D)
    (
        r"\binobrodib\b|\bccs1477\b|\bft-?6876\b|\bep300\b|\bcrebbp\b|\bp300/cbp\b|"
        r"\btulmimetostat\b|\bcpi-?0209\b|\btazemetostat\b|\bvalemetostat\b|\bezh2\b|\bsw-?682\b",
        None,
        "EP300_CREBBP",
        None,
        1.0,
    ),
    # CDK2 / PKMYT1 / KIF18A mitotic CIN (col 20 in 24D)
    (
        r"\bvls-?1488\b|\bsovilnesib\b|\bamg[\s-]*650\b|\bhtx-?201\b|\bkif18a\b",
        None,
        "CDK2_PKMYT1",
        "KIF18A_Mitotic_Kinesin",
        1.0,
    ),
    (
        r"\blunresertib\b|\brp-?6306\b|\beci-?830\b|\binx-?315\b|\bpf-?07104091\b|"
        r"\btagtociclib\b|\bincb123667\b|\bblu-?222\b|\barts-?021\b|\bnkt5097\b|\bcdk2\b|\bpkmyt1\b",
        None,
        "CDK2_PKMYT1",
        None,
        1.0,
    ),
    # MCL-1 / dual BCL-xL+MCL-1 (col 21 in 24D)
    (
        r"\btw-?37\b|\btapotoclax\b|\bamg[\s-]*176\b|\bmik665\b|\bs64315\b|\bazd5991\b|"
        r"\bpelcitoclax\b|\bapg-?1252\b|\bmcl-?1\b",
        None,
        "MCL1_BCLxL_TW37",
        None,
        1.0,
    ),
    # ATR / WEE1 / CHK1 / PARG / Pol-theta replication stress
    (
        r"\bceralasertib\b|\bazd6738\b|\bberzosertib\b|\bm6620\b|\btuvusertib\b|\bm1774\b|"
        r"\belimusertib\b|\bbay\s*1895344\b|\bcamonsertib\b|\brp-?3500\b|\bgartisertib\b|\bm4344\b|\batr\s*inhib",
        "ATR_WEE1_Inhibitor",
        "ATR_WEE1_Inhibitor",
        None,
        1.0,
    ),
    (
        r"\badavosertib\b|\bmk-?1775\b|\bazd1775\b|\bzenosertib\b|\bzn-?c3\b|\bapr-?1051\b|"
        r"\bprexasertib\b|\bsmp-?3124(?:lp)?\b|\bsyn818\b|\betx-?19477\b|\bide161\b|"
        r"\bmoma-?313\b|\bart6043\b|\bwee1\b|\bchk1\b|\bparg\b|\bpolq\b",
        "ATR_WEE1_Inhibitor",
        "ATR_WEE1_Inhibitor",
        None,
        1.0,
    ),
    # PARP
    (
        r"\bolaparib\b|\bniraparib\b|\brucaparib\b|\btalazoparib\b|\bveliparib\b|"
        r"\bsaruparib\b|\bazd5305\b|\bpamiparib\b|\bsenaparib\b|\bhs-?10502\b|\bfluzoparib\b|\bparp\b",
        "PARP_Inhibitor",
        "PARP_Inhibitor",
        None,
        1.0,
    ),
    # PD-1 / PD-L1
    (
        r"\bpembrolizumab\b|\bpembrollizumab\b|\bnivolumab\b|\bcemiplimab\b|\bdostarlimab\b|"
        r"\bretifanlimab\b|\bzimberelimab\b|\btoripalimab\b|\bsintilimab\b|\btislelizumab\b|\bpembro\b",
        "Anti_PD1_PDL1",
        "Anti_PD1_PDL1",
        None,
        1.0,
    ),
    (
        r"\bdurvalumab\b|\batezolizumab\b|\bavelumab\b|\bpd-?l1\b",
        "Anti_PD1_PDL1",
        "Anti_PD1_PDL1",
        None,
        1.0,
    ),
    # CTLA-4
    (r"\bipilimumab\b|\btremelimumab\b|\bctla-?4\b", "Anti_CTLA4", "Anti_CTLA4", None, 1.0),
    # EGFR / HER2 RTK & EGFR ADCs
    (
        r"\bcetuximab\b|\bpanitumumab\b|\banti-?egfr\b|\bosimertinib\b|\bazd9291\b|\bzorifertinib\b|"
        r"\bazd3759\b|\berlotinib\b|\bgefitinib\b|\blapatinib\b|\btucatinib\b|\bneratinib\b|"
        r"\bafatinib\b|\bdacomitinib\b|\bmocertatug\b|\brezetecan\b|\bbl-?b01d1\b|\begfr\s*tki\b",
        "Anti_EGFR",
        "Anti_EGFR",
        None,
        1.0,
    ),
    # VEGF
    (
        r"\bbevacizumab\b|\bbev\b|\baflibercept\b|\bramucirumab\b|\bramuscirumab\b|\blenvatinib\b|\bcediranib\b|\bforetinib\b",
        "Anti_VEGF_Bev",
        "Anti_VEGF_Bev",
        None,
        1.0,
    ),
    # RAS
    (
        r"\bdaraxonrasib\b|\brmc-?6236\b|\badagrasib\b|\bsotorasib\b|\bpan-?ras\b",
        "Pan_RAS_Daraxonrasib",
        "Pan_RAS_Daraxonrasib",
        None,
        1.0,
    ),
    # BRAF / MEK
    (r"\bencorafenib\b|\bvemurafenib\b|\bdabrafenib\b", "BRAF_Encorafenib", "BRAF_Encorafenib", None, 1.0),
    (r"\bcobimetinib\b|\btrametinib\b|\bbinimetinib\b|\bmek\b", "MEK_Cobimetinib", "MEK_Cobimetinib", None, 0.9),
    # Chemo
    (r"\bfolfox\b|\boxaliplatin\b|\bcapox\b", "FOLFOX_Oxaliplatin", "FOLFOX_Oxaliplatin", None, 0.9),
    (r"\btemozolomide\b|\btmz\b|\blomustine\b|\bccnu\b|\bcarmustine\b|\bbcnu\b", "FOLFOX_Oxaliplatin", "FOLFOX_Oxaliplatin", None, 0.6),
    (r"\bfolfiri\b|\birinotecan\b|\btopotecan\b", "FOLFIRI_Irinotecan_TOP1", "FOLFIRI_Irinotecan_TOP1", None, 0.9),
    (r"\bcarboplatin\b|\bpaclitaxel\b|\btaxol\b|\bgemcitabine\b", "FOLFOX_Oxaliplatin", "FOLFOX_Oxaliplatin", None, 0.4),
    # CEACAM5 DM4 vs TOP1 ADC / TROP2 TOP1 / Surface TOP1 ADCs
    (
        r"\btusamitamab\b|\bsar408701\b",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_DM4_ADC",
        1.0,
    ),
    (
        r"\bsgn-?ceacam5c?\b|\bprecemtabart\b|\bm9140\b|\bceacam5\b.*(?:adc|deruxtecan|top1|tocentecan)|(?:adc|deruxtecan).*ceacam5",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_TOP1_ADC",
        1.0,
    ),
    (
        r"\bdatopotamab\b|\bdato-?dxd\b|\bsacituzumab\b|\btrodelvy\b|\bmt-?302\b|\btrop-?2\b|\btacstd2\b",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_TOP1_ADC",
        "TACSTD2_TOP1_ADC",
        0.85,
    ),
    (
        r"\btrastuzumab\s+deruxtecan\b|\bt-?dxd\b|\bmgc026\b|\bsys6005\b|\bly4101174\b|\bly4052031\b",
        "CEACAM5_TOP1_ADC",
        "CEACAM5_TOP1_ADC",
        "SURFACE_TOP1_ADC",
        0.7,
    ),
    # Vaccine / Brenus / GBM peptide vaccine
    (r"\bstc-?1010\b|\bbrenus\b|\brindopepimut\b|\bcdx-?110\b|\bdcvax\b|\bsurvaxm\b|\bvaccine\b", "Vaccine_STC1010", "Vaccine_STC1010", None, 1.0),
    # Senolytic / BCL-xL
    (
        r"\bdasatinib\b|\bnavitoclax\b|\bdt2216\b|\babt-?263\b|\babt-?737\b|\bwehi-?539\b|\ba-?1331852\b|\bbcl-?x?l\b|\bsenolytic\b",
        "BCLxL_Dasatinib_Senolytic",
        "BCLxL_Dasatinib_Senolytic",
        None,
        1.0,
    ),
    # BCL-2 selective decoy (contraindicated in Door 2 BCL-xL dependency)
    (r"\bvenetoclax\b|\babt-?199\b", None, None, "BCL2_Selective_Decoy", 1.0),
    # BACE1 (GBM / BrM Dual Tumor + Myeloid Lock)
    (r"\bbace1\b|\bverubecestat\b|\bmk-?8931\b|\batabecestat\b|\bjnj-?54861911\b|\blanabecestat\b|\bazd3293\b|\belenbecestat\b", "BACE1_GBM_Targeted", "BACE1_GBM_Targeted", None, 1.0),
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
    (r"glioblast|\bgbm\b|\bglioma\b|astrocytoma|astroglioma|brain\s+met|cns\s+met|leptomeningeal|\bbrm\b|\bbrain\s+tumo", "brain"),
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
    "gbm": "brain",
    "glioblastoma": "brain",
    "glioma": "brain",
    "brm": "brain",
    "brain_metastasis": "brain",
    "brain metastases": "brain",
    "cns": "brain",
}


def empty_moa15() -> Dict[str, float]:
    return {k: 0.0 for k in MOA_15_CLASSES}


def empty_moa24() -> Dict[str, float]:
    return {k: 0.0 for k in MOA_24_CLASSES}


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
    """Return (moa_15d_weights, moa_extra_weights, matched_rules) for backward compatibility."""
    blob = text or ""
    weights = empty_moa15()
    extra: Dict[str, float] = {}
    matched: List[str] = []
    for pat, slot15, _slot24, slot_extra, w in _DRUG_RULES_24:
        if re.search(pat, blob, flags=re.I):
            matched.append(pat)
            if slot15:
                weights[slot15] = max(weights[slot15], float(w))
            if slot_extra:
                extra[slot_extra] = max(extra.get(slot_extra, 0.0), float(w))
    return weights, extra, matched


def map_drugs_to_moa24(text: str) -> Tuple[Dict[str, float], Dict[str, float], List[str]]:
    """Return (moa_24d_weights, moa_extra_weights, matched_rules) across all 24 W_MoA v2 columns."""
    blob = text or ""
    weights = empty_moa24()
    extra: Dict[str, float] = {}
    matched: List[str] = []
    for pat, _slot15, slot24, slot_extra, w in _DRUG_RULES_24:
        if re.search(pat, blob, flags=re.I):
            matched.append(pat)
            if slot24:
                weights[slot24] = max(weights[slot24], float(w))
            if slot_extra:
                extra[slot_extra] = max(extra.get(slot_extra, 0.0), float(w))
    return weights, extra, matched


def project_signed_8d(moa_weights: Dict[str, float], w_moa_matrix: List[List[float]]) -> Dict[str, float]:
    """learned_signed_8d = W_MoA @ m (supports both 8×24 v2 and 8×15 v1 matrices)."""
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
    if not w_moa_matrix or not w_moa_matrix[0]:
        return {ax: 0.0 for ax in axes}
    ncol = len(w_moa_matrix[0])
    if ncol >= 24:
        m = [float(moa_weights.get(k, 0.0)) for k in MOA_24_CLASSES]
        if m[22] == 0.0 and float(moa_weights.get("FOLR1_DM4_ADC", 0.0)) > 0.0:
            m[22] = float(moa_weights["FOLR1_DM4_ADC"])
        if m[23] == 0.0 and float(moa_weights.get("CDH6_TOP1_ADC", 0.0)) > 0.0:
            m[23] = float(moa_weights["CDH6_TOP1_ADC"])
        used_cols = 24
    else:
        m = [float(moa_weights.get(k, 0.0)) for k in MOA_15_CLASSES]
        used_cols = min(ncol, 15)
    out: Dict[str, float] = {}
    for i, axis in enumerate(axes):
        row = w_moa_matrix[i]
        out[axis] = float(sum(row[j] * m[j] for j in range(used_cols)))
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
    elif disease == "brain":
        axes.update({"d2_hibernation_sen": 0.55, "d3_rtk_egfr_addiction": 0.45, "d6_stroma_myeloid_barrier": 0.50, "d1_ddr_rs": 0.30})
    else:
        axes.update({"d5_io_effector": 0.2, "d1_ddr_rs": 0.2})
    if "kras" in t or "ras" in t:
        axes["d4_ras_raf_oncogenic"] = max(axes["d4_ras_raf_oncogenic"], 0.5)
    if "braf" in t:
        axes["d4_ras_raf_oncogenic"] = max(axes["d4_ras_raf_oncogenic"], 0.4)
    if "her2" in t or "egfr" in t:
        axes["d3_rtk_egfr_addiction"] = max(axes["d3_rtk_egfr_addiction"], 0.4)
    if "bace1" in t or "tmem119" in t or "microglia" in t:
        axes["d6_stroma_myeloid_barrier"] = max(axes["d6_stroma_myeloid_barrier"], 0.75)
        axes["d2_hibernation_sen"] = max(axes["d2_hibernation_sen"], 0.65)
    if "ceacam" in t or "adc" in t or "folr1" in t or "mirvetuximab" in t:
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
    if disease == "brain":
        title = (trial.get("title") or "").lower()
        cond_blob = " ".join(str(c) for c in (trial.get("conditions") or [])).lower()
        blob = f"{title} {cond_blob}"
        if any(k in blob for k in ("astronaut", "intracranial aneurysm", "idiopathic intracranial hypertension", "intracranial infection", "continuous glucose monitoring")):
            return False
        if "brain" in types_l or any(k in blob for k in ("glioblastoma", "glioma", "astrocytoma", "astroglioma", "brain met", "cns met", "leptomeningeal", "gbm")):
            return True
        if "solid_tumor" in types_l:
            return True
        return False
    if disease == "colorectal":
        if "colorectal" in types_l:
            return True
        title = (trial.get("title") or "").lower()
        if any(k in title for k in ("colon", "colorectal", "crc", "rectal", "mcrc")):
            return True
        if types_l & {"ovarian", "germ_cell"} and "colorectal" not in types_l:
            return False
        if types_l == {"unknown"} or types_l == {"solid_tumor"}:
            if any(k in title for k in ("ovarian", "breast", "lung", "melanoma", "germ cell", "gct")):
                return False
            return False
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
