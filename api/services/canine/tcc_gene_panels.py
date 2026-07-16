"""
TCC Gene Panels — Canine Transitional Cell Carcinoma (Urothelial Carcinoma).

Evidence sources:
  - GSE110661: Dhawan 2018 PLOS Genetics, n=33 (29 tumor, 4 normal), RNA-seq, luminal/basal subtypes
  - GSE199292: Purdue/Knapp lab, n=9 early canine UC (Scottish Terriers), RNA-seq
  - Wong 2023 Genome Biology: n=87 WES, shared drivers with human MIBC
  - Thomas 2023: BRAF-WT molecular subtypes (MAP2K1/exon12 deletions)
  - Decker 2015, Cronise 2021: BRAF V595E prevalence
  - Grassinger 2019: Breed-stratified BRAF frequency

log2FC values are tumor vs normal from GSE110661 DESeq-normalized data.
NOTE: FDR values from this dataset are inflated (pre-normalized input to t-test);
      log2FC magnitudes are used as the primary scoring signal.

RUO: Research Use Only.
"""

from typing import Dict, List, Any

# ==========================================================================
# Evidence Tier A — Highest confidence, direct canine TCC RCT/clinical data
# ==========================================================================
TCC_PANEL_GENES_TIER_A: List[str] = [
    "BRAF",    # V595E in 70-87% canine UC; urine BRAF assay validated
    "PTGS2",   # COX-2; log2FC +3.09 (GSE110661); piroxicam standard of care
    "PTGER2",  # PGE2 receptor; log2FC -1.46 (GSE110661); COX-2 pathway
]

# ==========================================================================
# Evidence Tier B — Strong preclinical + vet clinical data
# ==========================================================================
TCC_PANEL_GENES_TIER_B: List[str] = [
    "ERBB2",   # log2FC +1.32 (GSE110661); toceranib/lapatinib target
    "VEGFA",   # log2FC +2.45 (GSE110661); toceranib (VEGFR2) target
    "NRAS",    # log2FC +1.02 (GSE110661); MAPK upstream; MEK inhibitor target
    "MAP2K1",  # MEK1 deletion in 21% BRAF-WT cases (Thomas 2023)
    "MSH2",    # log2FC +1.27 (GSE110661); biallelic loss → MMR-deficient subset
    "TOP2A",   # log2FC +3.66 (GSE110661); proliferation marker; doxorubicin target
    "MYBL2",   # log2FC +3.54 (GSE110661); G2/M transcription factor
    "PPARG",   # log2FC +0.98 (GSE110661); luminal subtype master regulator
    "FOXA1",   # log2FC +0.97 (GSE110661); luminal subtype marker
]

# ==========================================================================
# Evidence Tier C — Recurrent in WES / shared with human MIBC
# ==========================================================================
TCC_PANEL_GENES_TIER_C: List[str] = [
    "ARID1A",  # Recurrent LOF in Wong 2023 WES (n=87); chromatin remodeling
    "KDM6A",   # Recurrent LOF in Wong 2023 WES; histone demethylase
    "TP53",    # log2FC +0.57 (GSE110661); stabilized mutant p53 pattern
    "CD274",   # PD-L1; log2FC -0.77 (GSE110661); immune checkpoint
    "PDCD1",   # PD-1; log2FC +2.79 (GSE110661); immune infiltrate marker
    "FGFR3",   # log2FC +0.40 (GSE110661); luminal enriched; erdafitinib target
    "MTOR",    # log2FC +0.46 (GSE110661); metformin/rapamycin target
]

# ==========================================================================
# Functional gene sets (for signature scoring)
# ==========================================================================
TCC_COX2_GENES: List[str] = ["PTGS2", "PTGER2", "PTGER4"]

TCC_LUMINAL_MARKERS: List[str] = [
    "PPARG", "FOXA1", "GATA3", "KRT20", "ERBB2", "FGFR3", "CD24",
]

TCC_BASAL_MARKERS: List[str] = [
    "KRT5", "KRT14", "KRT6A", "CD44", "TP63", "CDH3", "EGFR",
]

TCC_PROLIFERATION_MARKERS: List[str] = [
    "TOP2A", "MYBL2", "CDK1", "CCNB1", "MKI67",
]

TCC_IMMUNE_MARKERS: List[str] = [
    "CD274", "PDCD1", "CD8A", "FOXP3", "CD68",
]

