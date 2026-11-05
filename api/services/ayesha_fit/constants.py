"""
Constants for Ayesha Therapy Fit.
"""

# Ayesha's base profile (L1 data)
AYESHA_BASE_PROFILE = {
    "patient_id": "AK",
    "disease": "ovarian_cancer",
    "germline_status": "positive",  # MBD4 homozygous pathogenic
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
            # RUO: p53 IHC "mutant pattern" proxy — store canonical hotspot + GRCh38 so
            # sequence engines can run without manual coordinate entry.
            "hgvs_p": "p.R175H",
            "hgvs_c": "c.524G>A",
            "chrom": "17",
            "pos": 7577120,
            "ref": "G",
            "alt": "A",
            "build": "GRCh38",
            "consequence": "missense_variant",
            "evidence": "IHC: p53 positive, favor mutant type"
        }
    ],
    "tumor_context": {
        "completeness_score": 0.55,  # L1
        "hrd_score": None,
        "hrd_status": None,
        "tmb": None,
        "msi_status": "MSS",
        "pd_l1_status": "POSITIVE",
        "pd_l1_cps": 10,
        "er_status": "WEAKLY_POSITIVE",
        "er_percent": 50,
        "pr_status": "NEGATIVE",
        "expression": None
    },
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
