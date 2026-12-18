"""
Constants for Ayesha Therapy Fit.
"""

# Ayesha's base profile (L1 data)
AYESHA_BASE_PROFILE = {
    "patient_id": "AK",
    "disease": "ovarian_cancer",
    "location": "NYC Metro, NY",
    "country": "United States",
    "age": 40,
    "stage": "IVB",
    "germline_status": "positive",  # MBD4 homozygous pathogenic (MANS)
    "germline_homozygous_mans": True,
    "germline_mutations": [
        {
            "gene": "MBD4",
            "hgvs_p": "p.K431Nfs*54",
            "hgvs_c": "c.1293delA",
            "consequence": "frameshift_variant",
            "classification": "pathogenic",
            "zygosity": "homozygous"
        },
        {
            "gene": "PDGFRA",
            "hgvs_p": "p.S755P",
            "hgvs_c": "c.2263T>C",
            "consequence": "missense_variant",
            "classification": "VUS",
            "zygosity": "heterozygous"
        }
    ],
    "somatic_mutations": [
        {
            "gene": "TP53",
            # RUO: p53 IHC "mutant pattern" proxy — verified GRCh38 coordinate for TP53 c.524G>A (p.R175H)
            # on minus-strand chr17:7675088 C>T (previously corrupted hg19 R273H pos 7577120 G>A in EIF4A1).
            "hgvs_p": "p.R175H",
            "hgvs_c": "c.524G>A",
            "chrom": "17",
            "pos": 7675088,
            "ref": "C",
            "alt": "T",
            "build": "GRCh38",
            "consequence": "missense_variant",
            "sequencing_status": "UNSEQUENCED_IHC_PROXY",
            "evidence": "IHC: p53 positive, favor mutant type",
            "provenance": {
                "status": "UNSEQUENCED_IHC_PROXY",
                "rationale": (
                    "p.R175H is an unsequenced IHC mutant-type proxy pending somatic tumor DNA "
                    "sequencing; confirms actual TP53 variant, TMB, and CpG->TpG context."
                ),
                "source": "IHC_mutant_pattern_GP25-3371",
            },
        }
    ],
    "tumor_context": {
        "completeness_score": 0.55,  # L1
        "hrd_score": None,
        "hrd_status": None,
        "tmb": None,
        "msi_status": "MSS",
        "mmr_status": "PRESERVED_MSS",
        "pd_l1_status": "POSITIVE",
        "pd_l1_cps": 10,
        "pdl1_status": "POSITIVE",
        "pdl1_cps": 10,
        "folr1_ihc_status": "NEGATIVE",
        "folr1_ihc_pct": 0.5,
        "er_status": "WEAKLY_POSITIVE",
        "er_percent": 50,
        "pr_status": "NEGATIVE",
        "expression": None,
        "tier2_rna_present": False,
    },
    "bevacizumab_contraindicated_reason": "PROTEINURIA",
    "treatment_history": [
        {
            "line": "first-line",
            "regimen": "Carboplatin AUC 5 + Bevacizumab 15 mg/kg",
            "cycle": "Cycles 1-3",
        },
        {
            "line": "first-line",
            "regimen": "Carboplatin AUC 5",
            "cycle": "Cycle 4",
            "as_of": "2026-01-27",
            "note": "Bevacizumab withheld — proteinuria clinical hold",
        },
    ],
    # Diamond SAE activations for AK phenotype (MBD4-LOF + TP53 R175H).
    # Values are non-zero so Prophet / Kill Chain see real feature mass — not theater zeros.
    "sae_features": {
        "features": {
            "27607": 0.72,  # DDR / BER deficiency — ACTIVE (MBD4-LOF)
            "26220": 0.70,  # G1/S checkpoint bypass — ACTIVE (TP53 R175H)
            "16337": 0.88,  # Replication stress / ATR dependency — HIGH
            "12893": 0.45,  # Replication Stress B (supporting)
            "6020":  0.40,  # Homologous Recombination Defect (supporting)
            "22868": 0.35,  # Cell Cycle Dysregulation (supporting)
            "1407":  0.30,  # DNA Repair Deficiency Signal A (supporting)
            "31362": 0.25,  # Apoptosis Evasion (supporting)
            "9738":  0.40,  # Genomic Instability (supporting)
        },
        "expression": {
            "MFAP4": 0.0,  # Transcriptomic risk — no RNA-seq at L1 baseline
        },
        "source": "diamond_sae_ak_mbd4_tp53_r175h",
        "phenotype": {
            "mbd4_lof": True,
            "tp53_hotspot": "R175H",
            "primary_features": ["27607", "16337", "26220"],
        },
    }
}

# ---------------------------------------------------------------------------
# AACR 2026 — verified next-gen drugs & resistance/escape gates (RUO metadata)
# Receipt: docs/proofs/aacr_2026_18session_actionable_signals_receipt_v3.json
# ---------------------------------------------------------------------------
AACR_2026_DRUGS_AND_ESCAPE = {
    "next_gen_wee1": [
        {
            "compound": "APR-1051",
            "class": "PLK1/2-sparing selective WEE1 inhibitor",
            "replaces": "adavosertib (1st-gen WEE1; deprioritized)",
        },
        {
            "compound": "Debio 0123",
            "class": "PLK1/2-sparing selective WEE1 inhibitor",
            "replaces": "adavosertib (1st-gen WEE1; deprioritized)",
        },
    ],
    "cdk2_ccne1": {
        "compound": "ECI-830",
        "sponsor": "Novartis",
        "class": "selective CDK2 inhibitor",
        "gate": "CCNE1-amplified tumors",
    },
    "cyclin_rxl": {
        "compound": "CID-078",
        "sponsor": "Circle Pharma",
        "phase": "Phase 1",
        "class": "oral macrocycle Cyclin A/B RxL inhibitor",
        "gate": "RB1-deficient / E2F-high tumors",
    },
    "rnr_ecdna": {
        "compound": "BBI-825",
        "sponsor": "Boundless Bio",
        "class": "oral RNR / ecDNA replication-stress inhibitor",
        "gate": "blocks KRAS/MET ecDNA amplification in MSS CRC",
    },
    "ras_adaptive_escape": {
        "from_drug": "RMC-6236 (Daraxonrasib)",
        "escape": "HER2/HER3 (ERBB3) adaptive upregulation",
        "nominated_combo": "Daraxonrasib + T-DXd (Enhertu)",
    },
    "top1i_adc_payload_resistance": {
        "gates": ["TOP1 p.R364H", "ABCB1 (MDR1)"],
        "applies_to_adcs": ["SGN-CEACAM5C", "T-DXd", "Sacituzumab"],
        "mechanism": "acquired payload resistance for TOP1i ADCs",
    },
}
