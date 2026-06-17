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
            delta_ln_ic50=-2.3,    # MBD4-KO vs WT, ln-scaled (renamed from delta_ic50_log2)
            metric="LN_IC50",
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
    # BER stress → replication stress → ATR/WEE1 checkpoint dependency.
    #
    # PRIMARY ENDPOINT — GDSC2 ceralasertib (LN_IC50):
    #   n_LOF=14, n_WT=914, Δ=-0.7325, p=0.0215, Cohen's d=-0.503
    # Cross-metric confirmation (same n, same cohort):
    #   AUC:     Δ=-0.0556, p=0.01294, d=-0.557
    #   Z_SCORE: Δ=-0.5015, p=0.0215,  d=-0.503
    # Source: github.com/fjkiani/crispro@d33f640 canonical_atr_wee1_rerun_20260405.
    #
    # AUXILIARY EVIDENCE — see _AUXILIARY_RECEIPTS below for the 4 stress tests,
    # 1 axis-partner (adavosertib/WEE1), and 1 falsification arm (PARP1 not
    # upregulated, rules out PARP-trapping). They live on EvidenceRow.auxiliary_evidence,
    # not on the 7-key cells() dict, per PLAN.md.
    #
    # Schema-bug fixes vs prior cell:
    #   1. drug_screen_dataset: GDSC1 → GDSC2 (manuscript artifact says GDSC2)
    #   2. delta_ic50_log2 → delta_ln_ic50 (GDSC loader emits ln, not log2)
    #   3. pmid replaced: opaque "internal:crispro-mbd4-atr-gdsc-v1" → canonical
    #      manuscript artifact URL.
    #
    # ``effect_size`` is the LN_IC50 Cohen's d (-0.503), matching the primary
    # metric of this cell. The AUC d (-0.557) is rendered in ``summary`` so a
    # board reader sees the cross-metric robustness without mixing metrics in
    # the raw cell — per locked decision on statistical-consistency moat.
    ("MBD4", CandidateAxis.ATR_WEE1): {

        "gdsc": ModalityEvidence(
            modality=Modality.GDSC_PHARMACOLOGIC,
            status=ModalityStatus.POSITIVE,
            p_value=0.021484496737088882,
            delta_ln_ic50=-0.7324529879649893,
            delta_auc=-0.05564297952485164,
            effect_size=-0.5032867186922607,   # LN_IC50 Cohen's d (matches p, delta_ln_ic50)
            metric="LN_IC50",
            n_mut=14,
            n_wt=914,
            drug_screen_dataset="GDSC2",
            stratifier="MBD4_LOF_vs_WT",
            summary=(
                "GDSC2 pharmacologic stratification, drug=ceralasertib (ATR inhibitor): "
                "MBD4 True-LOF cell lines (n=14) show increased sensitivity vs MBD4-WT (n=914) "
                "on the Methods-rule cohort (no somatic MBD4). "
                "LN_IC50: Δ=-0.732, p=0.0215, Cohen's d=-0.503. "
                "AUC and Z_SCORE are direction-consistent: AUC Δ=-0.0556 p=0.01294 d=-0.557; "
                "Z_SCORE Δ=-0.501 p=0.0215. "
                "Manuscript-derived quantitative evidence supporting BER stress → ATR "
                "checkpoint dependency. See auxiliary_evidence for stress tests, WEE1 "
                "axis-partner, and PARP1 falsification arm."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json"
            ],
            origin_system="manuscript_receipt",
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
}


# ─────────────────────────────────────────────────────────────────────────────
# AUXILIARY RECEIPT STORE
#
# Holds open-ended ModalityEvidence cells that do not fit the fixed 7-key
# cells() dict on EvidenceRow — stress tests, axis partners on the same
# mechanism, and falsification arms ruling out competing hypotheses.
#
# matrix_builder.py Step 4 loads these into EvidenceRow.auxiliary_evidence,
# and modality_fuser.py sums them in a parallel pass to compute n_positive
# and weighted_score. Per PLAN.md, this is decoupled from cells().
#
# Source for all (MBD4, ATR_WEE1) cells:
#   github.com/fjkiani/crispro@d33f640
#   :publications/00-mbd4-manuscript/mbd4_parp_response/artifacts/
#    canonical_atr_wee1_rerun_20260405/canonical_atr_wee1_rerun.json
# (manuscript_repo_sha_at_audit = d33f6403fb11b314c86fa74d9c56e07b7ac3d7b1)
# ─────────────────────────────────────────────────────────────────────────────

_AUXILIARY_RECEIPTS: Dict[_ReceiptKey, List[ModalityEvidence]] = {

    # ── MBD4 + ATR/WEE1 — 4 stress tests, 1 axis partner, 1 falsification arm ──
    ("MBD4", CandidateAxis.ATR_WEE1): [

        # ── Stress 1: MSI purge (rules out MSI as confounder) ────────────────
        ModalityEvidence(
            modality=Modality.STRESS_TEST,
            status=ModalityStatus.POSITIVE,
            p_value=0.015328932966132268,
            delta_ln_ic50=-0.9095277046357615,
            effect_size=-0.6227047947387747,
            metric="LN_IC50",
            n_mut=10,
            n_wt=906,
            drug_screen_dataset="GDSC2",
            stratifier="MSI_purge",
            summary=(
                "Stress test #1 — MSI purge. Re-runs ceralasertib LN_IC50 with all "
                "MSI-H lines excluded from both arms (rationale: MBD4-LOF correlates "
                "with MSI-H; signal could be confounded by global MSI sensitivity to "
                "ATR). Result: signal STRENGTHENS without MSI-H lines "
                "(Δ=-0.910 vs primary -0.732; d=-0.623 vs primary -0.503). "
                "n_LOF=10, n_WT=906, p=0.0153. Rules out MSI-H as a confounder."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#stress_tests.1_msi_purge"
            ],
            origin_system="manuscript_receipt",
        ),

        # ── Stress 2: TP53 stratification (HGSOC-relevant subset) ───────────
        ModalityEvidence(
            modality=Modality.STRESS_TEST,
            status=ModalityStatus.POSITIVE,
            p_value=0.003002668797799231,
            delta_ln_ic50=-1.0692019443383756,
            delta_auc=-0.08694390659421358,
            effect_size=-0.7404782024497254,
            metric="LN_IC50",
            n_mut=11,
            n_wt=619,
            drug_screen_dataset="GDSC2",
            stratifier="TP53_mutant_only",
            summary=(
                "Stress test #2 — TP53 stratification. Restricts both arms to "
                "TP53-mutant lines (rationale: TP53 status modifies ATR-pathway "
                "dependency; >95% of HGSOC is TP53-mutant). Result: effect size "
                "LARGEST in TP53-mutant subpopulation. LN_IC50: Δ=-1.069, "
                "p=0.0030, Cohen's d=-0.740. AUC: Δ=-0.0869, p=0.000873, d=-0.889. "
                "n_LOF=11, n_WT=619. Especially relevant for HGSOC clinical translation."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#stress_tests.2_tp53_stratification"
            ],
            origin_system="manuscript_receipt",
        ),

        # ── Stress 3: Leave-one-out (no single cell line drives result) ─────
        # No single Δ/p numbers — this cell records the LOO sweep summary.
        ModalityEvidence(
            modality=Modality.STRESS_TEST,
            status=ModalityStatus.POSITIVE,
            p_value=0.045165724128583974,  # max p over 14 iterations
            metric="LN_IC50",
            n_mut=13,    # n_lof per iteration after removing one
            n_wt=914,
            drug_screen_dataset="GDSC2",
            stratifier="leave_one_out_LOF",
            summary=(
                "Stress test #3 — Leave-one-out. Removes one MBD4-LOF line at a "
                "time and re-runs the primary endpoint (rationale: a single "
                "highly-sensitive line could drive the n=14 result). Result: "
                "14/14 iterations remain significant. max p=0.0452, min p=0.0082, "
                "all p<0.05. No single cell line is driving the effect. "
                "n_LOF=13 per iteration, n_WT=914."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#stress_tests.3_leave_one_out"
            ],
            origin_system="manuscript_receipt",
        ),

        # ── Stress 4: Lineage stratification non-bowel ──────────────────────
        ModalityEvidence(
            modality=Modality.STRESS_TEST,
            status=ModalityStatus.POSITIVE,
            p_value=0.02533035508952329,
            delta_ln_ic50=-0.8706814558991984,
            effect_size=-0.5988100454283156,
            metric="LN_IC50",
            n_mut=9,
            n_wt=873,
            drug_screen_dataset="GDSC2",
            stratifier="non_bowel_lineage",
            summary=(
                "Stress test #4 — Lineage stratification (non-bowel). Splits the "
                "primary endpoint by bowel/non-bowel lineage (rationale: MSI-H "
                "bowel lines are over-represented in MBD4-LOF pool; effect could "
                "be bowel-specific artifact). Result: non-bowel cohort holds — "
                "n_LOF=9, n_WT=873, Δ=-0.871, p=0.0253, Cohen's d=-0.599. "
                "Effect generalizes outside bowel lineages. "
                "(The bowel subset n_LOF=5 is underpowered, p=0.126; see audit.)"
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#stress_tests.4_lineage_stratification"
            ],
            origin_system="manuscript_receipt",
        ),

        # ── Axis partner: adavosertib / WEE1 (same checkpoint mechanism) ────
        ModalityEvidence(
            modality=Modality.AXIS_PARTNER,
            status=ModalityStatus.MIXED,
            p_value=0.07445705343975263,
            delta_ln_ic50=-0.5080370851449276,
            effect_size=-0.3594348912682576,
            metric="LN_IC50",
            n_mut=15,
            n_wt=920,
            drug_screen_dataset="GDSC2",
            stratifier="MBD4_LOF_vs_WT",
            summary=(
                "Axis partner — adavosertib (MK-1775; WEE1 inhibitor), same "
                "replication-stress checkpoint axis as ATR. Direction-consistent "
                "with the ATR primary endpoint (negative Δ = more sensitive in "
                "MBD4-LOF) and similar effect magnitude (Cohen's d=-0.359), but "
                "p=0.074 sub-threshold. n_LOF=15, n_WT=920, Δ=-0.508. "
                "Status=MIXED encodes the manuscript's honest framing: this is a "
                "supporting trend, not an independent confirmation."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#axis_partner_confirmation"
            ],
            origin_system="manuscript_receipt",
        ),

        # ── Falsification arm: PARP1 expression NOT elevated in MBD4-LOF ────
        # Encoded as POSITIVE because successfully *falsifying* the competing
        # PARP-trapping hypothesis is positive evidence for the ATR axis.
        ModalityEvidence(
            modality=Modality.FALSIFICATION_ARM,
            status=ModalityStatus.POSITIVE,
            p_value=0.6047878879741422,
            n_mut=19,
            n_wt=1498,
            stratifier="PARP1_expression_LOF_vs_comparator",
            summary=(
                "Falsification arm — PARP1 expression in MBD4-LOF lines. Tests "
                "the competing hypothesis that MBD4-LOF sensitivity is driven by "
                "PARP1 upregulation (PARP-trapping pathway). Result: PARP1 is "
                "NOT elevated in MBD4-LOF — Mann-Whitney U p=0.605, median LOF "
                "6.770 vs comparator 6.656. n_LOF=19, n_comparator=1498. "
                "Encoded POSITIVE because this *rules out* PARP-trapping as the "
                "mechanism, which IS positive evidence for ATR over PARP "
                "(justifies recommending ATR inhibitors rather than olaparib/"
                "talazoparib). Sanity check: pan-cancer PARP1×PARPi correlation "
                "ρ=-0.416, p=1.4e-21 (n=481) confirms the framework — high PARP1 "
                "→ more PARPi-sensitive is real, MBD4-LOF lines just don't show it."
            ),
            pmids=[
                "github.com/fjkiani/crispro@d33f640:publications/00-mbd4-manuscript/"
                "mbd4_parp_response/artifacts/canonical_atr_wee1_rerun_20260405/"
                "canonical_atr_wee1_rerun.json#falsification_arm"
            ],
            origin_system="manuscript_receipt",
        ),
    ],
}


# ─────────────────────────────────────────────────────────────────────────────
# MANUSCRIPT CLAIM TYPES
#
# Row-level annotation that lets downstream consumers (frontend, drug bridge,
# audit reviewers) distinguish a manuscript-backed primary candidate from
# generic pathway alignment, without changing tier semantics.
#
# matrix_builder.py Step 4 reads this lookup and assigns the value to
# EvidenceRow.manuscript_claim_type. Rows with no entry get None.
# ─────────────────────────────────────────────────────────────────────────────

_CLAIM_TYPES: Dict[_ReceiptKey, str] = {
    ("MBD4", CandidateAxis.ATR_WEE1):         "primary_new_candidate_axis",
    ("MBD4", CandidateAxis.PARP_INHIBITORS):  "falsified_mechanism",
    ("MBD4", CandidateAxis.CYTIDINE_ANALOGS): "validated_benchmark",
}


# ─────────────────────────────────────────────────────────────────────────────
# Falsification narratives
# ─────────────────────────────────────────────────────────────────────────────
# User-facing prose attached to rows whose manuscript_claim_type ==
# "falsified_mechanism". Tumor-board readers seeing the falsified row in
# isolation need explicit signal that the axis is being actively disqualified
# (not merely lacking positive evidence), and a pointer to the recommended
# alternative axis.
#
# Source of truth: /mnt/results/tumor_board_evidence_chain.json sections
#   falsification_arm.purpose
#   parp1_expression_in_mbd4_lof.interpretation
#   summary_one_paragraph_for_tumor_board
# (manuscript_repo_sha_at_audit = d33f6403fb11b314c86fa74d9c56e07b7ac3d7b1).
#
# matrix_builder.py Step 4d reads this lookup and assigns the value to
# EvidenceRow.falsification_narrative. Rows with no entry get None and the
# fuser falls through to the generic interpretation branch.
# ─────────────────────────────────────────────────────────────────────────────

_FALSIFICATION_NARRATIVES: Dict[_ReceiptKey, str] = {
    ("MBD4", CandidateAxis.PARP_INHIBITORS): (
        "Falsified mechanism — PARP inhibitors (e.g., olaparib, talazoparib) "
        "are NOT recommended for MBD4-LOF tumors on a transcriptional-"
        "upregulation basis. The competing hypothesis — that MBD4-LOF benefits "
        "from PARP inhibitors via PARP1 transcriptional upregulation (i.e., a "
        "PARP-trapping mechanism) — is falsified directly by the manuscript "
        "data: PARP1 expression in MBD4-LOF cell lines is NOT elevated "
        "relative to comparator (n=19 vs 1498, p=0.605). The recommended "
        "axis is ATR/WEE1 inhibition (lead: ceralasertib); see the ATR/WEE1 "
        "row of this matrix for the full evidence chain."
    ),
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


def get_auxiliary_evidence(
    gene: str,
    axis: CandidateAxis,
) -> List[ModalityEvidence]:
    """
    Return the auxiliary manuscript-receipt cells (stress tests, axis partners,
    falsification arms) for (gene, axis). These are loaded onto
    EvidenceRow.auxiliary_evidence by matrix_builder Step 4 and counted by the
    fuser in a parallel pass to cells().

    Returns an empty list if no auxiliary evidence exists for this (gene, axis).
    Returned list is a shallow copy — mutating it does not affect the store.
    """
    return list(_AUXILIARY_RECEIPTS.get((gene.upper(), axis), []))


def get_manuscript_claim_type(
    gene: str,
    axis: CandidateAxis,
) -> Optional[str]:
    """
    Return the manuscript-level claim type for (gene, axis), or None if no
    typed claim is attached (live-data-only row).

    One of: 'validated_benchmark' | 'primary_new_candidate_axis' |
    'falsified_mechanism' | 'confounded_signal' | None.
    """
    return _CLAIM_TYPES.get((gene.upper(), axis))


def get_falsification_narrative(
    gene: str,
    axis: CandidateAxis,
) -> Optional[str]:
    """
    Return user-facing prose for a (gene, axis) row whose manuscript_claim_type
    is "falsified_mechanism", or None if no narrative is attached.

    The string is rendered verbatim by the fuser's _build_interpretation()
    when the row carries both claim_type == "falsified_mechanism" AND a
    non-None narrative. Used to make active disqualification of a standard-
    of-care drug class visible on the row itself, so a tumor-board reader
    viewing the row in isolation understands why the axis is unsupported.
    """
    return _FALSIFICATION_NARRATIVES.get((gene.upper(), axis))
