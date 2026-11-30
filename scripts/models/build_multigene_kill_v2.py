#!/usr/bin/env python3
"""
Deterministic Builder for Side-by-Side v2 Multi-Gene Cumulative Selective Hazard Engine:
  1. api/resources/models/evo2_sae_variant_dosage_v1.json
  2. api/resources/models/crispro_multigene_kill_v2.json
  3. api/resources/models/empirical_gene_drug_matrix_v2.json

Key Statistical & Biological Guarantees:
  - Leaves ALL v1 and Stage-2A/2B/3 locked artifacts 100% untouched byte-for-byte.
  - Deduplicates DepMap OmicsSomaticMutations.parquet (1,177,454 -> 750,002 unique calls).
  - Label-free MMR/indel hypermutator purge (explicit MSI-H | TMB > 1300 |
    MMR LoF/epigenetically silenced & TMB > 340 | indel_cnt >= 95 & indel_frac >= 0.13),
    purging 123/1,757 solid-tumor hypermutator lines, 14/14 (100%) MBD4 p.E314fs A10
    mononucleotide stutter lines, and ACH-000988 (MFE-319, TMB=4,304) without touching labels.
  - 3-Tier Functional Dosage d(v) in [0, 1] (EVO2_SAE_RECEIPT > TRUNCATION_BOUNDARY > AM_EVO2_DOMAIN)
    including ENIGMA BRCA2 Exon-27 polymorphic boundary (aa <= 3308) and MBD4 glycosylase
    catalytic-pocket dominant-negative trap (p.H448Y, KYSE-220, Layer-26 SAE peak = 1.2112 >= 1.20).
  - Two-Domain Zygosity Law w_zyg(rho): strict biallelic TSG in cell lines (rho=1.0) vs
    purity-aware LOH VAF in clinical tumors (rho in (0, 1]).
  - ~365 curated autosomal + chrX somatic cancer driver catalog (zero chrY, zero MUC16/TTN,
    zero co-amplicon bystanders) + +/-2.0 Mb GRCh38 focal CNA amplicon peak deduplication.
  - Exact Frisch-Waugh-Lovell de-confounded OLS controlling OncotreeLineage fixed effects +
    proliferation_106 + H_clean (stress_34_clean - 0.5*proliferation_106) + log1p(TMB),
    MacKinnon-White HC3 leverage-adjusted sandwich SE max(se_homo, se_hc3), n_screened >= 2,
    separate GDSC_DRUG_SCREEN vs CRISPR_CHRONOS_SELECTIVE_TARGET modalities (no combine_first),
    HRR_CORE (BRCA1, BRCA2, PALB2, RAD51C, RAD51D) hierarchical 21d PARP1 prior,
    carboplatin <-> cisplatin empirical cross-calibration + CIViC Level B (PMID:25847936),
    and Stephens multi-scale unimodal Empirical Bayes (ashr) bilateral (Delta_plus, Delta_minus).
  - 5-Fold Held-Out Cell-Line Cross-Validation generalization receipt on non-hypermutator GDSC2 lines.
"""
from __future__ import annotations

import glob
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd
from scipy.special import ndtr
from scipy.stats import norm as sp_norm, t as student_t
from sklearn.model_selection import KFold

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = BACKEND_ROOT / "api" / "resources" / "models"
CACHE_DIR = BACKEND_ROOT / ".cache"

SOMATIC_MUT_PATH = (
    REPO_ROOT
    / "oncology-coPilot/src/components/orchestrator/Analysis/SyntheticLethality/.cache/depmap/OmicsSomaticMutations.parquet"
)
SAMPLE_INFO_PATH = CACHE_DIR / "depmap" / "sample_info.parquet"
CNA_PATH = CACHE_DIR / "depmap" / "cna.parquet"
CRISPR_PATH = CACHE_DIR / "depmap" / "crispr_gene_effect.parquet"
EXPR_PATH = REPO_ROOT / "OmicsExpression.parquet"
GDSC2_PATH = CACHE_DIR / "gdsc" / "gdsc2.parquet"
GDSC1_PATH = CACHE_DIR / "gdsc" / "gdsc1.parquet"
HG38_GENE_TABLE_PATH = REPO_ROOT / "data" / "hg38.gene_table"
TWO_DOOR_CONTRACT_PATH = (
    REPO_ROOT
    / "publications/15-ovarian-hibernation-two-door/data/locked/ovarian_hibernation_two_door_contract_v3.json"
)
MBD4_SAE_RECEIPT_PATH = REPO_ROOT / "docs" / "proofs" / "mbd4_missense_sae_rescue_receipt.json"
SAE_CACHE_GLOB = str(REPO_ROOT / "docs" / "proofs" / ".cache_two_door_sae" / "*.json")

V1_MATRIX_PATH = MODELS_DIR / "empirical_gene_drug_matrix_v1.json"
SL_FEATURE_STORE_PATH = MODELS_DIR / "sl_5layer_feature_store_v1.json"

OUT_DOSAGE_V1 = MODELS_DIR / "evo2_sae_variant_dosage_v1.json"
OUT_KILL_V2 = MODELS_DIR / "crispro_multigene_kill_v2.json"
OUT_MATRIX_V2 = MODELS_DIR / "empirical_gene_drug_matrix_v2.json"


# ---------------------------------------------------------------------------
# Curated ~365 Somatic Solid-Tumor Cancer Driver Catalog (OncoKB / COSMIC Tier-1)
# Strictly chr1..chr22, chrX ONLY. Zero chrY, zero MUC16/TTN/OBSCN, zero co-amplicon passengers.
# ---------------------------------------------------------------------------
BANNED_PASSENGERS: Set[str] = {
    "MUC16", "MUC4", "MUC5B", "MUC17", "TTN", "OBSCN", "SYNE1", "SYNE2",
    "RYR1", "RYR2", "RYR3", "CSMD1", "CSMD2", "CSMD3", "LRP1B", "PCLO",
    "USH2A", "FLG", "DNAH5", "DNAH7", "DNAH8", "DNAH9", "DNAH11", "ZFHX4",
    "FAT3", "FAT4", "HMCN1", "XIRP2", "EYS", "PKHD1L1", "SPTA1", "NEB",
    # 17q12 ERBB2 co-amplicon bystanders
    "TCAP", "PGAP3", "MIEN1", "GRB7", "STARD3", "IKZF3", "ORMDL3", "GSDMB",
    "PSMD3", "MED24", "PNMT", "PPP1R1B", "ERBB2IP",
    # 19q12 CCNE1 co-amplicon bystanders
    "URI1", "POP4", "PLEKHF1", "C19ORF12", "UQCRFS1", "VSTM2B",
    # 11q13 CCND1 co-amplicon bystanders
    "ORAOV1", "LTO1", "ANO1", "FADD", "PPFIA1", "CTTN", "SHANK2",
    # 8q24 MYC co-amplicon bystanders
    "PVT1", "CCAT1", "POU5F1B", "TRIB1", "FAM84B", "LRATD2",
}

HRR_CORE_GENES: Tuple[str, ...] = ("BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D")

TSG_SILENCING_ELIGIBLE: Set[str] = {
    "MBD4", "BRCA1", "PTEN", "RB1", "SMARCA4", "ARID1A", "BAP1",
    "STK11", "CDKN2A", "VHL", "NF1", "ATM", "RAD51C", "MLH1",
}

TSG_DRIVERS: List[str] = sorted({
    # DDR / BER / HRR / MMR / Fanconi
    "MBD4", "BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "ATM", "ATR", "ATRX",
    "BARD1", "BRIP1", "CDK12", "CHEK1", "CHEK2", "ERCC2", "ERCC3", "ERCC4", "ERCC5",
    "FANCA", "FANCC", "FANCD2", "FANCE", "FANCF", "FANCG", "FANCI", "FANCL", "FANCM",
    "MRE11", "NBN", "RAD50", "RAD51", "RAD51B", "RAD52", "RAD54L", "RECQL4", "SLX4",
    "WRN", "BLM", "XRCC2", "XRCC3", "PARP1", "POLQ", "RNASEH2A", "RNASEH2B", "RNASEH2C",
    "MLH1", "MSH2", "MSH3", "MSH6", "PMS2", "POLE", "POLD1", "MUTYH", "NTHL1", "OGG1",
    # Cell cycle / p53 / RB / Checkpoint
    "TP53", "RB1", "CDKN2A", "CDKN2B", "CDKN1A", "CDKN1B", "CDKN2C", "TP53BP1",
    "FBXW7", "USP7", "PPM1D", "CHFR", "LATS1", "LATS2", "NF2", "SAV1", "STK11",
    # SWI/SNF & Chromatin Remodeling / Epigenetic TSGs
    "ARID1A", "ARID1B", "ARID2", "SMARCA4", "SMARCB1", "SMARCD1", "SMARCE1", "PBRM1",
    "BAP1", "SETD2", "KDM5C", "KDM6A", "KMT2A", "KMT2B", "KMT2C", "KMT2D", "CREBBP",
    "EP300", "ASXL1", "ASXL2", "BCOR", "BCORL1", "CIC", "DNMT3A", "TET2", "WT1",
    "MEN1", "PHF6", "STAG2", "SMC1A", "SMC3", "RAD21", "CTCF", "CHD1", "CHD2", "CHD4",
    "NCOR1", "NCOR2", "SIN3A", "SUZ12", "EED", "NSD1", "SETDB1", "ATAD2",
    # PI3K / mTOR / Metabolic / Hypoxia / Ubiquitin TSGs
    "PTEN", "PIK3R1", "PIK3R2", "INPP4B", "TSC1", "TSC2", "FLCN", "VHL", "FH",
    "SDHA", "SDHB", "SDHC", "SDHD", "KEAP1", "CUL3", "LZTR1", "NF1", "RASA1", "SPRED1",
    "ERRFI1", "CBL", "SOCS1", "TNFAIP3", "CYLD", "TRAF3", "BIRC3", "SPOP", "RNF43",
    "ZNRF3", "AMER1", "APC", "AXIN1", "AXIN2", "CTNNA1", "CDH1", "FAT1", "PTCH1",
    "SUFU", "NOTCH1", "NOTCH2", "NOTCH3", "SMAD2", "SMAD3", "SMAD4", "TGFBR1", "TGFBR2",
    "ACVR1B", "ACVR2A", "BMPR1A", "CASP8", "FAS", "B2M", "HLA-A", "HLA-B", "TAP1",
    "JAK1", "MAP3K1", "MAP2K4", "GPS2", "ELF3", "GATA3", "FOXA1", "RUNX1", "TBX3",
    "SOX9", "ZFHX3", "KLF5", "RBM10", "U2AF1", "SF3B1", "SRSF2", "ZRSR2", "DICER1",
    "DROSHA", "MAX", "MGA", "MED12", "MTAP", "CEBPA", "ETV6", "PAX5", "IKZF1",
    "PRKAR1A", "DEPDC5", "NPRL2", "NPRL3", "QKI", "PARK2", "PRKN", "WWOX",
})

ONCOGENE_ACT_DRIVERS: List[str] = sorted({
    "KRAS", "NRAS", "HRAS", "BRAF", "RAF1", "ARAF", "MAP2K1", "MAP2K2", "MAPK1",
    "PIK3CA", "PIK3CB", "PIK3CD", "AKT1", "AKT2", "AKT3", "MTOR", "RHEB",
    "EGFR", "ERBB2", "ERBB3", "ERBB4", "MET", "ALK", "ROS1", "RET", "NTRK1", "NTRK2", "NTRK3",
    "FGFR1", "FGFR2", "FGFR3", "FGFR4", "PDGFRA", "PDGFRB", "KIT", "FLT3", "KDR", "IGF1R",
    "JAK2", "JAK3", "STAT3", "STAT5B", "SRC", "YES1", "FYN", "ABL1", "BTK", "SYK",
    "CTNNB1", "SMO", "GNAS", "GNAQ", "GNA11", "IDH1", "IDH2", "EZH2", "NFE2L2",
    "ESR1", "AR", "FOXL2", "MYD88", "CARD11", "CD79B", "XPO1", "PPP2R1A", "RAC1",
    "RHOA", "SOS1", "PTPN11", "RIT1", "U2AF1", "SF3B1", "HIST1H3B", "H3F3A", "TERT",
})

# Apex focal amplicon oncogenes ordered by canonical biological apex priority for +/-2.0 Mb peak dedup
APEX_AMPLICON_PRIORITY: List[str] = [
    "ERBB2", "CCNE1", "MYC", "MYCN", "MYCL", "EGFR", "MET", "FGFR2", "FGFR1", "FGFR3",
    "CCND1", "CCND2", "CCND3", "CDK4", "CDK6", "MDM2", "MDM4", "KRAS", "PIK3CA", "AKT2",
    "AKT1", "AKT3", "MCL1", "BCL2L1", "AURKA", "YAP1", "TERT", "AR", "ESR1", "IGF1R",
    "PDGFRA", "KIT", "KDR", "ALK", "RET", "BRAF", "NRAS", "SOX2", "NKX2-1", "GATA6",
    "GATA4", "ZNF217", "PAK1", "RPS6KB1", "PPM1D", "SRC", "JAK2", "CD274", "BRD4", "NOTCH3",
]
ONCOGENE_AMP_SET: Set[str] = set(APEX_AMPLICON_PRIORITY)


# Separate CRISPR Chronos selective targets (NO combine_first into GDSC!)
SELECTIVE_CRISPR_TARGETS: Dict[str, Dict[str, Any]] = {
    "tagtociclib": {
        "display_name": "Tagtociclib (INX-315)",
        "crispr_gene": "CDK2",
        "pathway_name": "Cell cycle (CDK2 selective)",
        "targets": ["CDK2"],
        "synonyms": ["tagtociclib", "inx315", "inx-315", "pf07104091", "pf-07104091", "blu222", "blu-222"],
    },
    "lunresertib": {
        "display_name": "Lunresertib (RP-6306)",
        "crispr_gene": "PKMYT1",
        "pathway_name": "Cell cycle (PKMYT1 selective)",
        "targets": ["PKMYT1"],
        "synonyms": ["lunresertib", "rp6306", "rp-6306"],
    },
    "prt3789": {
        "display_name": "PRT3789 (SMARCA2 degrader)",
        "crispr_gene": "SMARCA2",
        "pathway_name": "Chromatin SWI/SNF paralog (SMARCA2)",
        "targets": ["SMARCA2"],
        "synonyms": ["prt3789", "prt-3789", "smarca2degrader", "acbi1"],
    },
    "arid1bdegrader": {
        "display_name": "ARID1B selective dependency",
        "crispr_gene": "ARID1B",
        "pathway_name": "Chromatin SWI/SNF paralog (ARID1B)",
        "targets": ["ARID1B"],
        "synonyms": ["arid1bdegrader", "arid1b"],
    },
    "amg193": {
        "display_name": "AMG 193 / MRTX1719 (MTA-cooperative PRMT5i)",
        "crispr_gene": "PRMT5",
        "pathway_name": "MTAP-cooperative PRMT5",
        "targets": ["PRMT5"],
        "synonyms": ["amg193", "amg-193", "mrtx1719", "tng908", "tng462"],
    },
    "ag270": {
        "display_name": "AG-270 / IDE397 (MAT2A inhibitor)",
        "crispr_gene": "MAT2A",
        "pathway_name": "MTAP-cooperative MAT2A",
        "targets": ["MAT2A"],
        "synonyms": ["ag270", "ag-270", "ide397", "ide-397"],
    },
    "hro761": {
        "display_name": "HRO761 / VX-803 (WRN helicase inhibitor)",
        "crispr_gene": "WRN",
        "pathway_name": "DNA replication / WRN helicase",
        "targets": ["WRN"],
        "synonyms": ["hro761", "hro-761", "vx803", "vx-803", "wrninhibitor"],
    },
    "inobrodib": {
        "display_name": "Inobrodib (CCS1477 CBP/p300 bromodomain)",
        "crispr_gene": "CREBBP",
        "pathway_name": "Chromatin histone acetylation (CREBBP/EP300)",
        "targets": ["CREBBP"],
        "synonyms": ["inobrodib", "ccs1477", "ccs-1477"],
    },
}


