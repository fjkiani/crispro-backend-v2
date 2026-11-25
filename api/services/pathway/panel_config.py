"""
Panel Configuration: Drug panel configuration management.

All prompt-dictated hand-typed `pathway_weights` float dictionaries have been removed.
Drug scoring is strictly driven by trained model artifacts (`crispro_sl_ml_v1_portable.json`,
`empirical_gene_drug_matrix_v1.json`, `pillar_e_v14_model.json`, `pillar_e_v12_model.json`,
and `mm_spe_ml_lolo_calibrated_weights_v2.json`).
"""
from __future__ import annotations

from typing import Any, Dict, List


# Multiple Myeloma 7-Class Therapeutic Panel (MM-SPE-ML v2)
DEFAULT_MM_PANEL: List[Dict[str, Any]] = [
    {
        "name": "MEK_Inhibitor",
        "legacy_name": "MEK inhibitor",
        "drug_class": "MEK_Inhibitor",
        "representative_drugs": ["Trametinib", "Cobimetinib", "Selumetinib"],
        "moa": "MAP2K1/2 (MEK1/2) allosteric inhibition blocking MAPK-ERK signaling in KRAS/NRAS/Class-III-BRAF mutant MM",
        "biomarker_gate": {
            "requires_any_pathway": ["P1_MAPK_ERK", "P2_BRAF_V600", "ras_mapk"],
            "contraindicated_if": [],
        },
    },
    {
        "name": "BRAF_Monomer_Inhibitor",
        "legacy_name": "BRAF inhibitor",
        "drug_class": "BRAF_Monomer_Inhibitor",
        "representative_drugs": ["Dabrafenib", "Vemurafenib", "Encorafenib"],
        "moa": "ATP-competitive monomeric Class I BRAF (V600E/K/D/R) kinase blockade; contraindicated in BRAF-WT or Class III kinase-dead BRAF due to paradoxical CRAF transactivation",
        "biomarker_gate": {
            "requires_demonstrated": ["BRAF_CLASS_I_V600"],
            "contraindicated_if": ["BRAF_WILD_TYPE", "BRAF_CLASS_III_KINASE_DEAD", "RAS_ACTIVATING_WITHOUT_BRAF_V600"],
            "reason_contraindicated": "Monomeric BRAF inhibitors cause paradoxical CRAF dimer transactivation and ERK hyperactivation in BRAF-wildtype, RAS-mutant, or Class III kinase-dead BRAF (D594G/N/A, G466V/E) tumors.",
        },
    },
    {
        "name": "BCL2_Inhibitor",
        "legacy_name": "BCL2 inhibitor",
        "drug_class": "BCL2_Inhibitor",
        "representative_drugs": ["Venetoclax"],
        "moa": "Selective BCL2 BH3-mimetic inducing mitochondrial apoptosis in t(11;14) CCND1-translocated / high BCL2:(MCL1+BCL2L1) ratio MM",
        "biomarker_gate": {
            "requires_demonstrated": ["BCL2_HIGH_OR_T11_14"],
            "contraindicated_if": ["MCL1_HIGH_WITHOUT_T11_14"],
        },
    },
    {
        "name": "Proteasome_Inhibitor",
        "legacy_name": "Proteasome inhibitor",
        "drug_class": "Proteasome_Inhibitor",
        "representative_drugs": ["Bortezomib", "Carfilzomib", "Ixazomib"],
        "moa": "26S proteasome beta5 subunit (PSMB5) inhibition triggering terminal unfolded protein response (XBP1/ERN1/IRE1) in secretory plasma cells; penalized by PSMB5 pocket mutations, 1q21 MCL1/CKS1B gain, or del(17p)/TP53 loss",
        "biomarker_gate": {
            "contraindicated_if": ["PSMB5_BINDING_POCKET_MUT"],
            "reason_contraindicated": "PSMB5 binding pocket mutations (A49T, A108T, G322A, M45I, C52F, T31A) sterically abrogate proteasome inhibitor binding.",
        },
    },
    {
        "name": "IMiD_CELMoD",
        "legacy_name": "IMiD",
        "drug_class": "IMiD_CELMoD",
        "representative_drugs": ["Lenalidomide", "Pomalidomide", "Iberdomide", "Mezigdomide"],
        "moa": "Cereblon (CRBN) E3 ubiquitin ligase modulation inducing neo-substrate degradation of IKZF1/IKZF3 and downregulation of IRF4/MYC; abrogated by CRBN loss-of-function or binding-pocket mutation",
        "biomarker_gate": {
            "contraindicated_if": ["CRBN_LOF_OR_POCKET_MUT"],
            "reason_contraindicated": "CRBN loss-of-function or IMiD-binding pocket mutation (Y384, W386, C391, H378, truncating) abolishes CRL4-CRBN E3 ligase recruitment of IKZF1/IKZF3.",
        },
    },
    {
        "name": "FGFR3_Inhibitor",
        "legacy_name": "FGFR3 inhibitor (Erdafitinib)",
        "drug_class": "FGFR3_Inhibitor",
        "representative_drugs": ["Erdafitinib"],
        "moa": "Pan-FGFR tyrosine kinase inhibition (Erdafitinib) for t(4;14)/FGFR3-activating mutations (K650E/M, Y373C, R248C) in high-risk MM",
        "biomarker_gate": {
            "requires_any_pathway": ["P6_FGFR3_t4_14", "P6_TP53_XPO1_FGFR3"],
            "contraindicated_if": [],
        },
    },
    {
        "name": "XPO1_Inhibitor",
        "legacy_name": "XPO1 inhibitor (Selinexor)",
        "drug_class": "XPO1_Inhibitor",
        "representative_drugs": ["Selinexor"],
        "moa": "Selective inhibitor of nuclear export (Selinexor / XPO1 inhibitor) restoring nuclear tumor suppressor retention in TP53/del(17p) high-risk MM",
        "biomarker_gate": {
            "requires_any_pathway": ["P7_TP53_XPO1_del17p", "P6_TP53_XPO1_FGFR3", "tp53"],
            "contraindicated_if": [],
        },
    },
]


