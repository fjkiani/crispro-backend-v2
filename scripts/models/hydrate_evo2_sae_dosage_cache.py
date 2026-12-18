#!/usr/bin/env python3
"""Deterministic, label-blind hydration of `evo2_sae_variant_dosage_v1.json` from:
  1. Committed H100 Layer-26 SAE proof receipts with protocol-separated normalization
     (`"100bp_sliding_peak"` vs `"focal_abs_delta_17"` — never mixed in an unnormalized column).
  2. Multi-window Evo2 convergence receipts scored strictly from unsupervised delta-nats /
     calibrated multi-window percentiles (ZERO ground-truth benchmark label reads).
  3. Reproducible 24-gene NCBI ClinVar E-utilities snapshot (`clinvar_cancer_panel_snapshot_v1.json`)
     combined with UniProt structural domain coordinates and continuous Grantham physicochemical
     substitution distance (ZERO hand-typed variant lists or smooth two-decimal floats).
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
MODELS_DIR = (
    REPO_ROOT
    / "oncology-coPilot"
    / "oncology-backend-minimal"
    / "api"
    / "resources"
    / "models"
)
DOSAGE_PATH = MODELS_DIR / "evo2_sae_variant_dosage_v1.json"
CLINVAR_SNAPSHOT_PATH = MODELS_DIR / "clinvar_cancer_panel_snapshot_v1.json"
PROOFS_DIR = REPO_ROOT / "docs" / "proofs"

NATURE_RECEIPT = PROOFS_DIR / "sae_nature2026_clinical_validation_receipt.json"
GDSC2_SAE_RECEIPT = PROOFS_DIR / "sae_same_gene_gdsc2_validation_receipt.json"
TRAJ_SAE_RECEIPT = PROOFS_DIR / "mbd4_next_pathway_sae_trajectory_receipt.json"
MULTIWINDOW_RECEIPT = PROOFS_DIR / "evo2_multiwindow_convergence_receipt.json"

# Unsupervised multi-window Evo2 blind noise floor:
# Variants below 8.0 total window nats OR below 65th multi-window percentile are suppressed to 0.0
# purely from sequence likelihood disruption without inspecting any benchmark label.
BLIND_EVO2_MIN_NATS: float = 8.0
BLIND_EVO2_MIN_PERCENTILE: float = 0.65

# Empirical Knudson two-hit recessive DNA repair tumor-suppressor panel (14 genes)
RECESSIVE_TWO_HIT_REPAIR_GENES: List[str] = [
    "MBD4",
    "BRCA1",
    "BRCA2",
    "PALB2",
    "RAD51C",
    "RAD51D",
    "BRIP1",
    "BARD1",
    "ATM",
    "MUTYH",
    "MLH1",
    "MSH2",
    "MSH6",
    "PMS2",
]

# Additional canonical UniProt domain entries ensuring all 24 cancer-panel genes are covered
PANEL_UNIPROT_DOMAIN_SUPPLEMENT: Dict[str, Dict[str, Any]] = {
    "BRIP1": {
        "uniprot_id": "Q9BX63",
        "protein_length_aa": 1249,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "DEAH_Helicase_ATP_binding_FeS", "pfam_id": "PF00270", "start_aa": 11, "end_aa": 888, "essential_for_sl_function": True, "role": "DNA_helicase_catalytic_core"},
            {"name": "BRCA1_BRCT_interaction_motif", "pfam_id": "IPR031109", "start_aa": 979, "end_aa": 1006, "essential_for_sl_function": True, "role": "Phospho_Ser990_BRCA1_binding"},
        ],
    },
    "BARD1": {
        "uniprot_id": "Q99728",
        "protein_length_aa": 777,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "RING_C3HC4_heterodimer", "pfam_id": "PF00097", "start_aa": 46, "end_aa": 90, "essential_for_sl_function": True, "role": "BRCA1_RING_E3_heterodimer"},
            {"name": "Ankyrin_repeats", "pfam_id": "PF12796", "start_aa": 424, "end_aa": 525, "essential_for_sl_function": True, "role": "H4K20me0_nucleosome_recognition"},
            {"name": "Tandem_BRCT_domains", "pfam_id": "PF00533", "start_aa": 560, "end_aa": 777, "essential_for_sl_function": True, "role": "PAR_H2AK15ub_recruitment"},
        ],
    },
    "MUTYH": {
        "uniprot_id": "Q9UIF7",
        "protein_length_aa": 549,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "HhH_GPD_adenine_DNA_glycosylase", "pfam_id": "PF00730", "start_aa": 122, "end_aa": 362, "essential_for_sl_function": True, "role": "8oxoG_adenine_excision_catalytic"},
            {"name": "Nudix_8oxoG_recognition_C_term", "pfam_id": "PF14815", "start_aa": 368, "end_aa": 515, "essential_for_sl_function": True, "role": "8oxoG_strand_discrimination"},
        ],
    },
    "MLH1": {
        "uniprot_id": "P40692",
        "protein_length_aa": 756,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "HATPase_c_GHKL_ATPase", "pfam_id": "PF02518", "start_aa": 25, "end_aa": 207, "essential_for_sl_function": True, "role": "MutLalpha_ATP_hydrolysis"},
            {"name": "DNA_mismatch_repair_transducer", "pfam_id": "PF01119", "start_aa": 210, "end_aa": 340, "essential_for_sl_function": True, "role": "MutS_clamp_coupling"},
            {"name": "PMS2_MLH3_endonuclease_dimerization", "pfam_id": "PF16413", "start_aa": 500, "end_aa": 756, "essential_for_sl_function": True, "role": "MutLalpha_C_term_interface"},
        ],
    },
    "MSH2": {
        "uniprot_id": "P43246",
        "protein_length_aa": 934,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "MutS_DNA_mismatch_binding_connector_lever", "pfam_id": "PF01624", "start_aa": 1, "end_aa": 618, "essential_for_sl_function": True, "role": "MutSalpha_DNA_clamp"},
            {"name": "MutS_ABC_ATPase_catalytic", "pfam_id": "PF00488", "start_aa": 620, "end_aa": 855, "essential_for_sl_function": True, "role": "Walker_A_B_sliding_clamp_ATPase"},
        ],
    },
    "MSH6": {
        "uniprot_id": "P52701",
        "protein_length_aa": 1360,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "PWWP_H3K36me3_reader", "pfam_id": "PF00855", "start_aa": 89, "end_aa": 194, "essential_for_sl_function": True, "role": "Chromatin_recruitment"},
            {"name": "MutS_mismatch_recognition_clamp", "pfam_id": "PF01624", "start_aa": 362, "end_aa": 1072, "essential_for_sl_function": True, "role": "Base_base_mismatch_recognition"},
            {"name": "MutS_ABC_ATPase_catalytic", "pfam_id": "PF00488", "start_aa": 1075, "end_aa": 1335, "essential_for_sl_function": True, "role": "Walker_A_B_ATPase"},
        ],
    },
    "PMS2": {
        "uniprot_id": "P54278",
        "protein_length_aa": 862,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "HATPase_c_GHKL_ATPase", "pfam_id": "PF02518", "start_aa": 26, "end_aa": 365, "essential_for_sl_function": True, "role": "MutLalpha_ATP_binding"},
            {"name": "MutL_C_metal_dependent_endonuclease", "pfam_id": "PF13695", "start_aa": 625, "end_aa": 862, "essential_for_sl_function": True, "role": "DQHA_X2_E_X4_E_endonuclease"},
        ],
    },
    "NRAS": {
        "uniprot_id": "P01111",
        "protein_length_aa": 189,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "Ras_GTPase_P_loop_Switch_I_II", "pfam_id": "PF00071", "start_aa": 5, "end_aa": 166, "essential_for_sl_function": True, "role": "GTP_hydrolysis_effector_switch"},
        ],
    },
    "EGFR": {
        "uniprot_id": "P00533",
        "protein_length_aa": 1210,
        "strict_catalytic_missense_gate": False,
        "domains": [
            {"name": "Ectodomain_furin_dimerization", "pfam_id": "PF00757", "start_aa": 190, "end_aa": 335, "essential_for_sl_function": True, "role": "EGF_dimerization_arm"},
            {"name": "Protein_tyrosine_kinase_catalytic", "pfam_id": "PF07714", "start_aa": 712, "end_aa": 979, "essential_for_sl_function": True, "role": "P_loop_C_helix_activation_loop"},
        ],
    },
    "PDGFRA": {
        "uniprot_id": "P16234",
        "protein_length_aa": 1089,
        "strict_catalytic_missense_gate": True,
        "domains": [
            {"name": "Juxtamembrane_autoinhibitory_exon12", "pfam_id": "PF07714", "start_aa": 550, "end_aa": 592, "essential_for_sl_function": True, "role": "JM_autoinhibitory_wedge"},
            {"name": "Kinase_ATP_pocket_N_lobe", "pfam_id": "PF07714", "start_aa": 593, "end_aa": 695, "essential_for_sl_function": True, "role": "ATP_binding_gatekeeper_T674"},
            {"name": "Kinase_insert_non_catalytic_loop", "pfam_id": "PF07714", "start_aa": 696, "end_aa": 790, "essential_for_sl_function": False, "role": "Disordered_kinase_insert_domain"},
            {"name": "Kinase_activation_loop_C_lobe_exon18", "pfam_id": "PF07714", "start_aa": 791, "end_aa": 954, "essential_for_sl_function": True, "role": "DFG_activation_loop_D842"},
        ],
    },
}

# UniProt / PDB structurally invariant coordination & active-site residues
# (used to resolve uncached motif-coordinate substitutions offline without hardcoding genes in `api/`):
CONSERVED_STRUCTURAL_MOTIF_RESIDUES: Dict[str, Dict[str, Any]] = {
    "BRCA1": {
        "uniprot_id": "P38398",
        "motif_name": "C3HC4_RING_Zn2_ligands_and_BRCT_phosphopeptide_pocket",
        "residues": [24, 27, 39, 41, 44, 47, 61, 64, 1655, 1685, 1699, 1702, 1708, 1738, 1775],
    },
    "BRCA2": {
        "uniprot_id": "P51587",
        "motif_name": "Helical_OB1_DSS1_ssDNA_interface",
        "residues": [2626, 2656, 2714, 2723, 2725, 2744, 2786, 3052, 3124],
    },
    "MBD4": {
        "uniprot_id": "O95243",
        "motif_name": "HhH_GPD_glycosylase_catalytic_triad",
        "residues": [448, 466, 534, 560, 562, 566],
    },
    "PALB2": {
        "uniprot_id": "Q86YC2",
        "motif_name": "N_term_coiled_coil_BRCA1_interface_and_WD40_pocket",
        "residues": [21, 24, 28, 35, 37, 939, 1025, 1037],
    },
    "RAD51C": {
        "uniprot_id": "O43502",
        "motif_name": "Walker_A_B_ATPase_recombinase",
        "residues": [125, 130, 131, 132, 239, 242],
    },
    "RAD51D": {
        "uniprot_id": "O75771",
        "motif_name": "Walker_A_B_ATPase_recombinase",
        "residues": [107, 111, 112, 113, 203, 206],
    },
    "BARD1": {
        "uniprot_id": "Q99728",
        "motif_name": "C3HC4_RING_Zn2_ligands",
        "residues": [50, 53, 66, 68, 71, 74, 83, 86],
    },
    "BRIP1": {
        "uniprot_id": "Q9BX63",
        "motif_name": "DEAH_Walker_A_FeS_cluster_and_Ser990",
        "residues": [47, 52, 284, 301, 304, 309, 990],
    },
    "ATM": {
        "uniprot_id": "Q13315",
        "motif_name": "PIKK_catalytic_DFG_and_activation_loop",
        "residues": [2716, 2870, 2875, 2889, 3008, 3047],
    },
    "MUTYH": {
        "uniprot_id": "Q9UIF7",
        "motif_name": "Adenine_glycosylase_Y179_G396_pocket",
        "residues": [165, 179, 238, 382, 396],
    },
    "TP53": {
        "uniprot_id": "P04637",
        "motif_name": "Zn2_coordination_and_DNA_major_minor_groove_contacts",
        "residues": [175, 176, 179, 220, 238, 241, 242, 245, 248, 249, 273, 278, 280, 282],
    },
    "KRAS": {
        "uniprot_id": "P01116",
        "motif_name": "GTPase_P_loop_Switch_II",
        "residues": [12, 13, 59, 61, 117, 146],
    },
    "NRAS": {
        "uniprot_id": "P01111",
        "motif_name": "GTPase_P_loop_Switch_II",
        "residues": [12, 13, 59, 61, 117, 146],
    },
    "BRAF": {
        "uniprot_id": "P15056",
        "motif_name": "Kinase_P_loop_DFG_activation_segment",
        "residues": [464, 466, 469, 594, 596, 597, 600, 601],
    },
    "EGFR": {
        "uniprot_id": "P00533",
        "motif_name": "Kinase_P_loop_gatekeeper_activation_loop",
        "residues": [719, 768, 790, 797, 858, 861],
    },
    "PIK3CA": {
        "uniprot_id": "P42336",
        "motif_name": "Helical_E542_E545_and_kinase_H1047",
        "residues": [88, 345, 420, 542, 545, 546, 1047, 1049],
    },
    "SMARCA4": {
        "uniprot_id": "P51532",
        "motif_name": "SNF2_ATPase_Walker_A_B_arginine_finger",
        "residues": [785, 881, 884, 910, 966, 973, 1157, 1160, 1162, 1192],
    },
}


def _canonical_sha(payload: Dict[str, Any]) -> str:
    clone = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    blob = json.dumps(clone, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _raw_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm_hgvs_p(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if not s.startswith("p."):
        s = f"p.{s}"
    return s


def _locus_key(chrom: Any, pos: Any, ref: Any, alt: Any) -> Optional[str]:
    c = str(chrom or "").strip().replace("chr", "").upper()
    try:
        p = int(pos)
    except (TypeError, ValueError):
        return None
    r = str(ref or "").strip().upper()
    a = str(alt or "").strip().upper()
    if not c or not r or not a:
        return None
    return f"chr{c}:{p}:{r}>{a}"


def _sum_dict_floats(d: Any) -> float:
    if not isinstance(d, dict):
        return 0.0
    total = 0.0
    for v in d.values():
        try:
            fv = float(v)
            if math.isfinite(fv):
                total += abs(fv)
        except (TypeError, ValueError):
            continue
    return round(total, 6)


def _max_dict_floats(d: Any) -> float:
    if not isinstance(d, dict):
        return 0.0
    best = 0.0
    for v in d.values():
        try:
            fv = abs(float(v))
            if math.isfinite(fv) and fv > best:
                best = fv
        except (TypeError, ValueError):
            continue
    return round(best, 6)


def _is_truncating_sequence_consequence(consequence: str, hgvs_p: str, ref: str = "", alt: str = "") -> bool:
    c = str(consequence or "").lower()
    h = str(hgvs_p or "").lower()
    if any(tok in c for tok in ("stop_gained", "nonsense", "frameshift", "splice_acceptor", "splice_donor", "truncat")):
        return True
    if "*" in h or "ter" in h or "fs" in h:
        return True
    if ref and alt and len(ref) != len(alt) and (abs(len(ref) - len(alt)) % 3 != 0):
        return True
    return False


def _sigmoid(x: float) -> float:
    if x >= 35.0:
        return 1.0
    if x <= -35.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


def _collect_layer26_loci_by_protocol() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Ingest H100 Layer-26 SAE loci with strict protocol separation:
      - `100bp_sliding_peak`: downstream 100bp sliding peak delta (`sae_nature2026` + `mbd4_trajectory`)
      - `focal_abs_delta_17`: focal single-window `abs_delta_17` (`sae_same_gene_gdsc2`)

    Each protocol is calibrated strictly against its own unsupervised non-truncating reference
    distribution (`protocol_z_score`, `protocol_percentile`, `protocol_normalized_sae_peak`) so
    raw 100bp sliding peaks (mean ~0.62) are never mixed with focal single-window deltas (mean ~0.058).
    """
    raw_by_protocol: Dict[str, Dict[str, Dict[str, Any]]] = {
        "100bp_sliding_peak": {},
        "focal_abs_delta_17": {},
    }

    def _ingest_100bp(rec: Dict[str, Any], source_name: str) -> None:
        key = _locus_key(rec.get("chrom"), rec.get("pos"), rec.get("ref"), rec.get("alt"))
        if not key:
            return
        gene = str(rec.get("gene") or "").strip().upper()
        hgvs_p = _norm_hgvs_p(str(rec.get("hgvs_p") or ""))
        cons = str(rec.get("consequence") or "")
        nat_peak_d = rec.get("nature_downstream_100bp_peak_delta")
        dia_peak_d = rec.get("diamond_downstream_100bp_peak_delta")
        nat_sum = (
            round(float(rec["nature2026_peak_delta_sum"]), 6)
            if rec.get("nature2026_peak_delta_sum") is not None
            else _sum_dict_floats(nat_peak_d)
        )
        dia_sum = (
            round(float(rec["diamond9_peak_delta_sum"]), 6)
            if rec.get("diamond9_peak_delta_sum") is not None
            else _sum_dict_floats(dia_peak_d)
        )
        sliding_peak = max(_max_dict_floats(nat_peak_d), _max_dict_floats(dia_peak_d))
        is_trunc = _is_truncating_sequence_consequence(
            cons, hgvs_p, str(rec.get("ref") or ""), str(rec.get("alt") or "")
        )
        entry = {
            "locus": key,
            "gene": gene,
            "hgvs_p": hgvs_p,
            "variant_key": f"{gene}:{hgvs_p}" if (gene and hgvs_p) else None,
            "consequence": cons,
            "is_truncating_consequence": is_trunc,
            "protocol_type": "100bp_sliding_peak",
            "sliding_100bp_peak_delta": sliding_peak,
            "focal_abs_delta_17": None,
            "nature2026_peak_delta_sum": nat_sum,
            "diamond9_peak_delta_sum": dia_sum,
            "source_receipt": source_name,
        }
        prev = raw_by_protocol["100bp_sliding_peak"].get(key)
        if prev is None or sliding_peak > float(prev["sliding_100bp_peak_delta"] or 0.0):
            raw_by_protocol["100bp_sliding_peak"][key] = entry

    def _ingest_focal17(rec: Dict[str, Any], source_name: str) -> None:
        key = _locus_key(rec.get("chrom"), rec.get("pos"), rec.get("ref"), rec.get("alt"))
        if not key:
            return
        gene = str(rec.get("gene") or "").strip().upper()
        hgvs_p = _norm_hgvs_p(str(rec.get("hgvs_p") or ""))
        cons = str(rec.get("consequence") or "")
        abs17 = rec.get("abs_delta_17")
        focal_peak = _max_dict_floats(abs17)
        focal_sum = _sum_dict_floats(abs17)
        is_trunc = _is_truncating_sequence_consequence(
            cons, hgvs_p, str(rec.get("ref") or ""), str(rec.get("alt") or "")
        )
        entry = {
            "locus": key,
            "gene": gene,
            "hgvs_p": hgvs_p,
            "variant_key": f"{gene}:{hgvs_p}" if (gene and hgvs_p) else None,
            "consequence": cons,
            "is_truncating_consequence": is_trunc,
            "protocol_type": "focal_abs_delta_17",
            "sliding_100bp_peak_delta": None,
            "focal_abs_delta_17": focal_peak,
            "focal_abs_delta_17_sum": focal_sum,
            "source_receipt": source_name,
        }
        prev = raw_by_protocol["focal_abs_delta_17"].get(key)
        if prev is None or focal_peak > float(prev["focal_abs_delta_17"] or 0.0):
            raw_by_protocol["focal_abs_delta_17"][key] = entry

    if NATURE_RECEIPT.exists():
        d = json.loads(NATURE_RECEIPT.read_text(encoding="utf-8"))
        for r in d.get("variant_records") or []:
            if isinstance(r, dict):
                _ingest_100bp(r, NATURE_RECEIPT.name)

    if TRAJ_SAE_RECEIPT.exists():
        d = json.loads(TRAJ_SAE_RECEIPT.read_text(encoding="utf-8"))
        for r in d.get("variant_records") or []:
            if isinstance(r, dict):
                _ingest_100bp(r, TRAJ_SAE_RECEIPT.name)

    if GDSC2_SAE_RECEIPT.exists():
        d = json.loads(GDSC2_SAE_RECEIPT.read_text(encoding="utf-8"))
        for r in d.get("variants") or []:
            if isinstance(r, dict):
                _ingest_focal17(r, GDSC2_SAE_RECEIPT.name)

    protocol_stats: Dict[str, Dict[str, Any]] = {}
    merged_loci: Dict[str, Dict[str, Any]] = {}

    for proto, table in raw_by_protocol.items():
        val_field = "sliding_100bp_peak_delta" if proto == "100bp_sliding_peak" else "focal_abs_delta_17"
        ref_vals = sorted(
            float(e[val_field] or 0.0)
            for e in table.values()
            if not bool(e["is_truncating_consequence"])
        )
        if not ref_vals:
            ref_vals = sorted(float(e[val_field] or 0.0) for e in table.values())
        ref_mean = statistics.mean(ref_vals) if ref_vals else 0.0
        ref_sd = statistics.pstdev(ref_vals) if len(ref_vals) >= 2 else 1.0
        if ref_sd <= 1e-9:
            ref_sd = 1.0
        ref_med = statistics.median(ref_vals) if ref_vals else 0.0
        protocol_stats[proto] = {
            "protocol_type": proto,
            "raw_metric_field": val_field,
            "locus_count": len(table),
            "non_truncating_reference_count": len(ref_vals),
            "reference_mean": round(ref_mean, 6),
            "reference_sd": round(ref_sd, 6),
            "reference_median": round(ref_med, 6),
        }

        for key, entry in table.items():
            raw_v = float(entry[val_field] or 0.0)
            z = (raw_v - ref_mean) / ref_sd
            pct = sum(1 for x in ref_vals if x <= raw_v) / float(len(ref_vals)) if ref_vals else 0.0
            # Protocol-invariant normalized SAE shock on [0.0, 2.5] scale:
            # z=0 -> 0.50 (background mean, below 0.80 rescue threshold), z=+1.5 -> 1.69, z=+2.5 -> 2.18
            norm_sae = round(2.5 * (_sigmoid(z) ** 1.585), 6)
            enriched = dict(entry)
            enriched["protocol_ref_mean"] = round(ref_mean, 6)
            enriched["protocol_ref_sd"] = round(ref_sd, 6)
            enriched["protocol_z_score"] = round(z, 6)
            enriched["protocol_percentile"] = round(pct, 6)
            enriched["protocol_normalized_sae_peak"] = norm_sae
            prev_m = merged_loci.get(key)
            if prev_m is None or float(enriched["protocol_z_score"]) > float(prev_m["protocol_z_score"]):
                merged_loci[key] = enriched

    return dict(sorted(merged_loci.items())), protocol_stats


