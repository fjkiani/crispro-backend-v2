"""
Kill Chain — Resistance Mechanism Vectors
==========================================
Defines the baseline SAE mechanism vector and per-resistance-class delta vectors
used by get_next_strike_vector() to re-rank trials after resistance is confirmed.

Modifying these vectors shifts which trial families surface after each resistance class:
  BRCA_REVERSION               → DDR↓ PI3K↑ IO↑   (PARP fails, look at PI3K + checkpoint)
  CCNE1_AMPLIFICATION          → DDR↓ MAPK↑ VEGF↑ (CDK2, anti-angiogenic)
  PTEN_LOSS_BYPASS             → PI3K↑↑           (PI3K/AKT inhibitors)
  CDK12_TDP                    → DDR↓ IO↑↑        (PARPi ambiguous, IO-preferred)
  HR_RESTORATION_NON_REVERSION → DDR↓ PI3K↑ IO↑   (53BP1/shieldin loss → HR restored)
  LINEAGE_PLASTICITY           → DDR↓↓ IO↑↑       (NE transform, standard chemo fails)
  DRUG_EFFLUX                  → Efflux↑↑ DDR↓    (ABCB1 fusion → PARPi/chemo pumped out)
  ANTIGEN_PRESENTATION_LOSS    → IO↑↑ DDR↓        (B2M/HLA LOF → need IO to restore)
  SLFN11_SILENCING             → DDR↓ PI3K↑ VEGF↑ (dual PARPi+plat resist, alt paths)
  UNKNOWN                      → broad DDR↓ spread

Gene → resistance class heuristic: maps somatic gene names to the most likely
resistance mechanism for automated classification.

Evidence basis:
  CDK12_TDP: Wu et al. Cell 2018 (PMID:29906450), Joshi et al. Clin Cancer Res 2019
  53BP1/Shieldin: Jaspers et al. Cancer Discov 2013 (PMID:23103855), Dev et al. Science 2018
  RB1+TP53: Mu et al. Science 2017 (PMID:28059767), lineage plasticity in prostate/OV
  ABCB1: Patch et al. Nature 2015 (S12.15: 4 fusions), Christie et al. Nat Comm 2019 (109)
  B2M: Sade-Feldman et al. Nat Med 2017, TCGA-OV 2/316 translation_start_site muts
  SLFN11: Murai et al. Mol Cancer Ther 2016, Stewart et al. Cancer Cell 2017
"""

from typing import Dict
from .models import ResistanceClass


# ── Baseline 7D Vector (pre-resistance) ────────────────────────────────────────
# Canonical axis order: [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
BASE_STRIKE_VECTOR: Dict[str, float] = {
    "ddr": 0.8, "mapk": 0.1, "pi3k": 0.1,
    "vegf": 0.0, "her2": 0.0, "io": 0.3, "efflux": 0.0,
}

