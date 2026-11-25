"""
Panel Configuration: Drug panel configuration management.
"""
from typing import Dict, Any, List


# Multiple Myeloma 6-Class Therapeutic Panel (MM-SPE-ML v2)
DEFAULT_MM_PANEL: List[Dict[str, Any]] = [
    {
        "name": "MEK_Inhibitor",
        "legacy_name": "MEK inhibitor",
        "drug_class": "MEK_Inhibitor",
        "representative_drugs": ["Trametinib", "Cobimetinib", "Selumetinib"],
        "moa": "MAP2K1/2 (MEK1/2) allosteric inhibition blocking MAPK-ERK signaling in KRAS/NRAS/Class-III-BRAF mutant MM",
        "pathway_weights": {
            "P1_MAPK_ERK": 0.90,
            "P2_BRAF_V600": 0.65,
            "ras_mapk": 0.90,
            "tp53": 0.05,
        },
        "evidence_weight": 0.85,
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
        "pathway_weights": {
            "P2_BRAF_V600": 0.98,
            "P1_MAPK_ERK": 0.15,
            "ras_mapk": 0.80,
            "tp53": 0.00,
        },
        "evidence_weight": 0.90,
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
        "pathway_weights": {
            "P3_BCL2_t11_14_vs_MCL1": 0.95,
            "P6_TP53_XPO1_FGFR3": 0.10,
        },
        "evidence_weight": 0.92,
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
        "pathway_weights": {
            "P4_Proteasome_UPR": 0.92,
            "ras_mapk": 0.20,
            "tp53": 0.15,
        },
        "evidence_weight": 0.95,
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
        "pathway_weights": {
            "P5_CRBN_IKZF_IRF4": 0.92,
            "ras_mapk": 0.15,
            "tp53": 0.15,
        },
        "evidence_weight": 0.95,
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
        "pathway_weights": {
            "P6_FGFR3_t4_14": 0.98,
            "P6_TP53_XPO1_FGFR3": 0.95,
            "P1_MAPK_ERK": 0.12,
        },
        "evidence_weight": 0.85,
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
        "pathway_weights": {
            "P7_TP53_XPO1_del17p": 0.98,
            "P6_TP53_XPO1_FGFR3": 0.95,
            "tp53": 0.95,
        },
        "evidence_weight": 0.85,
        "biomarker_gate": {
            "requires_any_pathway": ["P7_TP53_XPO1_del17p", "P6_TP53_XPO1_FGFR3", "tp53"],
            "contraindicated_if": [],
        },
    },
]

# Ovarian cancer drug panel (orthogonal BER / HRR / ATR_RSS weights — no uniform ddr=1.0 ties)
DEFAULT_OVARIAN_PANEL: List[Dict[str, Any]] = [
    {
        "name": "gemcitabine",
        "drug_class": "cytidine_analog",
        "moa": "nucleoside metabolic inhibitor / BER cytidine analog",
        "pathway_weights": {"ber": 0.92, "atr_rss": 0.12, "ddr": 0.08},
    },
    {
        "name": "olaparib",
        "moa": "PARP inhibitor",
        "pathway_weights": {"hrr": 0.88, "parp_synthetic_lethality": 0.0, "ddr": 0.22},
    },
    {
        "name": "niraparib",
        "moa": "PARP inhibitor",
        "pathway_weights": {"hrr": 0.84, "parp_synthetic_lethality": 0.0, "ddr": 0.20},
    },
    {
        "name": "rucaparib",
        "moa": "PARP inhibitor",
        "pathway_weights": {"hrr": 0.80, "parp_synthetic_lethality": 0.0, "ddr": 0.18},
    },
    {
        "name": "carboplatin",
        "moa": "platinum alkylating agent",
        "pathway_weights": {"hrr": 0.70, "platinum_crosslink": 0.0, "ddr": 0.28, "ber": 0.15},
    },
    {
        "name": "cisplatin",
        "moa": "platinum alkylating agent",
        "pathway_weights": {"hrr": 0.68, "platinum_crosslink": 0.0, "ddr": 0.26, "ber": 0.12},
    },
    {"name": "paclitaxel", "moa": "taxane chemotherapy", "pathway_weights": {"tp53": 0.55, "atr_rss": 0.25, "ddr": 0.15}},

    {
        "name": "ceralasertib",
        "moa": "ATR inhibitor",
        "pathway_weights": {"atr_rss": 0.90, "atr_replication_stress": 0.0, "ddr": 0.14, "tp53": 0.08},
    },
    {
        "name": "adavosertib",
        "moa": "WEE1 inhibitor",
        "pathway_weights": {"atr_rss": 0.55, "wee1_g2m_checkpoint": 0.0, "tp53": 0.42, "ddr": 0.10},
    },
    {"name": "trametinib", "moa": "MEK inhibitor", "pathway_weights": {"ras_mapk": 1.0}},

    {"name": "bevacizumab", "moa": "anti-VEGF", "pathway_weights": {"vegf": 0.9}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},

    {"name": "ivermectin", "moa": "antiparasitic (repurposing hypothesis; preclinical-only in gyn/ovarian)", "pathway_weights": {}},
]



