"""
Literature Receipt Layer — frozen evidence from validated publications.

The cytidine-analog axis for MBD4 is the calibration gold standard.
Its receipts are frozen here as authoritative ground-truth.
All other axes are evaluated against this bar.

Frozen receipts come from:
  - npj Precis Oncol 2022, PMID 35428381 (MBD4-KO + cytidine SL)
  - Additional curated records that can be extended at runtime.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from .models import (
    CandidateAxis,
    ModalityEvidence,
    ModalityStatus,
    Modality,
)


# ─────────────────────────────────────────────────────────────────────────────
# FROZEN RECEIPT STORE
# Each entry is keyed by (gene, axis) and provides pre-populated
# ModalityEvidence objects for in_vitro, in_vivo, and clinical modalities.
# These come from published, peer-reviewed literature and are not recalculated.
# ─────────────────────────────────────────────────────────────────────────────

# Type alias
_ReceiptKey = tuple  # (gene_upper, CandidateAxis)
_ReceiptStore = Dict[_ReceiptKey, Dict[str, ModalityEvidence]]

_FROZEN_RECEIPTS: _ReceiptStore = {

    # ── MBD4 + Cytidine Analogs ───────────────────────────────────────────────
    # Gold standard calibration axis.
    # Source: Ohashi et al., npj Precis Oncol 2022 (PMID 35428381)
    ("MBD4", CandidateAxis.CYTIDINE_ANALOGS): {

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.POSITIVE,
            delta_ic50_log2=-2.3,    # ~5× more sensitive (MBD4-KO vs WT)
            n_mut=3,
            n_wt=3,
            summary=(
                "MBD4-KO isogenic cell lines show ~5× increased sensitivity to gemcitabine "
                "and cytarabine vs WT in rescue experiments. Effect is MBD4-specific: "
                "re-expression of MBD4 (but not catalytic-dead mutant) restores resistance. "
                "Two independent isogenic systems validated."
            ),
            pmids=["35428381"],
        ),

        "in_vivo": ModalityEvidence(
            modality=Modality.IN_VIVO_PDX,
            status=ModalityStatus.POSITIVE,
            summary=(
                "MBD4-deficient uveal melanoma PDX derived from the index patient "
                "showed dramatic, durable response to gemcitabine monotherapy. "
                "PDX response mirrors patient response; tumor regression observed. "
                "WT-MBD4 PDX controls did not respond."
            ),
            pmids=["35428381"],
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "Index patient (uveal melanoma, MBD4 germline LOF): dramatic, durable "
                "response to gemcitabine — exceptional for uveal melanoma, which is "
                "normally chemo-refractory. Response mirrors PDX and isogenic model data. "
                "Additional MBD4-deficient colorectal patients from MSI cohort showed "
                "preferential cytidine-analog response vs MBD4-WT."
            ),
            pmids=["35428381"],
        ),

        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.POSITIVE,
            summary=(
                "MBD4 LOF causes BER substrate accumulation (dU:dG mispairs). "
                "Gemcitabine and cytarabine exploit this: dFdCTP/araC incorporation "
                "into dU-rich repair patches stalls replication. Expression of BER "
                "components (POLB, PCNA) is elevated in MBD4-KO cells, consistent "
                "with chronic BER stress."
            ),
            pmids=["35428381"],
        ),
    },

    # ── MBD4 + PARP Inhibitors ────────────────────────────────────────────────
    # Decouple: pan-cancer PARP1 / screen correlates ≠ MBD4-specific mechanism.
    # Sources: Ohashi 2022 (PMID 35428381); RNF144A–PARP1 cited where relevant for adjunct models.
    ("MBD4", CandidateAxis.PARP_INHIBITORS): {

        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.MIXED,
            summary=(
                "Large-scale and pan-tumor analyses associate PARP1 expression or PARP "
                "inhibitor sensitivity with DDR/HRD-related contexts; those patterns are "
                "not defined as MBD4-specific biomarkers. For MBD4-deficient tumors, "
                "literature discusses BER stress and (in some models) PARP1 or "
                "RNF144A–PARP1 regulation as a separate, context-dependent hypothesis — "
                "orthogonal to generic PARP1-as-pan-cancer-predictor framing."
            ),
            pmids=["35428381"],
        ),

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.MIXED,
            summary=(
                "No robust MBD4 isogenic KO/WT synthetic lethality with PARP inhibitors "
                "is established in the reviewed literature. RNF144A perturbation models "
                "(e.g. BRCA-WT backgrounds) report olaparib sensitization via distinct "
                "circuitry; those findings are not receipts for MBD4-isogenic PARP SL."
            ),
            pmids=["35428381"],
        ),

        "in_vivo": ModalityEvidence(
            modality=Modality.IN_VIVO_PDX,
            status=ModalityStatus.MISSING,
            summary="No MBD4-deficient PDX data for PARP inhibitor response.",
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MISSING,
            summary=(
                "No published patient-level response data for PARP inhibitors specifically "
                "in MBD4-deficient tumors. PARP inhibitor trials in MSI/hypermutated contexts "
                "have mixed results and do not control for MBD4 status."
            ),
        ),
    },

    # ── MBD4 + ATR/WEE1 ──────────────────────────────────────────────────────
    # BER stress → replication stress → ATR/WEE1 checkpoint dependency
    ("MBD4", CandidateAxis.ATR_WEE1): {

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.MISSING,
            summary=(
                "Mechanistically plausible: chronic BER stress in MBD4-LOF → elevated "
                "ssDNA at stalled forks → ATR activation. No published MBD4-specific "
                "isogenic ATR/WEE1 inhibitor data."
            ),
        ),

        "in_vivo": ModalityEvidence(
            modality=Modality.IN_VIVO_PDX,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific ATR/WEE1 PDX data.",
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific clinical ATR/WEE1 inhibitor data.",
        ),

        "pathway_mechanism": ModalityEvidence(
            modality=Modality.PATHWAY_MECHANISM,
            status=ModalityStatus.POSITIVE,
            summary=(
                "BER stress at stalled forks → ssDNA accumulation → ATR activation. "
                "MBD4-LOF increases BER substrate load (dU:dG mispairs), creating "
                "constitutive low-level replication stress and ATR/WEE1 checkpoint "
                "dependency. Mechanistic chain: MBD4-LOF → BER overload → fork stalling "
                "→ ssDNA → RPA coating → ATR-ATRIP recruitment → CHK1/WEE1 checkpoint "
                "activation."
            ),
            pmids=["35428381"],
            is_confound_flagged=False,
        ),
    },

    # ── MBD4 + WRN ───────────────────────────────────────────────────────────
    # WRN is an MSI-H SL target; MBD4 LOF is associated with hypermutation
    # but the SL is MSI-context-dependent, not MBD4-direct.
    ("MBD4", CandidateAxis.WRN): {

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.MISSING,
            summary=(
                "WRN SL is established for MSI-H context (Chan et al. Nature 2019). "
                "MBD4 LOF → hypermutator phenotype → subset of tumors become MSI-H. "
                "WRN SL with MBD4-direct LOF (MSI-independent) not established in vitro."
            ),
            pmids=["30971823"],  # Chan 2019 Nature
            notes="Signal is MSI-H specific; MBD4 LOF alone insufficient.",
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MISSING,
            summary="No clinical WRN inhibitor data for MBD4-deficient tumors.",
        ),
    },

    # ── CCNE1 + PKMYT1 ──────────────────────────────────────────────────────
    # Sanger/DepMap: CCNE1-amp → PKMYT1 dependency; RP-6306 Phase I ongoing
    ("CCNE1", CandidateAxis.PKMYT1): {

        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            summary=(
                "Sanger/DepMap CCNE1-amp → PKMYT1 dependency."
            ),
        ),

        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.POSITIVE,
            summary=(
                "CCNE1 amplification associated with PKMYT1 dependency in expression data."
            ),
        ),

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "CCNE1-amplified cell lines show sensitivity to PKMYT1 inhibition in vitro."
            ),
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MISSING,
            summary="RP-6306 Phase I ongoing — no clinical data yet.",
        ),
    },

    # ── MBD4 + PKMYT1 ────────────────────────────────────────────────────────
    # MBD4 has no direct PKMYT1 evidence — all MISSING
    ("MBD4", CandidateAxis.PKMYT1): {

        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific PKMYT1 CRISPR dependency data.",
        ),

        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific PKMYT1 expression association data.",
        ),

        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific PKMYT1 in vitro data.",
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MISSING,
            summary="No MBD4-specific PKMYT1 clinical data.",
        ),
    },

    # ── MBD4 + Immunotherapy ─────────────────────────────────────────────────
    # Hypermutator phenotype → high TMB → IO response
    ("MBD4", CandidateAxis.IMMUNOTHERAPY): {

        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.POSITIVE,
            summary=(
                "MBD4 LOF → CpG→TpG hypermutator clock → highest TMB in many tumor types. "
                "High TMB is associated with IO response (pan-cancer FDA approval). "
                "TMB > 10 mut/Mb threshold frequently exceeded in MBD4-deficient tumors."
            ),
            pmids=["35428381"],
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MIXED,
            summary=(
                "Exceptional IO responses reported in MBD4-germline-LOF uveal melanoma "
                "and colorectal cancer cases. Pan-cancer TMB-high FDA approval supports "
                "IO use. Not a direct SL axis; relies on hypermutator → TMB mechanism. "
                "Small n — case reports, not controlled trial data."
            ),
            pmids=["35428381"],
        ),
    },

    # ── DepMap OvCa CRISPR panel (59 lines, Chronos, Welch's t-test + Cohen's d, 23Q4) ──
    # GAP 4 / Prompt 4: DepMap CRISPR panel wired as frozen receipts.
    # pmids=[] on all receipts (internal analysis, not published).

    ("CDK2", CandidateAxis.CCNE1_AMP): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-0.72,
            p_value=0.037,
            fdr=None,
            effect_size=-0.716,
            n_mut=27,
            n_wt=11,
            stratifier="CCNE1_amplification",
            summary=(
                "CDK2 is significantly more essential in CCNE1-amplified ovarian cancer lines "
                "(Cohen's d=-0.716, p=0.037, n_amp=27 vs n_wt=11)."
            ),
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },

    ("HAUS1", CandidateAxis.CCNE1_AMP): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-1.13,
            p_value=None,
            fdr=None,
            effect_size=-1.13,
            n_mut=27,
            n_wt=11,
            stratifier="CCNE1_amplification",
            summary="HAUS1 (augmin complex) more essential in CCNE1-amplified OvCa lines (Cohen's d=-1.13).",
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },

    ("INTS4", CandidateAxis.CCNE1_AMP): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-1.31,
            p_value=None,
            fdr=None,
            effect_size=-1.31,
            n_mut=27,
            n_wt=11,
            stratifier="CCNE1_amplification",
            summary="INTS4 (Integrator complex) top CRISPR hit in CCNE1-amplified OvCa lines (Cohen's d=-1.31).",
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },

    ("POLR2K", CandidateAxis.TP53_REPLICATION_STRESS): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-1.25,
            p_value=None,
            fdr=None,
            effect_size=-1.25,
            n_mut=40,
            n_wt=19,
            stratifier="TP53_mutation",
            summary="POLR2K top CRISPR hit in TP53-mutant OvCa lines (Cohen's d=-1.25).",
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },

    ("WTAP", CandidateAxis.TP53_REPLICATION_STRESS): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-1.08,
            p_value=None,
            fdr=None,
            effect_size=-1.08,
            n_mut=40,
            n_wt=19,
            stratifier="TP53_mutation",
            summary="WTAP essential in TP53-mutant OvCa lines (Cohen's d=-1.08).",
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },

    ("CDT1", CandidateAxis.TP53_REPLICATION_STRESS): {
        "crispr": ModalityEvidence(
            modality=Modality.CRISPR_DEPENDENCY,
            status=ModalityStatus.POSITIVE,
            delta_dep=-1.00,
            p_value=None,
            fdr=None,
            effect_size=-1.00,
            n_mut=40,
            n_wt=19,
            stratifier="TP53_mutation",
            summary="CDT1 (replication licensing factor) essential in TP53-mutant OvCa lines (Cohen's d=-1.00).",
            pmids=[],
            drug_screen_dataset="DepMap_CRISPRGeneEffect_OvCa_59lines_23Q4",
            is_confound_flagged=False,
        ),
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def get_literature_receipts(
    gene: str,
    axis: CandidateAxis,
) -> Dict[str, ModalityEvidence]:
    """
    Return frozen literature-backed ModalityEvidence cells for (gene, axis).
    Keys are modality names: "in_vitro", "in_vivo", "clinical", "expression".
    Returns empty dict if no frozen data exists.
    """
    return dict(_FROZEN_RECEIPTS.get((gene.upper(), axis), {}))


def get_calibration_narrative(gene: str = "MBD4") -> str:
    """
    Return a structured narrative for the gold-standard calibration axis
    (cytidine analogs for MBD4). Used to define what "high evidence SL" looks like.
    """
    receipts = get_literature_receipts(gene, CandidateAxis.CYTIDINE_ANALOGS)
    if not receipts:
        return (
            f"No frozen calibration receipts available for {gene} / cytidine analogs."
        )

    lines = [
        f"=== CALIBRATION GOLD STANDARD: {gene} + Cytidine Analogs ===",
        "",
        "This is the bar that any SL axis must approach to be classified as 'Validated.'",
        "",
        "Evidence across modalities:",
    ]
    for mod_name, ev in receipts.items():
        pmid_str = " [PMID: " + ", ".join(ev.pmids) + "]" if ev.pmids else ""
        lines.append(f"  [{mod_name.upper()}] {ev.status.value.upper()}: {ev.summary}{pmid_str}")

    lines += [
        "",
        "Pattern that defines 'High Evidence / Validated SL lever':",
        "  • In vitro isogenic KO/WT with rescue validation",
        "  • In vivo PDX matching the in vitro sensitivity",
        "  • At least one patient-level clinical receipt",
        "  • Mechanistically coherent (not MSI confound alone)",
        "",
        "PARP inhibitors: treat pan-cancer PARP1 expression and broad screen–sensitivity "
        "correlates (often HRD/DDR–framed) as a separate evidence layer from any "
        "MBD4-only BER-adjunct or RNF144A–PARP1 hypothesis; do not merge them into one "
        "biomarker story. MBD4-isogenic PARP SL does NOT yet meet the Validated bar.",
        "ATR/WEE1 inhibitors for MBD4 are mechanistically plausible but lack in vitro/in vivo receipts.",
        "WRN inhibitors are MSI-H context-dependent and should NOT be declared MBD4-direct SL.",
    ]
    return "\n".join(lines)


def list_receipts_for_gene(gene: str) -> Dict[str, List[str]]:
    """Return a summary of which axes have frozen receipts for a gene."""
    gene_upper = gene.upper()
    result = {}
    for (g, axis), cells in _FROZEN_RECEIPTS.items():
        if g == gene_upper:
            positive = [k for k, v in cells.items() if v.status == ModalityStatus.POSITIVE]
            result[axis.value] = positive
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Gene-aware mechanism lookup (GAP 3 / Prompt 3)
# ─────────────────────────────────────────────────────────────────────────────

_GENE_AXIS_MECHANISMS: Dict[Tuple[str, str], str] = {
    ("MBD4",   "cytidine_analogs"):        "BER substrate accumulation in MBD4-LOF cells sensitises to cytidine analogs (gemcitabine, decitabine) via unrepaired dU:dG mispairs.",
    ("MBD4",   "atr_wee1"):                "BER stress → ssDNA at stalled forks → ATR activation. MBD4-LOF increases BER substrate load (dU:dG mispairs), creating constitutive low-level replication stress and ATR/WEE1 checkpoint dependency.",
    ("CDK2",   "ccne1_amp"):               "CDK2 is the catalytic partner of Cyclin E1. CCNE1 amplification creates CDK2 dependency via replication origin firing dysregulation (DepMap Cohen's d=-0.72, p=0.037).",
    ("HAUS1",  "ccne1_amp"):               "HAUS1 (augmin complex) is required for spindle assembly in CCNE1-amplified cells with elevated replication stress (DepMap Cohen's d=-1.13).",
    ("INTS4",  "ccne1_amp"):               "INTS4 (Integrator complex) is essential in CCNE1-amplified tumors; Integrator regulates RNA Pol II pausing at replication stress loci (DepMap Cohen's d=-1.31).",
    ("POLR2K", "tp53_replication_stress"): "RNA Pol II subunit; transcriptional stress in TP53-null cells creates dependency on Pol II fidelity (DepMap Cohen's d=-1.25).",
    ("WTAP",   "tp53_replication_stress"): "m6A methyltransferase adaptor; TP53-null cells depend on WTAP for stress-response mRNA regulation (DepMap Cohen's d=-1.08).",
    ("CDT1",   "tp53_replication_stress"): "Replication licensing factor; TP53 loss removes G1/S checkpoint, creating CDT1 dependency for S-phase entry (DepMap Cohen's d=-1.00).",
}

_AXIS_GENERIC_MECHANISMS: Dict[str, str] = {
    "cytidine_analogs":        "{gene} loss creates BER substrate accumulation sensitising to cytidine analogs.",
    "parp_inhibitors":         "{gene} loss creates HR deficiency sensitising to PARP inhibition via synthetic lethality.",
    "atr_wee1":                "{gene} loss creates replication stress dependency on ATR/WEE1 checkpoint.",
    "wrn":                     "{gene} loss in MSI-H context creates WRN helicase dependency.",
    "immunotherapy":           "{gene} loss creates hypermutation/TMB elevation sensitising to immune checkpoint blockade.",
    "pkmyt1":                  "{gene} loss in CCNE1-amplified context creates PKMYT1 dependency via replication stress.",
    "ccne1_amp":               "{gene} is essential in CCNE1-amplified tumors via replication stress dependency.",
    "tp53_replication_stress": "{gene} is essential in TP53-mutant tumors via replication stress checkpoint dependency.",
    "custom":                  "{gene} loss creates synthetic lethality via context-dependent mechanism.",
}

_ANCHOR_GENES: frozenset = frozenset({
    "MBD4", "BRCA1", "BRCA2", "CCNE1", "TP53",
    "CDK2", "POLR2K", "WTAP", "CDT1", "HAUS1", "INTS4",
})


def _references_foreign_gene(text: str, query_gene: str) -> bool:
    """Return True if text mentions an anchor gene that is NOT query_gene."""
    qg = query_gene.upper()
    for gene in _ANCHOR_GENES:
        if gene != qg and gene in text.upper():
            return True
    return False


def get_mechanism_for_gene_axis(gene: str, axis: str) -> str:
    """Return gene-specific mechanism text, falling back to generic template."""
    key = (gene.upper(), axis.lower())
    if key in _GENE_AXIS_MECHANISMS:
        return _GENE_AXIS_MECHANISMS[key]
    template = _AXIS_GENERIC_MECHANISMS.get(axis.lower(), "")
    if template:
        return template.format(gene=gene.upper())
    return ""
