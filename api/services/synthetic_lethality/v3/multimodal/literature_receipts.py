"""
Literature Receipt Layer — frozen evidence from validated publications.

The cytidine-analog axis for MBD4 is the calibration gold standard.
Its receipts are frozen here as authoritative ground-truth.
All other axes are evaluated against this bar.

Frozen receipts come from:
  - npj Precis Oncol 2022, PMID 36323843 (MBD4-KO + cytidine SL)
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
    # Source: Ohashi et al., npj Precis Oncol 2022 (PMID 36323843)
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
            pmids=["36323843"],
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
            pmids=["36323843"],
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
            pmids=["36323843"],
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
            pmids=["36323843"],
        ),
    },

    # ── MBD4 + PARP Inhibitors ────────────────────────────────────────────────
    # Decouple: pan-cancer PARP1 / screen correlates ≠ MBD4-specific mechanism.
    # Sources: Ohashi 2022 (PMID 36323843); RNF144A–PARP1 cited where relevant for adjunct models.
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
            pmids=["36323843"],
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
            pmids=["36323843"],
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
    # GDSC1 pharmacologic stratification: MBD4-LOF (n=14) vs WT (n=942)
    # delta_IC50_log2=-0.74, p=0.021 — manuscript-derived quantitative evidence.
    # This receipt overrides the pharmacologic-stratification NEGATIVE assigned by
    # matrix_builder Step 3 when GDSC data is loaded but no live stratification
    # signal is found. Step 4 now applies the gdsc receipt cell (see matrix_builder.py).
    ("MBD4", CandidateAxis.ATR_WEE1): {

        "gdsc": ModalityEvidence(
            modality=Modality.GDSC_PHARMACOLOGIC,
            status=ModalityStatus.POSITIVE,
            p_value=0.021,
            delta_ic50_log2=-0.74,
            n_mut=14,
            n_wt=942,
            drug_screen_dataset="GDSC1",
            stratifier="MBD4_LOF_vs_WT",
            summary=(
                "GDSC1 pharmacologic stratification: MBD4-LOF cell lines (n=14) show "
                "increased sensitivity to ATR inhibitors vs MBD4-WT (n=942). "
                "LN_IC50 delta_IC50_log2=-0.74, p=0.021, Cohen's d=-0.50. "
                "Supports mechanistic plausibility of BER stress → ATR checkpoint dependency."
            ),
            pmids=["internal:crispro-mbd4-atr-gdsc-v1"],
        ),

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
            pmids=["36323843"],
        ),

        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.MIXED,
            summary=(
                "UM Axis B (NOT ovarian): Rodrigues 2018 PMID 29760383 — exceptional "
                "anti-PD1 response with MBD4 germline LOF + somatic inactivation + "
                "outlier CpG>TpG TMB. Saint-Ghislain 2022 PMID 35863105 — mUM ICI cohort "
                "n=300; MBD4m 5/131 sequenced (3.8%); responders 3/5 MBD4m; median PFS "
                "22.3 vs 4.0 mo (p=0.01); OS HR 0.11. Status stays MIXED: UM-positive "
                "signal, tiny MBD4m n, no controlled trial; ovarian MBD4-stratified ICB "
                "series NOT FOUND (TCGA-OV MBD4 LOF n=0). Separate ovarian IO cold/hot "
                "proxy exists (GSE227666 NeoPembrOV LOO AUROC 0.822, n=29) without MBD4/"
                "TMB columns. Not a direct SL axis — hypermutator → MEASURE_TMB path."
            ),
            pmids=["29760383", "35863105", "36323843"],
        ),
    },

    # ── BRCA1/2 + PARP Inhibitors ────────────────────────────────────────────
    # Clinical/FDA receipts for canonical HR-deficient BRCA1/2. These fill the
    # previously empty (gene, PARP) literature slot so Gate-2/3 fusion is not
    # hard-excluded at n_positive=0. They do NOT bypass Gate 1: a benign BRCA
    # missense never reaches this matrix.
    ("BRCA1", CandidateAxis.PARP_INHIBITORS): {
        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "FDA-approved PARP inhibitors (olaparib, rucaparib, niraparib) for "
                "BRCA1/2-mutated ovarian cancer. Clinical synthetic lethality is "
                "established for pathogenic BRCA1 loss-of-function / HR deficiency, "
                "not for common benign BRCA1 polymorphisms."
            ),
            pmids=["27998224", "28327265"],
        ),
        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "BRCA1-deficient cells are selectively sensitive to PARP inhibition "
                "via unrepaired single-strand breaks collapsing to DSBs in HR-null "
                "backgrounds (Farmer/Bryant PARP-BRCA SL)."
            ),
            pmids=["15829966", "15829967"],
        ),
        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.POSITIVE,
            summary=(
                "Pathogenic BRCA1 loss disables homologous recombination and creates "
                "PARP dependence. Common benign BRCA1 missense polymorphisms do not."
            ),
            pmids=["15829966"],
        ),
    },
    ("BRCA2", CandidateAxis.PARP_INHIBITORS): {
        "clinical": ModalityEvidence(
            modality=Modality.CLINICAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "FDA-approved PARP inhibitors for BRCA1/2-mutated ovarian cancer. "
                "Clinical synthetic lethality is established for pathogenic BRCA2 "
                "loss-of-function / HR deficiency, not for benign BRCA2 polymorphisms."
            ),
            pmids=["27998224", "28327265"],
        ),
        "in_vitro": ModalityEvidence(
            modality=Modality.IN_VITRO_FUNCTIONAL,
            status=ModalityStatus.POSITIVE,
            summary=(
                "BRCA2-deficient cells are selectively sensitive to PARP inhibition "
                "via HR deficiency synthetic lethality."
            ),
            pmids=["15829966", "15829967"],
        ),
        "expression": ModalityEvidence(
            modality=Modality.EXPRESSION_ASSOC,
            status=ModalityStatus.POSITIVE,
            summary=(
                "Pathogenic BRCA2 loss disables homologous recombination and creates "
                "PARP dependence."
            ),
            pmids=["15829966"],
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