# Breast cancer drug panel (minimal for benchmarking)
DEFAULT_BREAST_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},
    {"name": "trametinib", "moa": "MEK inhibitor", "pathway_weights": {"ras_mapk": 1.0}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
]

# Prostate cancer drug panel (minimal for benchmarking)
DEFAULT_PROSTATE_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},
]



# Synthetic lethality publication panel (minimal, avoids non-specific chemo confounds)
# Goal: benchmark SL-specific ranking (PARP/ATR/WEE1) without carboplatin dominating ties.
DEFAULT_SL_PUBLICATION_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "niraparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "rucaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},

    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},

]

# ---------------------------------------------------------------------------
# Colorectal cancer drug panel
# ---------------------------------------------------------------------------
#
# Added because get_panel_for_disease() previously had NO colorectal branch, so
# every colorectal request fell through to get_default_panel() and was scored
# against DEFAULT_MM_PANEL - a multiple myeloma panel containing IMiD,
# Proteasome inhibitor and Anti-CD38, none of which have a role in colorectal
# cancer. The fallback was silent.
#
# TWO OF THESE FOUR CLASSES ARE BIOMARKER-GATED, AND THE GATE IS NOT OPTIONAL.
#
# anti-EGFR (panitumumab, cetuximab): no benefit and possible harm in RAS-mutant
#   disease. NCCN Colon Cancer v3.2024 states these agents show no clinical
#   benefit and may be associated with worse outcomes in KRAS/RAS-mutant mCRC.
#   Extended-RAS analyses of PRIME (panitumumab-FOLFOX4) and OPUS (cetuximab-
#   FOLFOX4) both show benefit confined to RAS wild-type with no benefit and
#   potential harm in any-RAS-mutant. The ARCAD pooled individual-patient
#   analysis finds no survival benefit in KRAS, NRAS or BRAF mutant disease.
#   The gate is written as "requires DEMONSTRATED RAS wild-type", not "blocked
#   if mutant", because unknown RAS status is not evidence of wild-type status.
#
# BRAF inhibitor (encorafenib): active in colorectal cancer only in combination
#   with an anti-EGFR antibody, and only in BRAF V600E disease. Single-agent
#   BRAF inhibition is minimally active in CRC - vemurafenib monotherapy gave a
#   median PFS of 2.1 months and median OS of 7.7 months - because EGFR-mediated
#   MAPK reactivation drives intrinsic resistance. BEACON established encorafenib
#   + cetuximab as the effective regimen. So the BRAF entry carries BOTH a
#   requirement for demonstrated BRAF V600E AND a declared combination partner
#   that is itself RAS-gated.
#
# fluoropyrimidines and bevacizumab carry no predictive biomarker gate. There is
# no validated predictive biomarker for bevacizumab benefit; it is included as a
# backbone agent, not as a biomarker-selected one.
#
# pathway_weights are mechanism-fit proxies for the existing scorer. They are NOT
# evidence of clinical benefit and must never be read as such. Eligibility is
# decided by the gate, not by the weight.

