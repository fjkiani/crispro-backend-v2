"""
Drug Mapping: Drug-to-pathway mapping utilities.
"""
from typing import Dict
from .panel_config import DEFAULT_MM_PANEL, DEFAULT_OVARIAN_PANEL, DEFAULT_MELANOMA_PANEL, get_panel_for_disease


# ═══════════════════════════════════════════════════════════════════════════════
# DYNAMIC MoA → SUB-PATHWAY INGESTION  (SPE/WiWFM audit PROBLEM 1 fix)
# ═══════════════════════════════════════════════════════════════════════════════
# Historically every DDR drug (PARP, platinum, ATR, WEE1) shared the single coarse
# bucket {"ddr": 1.0}. Because the drug-side and gene-side both collapsed onto one
# key, the pathway dot-product `s_path = Σ pathway_scores[p]·drug_weights[p]` could
# not differentiate mechanisms — olaparib and carboplatin scored identically on any
# DDR-mutant patient. This splits the coarse `ddr` bucket into MoA-derived
# sub-pathways so PARP / platinum / ATR / WEE1 populate distinct keys, while keeping
# a residual `ddr` weight for backward-compatibility with legacy consumers/panels.
#
# Keys are derived DYNAMICALLY from the free-text `moa` string carried on each panel
# entry (e.g. "PARP inhibitor", "platinum alkylating agent", "ATR inhibitor"),
# so new drugs added to a panel differentiate automatically as long as their MoA
# text is tagged — no per-drug hardcoding required.

# Residual coarse-DDR weight retained on every DDR sub-mechanism so that any
# consumer still keying only on "ddr" keeps a (dampened) signal.
_DDR_RESIDUAL = 0.4


def _moa_to_subpathways(moa: str, drug_name: str = "") -> Dict[str, float]:
    """Derive fine-grained pathway sub-keys from a free-text MoA string.

    Returns an ADDITIVE weight dict to merge onto a drug's coarse pathway_weights.
    Only DDR-cluster mechanisms are split into sub-pathways (DDR-centric scope);
    non-DDR mechanisms return {} and fall back to their coarse panel weights.

    Args:
        moa: mechanism-of-action free text from the panel entry (e.g. "PARP inhibitor")
        drug_name: optional, used only as a secondary hint if MoA text is sparse

    Returns:
        Dict of {sub_pathway_key: weight}. Empty if the MoA is not a DDR mechanism.
    """
    m = (moa or "").strip().lower()
    n = (drug_name or "").strip().lower()
    if not m and not n:
        return {}

    hay = f"{m} {n}"

    # PARP inhibitor → synthetic-lethality axis (BRCA/HRD-dependent)
    if "parp" in hay:
        return {"parp_synthetic_lethality": 1.0, "ddr": _DDR_RESIDUAL}

    # Platinum / alkylating agent → interstrand-crosslink repair axis
    if "platinum" in hay or "alkylating" in hay or "carboplatin" in hay or "cisplatin" in hay or "oxaliplatin" in hay:
        return {"platinum_crosslink": 1.0, "ddr": _DDR_RESIDUAL}

    # ATR inhibitor → replication-stress axis
    if "atr" in hay or "ceralasertib" in hay or "berzosertib" in hay:
        return {"atr_replication_stress": 1.0, "ddr": _DDR_RESIDUAL}

    # WEE1 inhibitor → G2/M checkpoint-abrogation axis.
    # WEE1i exploit p53-deficient reliance on the G2/M checkpoint, so we retain a
    # tp53 weight (matches legacy adavosertib panel weight {"tp53": 1.0}) in
    # addition to the new checkpoint sub-key.
    if "wee1" in hay or "adavosertib" in hay:
        return {"wee1_g2m_checkpoint": 1.0, "tp53": 0.5, "ddr": 0.3}

    # CHK1 inhibitor → replication-stress / checkpoint axis
    if "chk1" in hay or "chek1" in hay:
        return {"atr_replication_stress": 0.7, "wee1_g2m_checkpoint": 0.3, "ddr": _DDR_RESIDUAL}

    # Not a DDR mechanism — no sub-pathway split.
    return {}