# Ovarian cancer drug panel (scored exclusively from trained SL/OLS/Pillar-E artifacts)
DEFAULT_OVARIAN_PANEL: List[Dict[str, Any]] = [
    {
        "name": "gemcitabine",
        "drug_class": "cytidine_analog",
        "representative_drugs": ["Gemcitabine", "Cytarabine"],
        "moa": "nucleoside metabolic inhibitor / BER cytidine analog",
    },
    {"name": "olaparib", "representative_drugs": ["Olaparib"], "moa": "PARP inhibitor"},
    {"name": "niraparib", "representative_drugs": ["Niraparib"], "moa": "PARP inhibitor"},
    {"name": "rucaparib", "representative_drugs": ["Rucaparib"], "moa": "PARP inhibitor"},
    {"name": "talazoparib", "representative_drugs": ["Talazoparib"], "moa": "PARP inhibitor (high PARP-trapping potency)"},
    {"name": "carboplatin", "representative_drugs": ["Carboplatin", "Cisplatin"], "moa": "platinum alkylating agent"},
    {"name": "cisplatin", "representative_drugs": ["Cisplatin", "Carboplatin"], "moa": "platinum alkylating agent"},
    {"name": "paclitaxel", "representative_drugs": ["Paclitaxel", "Docetaxel"], "moa": "taxane chemotherapy"},
    {"name": "ceralasertib", "representative_drugs": ["Ceralasertib", "Berzosertib"], "moa": "ATR inhibitor"},
    {"name": "adavosertib", "representative_drugs": ["Adavosertib"], "moa": "WEE1 inhibitor"},
    {"name": "trametinib", "representative_drugs": ["Trametinib", "Selumetinib"], "moa": "MEK inhibitor"},
    {"name": "bevacizumab", "representative_drugs": ["Bevacizumab"], "moa": "anti-VEGF"},
    {"name": "pembrolizumab", "representative_drugs": ["Pembrolizumab"], "moa": "anti-PD-1"},
    {"name": "ivermectin", "representative_drugs": ["Ivermectin"], "moa": "antiparasitic (repurposing hypothesis; preclinical-only in gyn/ovarian)"},
]