DEFAULT_CRC_PANEL: List[Dict[str, Any]] = [
    # --- fluoropyrimidine backbone: ungated -------------------------------
    {"name": "5-fluorouracil",
     "moa": "fluoropyrimidine antimetabolite, thymidylate synthase inhibition",
     "drug_class": "fluoropyrimidines",
     "pathway_weights": {"tp53": 0.3},
     "biomarker_gate": None,
     "note": "backbone agent; component of FOLFOX/FOLFIRI and of the BreAK CRC-001 mFOLFOX6 backbone"},

    {"name": "capecitabine",
     "moa": "oral fluoropyrimidine, prodrug of 5-fluorouracil",
     "drug_class": "fluoropyrimidines",
     "pathway_weights": {"tp53": 0.3},
     "biomarker_gate": None,
     "note": "backbone agent; oral alternative to infusional 5-FU"},

    # --- anti-EGFR: requires demonstrated RAS wild-type -------------------
    {"name": "panitumumab",
     "moa": "anti-EGFR IgG2 monoclonal antibody",
     "drug_class": "anti_egfr",
     "pathway_weights": {"ras_mapk": 0.9},
     "biomarker_gate": {
         "requires_demonstrated": ["RAS_WILD_TYPE"],
         "contraindicated_if_any": ["KRAS_MUTANT", "NRAS_MUTANT"],
         "unknown_status_is_not_eligibility": True,
         "reason_if_mutant": "no benefit and possible harm in RAS-mutant mCRC",
         "reason_if_unknown": "RAS wild-type must be demonstrated before anti-EGFR; unknown is not wild-type",
         "evidence": ("NCCN Colon Cancer v3.2024; PRIME extended-RAS (panitumumab-FOLFOX4); "
                      "OPUS extended-RAS (cetuximab-FOLFOX4); ARCAD pooled individual-patient analysis")}},

    {"name": "cetuximab",
     "moa": "anti-EGFR IgG1 monoclonal antibody",
     "drug_class": "anti_egfr",
     "pathway_weights": {"ras_mapk": 0.9},
     "biomarker_gate": {
         "requires_demonstrated": ["RAS_WILD_TYPE"],
         "contraindicated_if_any": ["KRAS_MUTANT", "NRAS_MUTANT"],
         "unknown_status_is_not_eligibility": True,
         "reason_if_mutant": "no benefit and possible harm in RAS-mutant mCRC",
         "reason_if_unknown": "RAS wild-type must be demonstrated before anti-EGFR; unknown is not wild-type",
         "evidence": ("NCCN Colon Cancer v3.2024; OPUS extended-RAS; ARCAD pooled individual-patient analysis; "
                      "ASPECCT establishes panitumumab non-inferiority to cetuximab in RAS-WT only")}},

    # --- anti-VEGF: ungated, no validated predictive biomarker ------------
    {"name": "bevacizumab",
     "moa": "anti-VEGF-A monoclonal antibody",
     "drug_class": "anti_vegf",
     "pathway_weights": {"vegf": 0.9},
     "biomarker_gate": None,
     "note": ("no validated predictive biomarker for benefit; included as a backbone agent. "
              "The cross-trial bevacizumab ETS30 comparison in this codebase is a NULL result "
              "with a 14.36 pp confidence interval and licenses no pooling.")},

    # --- BRAF inhibitor: requires BRAF V600E AND a combination partner ----
    {"name": "encorafenib",
     "moa": "BRAF V600E kinase inhibitor; in CRC only as part of an anti-EGFR combination",
     "drug_class": "braf_inhibitors",
     "pathway_weights": {"ras_mapk": 0.9},
     "biomarker_gate": {
         "requires_demonstrated": ["BRAF_V600E"],
         "contraindicated_if_any": [],
         "unknown_status_is_not_eligibility": True,
         "requires_combination_partner": "anti_egfr",
         "monotherapy_prohibited": True,
         "reason_if_unknown": "BRAF V600E must be demonstrated; unknown is not V600E",
         "reason_monotherapy": ("single-agent BRAF inhibition is minimally active in CRC "
                                "(vemurafenib monotherapy median PFS 2.1 months, median OS 7.7 months) "
                                "because EGFR-mediated MAPK reactivation drives intrinsic resistance"),
         "evidence": "BEACON CRC (encorafenib + cetuximab); BREAKWATER first-line; NCCN Colon Cancer v3.2024"}},
]


# Colorectal biomarker status tokens. Deliberately three-valued: absence of an
# observed mutation is UNKNOWN, never WILD_TYPE. A negative result requires a
# performed assay, and a request that simply omits a gene is not an assay.
CRC_STATUS_MUTANT = "MUTANT"
CRC_STATUS_WILD_TYPE = "WILD_TYPE"
CRC_STATUS_UNKNOWN = "UNKNOWN"


