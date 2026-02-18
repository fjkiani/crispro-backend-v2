"""
Scenarios and Expression Baselines for Ayesha Therapy Fit.
"""
from api.services.efficacy_orchestrator.ovarian_pathway_model import OVARIAN_PATHWAYS
import hashlib
import json

# ============================================================================
# BASELINE_EXPR: Per-Pathway Baselines
# ============================================================================
PATHWAY_BASELINES = {
    "DDR": 7.2,      # DNA repair genes - moderate
    "PI3K": 7.8,     # PI3K/AKT pathway - moderately high
    "VEGF": 8.2,     # Angiogenesis - high in ovarian
    "MAPK": 7.5,     # RAS/MAPK - moderate
    "EFFLUX": 7.6,   # Drug transporters - moderate-high
    "IMMUNE": 7.4,   # Immune genes - moderate
    "APOPTOSIS": 7.7 # Cell death - moderate-high
}

# Generate BASELINE_EXPR for all required genes
BASELINE_EXPR = {}
for pathway_name, genes in OVARIAN_PATHWAYS.items():
    baseline_val = PATHWAY_BASELINES.get(pathway_name, 7.5)
    for gene in genes:
        BASELINE_EXPR[gene] = baseline_val

# Add additional genes (immune, apoptosis, etc.)
ADDITIONAL_GENES = {
    "CD274": PATHWAY_BASELINES["IMMUNE"],  # PD-L1
    "CXCL9": PATHWAY_BASELINES["IMMUNE"],
    "GZMB": PATHWAY_BASELINES["IMMUNE"],
    "IFNG": PATHWAY_BASELINES["IMMUNE"],
    "TNF": PATHWAY_BASELINES["IMMUNE"]
}
BASELINE_EXPR.update(ADDITIONAL_GENES)