# Breast cancer drug panel
DEFAULT_BREAST_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "representative_drugs": ["Olaparib"], "moa": "PARP inhibitor"},
    {"name": "talazoparib", "representative_drugs": ["Talazoparib"], "moa": "PARP inhibitor (high PARP-trapping potency)"},
    {"name": "ceralasertib", "representative_drugs": ["Ceralasertib", "Berzosertib"], "moa": "ATR inhibitor"},
    {"name": "adavosertib", "representative_drugs": ["Adavosertib"], "moa": "WEE1 inhibitor"},
    {"name": "palbociclib", "representative_drugs": ["Palbociclib", "Ribociclib", "Abemaciclib"], "moa": "CDK4/6 inhibitor"},
    {"name": "alpelisib", "representative_drugs": ["Alpelisib"], "moa": "PI3Kalpha inhibitor"},
    {"name": "trametinib", "representative_drugs": ["Trametinib"], "moa": "MEK inhibitor"},
    {"name": "pembrolizumab", "representative_drugs": ["Pembrolizumab"], "moa": "anti-PD-1"},
]


# Prostate cancer drug panel
DEFAULT_PROSTATE_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "representative_drugs": ["Olaparib"], "moa": "PARP inhibitor"},
    {"name": "talazoparib", "representative_drugs": ["Talazoparib"], "moa": "PARP inhibitor (high PARP-trapping potency)"},
    {"name": "rucaparib", "representative_drugs": ["Rucaparib"], "moa": "PARP inhibitor"},
    {"name": "ceralasertib", "representative_drugs": ["Ceralasertib"], "moa": "ATR inhibitor"},
    {"name": "adavosertib", "representative_drugs": ["Adavosertib"], "moa": "WEE1 inhibitor"},
]


# Synthetic lethality publication panel
DEFAULT_SL_PUBLICATION_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "representative_drugs": ["Olaparib"], "moa": "PARP inhibitor"},
    {"name": "niraparib", "representative_drugs": ["Niraparib"], "moa": "PARP inhibitor"},
    {"name": "rucaparib", "representative_drugs": ["Rucaparib"], "moa": "PARP inhibitor"},
    {"name": "talazoparib", "representative_drugs": ["Talazoparib"], "moa": "PARP inhibitor (high PARP-trapping potency)"},
    {"name": "ceralasertib", "representative_drugs": ["Ceralasertib"], "moa": "ATR inhibitor"},
    {"name": "adavosertib", "representative_drugs": ["Adavosertib"], "moa": "WEE1 inhibitor"},
]