def apply_crc_biomarker_gates(panel, biomarker_status):
    """
    Split a colorectal panel into scoreable and withheld drugs.

    Args:
        panel: list of panel entries, each optionally carrying "biomarker_gate".
        biomarker_status: dict of token -> one of MUTANT / WILD_TYPE / UNKNOWN,
            e.g. {"KRAS": "MUTANT", "NRAS": "UNKNOWN", "BRAF_V600E": "UNKNOWN"}.
            Missing keys are treated as UNKNOWN.

    Returns:
        (allowed, withheld) where withheld entries carry a "withheld_reason".

    A drug is withheld when a required biomarker is not DEMONSTRATED, or when a
    contraindicating biomarker is MUTANT. Withheld drugs are not scored and do
    not appear in any ranking - a contraindicated agent that is merely
    down-weighted is still a contraindicated agent in a ranked list.
    """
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
                    "evidence": gate.get("evidence")}
                break

        if blocked_reason is None:
            for token in gate.get("requires_demonstrated") or []:
                st = status_of(token)
                if st == CRC_STATUS_MUTANT and token == "RAS_WILD_TYPE":
                    blocked_reason = {
                        "code": "CONTRAINDICATED",
                        "trigger": "RAS_MUTANT",
                        "detail": gate.get("reason_if_mutant"),
                        "evidence": gate.get("evidence")}
                    break
                if st != CRC_STATUS_WILD_TYPE and token == "RAS_WILD_TYPE":
                    blocked_reason = {
                        "code": "REQUIRED_BIOMARKER_NOT_DEMONSTRATED",
                        "trigger": token,
                        "observed_status": st,
                        "detail": gate.get("reason_if_unknown"),
                        "evidence": gate.get("evidence")}
                    break
                if token != "RAS_WILD_TYPE" and st != CRC_STATUS_MUTANT:
                    blocked_reason = {
                        "code": "REQUIRED_BIOMARKER_NOT_DEMONSTRATED",
                        "trigger": token,
                        "observed_status": st,
                        "detail": gate.get("reason_if_unknown"),
                        "evidence": gate.get("evidence")}
                    break

        if blocked_reason is None and gate.get("monotherapy_prohibited"):
            partner_class = gate.get("requires_combination_partner")
            partner_available = any(
                (d or {}).get("drug_class") == partner_class
                and (d or {}).get("name") in [a.get("name") for a in allowed]
                for d in (panel or []))
            if not partner_available:
                blocked_reason = {
                    "code": "COMBINATION_PARTNER_UNAVAILABLE",
                    "trigger": partner_class,
                    "detail": gate.get("reason_monotherapy"),
                    "evidence": gate.get("evidence")}

        if blocked_reason is None:
            allowed.append(drug)
        else:
            entry = dict(drug)
            entry["withheld_reason"] = blocked_reason
            withheld.append(entry)

    return allowed, withheld


# Melanoma drug panel
DEFAULT_MELANOMA_PANEL: List[Dict[str, Any]] = [
    {"name": "BRAF inhibitor", "moa": "MAPK blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "MEK inhibitor", "moa": "MAPK downstream blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
    {"name": "nivolumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
    {"name": "ipilimumab", "moa": "anti-CTLA-4", "pathway_weights": {"io": 0.7}},
]


def get_default_panel() -> List[Dict[str, Any]]:
    """Get the default MM drug panel configuration."""
    return DEFAULT_MM_PANEL.copy()


def get_panel_for_disease(disease: str = None) -> List[Dict[str, Any]]:
    """
    Get disease-specific drug panel.
    
    Args:
        disease: Disease name (e.g., "ovarian_cancer", "melanoma", "multiple_myeloma")
        
    Returns:
        List of drug dictionaries with pathway weights
    """
    if not disease:
        return get_default_panel()  # Backward compatible
    
    disease_lower = disease.lower().replace(" ", "_")
    
    if "sl_publication" in disease_lower or disease_lower in {"sl", "synthetic_lethality"}:
        return DEFAULT_SL_PUBLICATION_PANEL.copy()
    if "ovarian" in disease_lower:
        return DEFAULT_OVARIAN_PANEL.copy()
    elif "breast" in disease_lower:
        return DEFAULT_BREAST_PANEL.copy()
    elif "prostate" in disease_lower:
        return DEFAULT_PROSTATE_PANEL.copy()
    elif "melanoma" in disease_lower:
        return DEFAULT_MELANOMA_PANEL.copy()
    elif "myeloma" in disease_lower or disease_lower == "mm":
        return DEFAULT_MM_PANEL.copy()
    elif ("colorectal" in disease_lower or "colon" in disease_lower
          or "rectal" in disease_lower or disease_lower in {"crc", "mcrc"}):
        return DEFAULT_CRC_PANEL.copy()

    # Fallback to MM panel for unknown diseases.
    # This fallback is SILENT and is the reason panel_disease_resolution is
    # stamped into every response. Adding a branch above is the only correct way
    # to serve a new indication; relying on this line is a defect, not a default.
    return get_default_panel()


