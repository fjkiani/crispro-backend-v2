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
    # ARSENAL INJECTION (Zo — THE_ARSENAL.mdc Mission 3)
    # Zeroed baseline: activates Prophet code path without false signal.
    # Will light up when SAE service feeds real Evo2 Layer 26 extractions.
    "sae_features": {
        "features": {
            "27607": 0.0,   # DDR Compromise (NF1-linked)
            "26220": 0.0,   # Checkpoint Bypass (TP53-linked)
            "16337": 0.0,   # Replication Stress A
            "12893": 0.0,   # Replication Stress B
            "6020":  0.0,   # Homologous Recombination Defect
            "22868": 0.0,   # Cell Cycle Dysregulation
            "1407":  0.0,   # DNA Repair Deficiency Signal A
            "31362": 0.0,   # Apoptosis Evasion
            "9738":  0.0,   # Genomic Instability
        },
        "expression": {
            "MFAP4": 0.0,   # Transcriptomic risk — no signal at baseline
        },
        "source": "arsenal_demo_v1",
    }
}