# ============================================================================
# L2 SCENARIOS
# ============================================================================
L2_SCENARIOS = {
    "L2A_HRDhi_TMBhi": {
        "somatic_mutations": [{
            "gene": "TP53",
            "hgvs_p": "p.R273H",
            "hgvs_c": "c.818G>A",
            "chrom": "17",
            "pos": 7673802,
            "ref": "G",
            "alt": "A",
            "consequence": "missense_variant",
        }],
        "tumor_context_additions": {
            "hrd_score": 52.0,
            "hrd_status": "HIGH",
            "tmb": 25.0,
            "tmb_status": "HIGH",
            "sig7_exposure": 0.12 # Low volatility (Best Case)
        },
        "description": "Sensitivity Test: High HRD context (Soft Knob) + TP53 Only",
        "completeness_score": 0.75
    },
    "L2B_HRDhighTMBlow": {
        "somatic_mutations": [{
            "gene": "TP53",
            "hgvs_p": "p.R273H",
            "hgvs_c": "c.818G>A",
            "chrom": "17",
            "pos": 7673802,
            "ref": "G",
            "alt": "A",
            "consequence": "missense_variant",
        }],
        "tumor_context_additions": {
            "hrd_score": 48.0,
            "hrd_status": "HIGH",
            "tmb": 6.0,
            "tmb_status": "LOW",
            "sig7_exposure": 0.15 # Low volatility
        },
        "description": "HRD-high (Scar only) but TMB-low (weaker IO signal)",
        "completeness_score": 0.72
    },
    "L2C_HRDlowTMBlow": {
        "somatic_mutations": [{
            "gene": "TP53",
            "hgvs_p": "p.R273H",
            "hgvs_c": "c.818G>A",
            "chrom": "17",
            "pos": 7673802,
            "ref": "G",
            "alt": "A",
            "consequence": "missense_variant",
        }],
        "tumor_context_additions": {
            "hrd_score": 22.0,
            "hrd_status": "LOW",
            "tmb": 3.0,
            "tmb_status": "LOW",
            "sig7_exposure": 0.88 # High Sig7 (MBD4-driven volatility unmasked)
        },
        "description": "Sensitivity Test: Low HRD context (Soft Knob) + TP53 Only",
        "completeness_score": 0.70
    },
    "L2D_HRDlowTMBhigh": {
        "somatic_mutations": [{
            "gene": "TP53",
            "hgvs_p": "p.R273H",
            "hgvs_c": "c.818G>A",
            "chrom": "17",
            "pos": 7673802,
            "ref": "G",
            "alt": "A",
            "consequence": "missense_variant",
        }],
        "tumor_context_additions": {
            "hrd_score": 22.0,
            "hrd_status": "LOW",
            "tmb": 28.0,
            "tmb_status": "HIGH",
            "sig7_exposure": 0.45 # Moderate volatility
        },
        "description": "Unusual: Low HRD (reduced PARP) but High TMB (strong IO signal)",
        "completeness_score": 0.73
    },
    "L2E_PARPOnIOOff": {
        "somatic_mutations": [{
            "gene": "TP53",
            "hgvs_p": "p.R273H",
            "hgvs_c": "c.818G>A",
            "chrom": "17",
            "pos": 7673802,
            "ref": "G",
            "alt": "A",
            "consequence": "missense_variant",
        }],
        "tumor_context_additions": {
            "hrd_score": 62.0,
            "hrd_status": "HIGH",
            "tmb": 6.0,
            "tmb_status": "LOW",
            "msi_status": "MSS",
            "sig7_exposure": 0.10 # Suppressed
        },
        "description": "HRD-high + TMB-low (MSS): PARP rises; IO stays subdued.",
        "completeness_score": 0.74
    },
    # ---------------------------------------------------------
    # KINETIC SCENARIOS (Demo Drivers) - ZETA-002
    # ---------------------------------------------------------
    "L2K_BestCase_Kinetic": {
        "somatic_mutations": [
            {
                "gene": "TP53",
                "hgvs_p": "p.R273H",
                "hgvs_c": "c.818G>A",
                "chrom": "17",
                "pos": 7673802,
                "ref": "G",
                "alt": "A",
                "consequence": "missense_variant",
            },
            {
                "gene": "BRCA1",
                "hgvs_p": "p.E23fs",
                "hgvs_c": "c.68_69delAG",
                "chrom": "17",
                "pos": 43044295,
                "ref": "AG",
                "alt": "-",
                "consequence": "frameshift_variant",
                "description": "Synthetic Driver: Pathogenic Frameshift (Demo Payload)"
            }
        ],
        "tumor_context_additions": {
            "hrd_score": 72.0,
            "hrd_status": "HIGH",
            "tmb": 25.0,
            "tmb_status": "HIGH",
            "sig7_exposure": 0.12
        },
        "description": "KINETIC DEMO: Somatic BRCA1 + High HRD (Forces PARP-Super-Responder)",
        "completeness_score": 0.80
    },
    "L2K_WorstCase_Kinetic": {
        "somatic_mutations": [
            {
                "gene": "TP53",
                "hgvs_p": "p.R273H",
                "hgvs_c": "c.818G>A",
                "chrom": "17",
                "pos": 7673802,
                "ref": "G",
                "alt": "A",
                "consequence": "missense_variant",
            },

        ],
        "tumor_context_additions": {
            "hrd_score": 20.0,
            "hrd_status": "LOW",
            "tmb": 3.0,
            "tmb_status": "LOW",
            "sig7_exposure": 0.88
        },
        "description": "KINETIC DEMO: Resistance Profile (Baseline)",
        "completeness_score": 0.79,
        # REAL TWIN: SAE features override to activate Resistance Prophet
        # Feature IDs match Diamond SAE feature list (ovarian resistance signals)
        "sae_features_override": {
            "features": {
                "1407": 0.65,   # DNA Repair Deficiency — elevated
                "6020": 0.55,   # Homologous Recombination Defect — elevated
                "27607": 0.40,  # DDR Compromise (NF1-linked)
                "9738": 0.35,   # Genomic Instability
            },
            "expression": {
                "MFAP4": 0.40,  # Transcriptomic intrinsic resistance risk
            },
            "dna_repair_deficiency": 0.65,  # Direct key for detect_restoration()
            "source": "scenario_L2K_WorstCase_override",
        },
    },
}