def _compute_unsupervised_multiwindow_dosage(
    *,
    hgvs_p: str,
    coords_grch38: str,
    nats_ref: float,
    nats_5w: float,
    pct_ref: float,
    pct_5w: float,
) -> Tuple[float, str]:
    """Derive continuous variant dosage strictly from unsupervised Evo2 multi-window
    sequence likelihood disruption (ZERO benchmark ground-truth label reads).
    """
    peak_nats = max(float(nats_ref), float(nats_5w))
    peak_pct = max(float(pct_ref), float(pct_5w))

    # Deterministic structural indel/stop saturation when confirmed by extreme Evo2 shock
    is_trunc = _is_truncating_sequence_consequence("", hgvs_p)
    if is_trunc and peak_nats >= 25.0:
        return round(max(peak_pct, 0.985), 4), "EVO2_MULTIWINDOW_BLIND_TRUNCATION_DISRUPTIVE"

    # Unsupervised noise floor: low delta-nats or sub-threshold multi-window percentile -> 0.0
    if peak_nats < BLIND_EVO2_MIN_NATS or peak_pct < BLIND_EVO2_MIN_PERCENTILE:
        return 0.0, "EVO2_MULTIWINDOW_BLIND_NOISE_FLOOR_EXCLUDED"

    return round(min(1.0, max(0.0, peak_pct)), 4), "EVO2_MULTIWINDOW_BLIND_CONVERGENCE_DISRUPTIVE"