def get_pathway_weights_for_drug(drug_name: str, disease: str = None) -> Dict[str, float]:
    """Get pathway weights for a specific drug.

    The coarse per-drug `pathway_weights` from the panel are merged with
    MoA-derived sub-pathway keys (see `_moa_to_subpathways`) so that DDR
    mechanisms (PARP / platinum / ATR / WEE1) differentiate at the S-term
    instead of collapsing onto a single `ddr` bucket.

    Args:
        drug_name: Name of the drug
        disease: Optional disease context to search disease-specific panels

    Returns:
        Dictionary of pathway weights for the drug (coarse ⊕ MoA sub-pathways)
    """
    search_name = drug_name.lower()

    def _merge(entry: Dict) -> Dict[str, float]:
        base = dict(entry.get("pathway_weights", {}) or {})
        sub = _moa_to_subpathways(entry.get("moa", ""), entry.get("name", ""))
        if not sub:
            return base
        # Additive merge: MoA sub-keys augment/refine the coarse weights.
        # For the residual `ddr` key we keep the MAX of the coarse and residual
        # so drugs whose panel already sets ddr:1.0 are not diluted below the
        # residual floor, while the new sub-keys carry the differentiating signal.
        merged = dict(base)
        for k, v in sub.items():
            if k == "ddr":
                merged["ddr"] = max(base.get("ddr", 0.0), v)
            else:
                merged[k] = max(base.get(k, 0.0), v)
        return merged

    # Try disease-specific panel first if provided
    if disease:
        panel = get_panel_for_disease(disease)
        for drug in panel:
            if drug["name"].lower() == search_name:
                return _merge(drug)

    # Fallback to MM panel
    for drug in DEFAULT_MM_PANEL:
        if drug["name"].lower() == search_name:
            return _merge(drug)

    # Try ovarian panel
    for drug in DEFAULT_OVARIAN_PANEL:
        if drug["name"].lower() == search_name:
            return _merge(drug)

    # Try melanoma panel
    for drug in DEFAULT_MELANOMA_PANEL:
        if drug["name"].lower() == search_name:
            return _merge(drug)

    return {}


def get_pathway_weights_for_gene(gene_symbol: str) -> Dict[str, float]:
    """Get pathway weights for a gene (used to aggregate sequence impact by pathway).

    Pathway mappings:
    - MAPK drivers (BRAF/KRAS/NRAS) → ras_mapk
    - DDR genes (BRCA1/BRCA2/ATR) → ddr
    - TP53 and related → tp53
    - PI3K pathway → pi3k
    - VEGF pathway → vegf
    """
    if not gene_symbol:
        return {}
    g = gene_symbol.strip().upper()

    # MAPK/RAS pathway
    if g in {"BRAF", "KRAS", "NRAS", "EGFR", "MAP2K1", "MAPK1", "MEK1", "MEK2"}:
        return {"ras_mapk": 1.0}

    # DDR (DNA Damage Response) pathway - separate from TP53
    # Includes BER (Base Excision Repair) genes like MBD4
    #
    # DDR is split into MoA-aligned sub-pathways (see `_moa_to_subpathways`) so the
    # gene-side signal lands on the axis the corresponding drug class exploits,
    # instead of collapsing every DDR gene onto one coarse `ddr` key. Each mapping
    # still carries a residual `ddr` weight for backward-compatibility.
    #
    # NOTE: This is the GENE-INTRINSIC prior (what the mutation implies on its own).
    # Biomarker-conditional refinement (HRD status, MSI-H, PARP-refractory BER
    # context) is layered on later in `sequence_scorer.py`, where tumor_context is
    # available. Here we only know the gene symbol.
    #
    # Homologous-recombination core (BRCA/PALB2/RAD51 paralogs/BARD1): the canonical
    # PARP synthetic-lethal axis; also platinum-sensitizing.
    if g in {"BRCA1", "BRCA2", "PALB2", "RAD51", "RAD51C", "RAD51D", "BARD1", "RAD50", "NBN"}:
        return {"parp_synthetic_lethality": 1.0, "platinum_crosslink": 0.6, "ddr": _DDR_RESIDUAL}

    # Replication-stress / checkpoint DDR genes (ATM/ATR/CHEK1/CDK12): map to the
    # ATR / checkpoint axis rather than the PARP-SL axis.
    if g in {"ATM", "ATR", "CHEK1", "CDK12"}:
        return {"atr_replication_stress": 1.0, "ddr": _DDR_RESIDUAL}

    # ARID1A (SWI/SNF; ATR-inhibitor synthetic lethality per Williamson et al.)
    if g in {"ARID1A"}:
        return {"atr_replication_stress": 0.9, "ddr": _DDR_RESIDUAL}

    # MBD4 (base-excision-repair glycosylase). Manuscript finding: MBD4-LOF drives a
    # hypermutator / MSI-like phenotype that is PARP-REFRACTORY — the vulnerability
    # is replication-stress / checkpoint (ATR/WEE1), NOT PARP synthetic lethality.
    # Encode that falsified-PARP axis directly in the gene prior: high ATR/WEE1,
    # weak PARP.
    if g in {"MBD4"}:
        return {
            "atr_replication_stress": 1.0,
            "wee1_g2m_checkpoint": 0.7,
            "parp_synthetic_lethality": 0.15,
            "ddr": _DDR_RESIDUAL,
        }

    # TP53 pathway (tumor suppressor, separate from DDR)
    if g in {"TP53", "MDM2", "CHEK2"}:
        return {"tp53": 1.0}

    # PI3K pathway
    if g in {"PTEN", "PIK3CA", "PIK3CB", "PIK3CD", "AKT1", "AKT2", "AKT3", "MTOR"}:
        return {"pi3k": 1.0}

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


