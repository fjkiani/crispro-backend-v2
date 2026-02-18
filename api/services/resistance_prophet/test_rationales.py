"""
Clinical Test Rationales & Operational Protocols
Centralized repository for actionable test descriptions, rationales, and protocols.
Source: Manager Policy / Clinical Guidelines (2026)
"""

TEST_DEFINITIONS = {
    "LOW_PASS_WGS": {
        "full_name": "Low-Pass Whole Genome Sequencing (lp-WGS)",
        "methodology": "Plasma cfDNA (Tumor-Agnostic, Genome-Wide Copy Number Profiling). Alternative: Tissue-based if plasma low-fraction.",
        "scientific_rationale": "Computes CN7 ('Sig7') exposure from genome-wide copy-number signal. Detects structural instability independent of specific mutations.",
        "trigger_policy": "IMMEDIATE upon 'Molecular Prognosis: POOR' (Red Flag).",
        "timing_protocol": {
            "baseline": "At first 'RED' flag event.",
            "early_check": "2-4 weeks after therapy start (ctDNA dynamic window).",
            "routine": "Every 3-4 weeks (cycle-aligned) while active.",
            "deescalation": "Shift to imaging cadence if tumor fraction stays low/stable."
        },
        "clinical_impact": {
            "positive_result": "Confirms Structural Instability (Sig7). ACTION: Intensify surveillance (1mo interval). Consider replication-stress agents.",
            "negative_result": "Signal was transient noise. ACTION: Revert to standard surveillance (3mo).",
            "stable_low_burden": "Therapy effective. ACTION: Space out testing to align with imaging."
        }
    },
    "CA125_SERIES": {
        "full_name": "Serial CA-125 Monitoring",
        "methodology": "Standard Serum Immunoassay",
        "scientific_rationale": "Established biomarker for epithelial ovarian cancer load. Kinetics (Doubling Time) correlate with progression.",
        "trigger_policy": "Insufficient data points for Kinetic Analysis.",
        "clinical_impact": {
            "action": "Enable Kinetic Analysis (Signal 3)",
            "significance": "Differentiates 'Stable Disease' from 'Slow Progression'."
        }
    },
    "LIQUID_BIOPSY": {
        "full_name": "Comprehensive Liquid Biopsy (Panel)",
        "methodology": "NGS-based cfDNA Panel (e.g., Guardant360)",
        "scientific_rationale": "Detects 'Self-Repair' Mechanisms: Identifies Reversion Mutations (e.g., in BRCA, RAD51-family) that restore DNA repair function, or new drivers (e.g., RAS, PI3K) that bypass the blockade.",
        "trigger_policy": "Phenotypic signal (Restoration/Escape) requires genotypic confirmation.",
        "clinical_impact": {
            "positive_result": "Confirmed Reversion (The 'Lazarus Effect'). ACTION: Stop PARP inhibitor (futile). Switch to chemo or trial.",
            "new_driver": "Identified Escape Route. ACTION: Add targeted therapy (e.g. MEK inhibitor).",
            "negative_result": "Phenotype shift unconfirmed genotypically. ACTION: Continue therapy with heightened imaging."
        }
    }
}