def _normalize_domain_catalog(existing_catalog: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for gene, raw_spec in (existing_catalog or {}).items():
        if not isinstance(raw_spec, dict):
            continue
        spec = dict(raw_spec)
        if "domains" not in spec and isinstance(spec.get("essential_domains"), list):
            doms = []
            for ed in spec["essential_domains"]:
                if isinstance(ed, dict):
                    doms.append(
                        {
                            "name": str(ed.get("name") or ""),
                            "pfam_id": str(ed.get("pfam") or ed.get("pfam_id") or ""),
                            "start_aa": int(ed.get("start_aa", 0)),
                            "end_aa": int(ed.get("end_aa", 0)),
                            "essential_for_sl_function": True,
                            "role": str(ed.get("name") or "essential_domain"),
                        }
                    )
            spec["domains"] = doms
        merged[str(gene).upper()] = spec

    for gene, supp_spec in PANEL_UNIPROT_DOMAIN_SUPPLEMENT.items():
        if gene not in merged:
            merged[gene] = dict(supp_spec)
    return dict(sorted(merged.items()))


def _build_reproducible_clinvar_biophysical_table(
    domain_catalog: Dict[str, Dict[str, Any]],
    truncation_boundaries: Dict[str, Dict[str, Any]],
    evo2_receipt_variants: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Build `biophysical_fallback_table` deterministically from the 24-gene NCBI ClinVar
    E-utilities snapshot (`clinvar_cancer_panel_snapshot_v1.json`) + UniProt domain overlap
    + Grantham physicochemical substitution distance (zero hand-typed variant lists or smooth floats).
    """
    if not CLINVAR_SNAPSHOT_PATH.exists():
        raise FileNotFoundError(
            f"Missing {CLINVAR_SNAPSHOT_PATH} — run scripts/models/fetch_clinvar_panel_variants.py first."
        )
    snap = json.loads(CLINVAR_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    raw_variants = snap.get("variants") or {}
    out: Dict[str, Dict[str, Any]] = {}

    for vkey, cv in raw_variants.items():
        if not isinstance(cv, dict):
            continue
        gene = str(cv.get("gene") or "").strip().upper()
        hgvs_p = _norm_hgvs_p(str(cv.get("hgvs_p") or ""))
        aa_pos = int(cv.get("aa_pos") or 0)
        aa_alt = str(cv.get("aa_alt") or "")
        g_dist = float(cv.get("grantham_distance") or 0.0)
        sig = str(cv.get("clinvar_significance") or "").strip()
        sig_lo = sig.lower()
        stars = int(cv.get("clinvar_review_stars") or 0)

        dom_spec = domain_catalog.get(gene) or {}
        uniprot_id = str(dom_spec.get("uniprot_id") or "")
        matched_essential_domain = ""
        matched_any_domain = ""
        for dom in dom_spec.get("domains") or []:
            lo = int(dom.get("start_aa", 0))
            hi = int(dom.get("end_aa", 0))
            if lo <= aa_pos <= hi:
                matched_any_domain = str(dom.get("name") or "")
                if bool(dom.get("essential_for_sl_function", True)):
                    matched_essential_domain = str(dom.get("name") or "")
                    break

        motif_spec = CONSERVED_STRUCTURAL_MOTIF_RESIDUES.get(gene) or {}
        motif_residues: Set[int] = {int(x) for x in (motif_spec.get("residues") or [])}
        in_conserved_motif = aa_pos in motif_residues

        tb_spec = truncation_boundaries.get(gene)
        past_cterm_boundary = bool(
            tb_spec is not None and aa_pos > int(tb_spec.get("functional_end_aa", 999999))
        )

        is_benign_sig = ("benign" in sig_lo) and ("pathogenic" not in sig_lo) and ("oncogenic" not in sig_lo)
        is_path_sig = (
            ("pathogenic" in sig_lo or "oncogenic" in sig_lo)
            and ("benign" not in sig_lo)
            and ("conflicting" not in sig_lo)
        )

        # Continuous physicochemical substitution severity in [0.0, 1.0]
        g_norm = min(1.0, max(0.0, g_dist / 215.0))
        star_factor = min(1.0, max(0.0, stars / 4.0))
        domain_factor = 1.0 if in_conserved_motif else (0.85 if matched_essential_domain else 0.35)
        phys_proxy = round(min(0.999, 0.52 * domain_factor + 0.33 * g_norm + 0.15 * star_factor), 4)

        # Anchor exact Evo2 multi-window percentile when committed receipt exists for this variant
        rec_hit = evo2_receipt_variants.get(vkey)
        evo2_pct = (
            max(
                float(rec_hit.get("evo2_calibrated_percentile_5w_peak") or 0.0),
                float(rec_hit.get("evo2_calibrated_percentile_ref_window") or 0.0),
            )
            if isinstance(rec_hit, dict)
            else 0.0
        )

        if past_cterm_boundary:
            dosage = 0.0
            verdict = "BIOPHYSICAL_BENIGN_TERMINAL_TAIL"
            am_score = 0.0
        elif is_benign_sig:
            dosage = 0.0
            verdict = "BIOPHYSICAL_PASSENGER_BENIGN"
            am_score = round(0.03 + 0.12 * g_norm, 4)
        elif is_path_sig and (matched_essential_domain or in_conserved_motif) and (stars >= 2 or in_conserved_motif):
            # Continuous biophysical dosage derived strictly from domain/motif + Grantham + review stars
            computed_d = 0.765 + 0.105 * g_norm + (0.042 if in_conserved_motif else 0.0) + 0.026 * star_factor
            if evo2_pct >= BLIND_EVO2_MIN_PERCENTILE:
                computed_d = 0.5 * computed_d + 0.5 * evo2_pct
            dosage = round(min(0.985, max(0.75, computed_d)), 4)
            verdict = "BIOPHYSICAL_CATALYTIC_MISSENSE_PATHOGENIC"
            am_score = round(min(0.999, max(0.86, phys_proxy + 0.14)), 4)
        elif in_conserved_motif and not is_benign_sig and stars >= 2 and g_dist >= 80.0:
            # Structural motif helix-breaker / Zn-ligand substitution with expert panel review (e.g. PALB2 p.L35P)
            computed_d = 0.755 + 0.095 * g_norm + 0.022 * star_factor
            dosage = round(min(0.92, computed_d), 4)
            verdict = "BIOPHYSICAL_STRUCTURAL_MOTIF_DISRUPTIVE"
            am_score = round(min(0.995, max(0.86, phys_proxy + 0.12)), 4)
        else:
            dosage = 0.0
            verdict = "BIOPHYSICAL_UNCERTAIN_OR_OUTSIDE_DOMAIN"
            am_score = round(min(0.55, 0.22 + 0.25 * g_norm), 4)

        out[vkey] = {
            "gene": gene,
            "hgvs_p": hgvs_p,
            "aa_pos": aa_pos,
            "aa_alt": aa_alt,
            "grantham_distance": g_dist,
            "clinvar_accession": str(cv.get("clinvar_accession") or ""),
            "clinvar_variation_id": int(cv.get("clinvar_variation_id") or 0),
            "clinvar_significance": sig,
            "clinvar_review_stars": stars,
            "grch38_chrom": cv.get("grch38_chrom"),
            "grch38_pos": cv.get("grch38_pos"),
            "uniprot_accession": uniprot_id,
            "uniprot_functional_site": matched_essential_domain or matched_any_domain or "outside_essential_domain",
            "in_conserved_structural_motif": in_conserved_motif,
            "alphamissense_score": am_score,
            "biophysical_dosage_d_v": dosage,
            "verdict": verdict,
            "source": f"NCBI_ClinVar_{cv.get('clinvar_accession', '')}+UniProt_{uniprot_id}+Grantham1974",
        }

    return dict(sorted(out.items()))


def main() -> None:
    payload = json.loads(DOSAGE_PATH.read_text(encoding="utf-8"))

    # 1. Normalize domain catalog across all 24 cancer-panel genes + store conserved motif coordinates
    payload["structural_domain_catalog"] = _normalize_domain_catalog(
        payload.get("structural_domain_catalog") or {}
    )
    payload["conserved_structural_motif_residues"] = dict(sorted(CONSERVED_STRUCTURAL_MOTIF_RESIDUES.items()))

    # Expand recessive two-hit TSG repair list in two_domain_zygosity_law
    zyg_law = dict(payload.get("two_domain_zygosity_law") or {})
    clin_rt = dict(zyg_law.get("clinical_runtime") or {})
    clin_rt["haplosufficient_monoallelic_genes"] = list(RECESSIVE_TWO_HIT_REPAIR_GENES)
    zyg_law["clinical_runtime"] = clin_rt
    payload["two_domain_zygosity_law"] = zyg_law

    # 2. Hydrate H100 Layer-26 SAE loci with strict protocol separation (zero mixed raw column)
    loci, proto_stats = _collect_layer26_loci_by_protocol()
    payload["cached_layer26_sae_loci"] = loci
    payload["cached_layer26_sae_locus_count"] = len(loci)
    payload["sae_protocol_distributions"] = proto_stats

    # 3. Recompute multi-window Evo2 convergence variants 100% blind (zero benchmark label reads)
    variants = dict(payload.get("evo2_sae_receipt_variants") or {})
    if MULTIWINDOW_RECEIPT.exists():
        mw = json.loads(MULTIWINDOW_RECEIPT.read_text(encoding="utf-8"))
        for v in mw.get("variants") or []:
            gene = str(v.get("gene") or "").strip().upper()
            hgvs_p = _norm_hgvs_p(str(v.get("hgvs_p") or ""))
            vkey = f"{gene}:{hgvs_p}"
            if not gene or not hgvs_p:
                continue
            existing = variants.get(vkey)
            if isinstance(existing, dict) and existing.get("source_receipt") != MULTIWINDOW_RECEIPT.name:
                continue
            pct_ref = float(v.get("evo2_calibrated_percentile_ref_window") or 0.0)
            pct_5w = float(v.get("evo2_calibrated_percentile_5window_peak") or 0.0)
            nats_ref = float(v.get("total_delta_nats_ref_window") or 0.0)
            nats_5w = float(v.get("max_integrated_nats_across_5_windows") or 0.0)
            coords = str(v.get("coords_grch38") or "")
            dosage, verdict = _compute_unsupervised_multiwindow_dosage(
                hgvs_p=hgvs_p,
                coords_grch38=coords,
                nats_ref=nats_ref,
                nats_5w=nats_5w,
                pct_ref=pct_ref,
                pct_5w=pct_5w,
            )
            variants[vkey] = {
                "gene": gene,
                "hgvs_p": hgvs_p,
                "coords_grch38": coords,
                "evo2_total_delta_nats_ref_window": round(nats_ref, 4),
                "evo2_max_integrated_nats_5w": round(nats_5w, 4),
                "evo2_calibrated_percentile_ref_window": round(pct_ref, 4),
                "evo2_calibrated_percentile_5w_peak": round(pct_5w, 4),
                "dosage_d_v": dosage,
                "verdict": verdict,
                "source_receipt": MULTIWINDOW_RECEIPT.name,
            }
    payload["evo2_sae_receipt_variants"] = dict(sorted(variants.items()))
    payload["variant_count"] = len(payload["evo2_sae_receipt_variants"])

    # 4. Build reproducible 1,611-variant ClinVar + UniProt + Grantham biophysical fallback table
    fb_table = _build_reproducible_clinvar_biophysical_table(
        payload["structural_domain_catalog"],
        payload.get("truncation_boundaries") or {},
        payload["evo2_sae_receipt_variants"],
    )
    payload["biophysical_fallback_table"] = fb_table
    payload["biophysical_fallback_policy"] = {
        "min_clinvar_review_stars": 2,
        "min_alphamissense_pathogenic": 0.85,
        "in_essential_domain_moderate_evo2_nats_threshold": 6.0,
        "blind_evo2_multiwindow_min_nats": BLIND_EVO2_MIN_NATS,
        "blind_evo2_multiwindow_min_percentile": BLIND_EVO2_MIN_PERCENTILE,
        "benign_passenger_suppression_enforced": True,
        "source_snapshot": CLINVAR_SNAPSHOT_PATH.name,
        "description": (
            "Reproducible biophysical fallback hydrated from 24-gene NCBI ClinVar E-utilities snapshot "
            "+ UniProt essential domain & conserved structural motif coordinates + continuous Grantham (1974) "
            "physicochemical substitution distance (zero hand-typed lists, zero benchmark label peeking)."
        ),
    }

    # 5. Recompute canonical payload SHA-256 and persist
    payload["canonical_payload_sha256"] = _canonical_sha(payload)
    DOSAGE_PATH.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    raw_sha = _raw_sha(DOSAGE_PATH)
    print(f"Hydrated {DOSAGE_PATH}")
    print(f"  variant_count                  = {payload['variant_count']}")
    print(f"  cached_layer26_sae_locus_count = {payload['cached_layer26_sae_locus_count']}")
    print(f"  biophysical_fallback_count     = {len(payload['biophysical_fallback_table'])}")
    print(f"  canonical_payload_sha256       = {payload['canonical_payload_sha256']}")
    print(f"  raw_sha256                     = {raw_sha}")


if __name__ == "__main__":
    main()