# ── Per-Resistance-Class Delta Vectors ─────────────────────────────────────────
# These are the REPLACEMENT vectors (not deltas), applied when the Kill Chain
# confirms a specific resistance class.  Delta-from-baseline is computed
# dynamically for provenance reporting.
RESISTANCE_VECTOR_DELTAS: Dict[ResistanceClass, Dict[str, float]] = {
    ResistanceClass.BRCA_REVERSION: {
        # BRCA reversion → DDR pathway restored, shift to PI3K + IO
        "ddr": 0.3, "mapk": 0.1, "pi3k": 0.5,
        "vegf": 0.0, "her2": 0.0, "io": 0.5, "efflux": 0.1,
    },
    ResistanceClass.CCNE1_AMPLIFICATION: {
        # Cyclin E1 → CDK2-driven, shift away from DDR to MAPK + VEGF
        "ddr": 0.2, "mapk": 0.4, "pi3k": 0.2,
        "vegf": 0.3, "her2": 0.0, "io": 0.2, "efflux": 0.0,
    },
    ResistanceClass.PTEN_LOSS_BYPASS: {
        # PTEN loss → PI3K/AKT hyperactivation
        "ddr": 0.3, "mapk": 0.2, "pi3k": 0.8,
        "vegf": 0.1, "her2": 0.0, "io": 0.2, "efflux": 0.0,
    },
    ResistanceClass.CDK12_TDP: {
        # CDK12 LOF → tandem duplicator phenotype, IO-preferred, PARPi-ambiguous
        # Refined for HGSOC: CDK12 LOF creates TDP with focal tandem duplications (PMID: 30017478).
        # IO sensitivity is high-potential but less robust in HGSOC than prostate.
        "ddr": 0.1, "mapk": 0.1, "pi3k": 0.2,
        "vegf": 0.1, "her2": 0.0, "io": 0.5, "efflux": 0.0,
    },
    ResistanceClass.NRF2_ACTIVATION: {
        # NRF2 activation via KEAP1/CUL3/RBX1 loss → platinum/chemo resistance
        # Evidence: PMID 25114896 — Disruption in 90% of HGSOC.
        "ddr": 0.1, "mapk": 0.4, "pi3k": 0.4,
        "vegf": 0.1, "her2": 0.0, "io": 0.2, "efflux": 0.1,
    },
    ResistanceClass.DRUG_UPTAKE_LOSS: {
        # SLC31A1 (CTR1) loss → impaired platinum influx
        # Evidence: PMID 32816860 — downregulation promotes cisplatin resistance.
        "ddr": 0.05, "mapk": 0.1, "pi3k": 0.3,
        "vegf": 0.4, "her2": 0.0, "io": 0.2, "efflux": 0.5,
    },
    ResistanceClass.HR_RESTORATION_NON_REVERSION: {
        # 53BP1/Shieldin loss → HR restored WITHOUT BRCA reversion
        # Evidence: Jaspers et al. Cancer Discov 2013 (PMID:23103855) — 53BP1 loss
        # restores HR in BRCA1-deficient cells. Dev et al. Science 2018 — shieldin
        # complex (SHLD1/2/3, REV7) cooperates with 53BP1.
        # Same phenotype as BRCA_REVERSION but different genotype.
        "ddr": 0.3, "mapk": 0.1, "pi3k": 0.5,
        "vegf": 0.0, "her2": 0.0, "io": 0.5, "efflux": 0.1,
    },
    ResistanceClass.LINEAGE_PLASTICITY: {
        # RB1 + TP53 co-loss → neuroendocrine transformation risk
        # Evidence: Mu et al. Science 2017 (PMID:28059767) — TP53+RB1 co-loss
        # enables lineage plasticity in prostate cancer, emerging in OV.
        # Validated: MSK-SPECTRUM H000021 (RB1+TP53 FS), H000023 (RB1 deep del + TP53 splice)
        # Standard chemo and PARPi lose efficacy after lineage switch.
        "ddr": 0.1, "mapk": 0.3, "pi3k": 0.3,
        "vegf": 0.1, "her2": 0.0, "io": 0.7, "efflux": 0.0,
    },
    ResistanceClass.DRUG_EFFLUX: {
        # ABCB1/MDR1 fusion or overexpression → drug physically pumped out
        # Evidence: Patch et al. Nature 2015 — SLC25A40-ABCB1 fusions in 4/92 (4.3%)
        # relapsed HGSOC after 3+ lines of chemo substrates.
        # Christie et al. Nat Comm 2019 — 109-patient ABCB1 fusion cohort.
        # Shift: deprioritise DDR (PARP pumped out), push efflux axis + alt paths.
        "ddr": 0.1, "mapk": 0.2, "pi3k": 0.3,
        "vegf": 0.3, "her2": 0.0, "io": 0.3, "efflux": 0.8,
    },
    ResistanceClass.ANTIGEN_PRESENTATION_LOSS: {
        # B2M / HLA-A/B/C LOF → tumor invisible to CD8+ T cells
        # Evidence: TCGA-OV B2M 2 muts (translation_start_site), CD274 1 mut.
        # Mutation-rare in OV but expression-driven (methylation, LOH).
        # IO still top priority to restore recognition pathway.
        "ddr": 0.3, "mapk": 0.1, "pi3k": 0.2,
        "vegf": 0.1, "her2": 0.0, "io": 0.8, "efflux": 0.0,
    },
    ResistanceClass.SLFN11_SILENCING: {
        # SLFN11 promoter methylation → dual PARPi + platinum resistance
        # Evidence: Murai et al. Mol Cancer Ther 2016 — SLFN11 sensitizes to PARPi;
        # silencing → resistance. Stewart et al. Cancer Cell 2017.
        # Shift: away from DDR + platinum, toward VEGF/PI3K alt pathways.
        "ddr": 0.1, "mapk": 0.2, "pi3k": 0.4,
        "vegf": 0.4, "her2": 0.0, "io": 0.3, "efflux": 0.0,
    },
    ResistanceClass.UNKNOWN: {
        # Unknown → broad, slightly deprioritise DDR
        "ddr": 0.4, "mapk": 0.2, "pi3k": 0.3,
        "vegf": 0.1, "her2": 0.0, "io": 0.4, "efflux": 0.1,
    },
    ResistanceClass.MAPK_BYPASS: {
        # NF1 loss → MAPK pathway activation → platinum resistance
        # Evidence: TCGA-OV 469 patients, RR=2.10 (TCGA_OV_469)
        # NF1 is a RAS-GAP; loss → constitutive RAS/MAPK signaling → bypass of DDR
        "ddr": 0.2, "mapk": 0.7, "pi3k": 0.3,
        "vegf": 0.1, "her2": 0.0, "io": 0.2, "efflux": 0.0,
    },
}

