"""
Drug Mapping: Drug-to-pathway mapping utilities.
"""
from typing import Dict
from .panel_config import DEFAULT_MM_PANEL, DEFAULT_OVARIAN_PANEL, DEFAULT_MELANOMA_PANEL, get_panel_for_disease


def get_pathway_weights_for_drug(drug_name: str, disease: str = None) -> Dict[str, float]:
    """Get pathway weights for a specific drug.

    Args:
        drug_name: Name of the drug
        disease: Optional disease context to search disease-specific panels

    Returns:
        Dictionary of pathway weights for the drug
    """
    search_name = drug_name.lower()

    # Try disease-specific panel first if provided
    if disease:
        panel = get_panel_for_disease(disease)
        for drug in panel:
            if drug["name"].lower() == search_name or str(drug.get("legacy_name") or "").lower() == search_name:
                return drug.get("pathway_weights", {})

    # Fallback to MM panel
    for drug in DEFAULT_MM_PANEL:
        if drug["name"].lower() == search_name or str(drug.get("legacy_name") or "").lower() == search_name:
            return drug.get("pathway_weights", {})

    # Try ovarian panel
    for drug in DEFAULT_OVARIAN_PANEL:
        if drug["name"].lower() == search_name:
            return drug.get("pathway_weights", {})

    # Try melanoma panel
    for drug in DEFAULT_MELANOMA_PANEL:
        if drug["name"].lower() == search_name:
            return drug.get("pathway_weights", {})

    return {}


def classify_braf_structural_class(hgvs_p: str = "") -> str:
    """
    Classify a BRAF protein variant by structural kinase class:
      - CLASS_I_V600: Monomer-activating (V600E/K/D/R/M/G) -> sensitive to monomeric BRAF inhibitors + MEK inhibitors
      - CLASS_III_KINASE_DEAD: Kinase-impaired/dead DFG/P-loop (D594G/N/A/V/E/H, G466V/E/A/R, G596R/D) -> signals via RAS-dependent CRAF heterodimers; CONTRAINDICATED for monomeric BRAF inhibitors, sensitive to MEK inhibitors
      - CLASS_II_DIMER: RAS-independent dimer-activating (K601E/N/T, L597Q/R/S/V, G469A/V/R/E) -> resistant to monomeric BRAF inhibitors, sensitive to MEK inhibitors
      - BRAF_OTHER: Other/unspecified BRAF variant
    """
    p = str(hgvs_p or "").upper().replace("P.", "").strip()
    if not p:
        return "BRAF_OTHER"
    if any(k in p for k in ("V600", "VAL600")):
        return "CLASS_I_V600"
    if any(k in p for k in ("D594", "ASP594", "G466", "GLY466", "G596", "GLY596", "N581", "ASN581")):
        return "CLASS_III_KINASE_DEAD"
    if any(k in p for k in ("K601", "LYS601", "L597", "LEU597", "G469", "GLY469")):
        return "CLASS_II_DIMER"
    return "BRAF_OTHER"