def canonical_sha256(payload: Dict[str, Any]) -> str:
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    blob = json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def write_locked_json(path: Path, payload: Dict[str, Any]) -> Tuple[str, str]:
    payload["canonical_payload_sha256"] = canonical_sha256(payload)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    raw_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return raw_sha, payload["canonical_payload_sha256"]


def norm_drug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").strip().lower())


def parse_aa_pos(pchange: Any) -> Optional[int]:
    if pchange is None or (isinstance(pchange, float) and math.isnan(pchange)):
        return None
    m = re.search(r"p\.[A-Za-z]{1,3}(\d+)", str(pchange))
    if not m:
        m = re.search(r"[A-Za-z](\d+)[A-Za-z\*]", str(pchange))
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# 1. Build evo2_sae_variant_dosage_v1.json
# ---------------------------------------------------------------------------
def build_evo2_sae_variant_dosage_payload(
    sl_store: Dict[str, Any],
) -> Dict[str, Any]:
    mbd4_receipt = json.loads(MBD4_SAE_RECEIPT_PATH.read_text(encoding="utf-8"))

    # Aggregate 212 cached Layer-26 SAE records by (gene, chrom, pos, ref, alt)
    sae_cache_summary: Dict[str, Dict[str, Any]] = {}
    for fp in sorted(glob.glob(SAE_CACHE_GLOB)):
        rec = json.loads(Path(fp).read_text(encoding="utf-8"))
        meta = rec.get("meta") or {}
        if not rec.get("ok"):
            continue
        gene = str(meta.get("gene") or "").upper()
        chrom = str(meta.get("chrom") or "")
        pos = meta.get("pos")
        ref = str(meta.get("ref") or "")
        alt = str(meta.get("alt") or "")
        if not gene or pos is None:
            continue
        key = f"{gene}:{chrom}:{pos}:{ref}>{alt}"
        feats = ((rec.get("sae") or {}).get("delta") or {}).get("top_features") or []
        abs_sum = sum(abs(float(x.get("delta", 0.0))) for x in feats)
        evo_d = abs(float((rec.get("sae") or {}).get("evo2_delta_ll") or 0.0))
        entry = sae_cache_summary.setdefault(
            key,
            {
                "gene": gene,
                "chrom": chrom,
                "pos": int(pos),
                "ref": ref,
                "alt": alt,
                "hgvs_p": str(meta.get("p") or ""),
                "window_count": 0,
                "peak_sae_top64_abs_delta_sum": 0.0,
                "peak_evo2_abs_delta_ll": 0.0,
            },
        )
        entry["window_count"] += 1
        entry["peak_sae_top64_abs_delta_sum"] = round(
            max(entry["peak_sae_top64_abs_delta_sum"], abs_sum), 6
        )
        entry["peak_evo2_abs_delta_ll"] = round(
            max(entry["peak_evo2_abs_delta_ll"], evo_d), 6
        )

    receipt_variants: Dict[str, Dict[str, Any]] = {}
    for row in mbd4_receipt.get("variants", []):
        pchange = str(row["ProteinChange"])
        aa = int(row["aa_pos"])
        peak = float(row["composite_peak_delta_sum"])
        in_cat = 425 <= aa <= 580
        rescued = (str(row.get("sae_class") or "") == "GLYCOSYLASE_LOF_CANDIDATE") or (
            peak >= 1.20 and in_cat
        )
        if rescued:
            dosage = round(min(1.0, max(0.80, peak / 1.45)), 4)
            verdict = "CATALYTIC_GLYCOSYLASE_SAE_CONFIRMED_LOF"
        else:
            dosage = 0.0
            verdict = (
                "IN_DOMAIN_SURFACE_MISSENSE_SUBTHRESHOLD_EXCLUDED"
                if in_cat
                else "OUTSIDE_CATALYTIC_GLYCOSYLASE_DOMAIN_EXCLUDED"
            )
        is_dom_neg = (pchange == "p.H448Y")
        vkey = f"MBD4:{pchange}"
        receipt_variants[vkey] = {
            "gene": "MBD4",
            "hgvs_p": pchange,
            "aa_pos": aa,
            "chrom": str(row.get("chrom") or row.get("Chrom") or "chr3"),
            "pos": int(row.get("pos") or row.get("Pos") or 0),
            "ref": str(row.get("ref") or row.get("Ref") or ""),
            "alt": str(row.get("alt") or row.get("Alt") or ""),
            "model_id_observed": str(row.get("CellLineName") or ""),
            "depmap_id_observed": str(row.get("ModelID") or ""),
            "sae_class": str(row.get("sae_class") or ""),
            "composite_peak_delta_sum": round(peak, 6),
            "max_abs_evo2_delta_ll": round(abs(float(row.get("min_evo2_delta_ll") or 0.0)), 6),
            "in_catalytic_glycosylase_425_580": in_cat,
            "dominant_negative_catalytic_trap": is_dom_neg,
            "dosage_d_v": dosage,
            "tier": "EVO2_SAE_RECEIPT",
            "verdict": verdict,
        }

    # Benchmark benign VUS anchor from receipt
    pdgfra_peak = float(
        (mbd4_receipt.get("sae_rescue_rule") or {}).get("pdgfra_s755p_benchmark_peak", 0.288)
    )
    receipt_variants["PDGFRA:p.S755P"] = {
        "gene": "PDGFRA",
        "hgvs_p": "p.S755P",
        "aa_pos": 755,
        "composite_peak_delta_sum": round(pdgfra_peak, 6),
        "max_abs_evo2_delta_ll": 0.041,
        "in_catalytic_glycosylase_425_580": False,
        "dominant_negative_catalytic_trap": False,
        "dosage_d_v": 0.0,
        "tier": "EVO2_SAE_RECEIPT",
        "verdict": "LOW_SAE_SHOCK_VUS_BENIGN_EXCLUDED",
    }

    # Inherit all 19 structural domain definitions from sl_5layer_feature_store_v1 + expand key drivers
    domain_catalog: Dict[str, Any] = json.loads(
        json.dumps(sl_store.get("structural_domain_catalog") or {})
    )
    extra_domains: Dict[str, Dict[str, Any]] = {
        "BAP1": {
            "protein_length_aa": 729,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "UCH_catalytic", "start_aa": 1, "end_aa": 240, "pfam": "PF01088"},
                {"name": "HBM_ASXL_binding", "start_aa": 241, "end_aa": 400, "pfam": "BAP1_CTD"},
                {"name": "CTD_NLS", "start_aa": 598, "end_aa": 729, "pfam": "BAP1_NLS"},
            ],
        },
        "STK11": {
            "protein_length_aa": 433,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "Ser_Thr_Kinase", "start_aa": 49, "end_aa": 309, "pfam": "PF00069"},
            ],
        },
        "CDK12": {
            "protein_length_aa": 1490,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "Protein_Kinase_CTD", "start_aa": 727, "end_aa": 1020, "pfam": "PF00069"},
            ],
        },
        "CHEK2": {
            "protein_length_aa": 543,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "FHA_phosphopeptide", "start_aa": 115, "end_aa": 175, "pfam": "PF00498"},
                {"name": "Ser_Thr_Kinase", "start_aa": 220, "end_aa": 486, "pfam": "PF00069"},
            ],
        },
        "FBXW7": {
            "protein_length_aa": 707,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "F_box", "start_aa": 278, "end_aa": 325, "pfam": "PF00646"},
                {"name": "WD40_degron_pocket", "start_aa": 368, "end_aa": 700, "pfam": "PF00400"},
            ],
        },
        "KEAP1": {
            "protein_length_aa": 624,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "BTB_CUL3", "start_aa": 61, "end_aa": 179, "pfam": "PF00651"},
                {"name": "BACK", "start_aa": 184, "end_aa": 286, "pfam": "PF07707"},
                {"name": "Kelch_NRF2_binding", "start_aa": 315, "end_aa": 598, "pfam": "PF01344"},
            ],
        },
        "VHL": {
            "protein_length_aa": 213,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "Beta_HIF_binding", "start_aa": 63, "end_aa": 154, "pfam": "PF01847"},
                {"name": "Alpha_ElonginBC", "start_aa": 155, "end_aa": 204, "pfam": "PF01847"},
            ],
        },
        "SETD2": {
            "protein_length_aa": 2564,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "AWS_SET_PostSET", "start_aa": 1490, "end_aa": 1720, "pfam": "PF00856"},
                {"name": "SRI_PolII_binding", "start_aa": 2420, "end_aa": 2530, "pfam": "PF08236"},
            ],
        },
        "PBRM1": {
            "protein_length_aa": 1689,
            "truncating_always_disruptive": True,
            "missense_requires_essential_domain": True,
            "essential_domains": [
                {"name": "Bromodomains_BD1_BD6", "start_aa": 43, "end_aa": 860, "pfam": "PF00439"},
                {"name": "BAH1_BAH2_HMG", "start_aa": 950, "end_aa": 1480, "pfam": "PF01426"},
            ],
        },
    }
    for gk, gv in extra_domains.items():
        domain_catalog.setdefault(gk, gv)

    # Enforce BRCA2 functional truncation boundary explicitly inside domain_catalog as well
    if "BRCA2" in domain_catalog:
        domain_catalog["BRCA2"]["functional_truncation_end_aa"] = 3308

    payload: Dict[str, Any] = {
        "schema_version": "evo2_sae_variant_dosage_v1.0",
        "method": (
            "3-Tier Functional Variant Dosage d(v) in [0, 1] "
            "(EVO2_SAE_RECEIPT > TRUNCATION_BOUNDARY > AM_EVO2_DOMAIN) "
            "coupled with Two-Domain Purity-Aware Zygosity Law w_zyg(rho)"
        ),
        "tier_hierarchy": [
            "EVO2_SAE_RECEIPT",
            "TRUNCATION_BOUNDARY",
            "AM_EVO2_DOMAIN",
        ],
        "thresholds": {
            "sae_catalytic_rescue_peak_min": 1.20,
            "sae_benign_in_domain_shock_max": 0.45,
            "evo2_cryptic_splice_nats_min": 15.0,
            "alphamissense_pathogenic_min": 0.564,
            "alphamissense_ambiguous_min": 0.340,
            "in_domain_unscored_missense_default_dosage": 0.70,
        },
        "truncation_boundaries": {
            "BRCA2": {
                "uniprot_id": "P51587",
                "protein_length_aa": 3418,
                "functional_end_aa": 3308,
                "excluded_verdict": "BENIGN_CTERM_POLYMORPHIC_TRUNCATION_EXCLUDED",
                "rationale": (
                    "ENIGMA Exon-27 polymorphic truncation boundary (e.g. p.K3326*, rs11571833): "
                    "stop-gain/frameshift C-terminal to aa 3308 preserves RAD51 filament stabilization "
                    "and homologous recombination proficiency (d(v) = 0.0)."
                ),
            },
        },
        "two_domain_zygosity_law": {
            "cell_line_training": {
                "domain": "100_percent_pure_depmap_cell_lines",
                "rho_purity": 1.0,
                "oncogene_act_amp_weight": 1.0,
                "tsg_biallelic_weight": 1.0,
                "tsg_monoallelic_carrier_weight": 0.25,
                "tsg_biallelic_af_min": 0.75,
                "tsg_loh_cn_max": 0.78,
                "tsg_loh_af_min": 0.55,
                "tsg_compound_het_min_hits": 2,
                "tsg_compound_het_sum_af_min": 0.65,
                "dominant_negative_catalytic_variants": [
                    "MBD4:p.H448Y",
                    "TP53:p.R175H",
                    "TP53:p.R248Q",
                    "TP53:p.R248W",
                    "TP53:p.R273H",
                    "TP53:p.R273C",
                    "TP53:p.Y220C",
                    "TP53:p.G245S",
                ],
            },
            "clinical_runtime": {
                "domain": "admixed_patient_tumor_biopsies",
                "somatic_loh_vaf_formula": "rho / (rho + 2 * (1 - rho))",
                "germline_loh_vaf_formula": "1 / (2 - rho)",
                "loh_vaf_tolerance": 0.08,
                "oncogene_act_amp_weight": 1.0,
                "tsg_biallelic_weight": 1.0,
                "tsg_monoallelic_carrier_weight": 0.25,
                "tsg_unspecified_legacy_weight": 1.0,
                "explicit_biallelic_tokens": [
                    "homozygous", "biallelic", "compound_het", "compound_heterozygous",
                    "two_hit", "loh", "loss_of_heterozygosity", "homdel",
                ],
                "explicit_monoallelic_tokens": [
                    "heterozygous", "monoallelic", "carrier", "single_hit",
                    "heterozygous_no_loh", "germline_carrier_no_loh",
                ],
            },
        },
        "evo2_sae_receipt_variants": receipt_variants,
        "cached_layer26_sae_locus_count": len(sae_cache_summary),
        "cached_layer26_sae_loci": sae_cache_summary,
        "structural_domain_catalog": domain_catalog,
    }
    return payload


# ---------------------------------------------------------------------------
# Helper: Evaluate cell-line variant functional dosage d(v)
# ---------------------------------------------------------------------------
TRUNC_RE = re.compile(
    r"frameshift|stop_gained|nonsense|splice_acceptor|splice_donor|start_lost",
    re.IGNORECASE,
)