# ============================================================================
# L3 SCENARIOS
# ============================================================================
L3_SCENARIOS = {
    "L3A_VEGFhigh_CA125high": {
        "tumor_context_additions": {
            "ca125_value": 2800.0,
            "ca125_units": "U/mL",
            "ca125_date": "2025-11-17",
            "expression": {
                "VEGFA": 10.2, "KDR": 9.1, "FLT1": 8.6, "VEGFB": 9.0,
                "ANGPT1": 8.8, "ANGPT2": 9.2, "TEK": 8.5,
                "ABCB1": 8.7, "ABCC1": 8.1, "ABCG2": 8.3,
                "BRCA1": 7.8, "BRCA2": 7.0, "RAD51C": 6.8, "PALB2": 7.2,
                "CD274": 7.8, "CXCL9": 7.2, "GZMB": 7.5
            },
            "sig7_exposure": 0.92 # Very High (Recurrence context)
        },
        "description": "High angiogenesis (Bev-sensitive) + High CA-125 burden",
        "completeness_score": 0.85
    },
    "L3B_EffluxHigh_CA125High": {
        "tumor_context_additions": {
            "ca125_value": 3200.0,
            "ca125_units": "U/mL",
            "ca125_date": "2025-11-17",
            "expression": {
                "VEGFA": 9.2, "KDR": 8.2, "FLT1": 7.8,
                "ABCB1": 10.1, "ABCC1": 9.4, "ABCG2": 9.6,
                "ABCC2": 9.2, "ABCC3": 9.0, "ABCC4": 8.8,
                "BRCA1": 8.4, "BRCA2": 7.6, "RAD51C": 7.4, "PALB2": 7.8,
                "CD274": 7.2, "CXCL9": 6.5, "GZMB": 6.7
            },
            "sig7_exposure": 0.95 # Extreme (Multi-drug failure)
        },
        "description": "High efflux pumps (chemo resistance) + High CA-125 burden",
        "completeness_score": 0.88
    },
    "L3C_Inflamed_CA125Low": {
        "tumor_context_additions": {
            "ca125_value": 180.0,
            "ca125_units": "U/mL",
            "ca125_date": "2025-11-17",
            "expression": {
                "VEGFA": 8.8, "KDR": 8.0, "FLT1": 7.6,
                "ABCB1": 7.4, "ABCC1": 7.2, "ABCG2": 7.3,
                "BRCA1": 7.2, "BRCA2": 6.6, "RAD51C": 6.4, "PALB2": 6.8,
                "ATM": 7.0, "ATR": 6.9, "CHEK1": 7.1,
                "CD274": 8.4, "CXCL9": 8.1, "GZMB": 8.0,
                "IFNG": 7.8, "TNF": 7.5
            },
            "sig7_exposure": 0.30 # Controlled (Immune suppression of clones)
        },
        "description": "Low CA-125 burden + High immune activation (best-case IO scenario)",
        "completeness_score": 0.82
    }
}

def _compute_scenario_hash() -> str:
    """Compute content hash of scenarios for cache invalidation."""
    try:
        content = {
            "l2": L2_SCENARIOS,
            "l3": L3_SCENARIOS,
            "baseline": BASELINE_EXPR
        }
        # default=str handles non-serializable objects (though here all should be primitive)
        s = json.dumps(content, sort_keys=True, default=str)
        return hashlib.md5(s.encode()).hexdigest()
    except Exception:
        return "unknown_hash"

SCENARIO_VERSION_HASH = _compute_scenario_hash()