# Colorectal cancer drug panel (biomarker-gated)
DEFAULT_CRC_PANEL: List[Dict[str, Any]] = [
    {
        "name": "5-fluorouracil",
        "representative_drugs": ["5-Fluorouracil"],
        "moa": "fluoropyrimidine antimetabolite, thymidylate synthase inhibition",
        "drug_class": "fluoropyrimidines",
        "biomarker_gate": None,
        "note": "backbone agent; component of FOLFOX/FOLFIRI and of the BreAK CRC-001 mFOLFOX6 backbone",
    },
    {
        "name": "capecitabine",
        "representative_drugs": ["Capecitabine", "5-Fluorouracil"],
        "moa": "oral fluoropyrimidine, prodrug of 5-fluorouracil",
        "drug_class": "fluoropyrimidines",
        "biomarker_gate": None,
        "note": "backbone agent; oral alternative to infusional 5-FU",
    },
    {
        "name": "panitumumab",
        "representative_drugs": ["Panitumumab", "Cetuximab"],
        "moa": "anti-EGFR IgG2 monoclonal antibody",
        "drug_class": "anti_egfr",
        "biomarker_gate": {
            "requires_demonstrated": ["RAS_WILD_TYPE"],
            "contraindicated_if_any": ["KRAS_MUTANT", "NRAS_MUTANT"],
            "unknown_status_is_not_eligibility": True,
            "reason_if_mutant": "no benefit and possible harm in RAS-mutant mCRC",
            "reason_if_unknown": "RAS wild-type must be demonstrated before anti-EGFR; unknown is not wild-type",
            "evidence": (
                "NCCN Colon Cancer v3.2024; PRIME extended-RAS (panitumumab-FOLFOX4); "
                "OPUS extended-RAS (cetuximab-FOLFOX4); ARCAD pooled individual-patient analysis"
            ),
        },
    },
    {
        "name": "cetuximab",
        "representative_drugs": ["Cetuximab"],
        "moa": "anti-EGFR IgG1 monoclonal antibody",
        "drug_class": "anti_egfr",
        "biomarker_gate": {
            "requires_demonstrated": ["RAS_WILD_TYPE"],
            "contraindicated_if_any": ["KRAS_MUTANT", "NRAS_MUTANT"],
            "unknown_status_is_not_eligibility": True,
            "reason_if_mutant": "no benefit and possible harm in RAS-mutant mCRC",
            "reason_if_unknown": "RAS wild-type must be demonstrated before anti-EGFR; unknown is not wild-type",
            "evidence": (
                "NCCN Colon Cancer v3.2024; OPUS extended-RAS; ARCAD pooled individual-patient analysis; "
                "ASPECCT establishes panitumumab non-inferiority to cetuximab in RAS-WT only"
            ),
        },
    },
    {
        "name": "bevacizumab",
        "representative_drugs": ["Bevacizumab"],
        "moa": "anti-VEGF-A monoclonal antibody",
        "drug_class": "anti_vegf",
        "biomarker_gate": None,
        "note": (
            "no validated predictive biomarker for benefit; included as a backbone agent. "
            "The cross-trial bevacizumab ETS30 comparison in this codebase is a NULL result "
            "with a 14.36 pp confidence interval and licenses no pooling."
        ),
    },
    {
        "name": "encorafenib",
        "representative_drugs": ["Encorafenib", "Dabrafenib"],
        "moa": "BRAF V600E kinase inhibitor; in CRC only as part of an anti-EGFR combination",
        "drug_class": "braf_inhibitors",
        "biomarker_gate": {
            "requires_demonstrated": ["BRAF_V600E"],
            "contraindicated_if_any": [],
            "unknown_status_is_not_eligibility": True,
            "requires_combination_partner": "anti_egfr",
            "monotherapy_prohibited": True,
            "reason_if_unknown": "BRAF V600E must be demonstrated; unknown is not V600E",
            "reason_monotherapy": (
                "single-agent BRAF inhibition is minimally active in CRC "
                "(vemurafenib monotherapy median PFS 2.1 months, median OS 7.7 months) "
                "because EGFR-mediated MAPK reactivation drives intrinsic resistance"
            ),
            "evidence": "BEACON CRC (encorafenib + cetuximab); BREAKWATER first-line; NCCN Colon Cancer v3.2024",
        },
    },
]


CRC_STATUS_MUTANT = "MUTANT"
CRC_STATUS_WILD_TYPE = "WILD_TYPE"
CRC_STATUS_UNKNOWN = "UNKNOWN"