def get_pathway_weights_for_gene(gene_symbol: str, hgvs_p: str = "") -> Dict[str, float]:
    """Get pathway weights for a gene (used to aggregate sequence impact by pathway).

    Includes both canonical cross-disease keys (ras_mapk, ddr, tp53, pi3k, vegf)
    and the 6-axis Multiple Myeloma pathway vector:
      - P1_MAPK_ERK: KRAS/NRAS/MAP2K1/MAPK1/Class-II/III-BRAF signaling
      - P2_BRAF_V600: Class I monomeric BRAF V600E/K/D/R
      - P3_BCL2_t11_14_vs_MCL1: CCND1 / BCL2 / t(11;14) axis (vs MCL1/BCL2L1)
      - P4_Proteasome_UPR: XBP1 / ERN1 / IRE1 / PSMB5 / DIS3 secretory UPR axis
      - P5_CRBN_IKZF_IRF4: CRBN / IKZF1 / IKZF3 / IRF4 / CUL4A / DDB1 axis
      - P6_TP53_XPO1_FGFR3: TP53 / del(17p) / XPO1 / FGFR3 / t(4;14) high-risk axis
    """
    if not gene_symbol:
        return {}
    g = gene_symbol.strip().upper()
    p = str(hgvs_p or "").upper().replace("P.", "").strip()

    # BRAF structural class routing (Class I V600 vs Class II/III dimer/kinase-dead)
    if g == "BRAF":
        bclass = classify_braf_structural_class(p)
        if bclass == "CLASS_I_V600" or (not p):
            # When hgvs_p is Class I V600 (or not passed in legacy signature), route to P2_BRAF_V600 + P1_MAPK_ERK + ras_mapk
            return {"ras_mapk": 1.0, "P2_BRAF_V600": 1.0, "P1_MAPK_ERK": 0.65}
        elif bclass in ("CLASS_III_KINASE_DEAD", "CLASS_II_DIMER"):
            # Class III kinase-dead (D594G/N) and Class II (K601E/N) drive CRAF->MEK->ERK (P1_MAPK_ERK), NOT monomeric BRAF V600 (P2=0.0)
            return {"ras_mapk": 1.0, "P1_MAPK_ERK": 1.0, "P2_BRAF_V600": 0.0}
        else:
            return {"ras_mapk": 0.8, "P1_MAPK_ERK": 0.8, "P2_BRAF_V600": 0.0}

    # MAPK/RAS pathway (KRAS, NRAS, MAP2K1, MAPK1, NF1) -> P1_MAPK_ERK only (P2_BRAF_V600 = 0.0)
    if g in {"KRAS", "NRAS", "HRAS", "EGFR", "MAP2K1", "MAP2K2", "MAPK1", "MEK1", "MEK2", "NF1"}:
        return {"ras_mapk": 1.0, "P1_MAPK_ERK": 1.0}

    #BCL2 / t(11;14) CCND1 axis -> P3_BCL2_t11_14_vs_MCL1
    if g in {"CCND1", "BCL2"}:
        return {"P3_BCL2_t11_14_vs_MCL1": 1.0}

    # 1q21 MCL1 / CKS1B / BCL2L1 anti-apoptotic resistance axis
    if g in {"MCL1", "CKS1B", "BCL2L1"}:
        return {"P3_BCL2_t11_14_vs_MCL1": 0.0, "P6_TP53_XPO1_FGFR3": 0.7}

    # Proteasome / Unfolded Protein Response (UPR) axis -> P4_Proteasome_UPR
    if g in {"XBP1", "ERN1", "IRE1", "ATF4", "ATF6", "HSPA5", "TRAF3", "CYLD", "NFKB1", "RELA", "DIS3"}:
        return {"P4_Proteasome_UPR": 1.0, "P5_CRBN_IKZF_IRF4": 0.4}

    if g == "PSMB5":
        # PSMB5 pocket mutation confers PI resistance -> route to alternative IMiD/CELMoD or HighRisk
        return {"P5_CRBN_IKZF_IRF4": 0.85, "P4_Proteasome_UPR": 0.10}

    # Cereblon / IMiD-CELMoD axis -> P5_CRBN_IKZF_IRF4
    if g in {"IKZF1", "IKZF3", "IRF4", "CUL4A", "DDB1", "MYC"}:
        return {"P5_CRBN_IKZF_IRF4": 1.0, "P4_Proteasome_UPR": 0.45}

    if g == "CRBN":
        # CRBN LOF/pocket mutation confers IMiD resistance -> route to Proteasome Inhibitor
        return {"P4_Proteasome_UPR": 0.90, "P5_CRBN_IKZF_IRF4": 0.05}

    # FGFR3 / t(4;14) MM axis -> P6_FGFR3_t4_14
    if g in {"FGFR3", "WHSC1", "NSD2", "MMSET"}:
        return {"P6_FGFR3_t4_14": 1.0, "P6_TP53_XPO1_FGFR3": 1.0, "P1_MAPK_ERK": 0.25, "ras_mapk": 0.25}

    # XPO1 / MAF High-Risk MM axis -> P7_TP53_XPO1_del17p
    if g in {"XPO1", "MAF", "MAFB"}:
        return {"P7_TP53_XPO1_del17p": 1.0, "P6_TP53_XPO1_FGFR3": 1.0, "tp53": 0.8}

    # BER (base excision repair) — cytidine-analog / MBD4 axis (orthogonal to HRR)
    if g in {
        "MBD4", "MUTYH", "OGG1", "NTHL1", "APEX1", "PARP1", "XRCC1", "TDG", "SMUG1",
        "NEIL1", "POLB", "LIG3",
    }:
        return {"ber": 1.0, "ddr": 0.25}

    # HRR (homologous recombination) — PARP trapping + platinum crosslinking
    if g in {
        "BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "BRIP1", "BARD1", "RAD51",
        "RAD54L", "ATM", "NBN", "MRE11", "CDK12", "ARID1A", "RAD50",
    }:
        return {"hrr": 1.0, "ddr": 0.35}

    # ATR / replication-stress checkpoint axis (WEE1, RS coupling)
    if g in {
        "ATR", "CHEK1", "WEE1", "CCNE1", "RB1", "CDC25A", "CHEK2", "RPA1", "TOPBP1",
    }:
        return {"atr_rss": 1.0, "ddr": 0.20}

    # TP53 pathway (tumor suppressor, separate from DDR; maps to P7_TP53_XPO1_del17p in MM)
    if g in {"TP53", "MDM2", "CHEK2", "RB1", "CDKN2A"}:
        return {"tp53": 1.0, "P7_TP53_XPO1_del17p": 1.0, "P6_TP53_XPO1_FGFR3": 1.0}

    #PI3K pathway
    if g in {"PTEN", "PIK3CA", "PIK3CB", "PIK3CD", "AKT1", "AKT2", "AKT3", "MTOR"}:
        return {"pi3k": 1.0}

    # Receptor tyrosine kinases (RTK -> PI3K / RAS-MAPK signaling)
    if g in {"PDGFRA", "PDGFRB", "KIT", "MET", "ERBB2", "RET", "ALK", "ROS1"}:
        return {"pi3k": 0.5, "ras_mapk": 0.5}

    # VEGF pathway
    if g in {"VEGFA", "VEGFR1", "VEGFR2", "KDR", "FLT1"}:
        return {"vegf": 1.0}


    # ═══════════════════════════════════════════════════════════════════════════════
    # PHARMACOGENE PATHWAYS (PGx - Drug Metabolism/Toxicity)
    # These route to drug-specific toxicity assessments
    # ═══════════════════════════════════════════════════════════════════════════════

    # DPYD - Fluoropyrimidine metabolism (5-FU, Capecitabine)
    if g in {"DPYD", "DPD"}:
        return {"fluoropyrimidine_metabolism": 1.0, "pgx_toxicity": 1.0}

    # TPMT - Thiopurine Methyltransferase (6-MP, Azathioprine)
    if g in {"TPMT"}:
        return {"thiopurine_metabolism": 1.0, "pgx_toxicity": 1.0}

    # UGT1A1 - UDP Glucuronosyltransferase (Irinotecan)
    if g in {"UGT1A1"}:
        return {"irinotecan_metabolism": 1.0, "pgx_toxicity": 1.0}

    # CYP2D6 - Cytochrome P450 2D6 (Codeine, Tamoxifen, many others)
    if g in {"CYP2D6"}:
        return {"cyp2d6_metabolism": 1.0, "pgx_toxicity": 1.0}

    # CYP2C19 - Cytochrome P450 2C19 (Clopidogrel, PPIs)
    if g in {"CYP2C19"}:
        return {"cyp2c19_metabolism": 1.0, "pgx_toxicity": 1.0}

    # NUDT15 - Thiopurine metabolism (especially East Asian populations)
    if g in {"NUDT15"}:
        return {"thiopurine_metabolism": 1.0, "pgx_toxicity": 1.0}

    return {}


def get_drug_moa(drug_name: str, disease: str = None) -> str:
    """Get mechanism of action for a specific drug.

    Args:
        drug_name: Name of the drug
        disease: Optional disease context to search disease-specific panels

    Returns:
        Mechanism of action string
    """
    search_name = drug_name.lower()

    # Try disease-specific panel first if provided
    if disease:
        panel = get_panel_for_disease(disease)
        for drug in panel:
            if drug["name"].lower() == search_name:
                return drug.get("moa", "")

    # Fallback to MM panel
    for drug in DEFAULT_MM_PANEL:
        if drug["name"].lower() == search_name:
            return drug.get("moa", "")

    # Try ovarian panel
    for drug in DEFAULT_OVARIAN_PANEL:
        if drug["name"].lower() == search_name:
            return drug.get("moa", "")

    # Try melanoma panel
    for drug in DEFAULT_MELANOMA_PANEL:
        if drug["name"].lower() == search_name:
            return drug.get("moa", "")

    return ""