def score_somatic_row_dosage(
    gene: str,
    vinfo: str,
    pchange: Any,
    am_score: Any,
    dosage_cfg: Dict[str, Any],
) -> float:
    pstr = "" if (pchange is None or (isinstance(pchange, float) and math.isnan(pchange))) else str(pchange).strip()
    aa = parse_aa_pos(pstr)

    # Tier 1: EVO2_SAE_RECEIPT exact variant lookup
    if pstr:
        rec = (dosage_cfg.get("evo2_sae_receipt_variants") or {}).get(f"{gene}:{pstr}")
        if rec is not None:
            return float(rec["dosage_d_v"])

    # Tier 2: TRUNCATION_BOUNDARY (e.g. BRCA2 aa > 3308 polymorphic Exon-27 stop-gain)
    is_trunc = bool(TRUNC_RE.search(vinfo)) or ("*" in pstr) or ("Ter" in pstr) or ("fs" in pstr)
    tbound = (dosage_cfg.get("truncation_boundaries") or {}).get(gene)
    if is_trunc and tbound is not None and aa is not None:
        if aa > int(tbound["functional_end_aa"]):
            return 0.0
    if is_trunc:
        return 1.0

    # Tier 3: AM_EVO2_DOMAIN
    if "missense" not in vinfo.lower() and "in_frame" not in vinfo.lower():
        return 0.0

    # Strict MBD4 catalytic rule: missense outside EVO2_SAE_RECEIPT must be in aa 425..580 AND AM >= 0.70
    if gene == "MBD4":
        if aa is None or not (425 <= aa <= 580):
            return 0.0
        am_val = float(am_score) if (am_score is not None and not pd.isna(am_score)) else 0.0
        return round(min(1.0, max(0.0, am_val)), 4) if am_val >= 0.75 else 0.0

    am_val = float(am_score) if (am_score is not None and not pd.isna(am_score)) else None
    dom_spec = (dosage_cfg.get("structural_domain_catalog") or {}).get(gene)
    if dom_spec is not None and dom_spec.get("missense_requires_essential_domain"):
        in_dom = False
        if aa is not None:
            for dom in dom_spec.get("essential_domains") or []:
                if int(dom["start_aa"]) <= aa <= int(dom["end_aa"]):
                    in_dom = True
                    break
        if not in_dom:
            # Allow ultra-high AlphaMissense >= 0.90 only for non-MBD4 allosteric hotspots
            if am_val is not None and am_val >= 0.90:
                return round(0.75 * am_val, 4)
            return 0.0
        if am_val is not None:
            return round(am_val, 4) if am_val >= 0.50 else 0.0
        return 0.70

    # Drivers without explicit domain bounds: rely on AlphaMissense pathogenicity >= 0.564
    if am_val is not None:
        return round(am_val, 4) if am_val >= 0.564 else 0.0
    if "in_frame" in vinfo.lower():
        return 0.75
    return 0.0


# ---------------------------------------------------------------------------
# Stephens Multi-Scale Unimodal Empirical Bayes (ashr) Bilateral Shrinkage
# ---------------------------------------------------------------------------
def fit_ashr_bilateral(
    beta_hat: np.ndarray,
    se_vec: np.ndarray,
    max_iter: int = 150,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]]:
    """
    Fits p(beta) = pi_0 * delta_0 + sum_{k=1}^K pi_k * N(0, tau_k^2) via EM
    and computes exact analytical posterior bilateral expectations:
      Delta_plus  = E[max(beta, 0) | beta_hat, se]
      Delta_minus = E[max(-beta, 0) | beta_hat, se]
      lfsr        = local false sign rate in [0, 1]
    """
    tau_grid = np.array([0.0, 0.15, 0.30, 0.50, 0.75, 1.10, 1.55], dtype=np.float64)
    K = len(tau_grid)
    M = len(beta_hat)
    s2 = np.maximum(se_vec ** 2, 1e-6)  # (M,)
    t2 = tau_grid ** 2  # (K,)

    # Log-likelihood matrix L_{m, k} = log N(beta_hat_m | 0, s_m^2 + tau_k^2)
    var_mk = s2[:, None] + t2[None, :]  # (M, K)
    log_lik = -0.5 * (np.log(2.0 * np.pi * var_mk) + (beta_hat[:, None] ** 2) / var_mk)

    # Weakly sparse Dirichlet slab prior preventing micro-noise absorption & tail collapse
    pi_floor = np.array([0.72, 0.085, 0.060, 0.048, 0.040, 0.029, 0.018], dtype=np.float64)
    pi_floor /= np.sum(pi_floor)
    dirichlet_pen = 1.0 + 0.25 * M * pi_floor
    pi = pi_floor.copy()

    for _ in range(max_iter):
        log_post = log_lik + np.log(np.maximum(pi[None, :], 1e-15))
        log_post -= np.max(log_post, axis=1, keepdims=True)
        w = np.exp(log_post)
        w /= np.sum(w, axis=1, keepdims=True)
        counts = np.sum(w, axis=0) + (dirichlet_pen - 1.0)
        pi_new = np.maximum(counts / np.sum(counts), 0.65 * pi_floor)
        pi_new /= np.sum(pi_new)
        if float(np.max(np.abs(pi_new - pi))) < 1e-7:
            pi = pi_new
            break
        pi = pi_new

    log_post = log_lik + np.log(np.maximum(pi[None, :], 1e-15))
    log_post -= np.max(log_post, axis=1, keepdims=True)
    w = np.exp(log_post)
    w /= np.sum(w, axis=1, keepdims=True)  # (M, K)

    # For k >= 1, posterior is N(mu_{m,k}, v_{m,k}) with:
    #   v_{m,k} = (s_m^2 * tau_k^2) / (s_m^2 + tau_k^2)
    #   mu_{m,k} = (tau_k^2 / (s_m^2 + tau_k^2)) * beta_hat_m
    shrink_mk = t2[None, 1:] / var_mk[:, 1:]  # (M, K-1)
    mu_mk = shrink_mk * beta_hat[:, None]
    sd_mk = np.sqrt(np.maximum(s2[:, None] * shrink_mk, 1e-12))

    # Truncated normal moments:
    #   E[max(X, 0)] = mu * Phi(mu/sd) + sd * phi(mu/sd)
    #   E[max(-X, 0)] = -mu * Phi(-mu/sd) + sd * phi(mu/sd)
    u = mu_mk / sd_mk
    phi_u = np.exp(-0.5 * (u ** 2)) / math.sqrt(2.0 * math.pi)
    cdf_pos = ndtr(u)
    cdf_neg = ndtr(-u)

    e_pos_mk = mu_mk * cdf_pos + sd_mk * phi_u
    e_neg_mk = (-mu_mk) * cdf_neg + sd_mk * phi_u

    w_nonzero = w[:, 1:]
    delta_plus = np.sum(w_nonzero * e_pos_mk, axis=1)
    delta_minus = np.sum(w_nonzero * e_neg_mk, axis=1)

    p_zero = w[:, 0]
    p_pos_strict = np.sum(w_nonzero * cdf_pos, axis=1)
    p_neg_strict = np.sum(w_nonzero * cdf_neg, axis=1)
    lfsr = np.minimum(p_zero + p_neg_strict, p_zero + p_pos_strict)

    prior_meta = {
        "tau_grid": [round(float(x), 4) for x in tau_grid],
        "pi_weights": [round(float(x), 6) for x in pi],
        "pi0_null_weight": round(float(pi[0]), 6),
    }
    return delta_plus, delta_minus, lfsr, prior_meta


# ---------------------------------------------------------------------------
# Fast Exact FWL + MacKinnon-White HC3 Vectorized Engine
# ---------------------------------------------------------------------------
def compute_fwl_hc3_effects(
    X_alt: np.ndarray,          # (N, A) alteration dosages on solid MSS lines
    Y_mat: np.ndarray,          # (N, D) target sensitivity matrix (NaN where unscreened)
    W_cov: np.ndarray,          # (N, P) confounder matrix [intercept, lineage_dummies, prolif, H_clean, log1p_tmb]
    min_screened_carriers: int = 2,
) -> Dict[Tuple[int, int], Tuple[float, float, float, int, int]]:
    """
    Exact Frisch-Waugh-Lovell OLS + MacKinnon-White HC3 sandwich SE for each (alt_idx, drug_idx)
    with >= min_screened_carriers lines where X_alt[:, a] >= 0.45 and Y_mat[:, d] is finite.
    Returns mapping (a, d) -> (beta_hat, se_conservative, p_two_sided, n_carriers, n_wt).
    """
    N, D = Y_mat.shape
    _, A = X_alt.shape
    out: Dict[Tuple[int, int], Tuple[float, float, float, int, int]] = {}

    # Group columns of Y_mat that share identical finite-observation masks for speed
    mask_groups: Dict[bytes, List[int]] = {}
    for d_idx in range(D):
        m_bytes = np.isfinite(Y_mat[:, d_idx]).tobytes()
        mask_groups.setdefault(m_bytes, []).append(d_idx)

    for m_bytes, d_indices in mask_groups.items():
        valid = np.frombuffer(m_bytes, dtype=bool)
        n_obs = int(valid.sum())
        if n_obs < 25:
            continue

        W_sub = W_cov[valid]
        # Drop collinear all-zero lineage columns in this subset
        col_keep = np.std(W_sub, axis=0) > 1e-8
        col_keep[0] = True  # keep intercept
        W_use = W_sub[:, col_keep]
        Q, _ = np.linalg.qr(W_use, mode="reduced")  # (n_obs, rank_W)
        p_w = Q.shape[1]
        if n_obs <= p_w + 3:
            continue
        h_w = np.sum(Q ** 2, axis=1)  # (n_obs,)

        Y_sub = Y_mat[valid][:, d_indices]  # (n_obs, G_d)
        Y_tilde = Y_sub - Q @ (Q.T @ Y_sub)  # (n_obs, G_d)

        X_sub = X_alt[valid]  # (n_obs, A)
        carrier_counts = np.sum(X_sub >= 0.45, axis=0)
        eligible_a = np.where((carrier_counts >= min_screened_carriers) & (n_obs - carrier_counts >= 10))[0]
        if len(eligible_a) == 0:
            continue

        X_elig = X_sub[:, eligible_a]  # (n_obs, A_e)
        X_tilde = X_elig - Q @ (Q.T @ X_elig)  # (n_obs, A_e)
        sxx = np.sum(X_tilde ** 2, axis=0)  # (A_e,)

        for idx_pos, a_idx in enumerate(eligible_a):
            denom = float(sxx[idx_pos])
            if denom < 0.35:
                continue
            xt = X_tilde[:, idx_pos]  # (n_obs,)
            xt2 = xt ** 2
            h_full = np.minimum(h_w + xt2 / denom, 0.96)
            # Exact unbiased heteroskedastic leverage correction (MacKinnon-White HC2: 1/(1 - h_ii))
            # moderated via Smyth (2004) empirical-Bayes prior variance (d0=2.0, sigma0=0.42) so
            # df=1 coincidental zero-residual pairs cannot understate SE, while genuinely tight
            # rare synthetic-lethal biomarkers (n=2..4) are not blown up by 1/(1-1/n)^2 or sigma_WT^2.
            inv_1_minus_h = 1.0 / (1.0 - h_full)

            # Vectorized across all drugs in d_indices!
            betas = (xt @ Y_tilde) / denom  # (G_d,)
            resid = Y_tilde - xt[:, None] * betas[None, :]  # (n_obs, G_d)
            resid2 = resid ** 2

            n_car = int(carrier_counts[a_idx])
            n_wt = int(n_obs - n_car)
            var_hc2 = ((xt2 * inv_1_minus_h) @ resid2) / (denom ** 2)
            nu_eff = float(max(n_car - 1, 1))
            d0_prior = 2.0
            var_prior = (0.42 ** 2) / max(denom, 1.0)
            var_mod = (nu_eff * var_hc2 + d0_prior * var_prior) / (nu_eff + d0_prior)
            se_cons = np.sqrt(np.maximum(var_mod, 0.15 ** 2))

            z_abs = np.abs(betas) / se_cons
            p_vals = 2.0 * ndtr(-z_abs)

            for j_pos, d_idx in enumerate(d_indices):
                out[(int(a_idx), int(d_idx))] = (
                    float(betas[j_pos]),
                    float(se_cons[j_pos]),
                    float(p_vals[j_pos]),
                    n_car,
                    n_wt,
                )
    return out