# ── Gene → Resistance Class Heuristic ──────────────────────────────────────────
# Used by KillChainPolicy.get_resistance_class() to auto-classify from somatic
# variant gene names without requiring a pre-computed label.
# NOTE: Classification heuristic only. For compound rules (e.g., RB1+TP53 co-loss
# → LINEAGE_PLASTICITY), see detect_lineage_plasticity() in signals/ovarian.py.
GENE_TO_RESISTANCE_CLASS: Dict[str, ResistanceClass] = {
    # ── BRCA Reversion pathway ──
    "BRCA1":   ResistanceClass.BRCA_REVERSION,
    "BRCA2":   ResistanceClass.BRCA_REVERSION,
    "RAD51C":  ResistanceClass.BRCA_REVERSION,
    "RAD51D":  ResistanceClass.BRCA_REVERSION,
    "PALB2":   ResistanceClass.BRCA_REVERSION,
    # ── CCNE1 Amplification pathway ──
    "CCNE1":   ResistanceClass.CCNE1_AMPLIFICATION,
    "CDK2":    ResistanceClass.CCNE1_AMPLIFICATION,
    # ── PTEN / PI3K bypass ──
    "PTEN":    ResistanceClass.PTEN_LOSS_BYPASS,
    "AKT1":    ResistanceClass.PTEN_LOSS_BYPASS,
    "PIK3CA":  ResistanceClass.PTEN_LOSS_BYPASS,
    # ── CDK12 Tandem Duplicator Phenotype ──
    "CDK12":   ResistanceClass.CDK12_TDP,
    # ── NRF2 Activation pathway (KEAP1/CUL3/RBX1 complex) ──
    "RBX1":    ResistanceClass.NRF2_ACTIVATION,
    "KEAP1":   ResistanceClass.NRF2_ACTIVATION,
    "CUL3":    ResistanceClass.NRF2_ACTIVATION,
    # ── Drug Uptake Loss (CTR1) ──
    "SLC31A1": ResistanceClass.DRUG_UPTAKE_LOSS,
    # ── HR Restoration via non-reversion (53BP1 / Shieldin) ──
    "TP53BP1":  ResistanceClass.HR_RESTORATION_NON_REVERSION,
    "SHLD1":    ResistanceClass.HR_RESTORATION_NON_REVERSION,
    "SHLD2":    ResistanceClass.HR_RESTORATION_NON_REVERSION,
    "MAD2L2":   ResistanceClass.HR_RESTORATION_NON_REVERSION,  # REV7
    # ── Lineage Plasticity (RB1 is primary; requires TP53 co-loss for activation) ──
    "RB1":      ResistanceClass.LINEAGE_PLASTICITY,
    # ── Drug Efflux (ABCB1/MDR1) ──
    "ABCB1":    ResistanceClass.DRUG_EFFLUX,       # P-glycoprotein, fusions in Patch/Christie
    # ── Antigen Presentation Loss ──
    "B2M":      ResistanceClass.ANTIGEN_PRESENTATION_LOSS,
    "HLA-A":    ResistanceClass.ANTIGEN_PRESENTATION_LOSS,
    "HLA-B":    ResistanceClass.ANTIGEN_PRESENTATION_LOSS,
    "TAP1":     ResistanceClass.ANTIGEN_PRESENTATION_LOSS,
    # ── SLFN11 Silencing → dual resistance ──
    "SLFN11":   ResistanceClass.SLFN11_SILENCING,
    # ── MAPK Bypass (NF1 loss → RAS/MAPK constitutive activation) ──
    # Evidence: TCGA-OV 469 patients, RR=2.10 (TCGA_OV_469)
    # NF1 is a RAS-GAP; loss → constitutive RAS/MAPK signaling → platinum resistance
    "NF1":      ResistanceClass.MAPK_BYPASS,
}