def apply_crc_biomarker_gates(panel, biomarker_status):
    """Split a colorectal panel into scoreable and withheld drugs."""
    def status_of(token):
        if token == "RAS_WILD_TYPE":
            kras = (biomarker_status or {}).get("KRAS", CRC_STATUS_UNKNOWN)
            nras = (biomarker_status or {}).get("NRAS", CRC_STATUS_UNKNOWN)
            if CRC_STATUS_MUTANT in (kras, nras):
                return CRC_STATUS_MUTANT
            if kras == CRC_STATUS_WILD_TYPE and nras == CRC_STATUS_WILD_TYPE:
                return CRC_STATUS_WILD_TYPE
            return CRC_STATUS_UNKNOWN
        return (biomarker_status or {}).get(token, CRC_STATUS_UNKNOWN)

    allowed, withheld = [], []
    for drug in (panel or []):
        gate = (drug or {}).get("biomarker_gate")
        if not gate:
            allowed.append(drug)
            continue

        blocked_reason = None

        for token in gate.get("contraindicated_if_any") or []:
            gene = token.replace("_MUTANT", "")
            if (biomarker_status or {}).get(gene, CRC_STATUS_UNKNOWN) == CRC_STATUS_MUTANT:
                blocked_reason = {
                    "code": "CONTRAINDICATED",
                    "trigger": token,
                    "detail": gate.get("reason_if_mutant"),
                    "evidence": gate.get("evidence"),
                }
                break

        if blocked_reason is None:
            for token in gate.get("requires_demonstrated") or []:
                st = status_of(token)
                if st == CRC_STATUS_MUTANT and token == "RAS_WILD_TYPE":
                    blocked_reason = {
                        "code": "CONTRAINDICATED",
                        "trigger": "RAS_MUTANT",
                        "detail": gate.get("reason_if_mutant"),
                        "evidence": gate.get("evidence"),
                    }
                    break
                if st != CRC_STATUS_WILD_TYPE and token == "RAS_WILD_TYPE":
                    blocked_reason = {
                        "code": "REQUIRED_BIOMARKER_NOT_DEMONSTRATED",
                        "trigger": token,
                        "observed_status": st,
                        "detail": gate.get("reason_if_unknown"),
                        "evidence": gate.get("evidence"),
                    }
                    break
                if token != "RAS_WILD_TYPE" and st != CRC_STATUS_MUTANT:
                    blocked_reason = {
                        "code": "REQUIRED_BIOMARKER_NOT_DEMONSTRATED",
                        "trigger": token,
                        "observed_status": st,
                        "detail": gate.get("reason_if_unknown"),
                        "evidence": gate.get("evidence"),
                    }
                    break

        if blocked_reason is None and gate.get("monotherapy_prohibited"):
            partner_class = gate.get("requires_combination_partner")
            partner_available = any(
                (d or {}).get("drug_class") == partner_class
                and (d or {}).get("name") in [a.get("name") for a in allowed]
                for d in (panel or [])
            )
            if not partner_available:
                blocked_reason = {
                    "code": "COMBINATION_PARTNER_UNAVAILABLE",
                    "trigger": partner_class,
                    "detail": gate.get("reason_monotherapy"),
                    "evidence": gate.get("evidence"),
                }

        if blocked_reason is None:
            allowed.append(drug)
        else:
            entry = dict(drug)
            entry["withheld_reason"] = blocked_reason
            withheld.append(entry)

    return allowed, withheld


# Melanoma drug panel
DEFAULT_MELANOMA_PANEL: List[Dict[str, Any]] = [
    {"name": "BRAF inhibitor", "moa": "MAPK blockade", "representative_drugs": ["dabrafenib", "vemurafenib", "encorafenib"]},
    {"name": "MEK inhibitor", "moa": "MAPK downstream blockade", "representative_drugs": ["trametinib", "cobimetinib", "selumetinib"]},
    {"name": "pembrolizumab", "representative_drugs": ["pembrolizumab"], "moa": "anti-PD-1"},
    {"name": "nivolumab", "representative_drugs": ["nivolumab"], "moa": "anti-PD-1"},
    {"name": "ipilimumab", "representative_drugs": ["ipilimumab"], "moa": "anti-CTLA-4"},
]


def get_default_panel() -> List[Dict[str, Any]]:
    """Get the default MM drug panel configuration."""
    return DEFAULT_MM_PANEL.copy()


def get_panel_for_disease(disease: str = None) -> List[Dict[str, Any]]:
    """Get disease-specific drug panel."""
    if not disease:
        return get_default_panel()

    disease_lower = disease.lower().replace(" ", "_")

    if "sl_publication" in disease_lower or disease_lower in {"sl", "synthetic_lethality"}:
        return DEFAULT_SL_PUBLICATION_PANEL.copy()
    if "ovarian" in disease_lower:
        return DEFAULT_OVARIAN_PANEL.copy()
    if "breast" in disease_lower:
        return DEFAULT_BREAST_PANEL.copy()
    if "prostate" in disease_lower:
        return DEFAULT_PROSTATE_PANEL.copy()
    if "melanoma" in disease_lower:
        return DEFAULT_MELANOMA_PANEL.copy()
    if "myeloma" in disease_lower or disease_lower == "mm":
        return DEFAULT_MM_PANEL.copy()
    if (
        "colorectal" in disease_lower
        or "colon" in disease_lower
        or "rectal" in disease_lower
        or disease_lower in {"crc", "mcrc"}
    ):
        return DEFAULT_CRC_PANEL.copy()

    return get_default_panel()