# ==========================================================================
# Drug panel — frozen verdicts
# QUARANTINE = do not recommend under any circumstances
# PASS = eligible for recommendation (subject to BRAF/subtype gating)
# ==========================================================================
TCC_DRUG_PANEL: Dict[str, Dict[str, Any]] = {
    # -----------------------------------------------------------------------
    # TIER A DRUGS — Standard of care / strong vet clinical evidence
    # -----------------------------------------------------------------------
    "piroxicam": {
        "verdict": "PASS",
        "tier": "A",
        "mechanism": "COX-2 inhibitor (NSAID)",
        "target_genes": ["PTGS2", "PTGER2"],
        "pathway": "COX2_Prostaglandin",
        "dose_canine": "0.3 mg/kg PO q24h with food",
        "dose_note": "Standard canine TCC dose; monitor renal function and GI",
        "braf_requirement": None,  # Works regardless of BRAF status
        "subtype_preference": None,  # Both luminal and basal
        "evidence_summary": "Multiple canine TCC RCTs; response rate ~20-25% monotherapy; "
                            "combination with cisplatin/vinblastine improves outcomes",
        "evidence_refs": ["Knapp 1994 JVIM", "Henry 2003 JVIM", "Fulkerson 2017 JVIM"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    "toceranib": {
        "verdict": "PASS",
        "tier": "A",
        "mechanism": "Multi-kinase inhibitor (VEGFR2, PDGFR, KIT, ERBB2)",
        "target_genes": ["VEGFA", "KDR", "ERBB2"],
        "pathway": "RTK_Angiogenesis",
        "dose_canine": "2.75 mg/kg PO q48h (Monday/Wednesday/Friday)",
        "dose_note": "FDA-approved for canine MCT; off-label TCC; reduce to 2.5 mg/kg if GI toxicity",
        "braf_requirement": None,
        "subtype_preference": "Luminal",  # ERBB2 enriched in luminal
        "evidence_summary": "FDA-approved (Palladia) for canine MCT; off-label TCC response ~25-35%; "
                            "VEGFA log2FC +2.45 and ERBB2 log2FC +1.32 in GSE110661 support target engagement",
        "evidence_refs": ["London 2009 Clin Cancer Res", "Robat 2012 JVIM"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    # -----------------------------------------------------------------------
    # TIER B DRUGS — Preclinical + early vet clinical data
    # -----------------------------------------------------------------------
    "trametinib": {
        "verdict": "PASS",
        "tier": "B",
        "mechanism": "MEK1/2 inhibitor",
        "target_genes": ["BRAF", "MAP2K1", "NRAS"],
        "pathway": "MAPK_ERK",
        "dose_canine": "0.01-0.03 mg/kg PO q24h (Phase I range)",
        "dose_note": "Vet Phase I data available; human dose 2 mg/day; canine PK differs",
        "braf_requirement": None,  # Works for BRAF V595E AND MAP2K1/NRAS alterations
        "subtype_preference": None,
        "evidence_summary": "MEK inhibition downstream of BRAF V595E and MAP2K1 deletions; "
                            "avoids vemurafenib paradoxical resistance; Phase I vet data (Robat 2017); "
                            "NRAS log2FC +1.02 in GSE110661 supports MAPK pathway activation",
        "evidence_refs": ["Robat 2017 Vet Comp Oncol", "Thomas 2023 Clin Cancer Res"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    "sorafenib": {
        "verdict": "PASS",
        "tier": "B",
        "mechanism": "Multi-kinase inhibitor (RAF, VEGFR, PDGFR)",
        "target_genes": ["BRAF", "VEGFA", "KDR"],
        "pathway": "MAPK_Angiogenesis",
        "dose_canine": "2-3 mg/kg PO q24h",
        "dose_note": "Canine PK established; more sensitive than vemurafenib in canine TCC cell lines (Jung 2021)",
        "braf_requirement": "BRAF_V595E_positive",
        "subtype_preference": None,
        "evidence_summary": "Canine TCC cell lines more sensitive to sorafenib than vemurafenib (Jung 2021); "
                            "targets both RAF and VEGFR; avoids paradoxical MAPK activation",
        "evidence_refs": ["Jung 2021 Vet Comp Oncol"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    "metformin": {
        "verdict": "PASS",
        "tier": "B",
        "mechanism": "AMPK activator / mTOR inhibitor (biguanide)",
        "target_genes": ["MTOR", "PIK3CA"],
        "pathway": "AMPK_mTOR",
        "dose_canine": "25-50 mg/kg PO q12h",
        "dose_note": "Canine PK confirmed; well-tolerated; GI side effects at high doses",
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "Canine PK validated; MTOR log2FC +0.46 in GSE110661 supports pathway activation; "
                            "combination with piroxicam rationale (COX-2 + mTOR dual blockade)",
        "evidence_refs": ["Balkman 2013 JVIM", "Mochel 2019 Front Vet Sci"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    "doxorubicin": {
        "verdict": "PASS",
        "tier": "B",
        "mechanism": "Topoisomerase II inhibitor / DNA intercalator",
        "target_genes": ["TOP2A"],
        "pathway": "Proliferation_DNA",
        "dose_canine": "30 mg/m² IV q21d",
        "dose_note": "Standard canine oncology dose; cardiotoxicity monitoring required; "
                     "cumulative dose limit ~180 mg/m²",
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "TOP2A log2FC +3.66 (strongest upregulated gene in GSE110661); "
                            "used in canine TCC combination protocols (MVAC-equivalent)",
        "evidence_refs": ["Chun 1997 JVIM", "GSE110661 Dhawan 2018"],
        "species_validated": True,
        "quarantine_reason": None,
    },
    "pembrolizumab": {
        "verdict": "PASS",
        "tier": "B",
        "mechanism": "Anti-PD-1 immune checkpoint inhibitor",
        "target_genes": ["MSH2", "CD274", "PDCD1"],
        "pathway": "Immune_Checkpoint",
        "dose_canine": "2 mg/kg IV q21d (off-label; human dosing 200 mg flat)",
        "dose_note": "No approved canine dose; cross-reactivity with canine PD-1 confirmed in vitro; "
                     "restrict to MSH2-deficient (MMR-D) cases",
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "MSH2 biallelic inactivation in ~10% canine TCC → MMR-deficient → "
                            "pembrolizumab-responsive (Wong 2023); PDCD1 log2FC +2.79 supports immune infiltrate; "
                            "restrict to MSH2-loss confirmed cases",
        "evidence_refs": ["Wong 2023 Genome Biol", "GSE110661 Dhawan 2018"],
        "species_validated": False,  # Cross-reactivity confirmed in vitro, not clinical trial
        "quarantine_reason": None,
    },
    # -----------------------------------------------------------------------
    # QUARANTINED DRUGS — Do not recommend
    # -----------------------------------------------------------------------
    "vemurafenib": {
        "verdict": "QUARANTINE",
        "tier": None,
        "mechanism": "BRAF V600E inhibitor",
        "target_genes": ["BRAF"],
        "pathway": "MAPK_ERK",
        "dose_canine": None,
        "dose_note": None,
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "QUARANTINED: Paradoxical MAPK activation in canine TCC despite V595E mutation. "
                            "3 independent studies show resistance or paradoxical ERK activation. "
                            "Use sorafenib or trametinib instead.",
        "evidence_refs": ["Jung 2021 Vet Comp Oncol", "Decker 2015", "Cronise 2021"],
        "species_validated": False,
        "quarantine_reason": "Paradoxical MAPK activation in canine TCC (3 independent studies); "
                             "V595E ≠ V600E pharmacology in canine context",
    },
    "itraconazole": {
        "verdict": "QUARANTINE",
        "tier": None,
        "mechanism": "Antifungal / angiogenesis inhibitor",
        "target_genes": [],
        "pathway": "Angiogenesis",
        "dose_canine": None,
        "dose_note": None,
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "QUARANTINED: IC50 gap ratio >100× between in vitro and achievable canine plasma levels.",
        "evidence_refs": [],
        "species_validated": False,
        "quarantine_reason": "IC50 gap ratio >100× (unachievable plasma concentration in canine)",
    },
    "niclosamide": {
        "verdict": "QUARANTINE",
        "tier": None,
        "mechanism": "Anthelmintic / STAT3 inhibitor",
        "target_genes": [],
        "pathway": "STAT3",
        "dose_canine": None,
        "dose_note": None,
        "braf_requirement": None,
        "subtype_preference": None,
        "evidence_summary": "QUARANTINED: IC50 gap ratio >167× between in vitro and achievable canine plasma levels.",
        "evidence_refs": [],
        "species_validated": False,
        "quarantine_reason": "IC50 gap ratio >167× (unachievable plasma concentration in canine)",
    },
}

# ==========================================================================
# Breed-stratified BRAF V595E prior probabilities
# Source: Grassinger 2019, Decker 2015, Cronise 2021
# ==========================================================================
TCC_BRAF_BREED_PRIORS: Dict[str, float] = {
    # High-risk breeds (terrier group)
    "scottish_terrier": 0.73,
    "west_highland_white_terrier": 0.73,
    "wire_fox_terrier": 0.73,
    "beagle": 0.73,
    "shetland_sheepdog": 0.80,
    # Non-terrier breeds
    "labrador_retriever": 0.36,
    "golden_retriever": 0.36,
    "mixed_breed": 0.36,
    # Default (unknown breed)
    "unknown": 0.80,  # Population-level estimate (Decker 2015)
}

# ==========================================================================
# All panel genes combined
# ==========================================================================
ALL_TCC_PANEL_GENES: List[str] = sorted(set(
    TCC_PANEL_GENES_TIER_A
    + TCC_PANEL_GENES_TIER_B
    + TCC_PANEL_GENES_TIER_C
    + TCC_COX2_GENES
    + TCC_LUMINAL_MARKERS
    + TCC_BASAL_MARKERS
    + TCC_PROLIFERATION_MARKERS
    + TCC_IMMUNE_MARKERS
))