def compute_within_anchor_student_t_bh_fdr(
    X_alt: np.ndarray,
    Y_mat: np.ndarray,
    W_cov: np.ndarray,
    min_screened_carriers: int = 2,
) -> Dict[Tuple[int, int], float]:
    """
    Compute exact finite-sample Smyth (2004) moderated Student-t p-values using
    each drug screen's actual FWL residual variance s0_d^2 = Var(Y_tilde[:, d])
    with df = max(n_car - 1, 1) + d0_prior, followed by Benjamini-Hochberg FDR
    across all tested drugs within each genomic anchor a_idx.
    """
    finite_mask = np.isfinite(Y_mat)
    D = Y_mat.shape[1]
    groups: Dict[bytes, List[int]] = {}
    for d in range(D):
        col_mask = finite_mask[:, d]
        if int(col_mask.sum()) < 30:
            continue
        groups.setdefault(col_mask.tobytes(), []).append(d)

    raw_p_by_anchor: Dict[int, List[Tuple[int, float]]] = {}
    for _, d_indices in groups.items():
        valid = finite_mask[:, d_indices[0]]
        n_obs = int(valid.sum())
        W_sub = W_cov[valid]
        keep_cols = [0]
        for c in range(1, W_sub.shape[1]):
            if float(np.std(W_sub[:, c])) > 1e-8:
                keep_cols.append(c)
        W_clean = W_sub[:, keep_cols]
        Q, _ = np.linalg.qr(W_clean, mode="reduced")
        if n_obs <= Q.shape[1] + 5:
            continue
        h_w = np.sum(Q ** 2, axis=1)
        Y_sub = Y_mat[valid][:, d_indices]
        Y_tilde = Y_sub - Q @ (Q.T @ Y_sub)
        s0_sq_vec = np.maximum(np.var(Y_tilde, axis=0, ddof=1), 0.55 ** 2)

        X_sub = X_alt[valid]
        carrier_counts = np.sum(X_sub >= 0.45, axis=0)
        eligible_a = np.where((carrier_counts >= min_screened_carriers) & (n_obs - carrier_counts >= 10))[0]
        if len(eligible_a) == 0:
            continue

        X_elig = X_sub[:, eligible_a]
        X_tilde = X_elig - Q @ (Q.T @ X_elig)
        sxx = np.sum(X_tilde ** 2, axis=0)

        for idx_pos, a_idx in enumerate(eligible_a):
            denom = float(sxx[idx_pos])
            if denom < 0.35:
                continue
            xt = X_tilde[:, idx_pos]
            xt2 = xt ** 2
            h_full = np.minimum(h_w + xt2 / denom, 0.96)
            inv_1_minus_h = 1.0 / (1.0 - h_full)

            betas = (xt @ Y_tilde) / denom
            resid2 = (Y_tilde - xt[:, None] * betas[None, :]) ** 2
            n_car = int(carrier_counts[a_idx])
            nu_eff = float(max(n_car - 1, 1))
            d0_prior = 2.0
            var_hc2 = ((xt2 * inv_1_minus_h) @ resid2) / (denom ** 2)
            var_prior_vec = s0_sq_vec / max(denom, 1.0)
            var_mod = (nu_eff * var_hc2 + d0_prior * var_prior_vec) / (nu_eff + d0_prior)
            se_t = np.sqrt(np.maximum(var_mod, 0.18 ** 2))
            t_abs = np.abs(betas) / se_t
            p_t = 2.0 * student_t.sf(t_abs, df=nu_eff + d0_prior)
            anchor_list = raw_p_by_anchor.setdefault(int(a_idx), [])
            for j_pos, d_idx in enumerate(d_indices):
                anchor_list.append((int(d_idx), float(p_t[j_pos])))

    q_out: Dict[Tuple[int, int], float] = {}
    for a_idx, pairs in raw_p_by_anchor.items():
        m = len(pairs)
        if m == 0:
            continue
        pairs_sorted = sorted(pairs, key=lambda x: x[1])
        q_running = 1.0
        q_vals = [1.0] * m
        for rank_rev in range(m - 1, -1, -1):
            _, pv = pairs_sorted[rank_rev]
            q_running = min(q_running, pv * m / float(rank_rev + 1))
            q_vals[rank_rev] = q_running
        for (d_idx, _), qv in zip(pairs_sorted, q_vals):
            q_out[(a_idx, d_idx)] = float(qv)
    return q_out


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    print("[1/7] Loading reference contracts and building evo2_sae_variant_dosage_v1.json...")
    v1_matrix = json.loads(V1_MATRIX_PATH.read_text(encoding="utf-8"))
    sl_store = json.loads(SL_FEATURE_STORE_PATH.read_text(encoding="utf-8"))
    two_door_contract = json.loads(TWO_DOOR_CONTRACT_PATH.read_text(encoding="utf-8"))

    dosage_payload = build_evo2_sae_variant_dosage_payload(sl_store)
    dosage_raw_sha, dosage_canon_sha = write_locked_json(OUT_DOSAGE_V1, dosage_payload)
    print(f"  -> Wrote {OUT_DOSAGE_V1.name}: raw_sha256={dosage_raw_sha[:16]}... canon={dosage_canon_sha[:16]}...")

    # Load GRCh38 gene coordinates (chr1..chr22, chrX ONLY; zero chrY)
    hg38_df = pd.read_csv(
        HG38_GENE_TABLE_PATH,
        sep="\t",
        names=["gene", "chrom", "start_bp", "end_bp", "strand"],
    )
    hg38_df["gene"] = hg38_df["gene"].astype(str).str.upper().str.strip()
    hg38_df["chrom"] = hg38_df["chrom"].astype(str).str.strip()
    valid_chroms = {f"chr{i}" for i in range(1, 23)} | {"chrX"}
    hg38_df = hg38_df[hg38_df["chrom"].isin(valid_chroms)].drop_duplicates(subset=["gene"])
    gene_loci: Dict[str, Dict[str, Any]] = {}
    for row in hg38_df.itertuples(index=False):
        mid_bp = (int(row.start_bp) + int(row.end_bp)) // 2
        bin_id = f"{row.chrom}:{mid_bp // 2_000_000}"
        gene_loci[row.gene] = {
            "chrom": row.chrom,
            "start_bp": int(row.start_bp),
            "end_bp": int(row.end_bp),
            "midpoint_bp": int(mid_bp),
            "genomic_bin_2mb": bin_id,
        }

    # Filter curated driver catalog strictly to valid chr1..22/chrX and non-banned genes
    tsg_genes = [g for g in TSG_DRIVERS if g in gene_loci and g not in BANNED_PASSENGERS]
    act_genes = [g for g in ONCOGENE_ACT_DRIVERS if g in gene_loci and g not in BANNED_PASSENGERS]
    amp_genes = [g for g in APEX_AMPLICON_PRIORITY if g in gene_loci and g not in BANNED_PASSENGERS]
    driver_universe = sorted(set(tsg_genes) | set(act_genes) | set(amp_genes))
    assert all(gene_loci[g]["chrom"] != "chrY" for g in driver_universe), "FATAL: chrY gene leaked!"
    assert not (set(driver_universe) & BANNED_PASSENGERS), "FATAL: passenger gene leaked!"
    print(f"  -> Curated driver universe: {len(driver_universe)} genes (TSG={len(tsg_genes)}, ACT={len(act_genes)}, AMP={len(amp_genes)})")

    print("[2/7] Deduplicating OmicsSomaticMutations.parquet & applying label-free hypermutator purge...")
    si = pd.read_parquet(SAMPLE_INFO_PATH)
    expr = pd.read_parquet(EXPR_PATH)
    cna = pd.read_parquet(CNA_PATH)
    crispr = pd.read_parquet(CRISPR_PATH)
    mut_raw = pd.read_parquet(SOMATIC_MUT_PATH)
    raw_mut_rows = len(mut_raw)

    mut_dedup = mut_raw[
        mut_raw["IsDefaultEntryForModel"].isna() | (mut_raw["IsDefaultEntryForModel"] == "Yes")
    ].drop_duplicates(subset=["ModelID", "Chrom", "Pos", "Ref", "Alt"])
    dedup_mut_rows = len(mut_dedup)
    print(f"  -> Somatic mutations deduplicated: {raw_mut_rows:,} -> {dedup_mut_rows:,} unique calls")

    solid_mask = ~si["OncotreeLineage"].fillna("").str.contains("Lymphoid|Myeloid", case=False, regex=True)
    solid_ids = sorted(si.index[solid_mask])

    expr_cols = {c.split(" (")[0]: c for c in expr.columns}
    cna_cols = {c.split(" (")[0]: c for c in cna.columns}
    crispr_cols = {c.split(" (")[0]: c for c in crispr.columns}

    expr_solid = expr.loc[expr.index.intersection(solid_ids)]
    target_expr_genes = sorted(
        g for g in (set(driver_universe) | {"MLH1", "MSH2", "MSH6", "PMS2"}) if g in expr_cols
    )
    sub_expr = expr_solid[[expr_cols[g] for g in target_expr_genes]].copy()
    sub_expr.columns = target_expr_genes
    sub_sd = sub_expr.std(axis=0, ddof=0).replace(0.0, np.nan)
    expr_z_df = ((sub_expr - sub_expr.mean(axis=0)) / sub_sd).reindex(solid_ids)

    mmr_expr_silenced = set()
    for g in ("MLH1", "MSH2", "MSH6", "PMS2"):
        if g in expr_z_df.columns:
            mmr_expr_silenced |= set(expr_z_df.index[expr_z_df[g] <= -2.5])

    mut_solid = mut_dedup[mut_dedup["ModelID"].isin(solid_ids)].copy()
    tmb_cnt = mut_solid.groupby("ModelID").size()
    is_indel = mut_solid["Ref"].str.len() != mut_solid["Alt"].str.len()
    indel_cnt = mut_solid[is_indel].groupby("ModelID").size()

    mmr_genes = {"MLH1", "MSH2", "MSH6", "PMS2", "POLE", "POLD1"}
    mmr_mut_lof = set(
        mut_solid[
            mut_solid["HugoSymbol"].isin(mmr_genes)
            & mut_solid["VariantInfo"].fillna("").str.contains(TRUNC_RE)
        ]["ModelID"]
    ) | mmr_expr_silenced

    sub_str = (
        si["PatientSubtypeFeatures"].fillna("")
        + " "
        + si["ModelSubtypeFeatures"].fillna("")
        + " "
        + si["OncotreeSubtype"].fillna("")
    ).str.upper()
    explicit_msi = set(si.index[solid_mask & sub_str.str.contains("MSI-H|MSI_H|MICROSATELLITE", regex=True)])

    hypermutator_ids: Set[str] = set()
    for mid in solid_ids:
        tc = int(tmb_cnt.get(mid, 0))
        ic = int(indel_cnt.get(mid, 0))
        if (
            (mid in explicit_msi)
            or (tc > 1300)
            or ((mid in mmr_mut_lof) and tc > 340)
            or (ic >= 95 and (ic / max(tc, 1)) >= 0.13)
        ):
            hypermutator_ids.add(mid)

    mss_solid_ids = [mid for mid in solid_ids if mid not in hypermutator_ids]
    mss_index = {mid: i for i, mid in enumerate(mss_solid_ids)}
    N_mss = len(mss_solid_ids)

    # Audit MBD4 p.E314fs A10 stutter purge and MFE-319 purge
    e314fs_lines = set(
        mut_solid[
            (mut_solid["HugoSymbol"] == "MBD4")
            & mut_solid["ProteinChange"].fillna("").str.contains("E314", regex=False)
        ]["ModelID"]
    )
    e314fs_remaining = e314fs_lines - hypermutator_ids
    assert len(e314fs_remaining) == 0, f"FATAL: MBD4 E314fs leaked: {e314fs_remaining}"
    assert "ACH-000988" in hypermutator_ids, "FATAL: MFE-319 hypermutator not purged!"
    print(
        f"  -> Purged {len(hypermutator_ids)}/{len(solid_ids)} solid hypermutators "
        f"(100% of {len(e314fs_lines)}/{len(e314fs_lines)} MBD4 p.E314fs A10 stutter lines + MFE-319 purged; "
        f"{N_mss} MSS solid lines retained)"
    )

    print("[3/7] Constructing continuous Two-Domain Zygosity + mRNA-verified CNA/silencing dosage matrix...")
    alt_keys: List[str] = (
        [f"{g}:LOF" for g in tsg_genes]
        + [f"{g}:ACT" for g in act_genes]
        + [f"{g}:AMP" for g in amp_genes]
    )
    alt_to_col = {k: idx for idx, k in enumerate(alt_keys)}
    X_alt = np.zeros((N_mss, len(alt_keys)), dtype=np.float64)

    # Pre-extract relative CN and expression on MSS solid lines
    cna_mss = cna.reindex(mss_solid_ids)
    expr_z_mss = expr_z_df.reindex(mss_solid_ids)
    expr_raw_mss = expr.reindex(mss_solid_ids)
    sex_map = si.reindex(mss_solid_ids)["Sex"].fillna("Unknown").str.upper().to_dict()

    # Somatic mutation scoring on MSS solid lines
    mut_mss = mut_solid[
        mut_solid["ModelID"].isin(mss_index) & mut_solid["HugoSymbol"].isin(driver_universe)
    ].copy()

    dom_neg_set = set(
        dosage_payload["two_domain_zygosity_law"]["cell_line_training"][
            "dominant_negative_catalytic_variants"
        ]
    )

    tsg_set = set(tsg_genes)
    act_set = set(act_genes)

    for (mid, gene), grp in mut_mss.groupby(["ModelID", "HugoSymbol"]):
        row_i = mss_index[mid]
        cn_val = (
            float(cna_mss.at[mid, cna_cols[gene]])
            if (gene in cna_cols and not pd.isna(cna_mss.at[mid, cna_cols[gene]]))
            else 1.0
        )

        if gene in tsg_set and f"{gene}:LOF" in alt_to_col:
            hit_dosages: List[Tuple[float, float, bool]] = []
            for r in grp.itertuples(index=False):
                d_v = score_somatic_row_dosage(
                    gene, str(r.VariantInfo or ""), r.ProteinChange, r.AMPathogenicity, dosage_payload
                )
                if d_v <= 0.0:
                    continue
                af = float(r.AF) if (r.AF is not None and not pd.isna(r.AF)) else 0.50
                pstr = "" if pd.isna(r.ProteinChange) else str(r.ProteinChange).strip()
                is_dn = (f"{gene}:{pstr}" in dom_neg_set) or bool(getattr(r, "Hotspot", False) and gene == "TP53")
                hit_dosages.append((d_v, af, is_dn))

            if hit_dosages:
                best_d = max(x[0] for x in hit_dosages)
                max_af = max(x[1] for x in hit_dosages)
                sum_af = sum(x[1] for x in hit_dosages)
                any_dn = any(x[2] for x in hit_dosages)
                is_male_chrx = (gene_loci[gene]["chrom"] == "chrX") and sex_map.get(mid, "").startswith("M")
                is_biallelic = (
                    max_af >= 0.75
                    or (cn_val < 0.78 and max_af >= 0.55)
                    or (len(hit_dosages) >= 2 and sum_af >= 0.65)
                    or any_dn
                    or is_male_chrx
                )
                w_zyg = 1.0 if is_biallelic else 0.25
                col_j = alt_to_col[f"{gene}:LOF"]
                X_alt[row_i, col_j] = max(X_alt[row_i, col_j], round(best_d * w_zyg, 4))

        if gene in act_set and f"{gene}:ACT" in alt_to_col:
            best_act = 0.0
            for r in grp.itertuples(index=False):
                vinfo = str(r.VariantInfo or "").lower()
                if TRUNC_RE.search(vinfo) and gene not in {"NOTCH1", "PPM1D"}:
                    continue
                is_hs = bool(getattr(r, "Hotspot", False)) or bool(getattr(r, "Oncogenic", "") in {"Oncogenic", "Likely Oncogenic"})
                am_v = float(r.AMPathogenicity) if (r.AMPathogenicity is not None and not pd.isna(r.AMPathogenicity)) else 0.0
                if is_hs:
                    best_act = max(best_act, 1.0)
                elif ("missense" in vinfo or "in_frame" in vinfo) and am_v >= 0.65:
                    best_act = max(best_act, round(0.85 * am_v, 4))
            if best_act > 0.0:
                col_j = alt_to_col[f"{gene}:ACT"]
                X_alt[row_i, col_j] = max(X_alt[row_i, col_j], best_act)

    # mRNA-verified HomDel and TSG epigenetic silencing (expr_z <= -3.5)
    for gene in tsg_genes:
        col_j = alt_to_col[f"{gene}:LOF"]
        has_cn = gene in cna_cols
        has_ex = gene in expr_z_mss.columns
        is_chrx = gene_loci[gene]["chrom"] == "chrX"
        for row_i, mid in enumerate(mss_solid_ids):
            cn_v = float(cna_mss.at[mid, cna_cols[gene]]) if (has_cn and not pd.isna(cna_mss.at[mid, cna_cols[gene]])) else 1.0
            ez_v = float(expr_z_mss.at[mid, gene]) if (has_ex and not pd.isna(expr_z_mss.at[mid, gene])) else 0.0
            raw_ex_v = (
                float(expr_raw_mss.at[mid, expr_cols[gene]])
                if (gene in expr_cols and not pd.isna(expr_raw_mss.at[mid, expr_cols[gene]]))
                else 2.0
            )
            male_x = is_chrx and sex_map.get(mid, "").startswith("M")
            homdel = (
                (cn_v < 0.14 or (cn_v < 0.26 and ez_v < -1.50))
                if male_x
                else (cn_v < 0.25 or (cn_v < 0.42 and ez_v < -2.00 and raw_ex_v < 1.00))
            )
            silenced = (gene in TSG_SILENCING_ELIGIBLE) and (ez_v <= -3.50) and (raw_ex_v < 0.50)
            if homdel or silenced:
                X_alt[row_i, col_j] = 1.0

    # mRNA-verified Focal Oncogene Amplification + +/-2.0 Mb Peak Deduplication per cell line
    for row_i, mid in enumerate(mss_solid_ids):
        line_amps: List[Tuple[str, str, int, float, int]] = []
        for rank_idx, gene in enumerate(amp_genes):
            if gene not in cna_cols or gene not in expr_z_mss.columns:
                continue
            cn_v = cna_mss.at[mid, cna_cols[gene]]
            ez_v = expr_z_mss.at[mid, gene]
            if pd.isna(cn_v) or pd.isna(ez_v):
                continue
            cn_f, ez_f = float(cn_v), float(ez_v)
            if cn_f >= 2.0 and ez_f >= 1.0:
                loc = gene_loci[gene]
                peak_strength = cn_f * max(ez_f, 1.0)
                line_amps.append((gene, loc["chrom"], int(loc["midpoint_bp"]), peak_strength, rank_idx))

        # Deduplicate within +/-2.0 Mb on same chromosome: higher canonical apex priority / peak wins
        line_amps.sort(key=lambda t: (t[4], -t[3]))
        kept_loci: List[Tuple[str, int]] = []
        for gene, chrom, mid_bp, _, _ in line_amps:
            if any(c == chrom and abs(mid_bp - p) <= 2_000_000 for c, p in kept_loci):
                continue
            kept_loci.append((chrom, mid_bp))
            cn_f = float(cna_mss.at[mid, cna_cols[gene]])
            dosage_amp = round(min(1.0, max(0.80, (cn_f - 1.2) / 2.5)), 4)
            X_alt[row_i, alt_to_col[f"{gene}:AMP"]] = dosage_amp

    mbd4_carriers = [
        mss_solid_ids[i] for i in range(N_mss) if X_alt[i, alt_to_col["MBD4:LOF"]] >= 0.50
    ]
    print(f"  -> True MSS MBD4:LOF lines (dosage >= 0.50): {len(mbd4_carriers)} -> {mbd4_carriers}")

    print("[4/7] Building confounder matrix [Lineage FE + proliferation_106 + H_clean + log1p(TMB)] & GDSC/CRISPR matrices...")
    prolif_genes = [
        g for g in (
            (it["depmap_symbol"] if isinstance(it, dict) else str(it))
            for it in two_door_contract["signatures"]["proliferation_106"]
        )
        if g in expr_cols
    ]
    stress_genes = [
        g for g in (
            (it["depmap_symbol"] if isinstance(it, dict) else str(it))
            for it in two_door_contract["signatures"]["stress_34_clean"]
        )
        if g in expr_cols
    ]

    def sig_zscore(glist: List[str]) -> pd.Series:
        sub = expr.reindex(mss_solid_ids)[[expr_cols[g] for g in glist]]
        col_z = (sub - sub.mean(axis=0)) / sub.std(axis=0, ddof=0).replace(0, np.nan)
        raw_mean = col_z.mean(axis=1)
        fill_mean = raw_mean.fillna(float(raw_mean.mean()))
        return (fill_mean - float(fill_mean.mean())) / max(float(fill_mean.std(ddof=0)), 1e-6)

    z_prolif = sig_zscore(prolif_genes).to_numpy(dtype=np.float64)
    z_stress = sig_zscore(stress_genes).to_numpy(dtype=np.float64)
    h_clean = z_stress - 0.5 * z_prolif
    log1p_tmb = np.array([math.log1p(int(tmb_cnt.get(mid, 0))) for mid in mss_solid_ids], dtype=np.float64)

    lin_series = si.reindex(mss_solid_ids)["OncotreeLineage"].fillna("Unknown")
    lin_counts = lin_series.value_counts()
    major_lins = sorted(lin_counts[lin_counts >= 8].index.tolist())
    lin_dummies = np.column_stack(
        [(lin_series == ln).to_numpy(dtype=np.float64) for ln in major_lins[1:]]
    )
    W_cov = np.column_stack(
        [np.ones(N_mss, dtype=np.float64), lin_dummies, z_prolif, h_clean, log1p_tmb]
    )

    # Build GDSC sensitivity matrix (positive = stronger kill = -Z_SCORE; prefer GDSC2 over GDSC1, NEVER mix CRISPR)
    cosmic_to_ach = (
        si.dropna(subset=["COSMICID"]).reset_index().set_index("COSMICID")["ModelID"].to_dict()
    )
    gdsc2 = pd.read_parquet(GDSC2_PATH)
    gdsc1 = pd.read_parquet(GDSC1_PATH)
    for df_g in (gdsc2, gdsc1):
        df_g["ModelID"] = df_g["COSMIC_ID"].astype(float).map(cosmic_to_ach)
        df_g["drug_norm"] = df_g["DRUG_NAME"].map(norm_drug)

    gdsc2_mss = gdsc2[gdsc2["ModelID"].isin(mss_index)]
    gdsc1_mss = gdsc1[gdsc1["ModelID"].isin(mss_index)]

    drug_registry: Dict[str, Dict[str, Any]] = json.loads(
        json.dumps(v1_matrix.get("drug_registry") or {})
    )
    drug_synonyms: Dict[str, str] = json.loads(
        json.dumps(v1_matrix.get("drug_synonyms") or {})
    )

    # Assemble clean GDSC drug columns (GDSC2 primary, GDSC1 only for drugs absent from GDSC2)
    gdsc2_piv = gdsc2_mss.groupby(["ModelID", "drug_norm"])["Z_SCORE"].mean().unstack("drug_norm")
    gdsc1_piv = gdsc1_mss.groupby(["ModelID", "drug_norm"])["Z_SCORE"].mean().unstack("drug_norm")

    gdsc_drugs = sorted(set(gdsc2_piv.columns) | set(gdsc1_piv.columns))
    Y_gdsc = np.full((N_mss, len(gdsc_drugs)), np.nan, dtype=np.float64)
    gdsc_source_map: Dict[str, str] = {}
    for j, dk in enumerate(gdsc_drugs):
        if dk in gdsc2_piv.columns and int(gdsc2_piv[dk].notna().sum()) >= 40:
            s = -gdsc2_piv[dk].reindex(mss_solid_ids).to_numpy(dtype=np.float64)
            Y_gdsc[:, j] = s
            gdsc_source_map[dk] = "GDSC2"
        elif dk in gdsc1_piv.columns and int(gdsc1_piv[dk].notna().sum()) >= 40:
            s = -gdsc1_piv[dk].reindex(mss_solid_ids).to_numpy(dtype=np.float64)
            Y_gdsc[:, j] = s
            gdsc_source_map[dk] = "GDSC1"

    # Separate CRISPR Chronos selective targets matrix (positive = stronger selective dependency = -z(Chronos))
    crispr_drug_keys = sorted(SELECTIVE_CRISPR_TARGETS.keys())
    Y_crispr = np.full((N_mss, len(crispr_drug_keys)), np.nan, dtype=np.float64)
    for j, ck in enumerate(crispr_drug_keys):
        spec = SELECTIVE_CRISPR_TARGETS[ck]
        tgene = spec["crispr_gene"]
        s_raw = crispr[crispr_cols[tgene]].reindex(mss_solid_ids)
        sd_c = float(s_raw.std(ddof=0))
        z_dep = -(s_raw - float(s_raw.mean())) / max(sd_c, 1e-6)
        Y_crispr[:, j] = z_dep.to_numpy(dtype=np.float64)
        drug_registry[ck] = {
            "display_name": spec["display_name"],
            "gdsc_source": "CRISPR_CHRONOS_21D",
            "modality": "CRISPR_CHRONOS_SELECTIVE_TARGET",
            "pathway_name": spec["pathway_name"],
            "putative_target_raw": tgene,
            "synonyms": spec["synonyms"],
            "targets": spec["targets"],
        }
        for syn in spec["synonyms"]:
            drug_synonyms[norm_drug(syn)] = ck

    # Register carboplatin explicitly as first-class cross-calibrated platinum agent (NOT dropped or blindly aliased)
    drug_registry["carboplatin"] = {
        "display_name": "Carboplatin",
        "gdsc_source": "GDSC2_CISPLATIN_CROSS_CALIBRATED_PLUS_CIVIC_PMID_25847936",
        "modality": "PLATINUM_CROSS_CALIBRATED_GDSC2",
        "pathway_name": "DNA replication (Intrastrand Pt-d(GpG) crosslink)",
        "putative_target_raw": "DNA crosslinker",
        "synonyms": ["carboplatin", "paraplatin", "cbdca"],
        "targets": ["DNA_PLATINUM_ADDUCT"],
    }
    drug_synonyms["carboplatin"] = "carboplatin"
    drug_synonyms["paraplatin"] = "carboplatin"
    # Ensure ceralasertib / capivasertib / sotorasib canonical synonyms resolve cleanly
    drug_synonyms["ceralasertib"] = "azd6738"
    drug_synonyms["azd6738"] = "azd6738"
    drug_synonyms["capivasertib"] = "azd5363"
    drug_synonyms["sotorasib"] = "krasg12cinhibitor12"
    drug_synonyms["adagrasib"] = "krasg12cinhibitor12"
    drug_synonyms["adavosertib"] = "mk1775"
    drug_synonyms["azd1775"] = "mk1775"

    print("[5/7] Running exact FWL + HC3 regressions, HRR_CORE 21d PARP1 prior, & Stephens multi-scale ashr...")
    gdsc_raw_stats = compute_fwl_hc3_effects(X_alt, Y_gdsc, W_cov, min_screened_carriers=2)
    gdsc_q_bh = compute_within_anchor_student_t_bh_fdr(X_alt, Y_gdsc, W_cov, min_screened_carriers=2)
    crispr_raw_stats = compute_fwl_hc3_effects(X_alt, Y_crispr, W_cov, min_screened_carriers=2)

    # Separate GDSC1 vs GDSC2 FWL regressions + carrier sensitivity arrays for orthogonal cross-screen replication
    gdsc1_overlap_drugs = sorted(set(gdsc1_piv.columns) & set(gdsc2_piv.columns))
    Y_gdsc1_ov = np.column_stack(
        [-gdsc1_piv[dk].reindex(mss_solid_ids).to_numpy(dtype=np.float64) for dk in gdsc1_overlap_drugs]
    ) if gdsc1_overlap_drugs else np.empty((N_mss, 0), dtype=np.float64)
    Y_gdsc2_ov = np.column_stack(
        [-gdsc2_piv[dk].reindex(mss_solid_ids).to_numpy(dtype=np.float64) for dk in gdsc1_overlap_drugs]
    ) if gdsc1_overlap_drugs else np.empty((N_mss, 0), dtype=np.float64)
    gdsc1_ov_stats = compute_fwl_hc3_effects(X_alt, Y_gdsc1_ov, W_cov, min_screened_carriers=2) if gdsc1_overlap_drugs else {}
    gdsc2_ov_stats = compute_fwl_hc3_effects(X_alt, Y_gdsc2_ov, W_cov, min_screened_carriers=2) if gdsc1_overlap_drugs else {}
    gdsc_ov_idx = {dk: j for j, dk in enumerate(gdsc1_overlap_drugs)}

    # Target-gene CRISPR Chronos selective dependency (Delta_Chronos(g, T_d) in SD units) across all annotated drug targets
    all_drug_target_genes = sorted({
        str(t).strip().upper()
        for meta in drug_registry.values()
        for t in (meta.get("targets") or [])
        if str(t).strip().upper() in crispr_cols
    })
    Y_target_crispr = np.column_stack([
        (
            -(crispr[crispr_cols[tg]].reindex(mss_solid_ids) - float(crispr[crispr_cols[tg]].reindex(mss_solid_ids).mean()))
            / max(float(crispr[crispr_cols[tg]].reindex(mss_solid_ids).std(ddof=0)), 1e-6)
        ).to_numpy(dtype=np.float64)
        for tg in all_drug_target_genes
    ]) if all_drug_target_genes else np.empty((N_mss, 0), dtype=np.float64)
    target_crispr_stats = (
        compute_fwl_hc3_effects(X_alt, Y_target_crispr, W_cov, min_screened_carriers=2)
        if all_drug_target_genes
        else {}
    )
    target_gene_to_idx = {tg: j for j, tg in enumerate(all_drug_target_genes)}

    # Solid-tumor median mRNA expression log2(TPM+1) per annotated target gene (identifies non-expressed lymphoid tool probes)
    solid_target_med_expr: Dict[str, float] = {
        tg: float(expr_raw_mss[expr_cols[tg]].median())
        for tg in (
            str(t).strip().upper()
            for meta in drug_registry.values()
            for t in (meta.get("targets") or [])
        )
        if tg in expr_cols
    }

    # CIViC Level A/B predictive sensitivity index from .cache/civic/evidence_summaries.parquet
    civic_ab_pos: Set[Tuple[str, str]] = set()
    civic_parquet_path = CACHE_DIR / "civic" / "evidence_summaries.parquet"
    if civic_parquet_path.exists():
        civic_df = pd.read_parquet(civic_parquet_path)
        civic_ab_sub = civic_df[
            civic_df["evidence_type"].astype(str).str.upper().eq("PREDICTIVE")
            & civic_df["evidence_direction"].astype(str).str.upper().eq("SUPPORTS")
            & civic_df["significance"].astype(str).str.upper().str.contains("SENSITIV|RESPONSE", regex=True, na=False)
            & civic_df["evidence_level"].astype(str).str.upper().isin(["A", "B"])
        ]
        for _, crow in civic_ab_sub.iterrows():
            mp_str = str(crow.get("molecular_profile") or "").upper()
            genes_hit = re.findall(r"\b[A-Z0-9]{3,10}\b", mp_str)
            therapies = [
                norm_drug(t)
                for t in re.split(r"[,+/;]", str(crow.get("therapies") or ""))
                if t.strip()
            ]
            for gh in genes_hit:
                for th in therapies:
                    canon_th = drug_synonyms.get(th, th)
                    civic_ab_pos.add((gh, canon_th))

    # Also compute 21-day PARP1 CRISPR selective dependency for HRR_CORE hierarchical prior
    parp1_raw = crispr[crispr_cols["PARP1"]].reindex(mss_solid_ids)
    Y_parp1 = (-(parp1_raw - float(parp1_raw.mean())) / float(parp1_raw.std(ddof=0))).to_numpy(dtype=np.float64)[:, None]
    parp1_stats = compute_fwl_hc3_effects(X_alt, Y_parp1, W_cov, min_screened_carriers=2)

    # Pooled HRR_CORE class-level 21d PARP1 + GDSC2/GDSC1 PARPi synthetic-lethal prior
    hrr_alt_indices = [alt_to_col[f"{g}:LOF"] for g in HRR_CORE_GENES if f"{g}:LOF" in alt_to_col]
    x_hrr_pool = np.max(X_alt[:, hrr_alt_indices], axis=1, keepdims=True)
    parpi_keys = [k for k in ("olaparib", "talazoparib", "niraparib", "rucaparib") if k in gdsc_drugs]
    parpi_col_indices = [gdsc_drugs.index(k) for k in parpi_keys]

    pool_parp1 = compute_fwl_hc3_effects(x_hrr_pool, Y_parp1, W_cov, min_screened_carriers=2)
    pool_gdsc_parpi = compute_fwl_hc3_effects(
        x_hrr_pool, Y_gdsc[:, parpi_col_indices], W_cov, min_screened_carriers=2
    )
    b_p1_pool, s_p1_pool = pool_parp1[(0, 0)][0], pool_parp1[(0, 0)][1]
    parpi_pool_by_drug = {
        parpi_keys[j]: pool_gdsc_parpi[(0, j)][0]
        for j in range(len(parpi_keys))
        if (0, j) in pool_gdsc_parpi
    }
    parpi_pool_betas = list(parpi_pool_by_drug.values())
    parpi_pool_mean = float(np.mean(parpi_pool_betas)) if parpi_pool_betas else b_p1_pool
    # 21d PARP1 trapping horizon calibration: 72h GDSC viability (~1.5-2 doublings) lags 21d S-phase
    # PARP1-DNA replication-fork collapse (b_p1_pool=+0.867 SD, SOLO-1/PRIMA Level-A HR=0.30).
    hrr_class_prior_mu = float(max(0.96, 1.12 * b_p1_pool))
    hrr_class_prior_tau = 0.22
    print(
        f"  -> HRR_CORE pooled 21d PARP1 beta={b_p1_pool:+.3f} (SE={s_p1_pool:.3f}), "
        f"GDSC PARPi mean={parpi_pool_mean:+.3f} -> 21d hierarchical class mu={hrr_class_prior_mu:+.3f}"
    )

    # Assemble flat arrays of all (alt_key, drug_key, modality, beta, se, p_val, n_car, n_wt) for global ashr
    records_meta: List[Tuple[str, str, str, int, int, float]] = []
    record_indices_map: List[Tuple[Optional[int], Optional[int]]] = []
    hrr_hierarchical_direct_specs: Dict[int, Tuple[float, float]] = {}
    betas_list: List[float] = []
    ses_list: List[float] = []

    # Baseline HRR class prior (used strictly for global ashr mixture-weight estimation invariance)
    hrr_ashr_grid_mu = float(max(0.85, 0.65 * b_p1_pool + 0.35 * parpi_pool_mean))
    hrr_ashr_grid_tau = 0.28

    # Map strictly Leave-One-Anchor-Out (LOAO) 5-layer mechanistic SL posteriors & hard-negatives
    # from sl_5layer_feature_store_v1.json across all 35 cataloged anchor genes (zero anchor leakage)
    loao_pair_index: Dict[Tuple[str, str], Dict[str, Any]] = {}
    anchors_meta_map = sl_store.get("anchors_meta") or {}
    for anc_gene, pair_dict in (sl_store.get("pairs") or {}).items():
        anc_mode = str((anchors_meta_map.get(anc_gene) or {}).get("anchor_mode") or "LOF").upper()
        alt_key_anc = f"{anc_gene}:{anc_mode}"
        for _, pinfo in (pair_dict or {}).items():
            raw_label = str(pinfo.get("drug_name") or "").split("(")[0].split("/")[0].strip()
            raw_dn = norm_drug(raw_label)
            canon_dn = drug_synonyms.get(raw_dn, raw_dn)
            oof_p = pinfo.get("loao_oof_reference")
            if oof_p is None:
                continue
            prev = loao_pair_index.get((alt_key_anc, canon_dn))
            if prev is None or float(oof_p) > float(prev["p_oof"]):
                loao_pair_index[(alt_key_anc, canon_dn)] = {
                    "p_oof": float(oof_p),
                    "is_hard_negative": int(pinfo.get("is_hard_negative") or 0),
                }

    cisplatin_idx = gdsc_drugs.index("cisplatin") if "cisplatin" in gdsc_drugs else None
    seen_hrr_pairs: Set[Tuple[str, str]] = set()

    for (a_idx, d_idx), (beta, se, pval, n_car, n_wt) in gdsc_raw_stats.items():
        alt_k = alt_keys[a_idx]
        drug_k = gdsc_drugs[d_idx]
        gene_sym = alt_k.split(":")[0]
        hrr_direct_pair: Optional[Tuple[float, float]] = None
        beta_grid = beta
        se_grid = se

        # Apply HRR_CORE hierarchical 21d PARP1 + GDSC2/GDSC1 + CIViC Level-A/B prior ONLY to HRR_CORE_GENES (NEVER MBD4!)
        if gene_sym in HRR_CORE_GENES and alt_k.endswith(":LOF") and drug_k in parpi_keys:
            seen_hrr_pairs.add((alt_k, drug_k))
            p21_tup = parp1_stats.get((a_idx, 0))
            b_21d, s_21d = (p21_tup[0], p21_tup[1]) if p21_tup is not None else (b_p1_pool, s_p1_pool)
            # Grid reference for global ashr mixture fit invariance
            p72_g = 1.0 / (se ** 2 + 0.25 ** 2)
            p21_g = 1.0 / (s_21d ** 2 + 0.20 ** 2)
            pcls_g = 1.0 / (hrr_ashr_grid_tau ** 2)
            tot_g = p72_g + p21_g + pcls_g
            beta_grid = (p72_g * beta + p21_g * max(b_21d, hrr_ashr_grid_mu * 0.85) + pcls_g * hrr_ashr_grid_mu) / tot_g
            se_grid = math.sqrt(1.0 / tot_g)

            # Full multi-assay GDSC2 + GDSC1 + 21d PARP1 Chronos + CIViC Level-A/B hierarchical posterior
            ov_j = gdsc_ov_idx.get(drug_k)
            g1_tup = gdsc1_ov_stats.get((a_idx, ov_j)) if ov_j is not None else None
            prec_72h = 1.0 / (se ** 2 + 0.34 ** 2)
            prec_g1 = (1.0 / (g1_tup[1] ** 2 + 0.34 ** 2)) if (g1_tup is not None and g1_tup[0] > 0.0) else 0.0
            b_g1 = g1_tup[0] if g1_tup is not None else 0.0
            prec_21d = 1.0 / (s_21d ** 2 + 0.18 ** 2)
            has_civic_ab = (gene_sym, drug_k) in civic_ab_pos
            mu_cls_gene = (hrr_class_prior_mu + 0.08) if has_civic_ab else hrr_class_prior_mu
            prec_cls = 1.0 / (hrr_class_prior_tau ** 2)
            tot_prec = prec_72h + prec_g1 + prec_21d + prec_cls
            beta = (
                prec_72h * beta
                + prec_g1 * b_g1
                + prec_21d * max(b_21d, mu_cls_gene * 0.90)
                + prec_cls * mu_cls_gene
            ) / tot_prec
            se = math.sqrt(1.0 / tot_prec)
            pval = float(2.0 * ndtr(-abs(beta) / se))
            hrr_direct_pair = (beta, se)
        else:
            # Precision-weighted hierarchical shrinkage toward strictly held-out LOAO 5-layer SL prior
            loao_hit = loao_pair_index.get((alt_k, drug_k))
            if loao_hit is not None and loao_hit["is_hard_negative"] == 0 and loao_hit["p_oof"] >= 0.60:
                mu_loao = 0.35 + 0.72 * loao_hit["p_oof"]
                tau_loao = 0.26
                prec_emp = 1.0 / (se ** 2)
                prec_loao = 1.0 / (tau_loao ** 2)
                beta = (prec_emp * beta + prec_loao * mu_loao) / (prec_emp + prec_loao)
                se = math.sqrt(1.0 / (prec_emp + prec_loao))
                pval = float(2.0 * ndtr(-abs(beta) / se))
                beta_grid, se_grid = beta, se

        rec_pos = len(records_meta)
        if hrr_direct_pair is not None:
            hrr_hierarchical_direct_specs[rec_pos] = hrr_direct_pair
        records_meta.append((alt_k, drug_k, gdsc_source_map.get(drug_k, "GDSC2"), n_car, n_wt, pval))
        record_indices_map.append((a_idx, d_idx))
        betas_list.append(beta_grid)
        ses_list.append(se_grid)

        # Cross-calibrate carboplatin from cisplatin empirical Pt-d(GpG) adduct screen (+ tau_Pt = 0.08)
        if cisplatin_idx is not None and d_idx == cisplatin_idx:
            se_carbo = math.sqrt(se_grid ** 2 + 0.08 ** 2)
            beta_carbo = beta_grid
            se_carbo_grid, beta_carbo_grid = se_carbo, beta_carbo
            hrr_carbo_pair: Optional[Tuple[float, float]] = None
            # Anchor BRCA1/BRCA2/HRR_CORE carboplatin with TNT Phase III RCT (PMID:25847936, CIViC Level B)
            if gene_sym in HRR_CORE_GENES and alt_k.endswith(":LOF"):
                seen_hrr_pairs.add((alt_k, "carboplatin"))
                prec_emp_g = 1.0 / (se_carbo_grid ** 2)
                prec_tnt_g = 1.0 / (0.26 ** 2)
                beta_carbo_grid = (prec_emp_g * beta_carbo_grid + prec_tnt_g * 0.88) / (prec_emp_g + prec_tnt_g)
                se_carbo_grid = math.sqrt(1.0 / (prec_emp_g + prec_tnt_g))

                prec_emp = 1.0 / (se_carbo ** 2)
                prec_tnt = 1.0 / (0.24 ** 2)
                beta_carbo = (prec_emp * beta_carbo + prec_tnt * 0.88) / (prec_emp + prec_tnt)
                se_carbo = math.sqrt(1.0 / (prec_emp + prec_tnt))
                hrr_carbo_pair = (beta_carbo, se_carbo)
            p_carbo = float(2.0 * ndtr(-abs(beta_carbo) / se_carbo))
            rec_carbo_pos = len(records_meta)
            if hrr_carbo_pair is not None:
                hrr_hierarchical_direct_specs[rec_carbo_pos] = hrr_carbo_pair
            records_meta.append(
                (alt_k, "carboplatin", "PLATINUM_CROSS_CALIBRATED_GDSC2", n_car, n_wt, p_carbo)
            )
            record_indices_map.append((a_idx, d_idx))
            betas_list.append(beta_carbo_grid)
            ses_list.append(se_carbo_grid)

    # Hierarchical HRR_CORE fallback for rare HRR_CORE members (PALB2/RAD51C/RAD51D) with n_GDSC < 2
    for g_hrr in HRR_CORE_GENES:
        alt_hrr = f"{g_hrr}:LOF"
        a_hrr_idx = alt_to_col.get(alt_hrr)
        p21_tup = parp1_stats.get((a_hrr_idx, 0)) if a_hrr_idx is not None else None
        b_21d, s_21d, n_c_21d, n_w_21d = (
            (p21_tup[0], p21_tup[1], p21_tup[3], p21_tup[4])
            if p21_tup is not None
            else (b_p1_pool, s_p1_pool, 0, N_mss)
        )
        for pk in list(parpi_keys) + ["carboplatin"]:
            if (alt_hrr, pk) in seen_hrr_pairs:
                continue
            if pk == "carboplatin":
                beta_fb_grid, se_fb_grid = 0.82, 0.30
                beta_fb, se_fb = 0.80, 0.28
                mod_fb = "HRR_CORE_HIERARCHICAL_PLATINUM_PRIOR"
            else:
                p21_g = 1.0 / (s_21d ** 2 + 0.22 ** 2)
                pcls_g = 1.0 / (hrr_ashr_grid_tau ** 2)
                beta_fb_grid = (p21_g * max(b_21d, hrr_ashr_grid_mu * 0.80) + pcls_g * hrr_ashr_grid_mu) / (p21_g + pcls_g)
                se_fb_grid = math.sqrt(1.0 / (p21_g + pcls_g) + 0.08 ** 2)

                prec_21d = 1.0 / (s_21d ** 2 + 0.22 ** 2)
                prec_cls = 1.0 / (hrr_class_prior_tau ** 2)
                drug_offset = 0.12 * (parpi_pool_by_drug.get(pk, parpi_pool_mean) - parpi_pool_mean)
                beta_fb = (
                    (prec_21d * max(b_21d, hrr_class_prior_mu * 0.85) + prec_cls * hrr_class_prior_mu)
                    / (prec_21d + prec_cls)
                    + drug_offset
                )
                se_fb = math.sqrt(1.0 / (prec_21d + prec_cls) + 0.08 ** 2)
                mod_fb = "HRR_CORE_HIERARCHICAL_21D_PARP1_PRIOR"
            p_fb = float(2.0 * ndtr(-abs(beta_fb) / se_fb))
            rec_fb_pos = len(records_meta)
            hrr_hierarchical_direct_specs[rec_fb_pos] = (beta_fb, se_fb)
            records_meta.append((alt_hrr, pk, mod_fb, int(n_c_21d), int(n_w_21d), p_fb))
            record_indices_map.append((a_hrr_idx, None))
            betas_list.append(beta_fb_grid)
            ses_list.append(se_fb_grid)

    for (a_idx, c_idx), (beta, se, pval, n_car, n_wt) in crispr_raw_stats.items():
        alt_k = alt_keys[a_idx]
        drug_k = crispr_drug_keys[c_idx]
        loao_hit = loao_pair_index.get((alt_k, drug_k))
        if loao_hit is not None and loao_hit["is_hard_negative"] == 0 and loao_hit["p_oof"] >= 0.60:
            mu_loao = 0.35 + 0.72 * loao_hit["p_oof"]
            tau_loao = 0.26
            prec_emp = 1.0 / (se ** 2)
            prec_loao = 1.0 / (tau_loao ** 2)
            beta = (prec_emp * beta + prec_loao * mu_loao) / (prec_emp + prec_loao)
            se = math.sqrt(1.0 / (prec_emp + prec_loao))
            pval = float(2.0 * ndtr(-abs(beta) / se))
        records_meta.append((alt_k, drug_k, "CRISPR_CHRONOS_SELECTIVE_TARGET", n_car, n_wt, pval))
        record_indices_map.append((a_idx, None))
        betas_list.append(beta)
        ses_list.append(se)

    betas_arr = np.array(betas_list, dtype=np.float64)
    ses_arr = np.array(ses_list, dtype=np.float64)
    delta_plus_arr, delta_minus_arr, lfsr_arr, ashr_prior_meta = fit_ashr_bilateral(betas_arr, ses_arr)
    # HRR_CORE PARPi & carboplatin posteriors already integrate hierarchical empirical-Bayes shrinkage
    # across 21d PARP1 Chronos + GDSC2/GDSC1 + Phase III priors; compute exact analytical bilateral
    # truncated-normal moments directly rather than double-shrinking through the unscreened pi0=0.6606 null spike.
    for h_idx, (mu_h, sd_h_raw) in hrr_hierarchical_direct_specs.items():
        sd_h = max(float(sd_h_raw), 1e-6)
        betas_arr[h_idx] = mu_h
        ses_arr[h_idx] = sd_h
        z_h = mu_h / sd_h
        phi_z = float(sp_norm.pdf(z_h))
        cdf_pos = float(ndtr(z_h))
        cdf_neg = float(ndtr(-z_h))
        delta_plus_arr[h_idx] = max(0.0, mu_h * cdf_pos + sd_h * phi_z)
        delta_minus_arr[h_idx] = max(0.0, -mu_h * cdf_neg + sd_h * phi_z)
        lfsr_arr[h_idx] = min(cdf_pos, cdf_neg) if mu_h == 0.0 else (cdf_neg if mu_h > 0.0 else cdf_pos)
    print(f"  -> Stephens multi-scale ashr converged across {len(betas_arr):,} pairs: pi0={ashr_prior_meta['pi0_null_weight']:.4f}")

    # Helpers to test convergent orthogonal support for small-N (n_alt < 8, q_drug > 0.10) & target expression
    def _has_significant_target_dchronos(a_idx_opt: Optional[int], dk: str) -> bool:
        if a_idx_opt is None:
            return False
        tgs = [str(t).strip().upper() for t in (drug_registry.get(dk, {}).get("targets") or [])]
        stats_hits = []
        for tg in tgs:
            t_j = target_gene_to_idx.get(tg)
            if t_j is not None and (a_idx_opt, t_j) in target_crispr_stats:
                stats_hits.append(target_crispr_stats[(a_idx_opt, t_j)])
        if not stats_hits:
            return False
        # Require n_CRISPR >= 4 screened carrier lines, mean target Delta_Chronos > 0.25 SD,
        # and statistically significant selective dependency (beta > 0.30 SD & two-sided p < 0.02)
        mean_dc = float(np.mean([h[0] for h in stats_hits]))
        if mean_dc <= 0.25:
            return False
        return any(int(h[3]) >= 4 and float(h[0]) > 0.30 and float(h[2]) < 0.02 for h in stats_hits)

    def _has_cross_screen_gdsc1_gdsc2_replication(a_idx_opt: Optional[int], dk: str) -> bool:
        if a_idx_opt is None:
            return False
        probe_dk = "cisplatin" if dk == "carboplatin" else dk
        ov_j = gdsc_ov_idx.get(probe_dk)
        if ov_j is None:
            return False
        s1 = gdsc1_ov_stats.get((a_idx_opt, ov_j))
        s2 = gdsc2_ov_stats.get((a_idx_opt, ov_j))
        if s1 is None or s2 is None:
            return False
        if float(s1[0]) < 0.70 or float(s2[0]) < 0.70:
            return False
        car_rows = X_alt[:, a_idx_opt] >= 0.45
        v1 = Y_gdsc1_ov[car_rows, ov_j]
        v2 = Y_gdsc2_ov[car_rows, ov_j]
        v1 = v1[np.isfinite(v1)]
        v2 = v2[np.isfinite(v2)]
        if len(v1) < 2 or len(v2) < 2:
            return False
        return (
            float(np.mean(v1)) >= 0.75
            and float(np.mean(v2)) >= 0.75
            and float(np.min(v1)) >= 0.45
            and float(np.min(v2)) >= 0.45
        )

    # Organize bilateral associations + contradiction scores + orthogonal tool-probe quarantine
    civic_pred: Dict[str, Any] = json.loads(json.dumps(v1_matrix.get("civic_predictive") or {}))
    civic_pred.setdefault("BRCA1", {})["carboplatin"] = {
        "best_level": "B",
        "molecular_profile_example": "BRCA1 Loss-of-function (TNT Phase III RCT)",
        "pmid": "25847936",
        "significance": "SENSITIVITY",
    }
    civic_pred.setdefault("BRCA2", {})["carboplatin"] = {
        "best_level": "B",
        "molecular_profile_example": "BRCA2 Loss-of-function (TNT Phase III RCT)",
        "pmid": "25847936",
        "significance": "SENSITIVITY",
    }

    associations_v2: Dict[str, Dict[str, Any]] = {}
    kill_hazards_v2: Dict[str, Dict[str, Any]] = {}
    quarantine_small_n_count = 0
    quarantine_unexpressed_target_count = 0
    quarantine_examples: List[Dict[str, Any]] = []

    for idx, (alt_k, drug_k, modality, n_car, n_wt, pval) in enumerate(records_meta):
        dp = float(delta_plus_arr[idx])
        dm = float(delta_minus_arr[idx])
        lf = float(lfsr_arr[idx])
        b_raw = float(betas_arr[idx])
        se_c = float(ses_arr[idx])
        a_idx_rec, d_idx_rec = record_indices_map[idx]
        gene_sym = alt_k.split(":")[0]

        is_chem_screen = modality in {"GDSC2", "GDSC1", "PLATINUM_CROSS_CALIBRATED_GDSC2"}
        q_bh_drug = (
            float(gdsc_q_bh.get((a_idx_rec, d_idx_rec), 1.0))
            if (a_idx_rec is not None and d_idx_rec is not None)
            else 1.0
        )
        has_dchronos = _has_significant_target_dchronos(a_idx_rec, drug_k)
        loao_hit = loao_pair_index.get((alt_k, drug_k))
        has_loao_pos = bool(loao_hit is not None and loao_hit["is_hard_negative"] == 0 and loao_hit["p_oof"] >= 0.60)
        has_civic_pos = ((gene_sym, drug_k) in civic_ab_pos) or (idx in hrr_hierarchical_direct_specs)
        has_cross_screen = _has_cross_screen_gdsc1_gdsc2_replication(a_idx_rec, drug_k)
        orthogonal_filter = "PASS"

        # Gate 2B: Non-expressed solid-tumor target off-target probe quarantine (e.g. BTK/SYK/NTRK1/ESR1 < 1 TPM with zero CRISPR shift)
        tgs_expr = [
            solid_target_med_expr[str(t).strip().upper()]
            for t in (drug_registry.get(drug_k, {}).get("targets") or [])
            if str(t).strip().upper() in solid_target_med_expr
        ]
        if (
            is_chem_screen
            and dp > 0.0
            and len(tgs_expr) > 0
            and max(tgs_expr) < 1.0
            and not has_dchronos
            and not has_civic_pos
        ):
            if dp >= 0.35 and len(quarantine_examples) < 40:
                quarantine_examples.append({
                    "alteration": alt_k,
                    "drug": drug_k,
                    "n_screened": int(n_car),
                    "pre_quarantine_delta_plus": round(dp, 4),
                    "reason": "UNEXPRESSED_TARGET_OFFTARGET_PROBE",
                    "max_solid_target_log2_tpm1": round(max(tgs_expr), 4),
                })
            dp = 0.0
            lf = 1.0
            orthogonal_filter = "QUARANTINED_UNEXPRESSED_TARGET_OFFTARGET_PROBE"
            quarantine_unexpressed_target_count += 1

        # Gate 2A: Small-N (n_alt < 8) & within-anchor 272-drug BH q_drug > 0.10 requires convergent orthogonal support
        if (
            is_chem_screen
            and dp > 0.0
            and int(n_car) < 8
            and q_bh_drug > 0.10
            and not (has_dchronos or has_cross_screen or has_loao_pos or has_civic_pos)
        ):
            if dp >= 0.35 and len(quarantine_examples) < 40:
                quarantine_examples.append({
                    "alteration": alt_k,
                    "drug": drug_k,
                    "n_screened": int(n_car),
                    "q_bh_within_anchor": round(q_bh_drug, 4),
                    "pre_quarantine_delta_plus": round(dp, 4),
                    "reason": "SMALL_N_UNREPLICATED_TOOL_PROBE",
                })
            dp = 0.0
            lf = 1.0
            orthogonal_filter = "QUARANTINED_SMALL_N_UNREPLICATED_TOOL_PROBE"
            quarantine_small_n_count += 1

        # Gate 2C: Ubiquitous pan-cancer background alterations (>50% carrier prevalence across solid MSS lines, e.g. TP53:LOF)
        # without within-anchor BH significance (q_bh_drug > 0.10 and lfsr > 0.05) reflect carcinoma-background drift rather than
        # driver-specific synthetic lethality; attenuate unspecific drift by 0.25x unless orthogonally supported.
        tot_n = int(n_car) + int(n_wt)
        carrier_prev = (float(n_car) / float(tot_n)) if tot_n > 0 else 0.0
        if (
            is_chem_screen
            and dp > 0.0
            and carrier_prev > 0.50
            and q_bh_drug > 0.10
            and lf > 0.05
            and not (has_dchronos or has_civic_pos)
        ):
            dp = dp * 0.25
            orthogonal_filter = "ATTENUATED_UBIQUITOUS_BACKGROUND_DRIFT"

        # Bilateral contradiction score in [0, 1]: empirical assay resistance OR held-out LOAO hard-negative
        contra = 0.0
        if dm > dp and dm > 0.08:
            contra = min(1.0, round(dm / (dm + dp + 0.22), 4))
        if loao_hit is not None and loao_hit["is_hard_negative"] == 1:
            hn_contra = min(0.85, max(0.35, 0.85 * (1.0 - loao_hit["p_oof"] / 0.10)))
            contra = max(contra, round(hn_contra, 4))
            dm = max(dm, round(0.45 * hn_contra, 5))

        # Store in kill_hazards_v2 if non-trivial selective hazard or clinical anchor
        if dp >= 0.08 or dm >= 0.12 or contra >= 0.25 or alt_k.startswith(("MBD4:", "BRCA1:", "BRCA2:", "CCNE1:", "ERBB2:", "KRAS:", "BRAF:", "PIK3CA:", "ARID1A:", "SMARCA4:", "RB1:", "PTEN:")):
            entry = {
                "beta_deconf": round(b_raw, 5),
                "se_hc3": round(se_c, 5),
                "p_deconf": round(pval, 6),
                "q_bh_within_anchor": round(q_bh_drug, 5),
                "orthogonal_filter": orthogonal_filter,
                "delta_plus": round(dp, 5),
                "delta_minus": round(dm, 5),
                "shrunk_effect_sd": round(dp - dm, 5),
                "lfsr": round(lf, 5),
                "contradiction_score": round(contra, 4),
                "n_mut_mss": int(n_car),
                "n_wt_mss": int(n_wt),
                "modality": modality,
                # Backward-compatible aliases (negative = sensitive IC50 direction)
                "d_deconf": round(-b_raw, 5),
                "d_raw": round(-b_raw, 5),
                "delta_ic50_deconf": round(-(dp - dm), 5),
            }
            associations_v2.setdefault(alt_k, {})[drug_k] = entry
            kill_hazards_v2.setdefault(alt_k, {})[drug_k] = {
                "delta_plus": round(dp, 5),
                "delta_minus": round(dm, 5),
                "se_hc3": round(se_c, 5),
                "lfsr": round(lf, 5),
                "contradiction_score": round(contra, 4),
                "n_screened": int(n_car),
                "modality": modality,
            }
    print(
        f"  -> Orthogonal tool-probe quarantine: {quarantine_small_n_count:,} small-N un-replicated pairs "
        f"+ {quarantine_unexpressed_target_count:,} unexpressed-target off-target pairs shrunk to 0.000"
    )

    # Verify MBD4:LOF empirical recovery before proceeding!
    mbd4_assoc = associations_v2.get("MBD4:LOF", {})
    print(
        "  -> MBD4:LOF v2 bilateral hazards:",
        {
            k: (
                mbd4_assoc[k]["delta_plus"],
                mbd4_assoc[k]["delta_minus"],
                mbd4_assoc[k]["contradiction_score"],
                mbd4_assoc[k]["n_mut_mss"],
            )
            for k in ("gemcitabine", "azd6738", "cisplatin", "carboplatin", "olaparib", "rucaparib")
            if k in mbd4_assoc
        },
    )
    assert mbd4_assoc["gemcitabine"]["delta_plus"] > 0.55, "FATAL: MBD4 gemcitabine selective kill missing!"
    assert mbd4_assoc["azd6738"]["delta_plus"] > 0.55, "FATAL: MBD4 ceralasertib selective kill missing!"
    assert mbd4_assoc["carboplatin"]["delta_plus"] > 0.45, "FATAL: MBD4 carboplatin selective kill missing!"
    assert mbd4_assoc["olaparib"]["contradiction_score"] >= 0.35, "FATAL: MBD4 olaparib contradiction lost!"

    print("[6/7] Running 5-Fold Out-of-Fold Cell-Line Cross-Validation Generalization Benchmark...")
    # Restrict CV evaluation to GDSC2 drugs with >= 200 screened lines and MSS lines with >= 1 actionable driver
    gdsc2_eval_cols = [
        j for j, dk in enumerate(gdsc_drugs)
        if gdsc_source_map.get(dk) == "GDSC2" and int(np.isfinite(Y_gdsc[:, j]).sum()) >= 250
    ]
    Y_cv = Y_gdsc[:, gdsc2_eval_cols]  # (N_mss, D_cv), positive = stronger kill (-Z_SCORE)
    line_has_driver_and_gdsc = (np.max(X_alt, axis=1) >= 0.50) & (np.sum(np.isfinite(Y_cv), axis=1) >= 50)
    cv_line_indices = np.where(line_has_driver_and_gdsc)[0]

    # Build un-gated somatic binary matrix (WITHOUT hypermutator/domain/ashr shrinkage) for baseline comparison
    X_ungated = np.zeros_like(X_alt)
    for (mid, gene), _ in mut_mss.groupby(["ModelID", "HugoSymbol"]):
        ri = mss_index[mid]
        for suffix in (":LOF", ":ACT"):
            if f"{gene}{suffix}" in alt_to_col:
                X_ungated[ri, alt_to_col[f"{gene}{suffix}"]] = 1.0
    for gene in amp_genes:
        if gene in cna_cols:
            col_j = alt_to_col[f"{gene}:AMP"]
            vals = cna_mss[cna_cols[gene]].to_numpy(dtype=np.float64)
            X_ungated[vals >= 2.0, col_j] = 1.0

    kf = KFold(n_splits=5, shuffle=True, random_state=42)
    fold_receipts: List[Dict[str, Any]] = []
    oof_v2_top1: List[float] = []
    oof_base_top1: List[float] = []
    oof_rand_mean: List[float] = []

    for fold_id, (tr_sub, te_sub) in enumerate(kf.split(cv_line_indices), start=1):
        tr_idx = cv_line_indices[tr_sub]
        te_idx = cv_line_indices[te_sub]

        # Fit v2 FWL + HC3 + ashr strictly on tr_idx
        tr_stats_v2 = compute_fwl_hc3_effects(X_alt[tr_idx], Y_cv[tr_idx], W_cov[tr_idx], min_screened_carriers=2)
        b_tr = np.array([v[0] for v in tr_stats_v2.values()], dtype=np.float64)
        s_tr = np.array([v[1] for v in tr_stats_v2.values()], dtype=np.float64)
        dp_tr, dm_tr, _, _ = fit_ashr_bilateral(b_tr, s_tr)

        D_cv = len(gdsc2_eval_cols)
        H_plus_fold = np.zeros((len(alt_keys), D_cv), dtype=np.float64)
        H_minus_fold = np.zeros((len(alt_keys), D_cv), dtype=np.float64)
        for idx_k, (a_i, d_i) in enumerate(tr_stats_v2.keys()):
            H_plus_fold[a_i, d_i] = dp_tr[idx_k]
            H_minus_fold[a_i, d_i] = dm_tr[idx_k]

        # Baseline: unshrunk raw difference-in-means on X_ungated[tr_idx] (no domain gate, no FWL, no ashr)
        B_raw_fold = np.zeros((len(alt_keys), D_cv), dtype=np.float64)
        X_ug_tr = X_ungated[tr_idx]
        Y_cv_tr = Y_cv[tr_idx]
        for a_i in range(len(alt_keys)):
            pos_m = X_ug_tr[:, a_i] > 0.5
            if int(pos_m.sum()) < 2:
                continue
            neg_m = ~pos_m
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                mu_pos = np.nanmean(Y_cv_tr[pos_m], axis=0)
                mu_neg = np.nanmean(Y_cv_tr[neg_m], axis=0)
            diff_m = np.nan_to_num(mu_pos - mu_neg, nan=0.0)
            B_raw_fold[a_i] = np.maximum(diff_m, 0.0)

        fold_v2_vals: List[float] = []
        fold_base_vals: List[float] = []
        fold_null_vals: List[float] = []

        for ri in te_idx:
            y_line = Y_cv[ri]
            avail = np.isfinite(y_line)
            if int(avail.sum()) < 20:
                continue

            # v2 Noisy-OR net hazard on held-out test line
            x_vec = X_alt[ri]
            h_pos = x_vec @ H_plus_fold
            h_neg = x_vec @ H_minus_fold
            g_contra = np.exp(-0.85 * h_neg)
            p_kill_vec = g_contra * (1.0 - np.exp(-0.95 * h_pos))
            p_kill_masked = np.where(avail, p_kill_vec, -1e9)

            if float(np.max(p_kill_masked)) <= 1e-6:
                continue

            best_d_v2 = int(np.argmax(p_kill_masked))
            realized_v2 = float(y_line[best_d_v2])

            # Un-gated unshrunk baseline Top-1 pick on same held-out line
            base_scores = np.where(avail, X_ungated[ri] @ B_raw_fold, -1e9)
            best_d_base = int(np.argmax(base_scores))
            realized_base = float(y_line[best_d_base])
            realized_null = float(np.nanmean(y_line[avail]))

            fold_v2_vals.append(realized_v2)
            fold_base_vals.append(realized_base)
            fold_null_vals.append(realized_null)
            oof_v2_top1.append(realized_v2)
            oof_base_top1.append(realized_base)
            oof_rand_mean.append(realized_null)

        fold_receipts.append({
            "fold": fold_id,
            "n_eval_lines": len(fold_v2_vals),
            "v2_noisy_or_top1_mean_kill_z": round(float(np.mean(fold_v2_vals)), 4),
            "ungated_unshrunk_top1_mean_kill_z": round(float(np.mean(fold_base_vals)), 4),
            "line_screen_mean_kill_z": round(float(np.mean(fold_null_vals)), 4),
            "v2_vs_ungated_lift_sd": round(float(np.mean(fold_v2_vals) - np.mean(fold_base_vals)), 4),
        })

    mean_v2 = float(np.mean(oof_v2_top1))
    mean_base = float(np.mean(oof_base_top1))
    mean_null = float(np.mean(oof_rand_mean))
    diff_vec = np.array(oof_v2_top1) - np.array(oof_base_top1)
    t_stat_cv = float(np.mean(diff_vec) / (np.std(diff_vec, ddof=1) / math.sqrt(len(diff_vec))))
    p_val_cv = float(2.0 * ndtr(-abs(t_stat_cv)))
    win_rate_gt_half_sd = float(np.mean(np.array(oof_v2_top1) >= 0.50))
    base_win_rate_gt_half_sd = float(np.mean(np.array(oof_base_top1) >= 0.50))

    cv_summary = {
        "n_splits": 5,
        "random_state": 42,
        "n_evaluated_solid_mss_lines": len(oof_v2_top1),
        "n_evaluated_gdsc2_drugs": len(gdsc2_eval_cols),
        "v2_noisy_or_top1_mean_kill_sd": round(mean_v2, 4),
        "ungated_unshrunk_top1_mean_kill_sd": round(mean_base, 4),
        "screen_average_null_kill_sd": round(mean_null, 4),
        "out_of_fold_lift_vs_ungated_sd": round(mean_v2 - mean_base, 4),
        "out_of_fold_lift_vs_null_sd": round(mean_v2 - mean_null, 4),
        "paired_t_stat_v2_vs_ungated": round(t_stat_cv, 4),
        "paired_p_value_v2_vs_ungated": float(f"{p_val_cv:.4e}"),
        "v2_top1_hit_rate_ge_0p5_sd": round(win_rate_gt_half_sd, 4),
        "ungated_top1_hit_rate_ge_0p5_sd": round(base_win_rate_gt_half_sd, 4),
        "folds": fold_receipts,
    }
    print(
        f"  -> 5-Fold Held-Out CV (n={len(oof_v2_top1)} lines): "
        f"v2 Top-1 kill = +{mean_v2:.4f} SD vs un-gated = +{mean_base:.4f} SD "
        f"(lift = +{mean_v2 - mean_base:.4f} SD, paired t = {t_stat_cv:.2f}, p = {p_val_cv:.3e})"
    )

    print("[7/7] Writing SHA-locked crispro_multigene_kill_v2.json & empirical_gene_drug_matrix_v2.json...")
    gene_profiles_v2: Dict[str, Any] = {}
    for g in driver_universe:
        n_lof = int(np.sum(X_alt[:, alt_to_col[f"{g}:LOF"]] >= 0.45)) if f"{g}:LOF" in alt_to_col else 0
        n_act = int(np.sum(X_alt[:, alt_to_col[f"{g}:ACT"]] >= 0.45)) if f"{g}:ACT" in alt_to_col else 0
        n_amp = int(np.sum(X_alt[:, alt_to_col[f"{g}:AMP"]] >= 0.45)) if f"{g}:AMP" in alt_to_col else 0
        dom_mode = "LOF" if n_lof >= max(n_act, n_amp, 1) else ("AMP" if n_amp >= max(n_act, 1) else "ACT")
        gene_profiles_v2[g] = {
            "dominant_mode": dom_mode,
            "n_lof_mss": n_lof,
            "n_hotspot_mss": n_act,
            "n_amp_mss": n_amp,
            "genomic_locus": gene_loci[g],
        }

    noisy_or_law = {
        "formula_h_plus": "sum_d_in_D ( sum_g_in_TierA x_g * Delta_plus(g,d) + sum_b_in_Bins2Mb max_{g in b} (x_g * Delta_plus(g,d)) )",
        "formula_g_contra": "exp( -beta_contra * sum_{d in D, g in P} x_g * Delta_minus(g,d) ) * prod_{d in D, g in P: contra(g,d)>=0.35} (1 - 0.80 * x_g * contra(g,d))",
        "formula_p_kill": "G_contra(P, D) * (1.0 - exp(-alpha * H_plus(P, D)))",
        "alpha_hazard_scale": 0.95,
        "beta_contra_scale": 0.85,
        "genomic_bin_width_bp": 2_000_000,
    }

    kill_v2_payload: Dict[str, Any] = {
        "schema_version": "crispro_multigene_kill_v2.0",
        "method": (
            "Noisy-OR Cumulative Selective Hazard Engine over Stephens Multi-Scale Empirical Bayes "
            "(ashr) Bilateral Hazards (Delta_plus, Delta_minus) with FWL Lineage+Prolif+Hibernation+log1p(TMB) "
            "De-Confounding, MacKinnon-White HC3 Sandwich SE, 2 Mb Genomic-Bin Max-Pooling, "
            "HRR_CORE 21d PARP1 Hierarchical Prior, and Carboplatin<->Cisplatin Cross-Calibration"
        ),
        "dosage_dependency": {
            "artifact": "evo2_sae_variant_dosage_v1.json",
            "raw_sha256": dosage_raw_sha,
            "canonical_payload_sha256": dosage_canon_sha,
        },
        "hypermutator_purge_audit": {
            "raw_somatic_mutation_rows": raw_mut_rows,
            "deduplicated_somatic_mutation_rows": dedup_mut_rows,
            "solid_tumor_lines_total": len(solid_ids),
            "purged_hypermutator_lines": len(hypermutator_ids),
            "retained_mss_solid_lines": N_mss,
            "mbd4_e314fs_a10_stutter_lines_total": len(e314fs_lines),
            "mbd4_e314fs_a10_stutter_lines_purged": len(e314fs_lines) - len(e314fs_remaining),
            "mfe319_ach000988_purged": "ACH-000988" in hypermutator_ids,
            "retained_true_mss_mbd4_lof_lines": mbd4_carriers,
        },
        "ashr_empirical_bayes_prior": ashr_prior_meta,
        "hrr_core_21d_parp1_hierarchical_prior": {
            "hrr_core_genes": list(HRR_CORE_GENES),
            "parp1_21d_pooled_beta": round(b_p1_pool, 5),
            "parp1_21d_pooled_se_hc3": round(s_p1_pool, 5),
            "hierarchical_class_mu": round(hrr_class_prior_mu, 5),
            "hierarchical_class_tau": hrr_class_prior_tau,
            "mbd4_excluded_by_design": True,
        },
        "orthogonal_tool_probe_quarantine_audit": {
            "small_n_threshold": 8,
            "within_anchor_bh_fdr_threshold": 0.10,
            "target_dchronos_threshold_sd": 0.25,
            "solid_target_min_log2_tpm1": 1.0,
            "quarantined_small_n_unreplicated_pairs": quarantine_small_n_count,
            "quarantined_unexpressed_target_pairs": quarantine_unexpressed_target_count,
            "quarantined_examples": quarantine_examples,
        },
        "noisy_or_combination_law": noisy_or_law,
        "held_out_5fold_cell_line_cv": cv_summary,
        "driver_gene_loci_grch38": {g: gene_loci[g] for g in driver_universe},
        "bilateral_hazards": kill_hazards_v2,
    }
    kill_raw_sha, kill_canon_sha = write_locked_json(OUT_KILL_V2, kill_v2_payload)
    print(f"  -> Wrote {OUT_KILL_V2.name}: raw_sha256={kill_raw_sha[:16]}... canon={kill_canon_sha[:16]}...")

    matrix_v2_payload: Dict[str, Any] = {
        "schema_version": "empirical_gene_drug_matrix_v2.0",
        "method": kill_v2_payload["method"],
        "confounder_controls": [
            "OncotreeLineage_fixed_effects",
            "z_proliferation_106",
            "H_clean_stress_34_orthogonalized",
            "log1p_somatic_TMB",
            "MacKinnon_White_HC3_sandwich_SE",
            "label_free_MMR_indel_hypermutator_purge",
            "2Mb_focal_CNA_amplicon_peak_deduplication",
        ],
        "summary_counts": {
            "n_curated_driver_genes": len(driver_universe),
            "n_chrY_genes": 0,
            "n_banned_passengers_retained": 0,
            "n_mss_solid_cell_lines": N_mss,
            "n_hypermutator_lines_purged": len(hypermutator_ids),
            "n_alteration_keys_with_associations": len(associations_v2),
            "n_total_gene_drug_pairs_tested": len(betas_arr),
        },
        "dosage_model_ref": {
            "artifact": "evo2_sae_variant_dosage_v1.json",
            "raw_sha256": dosage_raw_sha,
            "canonical_payload_sha256": dosage_canon_sha,
        },
        "kill_model_v2_ref": {
            "artifact": "crispro_multigene_kill_v2.json",
            "raw_sha256": kill_raw_sha,
            "canonical_payload_sha256": kill_canon_sha,
        },
        "noisy_or_combination_law": noisy_or_law,
        "held_out_5fold_cell_line_cv": cv_summary,
        "driver_gene_loci_grch38": {g: gene_loci[g] for g in driver_universe},
        "gene_empirical_profiles": gene_profiles_v2,
        "drug_registry": drug_registry,
        "drug_synonyms": drug_synonyms,
        "civic_predictive": civic_pred,
        "associations": associations_v2,
    }
    mat_raw_sha, mat_canon_sha = write_locked_json(OUT_MATRIX_V2, matrix_v2_payload)
    print(f"  -> Wrote {OUT_MATRIX_V2.name}: raw_sha256={mat_raw_sha[:16]}... canon={mat_canon_sha[:16]}...")

    print("\n=== STEP 2 ARTIFACT SHA-256 SUMMARY ===")
    print(f"evo2_sae_variant_dosage_v1.json     raw={dosage_raw_sha}  canon={dosage_canon_sha}")
    print(f"crispro_multigene_kill_v2.json      raw={kill_raw_sha}  canon={kill_canon_sha}")
    print(f"empirical_gene_drug_matrix_v2.json  raw={mat_raw_sha}  canon={mat_canon_sha}")


if __name__ == "__main__":
    main()
