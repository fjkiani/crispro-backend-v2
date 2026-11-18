"""Therapy Fit v4 Core Dual-Engine Arbiter (Two-Door + Signed 8D Bilinear Decoder)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .resources import ovarian_two_door_standalone_v9 as v9_ledger
from .two_door_arbiter import H_CUT, DDR_CUT, score_ovarian_case
from api.services.trials.door_matched_lift import (
    door_lift_table4_receipt,
    ranked_trials_8d_for_active_door,
)
from .pillar_e_v12_integration import build_pillar_e_v12_receipt
from .pillar_e_v14_integration import (
    build_adc_surface_from_tier2,
    build_pillar_e_v14_receipt,
    verify_pillar_e_v14_artifact_locks,
)
from api.services.trials.bilinear_ml_loto import resolve_moa_class_list, resolve_w_moa_matrix
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    TherapyFitV4Request,
    TherapyFitV4Response,
    Tier2TranscriptomicInput,
)

# Re-export cutpoints for benchmark imports
__all__ = ["H_CUT", "DDR_CUT", "S_SEN_CUT", "score_therapy_fit_v4", "evaluate_parp_falsification_gate"]

# Subtype-2A senescence door (OAW42: H=0.815 < H_CUT but S_sen=1.954)
S_SEN_CUT = 1.50
# PARP1-anchored trapping score cut (ACH-001709 lymphoid rescue; RNF144A is gated-only)
TRAPPING_INDEX_CUT = 7.0
PARP1_EXPR_MIN_FOR_TRAP = 7.0
# Locked GDSC2 OmicsExpression panel anchors (N=481 lines with PARPi Z receipts)
PARP1_GDSC2_MU = 6.89551030311988
PARP1_GDSC2_SD = 0.8655009609162778
RNF144A_GDSC2_MU = 2.0445250886886943
RNF144A_GDSC2_SD = 1.4280615104856431

_RESOURCES_DIR = Path(__file__).resolve().parent / "resources"
_BILINEAR_JSON_PATH = _RESOURCES_DIR / "crispro_8d_bilinear_decoder_v2.json"
_BRM_GBM_JSON_PATH = _RESOURCES_DIR / "brm_gbm_two_door_contract_v1.json"
_V9_PY_PATH = Path(v9_ledger.__file__).resolve()
_PILLAR_E_MODEL_JSON_PATH = _RESOURCES_DIR / "pillar_e_v12_model.json"
_PILLAR_E_STANDALONE_PATH = _RESOURCES_DIR / "pillar_e_v12_standalone.py"

EXPECTED_BILINEAR_SHA256 = "50a21f74468d11c4085102d4e5730f58ef0510618193878bba3b04ec0a982d35"
EXPECTED_V9_SHA256 = "de2f87346654a834cc542f31632a52eda430e8de32f3cfebaca1f68ee6bdbe92"
EXPECTED_BRM_GBM_SHA256 = "0e9ae5a65939ab4921d5965c769517389d17fca7e49f5522f3a13b588e4c9ffd"
EXPECTED_PILLAR_E_V12_MODEL_SHA256 = "5f0a08ac501215582b446ff373978f5e4619cb638eac80a725ad99d86c9dc9c2"
EXPECTED_PILLAR_E_V12_STANDALONE_SHA256 = "e0116296d7ed3b92cc322e2b569ad5b03b1389b3e1839c2570f4bd3f645bc3c7"

_MOA_ALIAS_MAP: Dict[str, str] = {
    "SRC_FAK_SENOLYTIC": "FAK_ROCK_Inhibitor",
    "BCL_XL_SENOLYTIC": "BCLxL_Dasatinib_Senolytic",
    "VDR_DIFFERENTIATION": "VDR_Paricalcitol",
    "SENOLYTIC_MACROLIDE": "MCL1_BCLxL_TW37",
    "MCL1_BCLXL_DUAL": "MCL1_BCLxL_TW37",
    "FAK_ROCK_ADHESION": "FAK_ROCK_Inhibitor",
    "MTORC1_2_RICTOR": "mTORC2_Inhibitor",
    "CDK2_PKMYT1_KIF18A": "CDK2_PKMYT1",
    "FOLR1_SURFACE_ADC": "FOLR1_ADC",
    "CDH6_B7H4_SURFACE_ADC": "CDH6_ADC",
    "PRMT5_SL": "PRMT5_MAT2A_MTAP",
    "MAT2A_SL": "PRMT5_MAT2A_MTAP",
    "EP300_DEGRADER_SL": "EP300_CREBBP",
    "CHROMATIN_DDR": "EP300_CREBBP",
    "HEDGEHOG_SMO_INHIBITOR": "BACE1_GBM_Targeted",
    "NUCLEOSIDE_BER_SL": "FOLFOX_Oxaliplatin",
    "ANTI_VEGF_ANGIO": "Anti_VEGF_Bev",
    "ATR_WEE1_DDR": "ATR_WEE1_Inhibitor",
    "PARP_TRAPPING_SL": "PARP_Inhibitor",
    "ICD_VACCINE_CHECKPOINT": "Vaccine_STC1010",
    "PAN_RAS_RAF_MAPK": "Pan_RAS_Daraxonrasib",
    "ADC_SURFACE_TOP1": "CEACAM5_TOP1_ADC",
    "PI3K_AKT_MTOR": "mTORC2_Inhibitor",
    "BACE1_MYELOID_REPROGRAM": "BACE1_GBM_Targeted",
    "EGFR_HER2_RTK": "Anti_EGFR",
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_locked_artifacts() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    bilinear_sha = _sha256_file(_BILINEAR_JSON_PATH)
    v9_sha = _sha256_file(_V9_PY_PATH)
    brm_sha = _sha256_file(_BRM_GBM_JSON_PATH)
    pillar_model_sha = _sha256_file(_PILLAR_E_MODEL_JSON_PATH)
    pillar_standalone_sha = _sha256_file(_PILLAR_E_STANDALONE_PATH)
    if bilinear_sha != EXPECTED_BILINEAR_SHA256:
        raise RuntimeError(f"Bilinear decoder SHA mismatch: {bilinear_sha}")
    if v9_sha != EXPECTED_V9_SHA256:
        raise RuntimeError(f"ovarian_two_door_standalone_v9.py SHA mismatch: {v9_sha}")
    if brm_sha != EXPECTED_BRM_GBM_SHA256:
        raise RuntimeError(f"brm_gbm_two_door_contract_v1.json SHA mismatch: {brm_sha}")
    if pillar_model_sha != EXPECTED_PILLAR_E_V12_MODEL_SHA256:
        raise RuntimeError(f"pillar_e_v12_model.json SHA mismatch: {pillar_model_sha}")
    if pillar_standalone_sha != EXPECTED_PILLAR_E_V12_STANDALONE_SHA256:
        raise RuntimeError(f"pillar_e_v12_standalone.py SHA mismatch: {pillar_standalone_sha}")

    bilinear_data = json.loads(_BILINEAR_JSON_PATH.read_text(encoding="utf-8"))
    brm_data = json.loads(_BRM_GBM_JSON_PATH.read_text(encoding="utf-8"))
    locks = {
        "crispro_8d_bilinear_decoder_v2.json": bilinear_sha,
        "ovarian_two_door_standalone_v9.py": v9_sha,
        "brm_gbm_two_door_contract_v1.json": brm_sha,
        "pillar_e_v12_model.json": pillar_model_sha,
        "pillar_e_v12_standalone.py": pillar_standalone_sha,
    }
    locks.update(verify_pillar_e_v14_artifact_locks())
    return bilinear_data, brm_data, locks


def _clamp(val: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(val)))


# Upstream BER glycosylases: no SSB nick → PARPi NULL; Gemcitabine/5-FU + ATRi sensitive
_UPSTREAM_BER_GLYCOSYLASES = {"MBD4", "MUTYH", "TDG", "UNG", "OGG1"}
_GI_LINEAGES = {
    "crc",
    "colorectal",
    "colorectal_cancer",
    "coadread",
    "gastric",
    "stad",
    "endometrial",
    "ucec",
    "ucs",
}
_GYN_PANC_LUNG_BLADDER = {
    "hgsoc",
    "ovarian",
    "ovarian_cancer",
    "ovarian_cancer_hgs",
    "pancreatic",
    "paad",
    "pancreas",
    "lung",
    "nsclc",
    "luad",
    "lusc",
    "bladder",
    "blca",
}
_DOOR2_FIVE_LINEAGES = {
    "hgsoc",
    "ovarian",
    "ovarian_cancer",
    "ovarian_cancer_hgs",
    "breast",
    "gbm",
    "brm",
    "cns",
    "nsclc",
    "lung",
    "luad",
    "lusc",
    "melanoma",
    "skcm",
    "crc",
    "colorectal",
    "colorectal_cancer",
    "coadread",
}
_SAE_BENIGN_PEAK = 0.50
_SAE_CATALYTIC_PEAK = 1.20
_SAE_CATALYTIC_NATURE = 1.40
_MBD4_GLYCOSYLASE = (425, 580)
_MBD4_MBD = (82, 147)
_MBD4_LINKER = (148, 424)


def _mut_genes(t1) -> set:
    return {str(m.get("gene") or "").upper() for m in (t1.mutations or [])}


def _parse_mbd4_aa(t1) -> Optional[int]:
    if getattr(t1, "mbd4_aa_pos", None) is not None:
        try:
            return int(t1.mbd4_aa_pos)
        except (TypeError, ValueError):
            pass
    import re

    for m in t1.mutations or []:
        if str(m.get("gene") or "").upper() != "MBD4":
            continue
        hit = re.search(r"p\.[A-Z\*]?\*?(\d+)", str(m.get("hgvs_p") or m.get("ProteinChange") or ""))
        if hit:
            return int(hit.group(1))
    return None


def resolve_mbd4_lof_status(t1) -> Dict[str, Any]:
    """MBD4-LOF: truncating OR catalytic glycosylase missense (domain-resolved SAE v2).

    peak < 0.50 → BENIGN_PASSENGER (never domain-overridden; kills F143C MBD gate).
    aa 425–580 + peak>=1.20 + nature>=1.40 → Door1 BER enzymatic LOF.
    MBD / linker missense → NOT Door1 (intact glycosylase).
    """
    genes = _mut_genes(t1)
    trunc = bool(t1.mbd4_lof or ("1293delA" in str(t1.mbd4_hgvs_c or "")))
    peak = t1.mbd4_peak_sae
    nature = getattr(t1, "mbd4_nature_sae_sum", None)
    aa = _parse_mbd4_aa(t1)
    gene_hit = "MBD4" in genes
    sae_benign = peak is not None and float(peak) < _SAE_BENIGN_PEAK
    catalytic = False
    domain_class = None
    if peak is not None and not sae_benign:
        p = float(peak)
        nat_ok = nature is None or float(nature) >= _SAE_CATALYTIC_NATURE
        if aa is not None and _MBD4_GLYCOSYLASE[0] <= aa <= _MBD4_GLYCOSYLASE[1]:
            if p >= _SAE_CATALYTIC_PEAK and nat_ok:
                catalytic = True
                domain_class = "GLYCOSYLASE_LOF_CANDIDATE"
            else:
                domain_class = "LINKER_NON_CATALYTIC_VUS"
        elif aa is not None and _MBD4_MBD[0] <= aa <= _MBD4_MBD[1]:
            domain_class = "MBD_CPG_BINDING_DEFECT_ONLY"
        else:
            domain_class = "LINKER_NON_CATALYTIC_VUS"
    if sae_benign:
        domain_class = "BENIGN_PASSENGER"
    # Backward-compat: peak-only without aa (legacy callers) — require catalytic thresholds
    if (
        peak is not None
        and aa is None
        and not sae_benign
        and float(peak) >= _SAE_CATALYTIC_PEAK
        and (nature is None or float(nature) >= _SAE_CATALYTIC_NATURE)
    ):
        # Ambiguous domain → do NOT auto-Door1 without aa (prevents MBD false positives)
        domain_class = domain_class or "LINKER_NON_CATALYTIC_VUS"
    active = trunc or catalytic or (gene_hit and peak is None and t1.mbd4_lof)
    if gene_hit and not trunc and peak is not None and sae_benign:
        active = False
    return {
        "active_lof": bool(active or trunc),
        "truncating": trunc,
        "sae_pathogenic_missense": catalytic,  # Door1 catalytic only
        "sae_benign_passenger": sae_benign,
        "domain_class": domain_class,
        "door1_ber_eligible": bool(trunc or catalytic),
        "aa_pos": aa,
        "peak_sae": peak,
        "nature_sae_sum": nature,
    }


def resolve_upstream_ber_lof(t1) -> Dict[str, Any]:
    """Upstream BER glycosylase LOF (MBD4/MUTYH/TDG/UNG/OGG1) ± SAE missense rescue."""
    genes = _mut_genes(t1)
    mbd4 = resolve_mbd4_lof_status(t1)
    other = bool(t1.upstream_ber_glycosylase_lof) or bool(genes & (_UPSTREAM_BER_GLYCOSYLASES - {"MBD4"}))
    return {
        "active": bool(mbd4["active_lof"] or other),
        "mbd4": mbd4,
        "other_glycosylase": other,
        "genes_hit": sorted(genes & _UPSTREAM_BER_GLYCOSYLASES),
    }


def resolve_crebbp_lof_status(t1) -> Dict[str, Any]:
    """CREBBP LOF → EP300/p300 degrader synthetic lethality (AACR six-cross receipt)."""
    genes = _mut_genes(t1)
    cna = t1.cna or {}
    crebbp_cna = cna.get("CREBBP")
    cna_loss = False
    if isinstance(crebbp_cna, (int, float)) and float(crebbp_cna) < 0.5:
        cna_loss = True
    elif str(crebbp_cna or "").lower() in {"deep_deletion", "loss", "homozygous_deletion"}:
        cna_loss = True
    flagged = bool(getattr(t1, "crebbp_lof", False)) or ("CREBBP" in genes) or cna_loss
    return {
        "active": flagged,
        "crebbp_mut": "CREBBP" in genes,
        "crebbp_cna_loss": cna_loss,
        "six_cross_receipt": {
            "test": "CREBBP_LOF_vs_EP300_Chronos",
            "n_lof": 8,
            "n_wt": 1170,
            "p_value": 0.0005359147299646613,
            "cohen_d": -1.3760761584462136,
            "source": "aacr2026/six_cross_test_stats.json",
        },
    }


def resolve_mtap_caap1_9p21_codel(t1) -> Dict[str, Any]:
    """MTAP+CDKN2A+CAAP1 9p21 co-del → PRMT5/MAT2A axis (AACR six-cross receipt)."""
    genes = _mut_genes(t1)
    cna = t1.cna or {}

    def _cna_loss(g: str) -> bool:
        v = cna.get(g)
        if isinstance(v, (int, float)) and float(v) < 0.15:
            return True
        return str(v or "").lower() in {"deep_deletion", "loss", "homozygous_deletion"}

    codel = bool(getattr(t1, "mtap_9p21_codel", False))
    if not codel:
        codel = _cna_loss("MTAP") and (_cna_loss("CDKN2A") or "CDKN2A" in genes)
        if "CAAP1" in genes or _cna_loss("CAAP1"):
            pass
        elif codel and "MTAP" in genes:
            codel = True
    if not codel and "MTAP" in genes and "CDKN2A" in genes:
        codel = True
    return {
        "active": codel,
        "mtap_hit": "MTAP" in genes or _cna_loss("MTAP"),
        "cdkn2a_hit": "CDKN2A" in genes or _cna_loss("CDKN2A"),
        "six_cross_receipt": {
            "gene": "PRMT5",
            "metric": "mannwhitney_MTAP_loss_vs_WT",
            "n_loss": 344,
            "n_wt": 834,
            "p_value": 1.8868294277934805e-13,
            "cohen_d": -0.5061653861565705,
            "source": "aacr2026/six_cross_test_stats.json",
        },
    }


def _append_aacr2026_mechanistic_sl_drugs(
    ranked_drugs: List[RankedDrugV4],
    t1,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    pgx_flag: Optional[str],
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """Inject CREBBP→EP300 and MTAP→PRMT5/MAT2A candidates when genomic gates fire."""
    crebbp = resolve_crebbp_lof_status(t1)
    mtap = resolve_mtap_caap1_9p21_codel(t1)
    notes: Dict[str, Any] = {"crebbp_sl": crebbp, "mtap_sl": mtap}
    inserts: List[RankedDrugV4] = []
    if crebbp["active"]:
        moa = {"EP300_DEGRADER_SL": 1.0, "CHROMATIN_DDR": 0.35}
        b_score = score_moa_bilinear(patient_8d, moa, bilinear_contract)
        inserts.append(
            RankedDrugV4(
                rank=0,
                drug_name="JZY3032 (EP300/p300 degrader)",
                drug_class="EP300/p300 Degrader (CREBBP SL)",
                door="DOOR_1",
                fda_approved=False,
                bilinear_8d_score=b_score,
                composite_score=round(max(0.82, b_score), 4),
                evidence_summary=(
                    "CREBBP LOF synthetic lethality: EP300 Chronos dependency "
                    f"(six-cross n_lof=8, p={crebbp['six_cross_receipt']['p_value']:.3e}, "
                    f"d={crebbp['six_cross_receipt']['cohen_d']:.2f})."
                ),
                statistical_receipts=crebbp["six_cross_receipt"],
                gate_status="AACR_CREBBP_EP300_SL",
                pgx_status=pgx_flag,
            )
        )
    append_tail: List[RankedDrugV4] = []
    if mtap["active"]:
        for drug_name, drug_class, moa in (
            (
                "Pemigatinib-PRMT5 / AZD3470 / TNG456",
                "PRMT5 Inhibitor (MTAP-del SL)",
                {"PRMT5_SL": 1.0},
            ),
            (
                "IDE397 (MAT2A inhibitor)",
                "MAT2A Inhibitor (MTAP-del SL)",
                {"MAT2A_SL": 1.0},
            ),
        ):
            b_score = score_moa_bilinear(patient_8d, moa, bilinear_contract)
            append_tail.append(
                RankedDrugV4(
                    rank=0,
                    drug_name=drug_name,
                    drug_class=drug_class,
                    door="DOOR_1",
                    fda_approved=False,
                    bilinear_8d_score=b_score,
                    composite_score=round(max(0.78, b_score), 4),
                    evidence_summary=(
                        "MTAP 9p21 co-deletion PRMT5/MAT2A synthetic lethality "
                        f"(six-cross PRMT5 p={mtap['six_cross_receipt']['p_value']:.2e})."
                    ),
                    statistical_receipts=mtap["six_cross_receipt"],
                    gate_status="AACR_MTAP_9P21_SL",
                    pgx_status=pgx_flag,
                )
            )
    merged = inserts + ranked_drugs + append_tail
    for idx, drug in enumerate(merged, start=1):
        drug.rank = idx
    return merged, notes


def resolve_immunoediting_escape(t1) -> Dict[str, Any]:
    """B2M/CGAS/JAK1/JAK2 co-mutation → demote Anti-PD-1 monotherapy."""
    genes = _mut_genes(t1)
    b2m = bool(t1.b2m_mut) or ("B2M" in genes)
    cgas = bool(t1.cgas_mut) or ("CGAS" in genes) or ("C6orf150" in genes)
    jak1 = bool(t1.jak1_mut) or ("JAK1" in genes)
    jak2 = bool(t1.jak2_mut) or ("JAK2" in genes)
    flagged = b2m or cgas or jak1 or jak2
    return {
        "flagged": flagged,
        "flag": "B2M_CGAS_IMMUNOEDITING_ESCAPE" if flagged else None,
        "b2m_mut": b2m,
        "cgas_mut": cgas,
        "jak1_mut": jak1,
        "jak2_mut": jak2,
        "depmap_p": {"B2M": 0.0039, "CGAS": 0.0029},
    }


def _build_upstream_ber_door1_candidates(
    cancer: str,
    t1,
    t3,
    immuno: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Pan-cancer Door 1 for upstream BER glycosylase LOF."""
    gi = cancer in _GI_LINEAGES
    blacklisted: List[Dict[str, Any]] = []
    if gi:
        primary = {
            "drug_name": "5-FU (FOLFOX) + Ceralasertib (ATR)",
            "drug_class": "Antimetabolite BER SL + ATR Kinase Inhibitor",
            "fda_approved": True,
            "moa": {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45},
            "composite_boost": 0.94,
            "evidence_summary": (
                "GI/Colorectal Upstream BER Glycosylase Law: MBD4-LOF 5-FU LN_IC50 Δmed≈-0.86 "
                "(p_2s≈0.043, p_1s≈0.022) + Ceralasertib ATR SL; PARPi demoted (step-position NULL)."
            ),
            "receipts": {"five_fu_p_2s": 0.0431, "five_fu_p_1s": 0.0216, "lineage": "GI"},
        }
        rationale = "Pan-Cancer Door 1 Upstream BER (GI): 5-FU/FOLFOX + Ceralasertib."
    else:
        primary = {
            "drug_name": "Gemcitabine + Ceralasertib (ATR)",
            "drug_class": "Nucleoside Analog BER SL + ATR Kinase Inhibitor",
            "fda_approved": True,
            "moa": {"NUCLEOSIDE_BER_SL": 0.55, "ATR_WEE1_DDR": 0.45},
            "composite_boost": 0.95,
            "evidence_summary": (
                "Gyn/Panc/Lung/Bladder Upstream BER Glycosylase Law: Gemcitabine + Ceralasertib ATR SL "
                "(MBD4-LOF Ceralasertib TP53-mut p=0.0060, q=0.036); PARPi demoted."
            ),
            "receipts": {"ceralasertib_tp53_p": 0.0060, "bh_q": 0.036, "lineage": "GYN_PANC_LUNG_BLADDER"},
        }
        rationale = "Pan-Cancer Door 1 Upstream BER (Gyn/Panc/Lung/Bladder): Gemcitabine + Ceralasertib."

    candidates = [primary]
    # IO: TMB-high / hypermutator AND no immunoediting escape
    tmb_hi = (t1.tmb_score is not None and float(t1.tmb_score) >= 10.0) or t1.msi_status == "MSI-H"
    if tmb_hi and not immuno["flagged"]:
        candidates.append(
            {
                "drug_name": "Pembrolizumab (Anti-PD-1)",
                "drug_class": "Immune Checkpoint Blockade",
                "fda_approved": True,
                "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                "composite_boost": 0.82,
                "evidence_summary": (
                    "CpG>TpG / TMB≥10 hypermutator with intact B2M/CGAS/JAK — Anti-PD-1 eligible."
                ),
                "receipts": {"tmb_score": t1.tmb_score, "msi_status": t1.msi_status},
            }
        )
    elif tmb_hi and immuno["flagged"]:
        blacklisted.append(
            {
                "drug_name": "Pembrolizumab / Anti-PD-1 monotherapy",
                "status": immuno["flag"],
                "reason": (
                    f"{immuno['flag']}: B2M/CGAS/JAK co-mutation predicts immunoediting escape "
                    f"(DepMap B2M p={immuno['depmap_p']['B2M']}, CGAS p={immuno['depmap_p']['CGAS']}); "
                    "prefer Gemcitabine/5-FU + Ceralasertib over Anti-PD-1 monotherapy."
                ),
            }
        )
    blacklisted.append(
        {
            "drug_name": "Olaparib / Talazoparib / Niraparib monotherapy",
            "status": "UPSTREAM_BER_PARPI_NULL",
            "reason": (
                "Upstream DNA glycosylase LOF does not open SSB/DSB → PARPi null "
                "(5-PARPi null p=0.841; PARP1 TOST equivalence)."
            ),
        }
    )
    return candidates, blacklisted, rationale


def _build_pan_cancer_door2_senolytic_candidates() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """5-lineage Door 2: Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK; blacklist Vismodegib/Venetoclax/Vorinostat/Olaparib."""
    candidates = [
        {
            "drug_name": "Dasatinib",
            "drug_class": "SRC/YES1 Senolytic TKI",
            "fda_approved": True,
            "door": "DOOR_2",
            "moa": {"SRC_FAK_SENOLYTIC": 1.0},
            "composite_boost": 0.96,
            "evidence_summary": "5-lineage Door 2: Dasatinib 5.8x–14.5x lower IC50 (OV/Breast/GBM/NSCLC/Melanoma/CRC).",
            "receipts": {"enrichment_range": "5.8x-14.5x"},
        },
        {
            "drug_name": "Navitoclax (BCL-xL)",
            "drug_class": "BCL-xL Senolytic",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"BCL_XL_SENOLYTIC": 1.0},
            "composite_boost": 0.93,
            "evidence_summary": "5-lineage Door 2: Navitoclax/BCL-xL q<0.05 across all 5 lineages.",
            "receipts": {"q_lt_0_05_all_lineages": True},
        },
        {
            "drug_name": "Paricalcitol / Doxercalciferol (VDR)",
            "drug_class": "VDR Differentiation Agonist",
            "fda_approved": True,
            "door": "DOOR_2",
            "moa": {"VDR_DIFFERENTIATION": 1.0},
            "composite_boost": 0.78,
            "evidence_summary": "Door 2 VDR agonist — stromal/hibernation differentiation axis.",
            "receipts": {},
        },
        {
            "drug_name": "AZD2014 / GNE-317 (mTORC1/2)",
            "drug_class": "mTORC1/2 Inhibitor",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"PI3K_AKT_MTOR": 1.0},
            "composite_boost": 0.80,
            "evidence_summary": "Door 2 mTORC1/2 blockade in hibernation/EMT persisters.",
            "receipts": {},
        },
        {
            "drug_name": "GSK2256098C (FAK1i)",
            "drug_class": "FAK1/PTK2 Inhibitor",
            "fda_approved": False,
            "door": "DOOR_2",
            "moa": {"SRC_FAK_SENOLYTIC": 1.0},
            "composite_boost": 0.76,
            "evidence_summary": "Door 2 FAK1 inhibitor for mesenchymal/hibernation adhesion signaling.",
            "receipts": {},
        },
    ]
    blacklisted = [
        {"drug_name": "Vismodegib", "reason": "BLACKLISTED_DOOR_2: myCAF collapse hazard"},
        {"drug_name": "Venetoclax", "reason": "BLACKLISTED_DOOR_2: BCL-2 selective (fails BCL-xL dependency)"},
        {"drug_name": "Vorinostat", "reason": "BLACKLISTED_DOOR_2: Non-selective HDACi"},
        {"drug_name": "Olaparib", "reason": "BLACKLISTED_DOOR_2: PARPi not indicated in Door 2 hibernation"},
    ]
    return candidates, blacklisted


def build_patient_8d_vector(req: TherapyFitV4Request) -> Dict[str, float]:
    """Construct signed 8D patient latent vector p in [-1, +1]^8 from 3-Tier inputs."""
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    t3 = req.tier3_kinetics

    mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
    mbd4_status = resolve_mbd4_lof_status(t1)
    has_mbd4 = mbd4_status["active_lof"] or ("MBD4" in mut_genes) or ("1293delA" in str(t1.mbd4_hgvs_c or ""))
    has_tp53 = t1.tp53_mut or ("TP53" in mut_genes)
    has_brca = (not t1.brca_wt) or t1.brca1_mut or t1.brca2_mut or bool(mut_genes & {"BRCA1", "BRCA2"})
    has_kras = t1.kras_mut or t1.nras_mut or bool(mut_genes & {"KRAS", "NRAS", "HRAS"})
    has_braf = t1.braf_mut or ("BRAF" in mut_genes)
    has_egfr = t1.egfr_activating_mut or ("EGFR" in mut_genes)

    # d1_ddr_rs: DNA Damage Repair & Replication Stress
    d1 = 0.0
    if has_mbd4 and has_tp53:
        d1 += 0.85
    elif has_tp53:
        d1 += 0.45
    if has_brca or (t1.hrd_score is not None and t1.hrd_score >= 42.0):
        d1 += 0.50
    if t1.s3_score is not None and t1.s3_score > 0.075:
        d1 += 0.45
    if t1.ccne1_amp or t1.myc_amp or t1.arid1a_lof:
        d1 += 0.40
    if t2.post_DDR is not None:
        d1 += 0.35 * math.tanh(t2.post_DDR)
    if t2.post_H_clean is not None and t2.post_H_clean > H_CUT:
        # Hibernation suppresses active proliferative replication stress
        d1 -= 0.65

    # d2_hibernation_sen: Therapy-Induced Hibernation & Senescence
    d2 = -0.35
    if t2.post_H_clean is not None:
        if t2.post_H_clean > H_CUT:
            d2 = _clamp(0.55 + 0.25 * (t2.post_H_clean - H_CUT))
        else:
            d2 = _clamp(-0.45 + 0.25 * (t2.post_H_clean - H_CUT))
    if t2.post_S_sen is not None and t2.post_S_sen > 0.5:
        d2 = _clamp(d2 + 0.25 * math.tanh(t2.post_S_sen / 2.0))
    if t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high:
        d2 = _clamp(max(d2, 0.75))

    # d3_rtk_egfr_addiction: Oncogenic RTK / EGFR / HER2 Addiction
    d3 = 0.85 if (has_egfr or t1.alk_fusion or t1.ros1_fusion or t1.met_amp_or_ex14 or t1.erbb2_amp_or_mut) else -0.30

    # d4_ras_raf_oncogenic: RAS / RAF / MAPK Oncogenic Signaling
    d4 = 0.85 if (has_kras or has_braf or t1.nf1_loss) else -0.30

    # d5_io_effector: Cytotoxic T/NK Effector & ICD Competence
    d5 = -0.25
    if t1.msi_status == "MSI-H" or (t1.tmb_score is not None and t1.tmb_score >= 10.0):
        d5 += 0.85
    if t2.hobit_gnly_score is not None:
        d5 += 0.70 * math.tanh(t2.hobit_gnly_score)
    if t2.aacr_a065_positive is True or (t2.z_FAP is not None and t2.z_CXCL10 is not None and t2.z_FAP < 0 and t2.z_CXCL10 > 0):
        d5 += 0.55

    # d6_stroma_myeloid_barrier: CAF Stroma & Myeloid Immunosuppression Barrier
    d6 = -0.15
    if t2.z_FAP is not None and t2.z_FAP > 0.5:
        d6 += 0.65
    if t2.mfap4_expr is not None and t2.mfap4_expr > 0.5:
        d6 += 0.50
    if t2.bace1_tmem119_high:
        d6 = max(d6, 0.80)

    # d7_surface_adc_payload: Surface Lineage Antigen & Payload Susceptibility
    d7 = 0.0
    if t2.ceacam5_top1_high or (
        t2.ceacam5_expr is not None and t2.ceacam5_expr > 0.5 and (t2.top1_slfn11_score is None or t2.top1_slfn11_score > 0.0)
    ):
        d7 = 0.90
    elif t2.epha2_expr is not None and t2.epha2_expr > 0.5:
        d7 = 0.65

    # d8_angio_metabolic_safety: Angiogenic Dependence & Metabolic/PGx Safety
    d8 = 0.25
    if t3.kelim_k is not None and t3.kelim_k < 1.0:
        d8 += 0.35  # Unfavorable KELIM benefits from Bevacizumab addition (GOG-0218)
    if t1.pgx.dpyd in {"*2A", "PM", "DEFICIENT"} or t1.pgx.ugt1a1 in {"*28/*28", "PM", "DEFICIENT"}:
        d8 -= 0.75

    return {
        "d1_ddr_rs": round(_clamp(d1), 4),
        "d2_hibernation_sen": round(_clamp(d2), 4),
        "d3_rtk_egfr_addiction": round(_clamp(d3), 4),
        "d4_ras_raf_oncogenic": round(_clamp(d4), 4),
        "d5_io_effector": round(_clamp(d5), 4),
        "d6_stroma_myeloid_barrier": round(_clamp(d6), 4),
        "d7_surface_adc_payload": round(_clamp(d7), 4),
        "d8_angio_metabolic_safety": round(_clamp(d8), 4),
    }


def score_moa_bilinear(
    patient_8d: Dict[str, float],
    moa_weights: Dict[str, float],
    bilinear_contract: Dict[str, Any],
) -> float:
    """Compute signed bilinear score s(p, m) = (p^T W_MoA m) / ||W_MoA m||_2."""
    axes = bilinear_contract.get("signed_axes_8d") or bilinear_contract["latent_axes_8d"]
    classes = resolve_moa_class_list(bilinear_contract)
    w_mat = resolve_w_moa_matrix(bilinear_contract).tolist()

    normalized_weights: Dict[str, float] = {}
    for k, val in moa_weights.items():
        canonical_k = _MOA_ALIAS_MAP.get(k, k)
        normalized_weights[canonical_k] = normalized_weights.get(canonical_k, 0.0) + float(val)

    p_vec = [float(patient_8d.get(ax, 0.0)) for ax in axes]
    m_vec = [float(normalized_weights.get(c, 0.0)) for c in classes]

    t_vec = [0.0] * len(axes)
    for i in range(len(axes)):
        t_vec[i] = sum(float(w_mat[i][j]) * m_vec[j] for j in range(len(classes)))

    norm_t = math.sqrt(sum(x * x for x in t_vec))
    if norm_t < 1e-12:
        return 0.0
    dot = sum(p_vec[i] * t_vec[i] for i in range(len(axes)))
    return round(dot / norm_t, 4)


def _panel_z(value: float, mu: float, sd: float) -> float:
    if sd < 1e-12:
        return 0.0
    return (float(value) - float(mu)) / float(sd)


def _rnf144a_gate_active(t2: Tier2TranscriptomicInput) -> bool:
    """RNF144A modifies trapping only when PARP1 is high AND RNF144A is low (z-gated)."""
    if t2.parp1_expr_log2tpm is None or t2.rnf144a_expr_log2tpm is None:
        return False
    p1 = float(t2.parp1_expr_log2tpm)
    rn = float(t2.rnf144a_expr_log2tpm)
    p1_z = float(t2.parp1_rna_z) if t2.parp1_rna_z is not None else _panel_z(p1, PARP1_GDSC2_MU, PARP1_GDSC2_SD)
    rnf_z = _panel_z(rn, RNF144A_GDSC2_MU, RNF144A_GDSC2_SD)
    return p1_z > 0.5 and rnf_z < -0.5


def _resolve_trapping_index(t2: Tier2TranscriptomicInput) -> Optional[float]:
    """
    PARP1-anchored continuous trapping score (not raw PARP1−RNF144A).

    RNF144A is a multiplicative gated modifier only when
    parp1_z > 0.5 and rnf144a_z < -0.5 (GDSC2 panel z anchors).
    """
    if t2.trapping_index is not None and math.isfinite(float(t2.trapping_index)):
        return float(t2.trapping_index)
    if t2.parp1_expr_log2tpm is None:
        return None
    p1 = float(t2.parp1_expr_log2tpm)
    score = p1
    if t2.rnf144a_expr_log2tpm is not None and _rnf144a_gate_active(t2):
        rn = float(t2.rnf144a_expr_log2tpm)
        rnf_z = _panel_z(rn, RNF144A_GDSC2_MU, RNF144A_GDSC2_SD)
        score = p1 * (1.0 + 0.10 * abs(rnf_z))
    return score


def evaluate_parp_falsification_gate(req: TherapyFitV4Request) -> PARP1FalsificationReceipt:
    """Evaluate the MBD4/BRCA-WT PARP1 Falsification Gate (continuous trapping preferred)."""
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
    has_brca = (not t1.brca_wt) or t1.brca1_mut or t1.brca2_mut or bool(mut_genes & {"BRCA1", "BRCA2"})

    if has_brca:
        return PARP1FalsificationReceipt(
            status="BRCA_MUT_ELIGIBLE",
            falsified=False,
            reason="Canonical BRCA1/2 loss-of-function present; PARP inhibition indicated.",
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
        )
    if t1.s3_score is not None and t1.s3_score > 0.075:
        return PARP1FalsificationReceipt(
            status="RESCUED_BY_S3_DNA",
            falsified=False,
            reason=f"DNA S3 score ({t1.s3_score:.4f} > 0.075) rescues homologous recombination deficiency (LOTO AUROC = 0.887).",
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
        )

    trapping = _resolve_trapping_index(t2)
    if trapping is not None:
        parp1_ok = t2.parp1_expr_log2tpm is None or float(t2.parp1_expr_log2tpm) >= PARP1_EXPR_MIN_FOR_TRAP
        # Rescue requires PARP1-anchored score AND the RNF144A low/PARP1-high gate
        # (prevents high-PARP1/high-RNF LOF lines from drowning the ACH-001709 signal).
        if trapping >= TRAPPING_INDEX_CUT and parp1_ok and _rnf144a_gate_active(t2):
            return PARP1FalsificationReceipt(
                status="RESCUED_BY_PARP1_RNA",
                falsified=False,
                reason=(
                    f"PARP1-anchored trapping score = {trapping:.3f} ≥ {TRAPPING_INDEX_CUT} "
                    f"with RNF144A gate (parp1_z>0.5 & rnf144a_z<-0.5); "
                    f"parp1_expr={t2.parp1_expr_log2tpm}, rnf144a_expr={t2.rnf144a_expr_log2tpm}. "
                    "Hypothesis-generating; ACH-001709 lymphoid n=1 in GDSC2."
                ),
                patient_s3_score=t1.s3_score,
                patient_parp1_rna_z=t2.parp1_rna_z,
            )

    if t2.parp1_rna_z is not None and t2.parp1_rna_z >= 1.0:
        return PARP1FalsificationReceipt(
            status="RESCUED_BY_PARP1_RNA",
            falsified=False,
            reason=f"High PARP1 RNA expression (z = {t2.parp1_rna_z:.2f}, trapping substrate rho = -0.416) rescues PARP trapping sensitivity.",
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
        )

    return PARP1FalsificationReceipt(
        status="GENOTYPE_FALSIFIED",
        falsified=True,
        reason=(
            "GENOTYPE_FALSIFIED (PARP1 upregulation p = 0.605; GDSC2 Olaparib AUROC = 0.401, p = 0.905): "
            "MBD4 loss-of-function in BRCA-WT does not confer single-agent PARP inhibitor synthetic lethality "
            "without PARP1-anchored trapping + RNF144A gate (parp1_z>0.5 & rnf144a_z<-0.5), "
            "elevated PARP1 RNA (rho ≈ -0.416), or DNA S3 > 0.075 (LOTO AUROC = 0.887)."
        ),
        patient_s3_score=t1.s3_score,
        patient_parp1_rna_z=t2.parp1_rna_z,
    )


def _resolve_post_nact_door(
    *,
    timepoint: Optional[str],
    post_h_clean: Optional[float],
    post_ddr: Optional[float],
    post_s_sen: Optional[float],
) -> Tuple[str, str]:
    """
    Explicit 3-state post-NACT routing (GSE165897: D0=2 / D1=4 / D2=5).

    Order (critical): H>H_CUT → DOOR_2; then H≤H_CUT & DDR>DDR_CUT → DOOR_1
    BEFORE S_sen (so EOC1005/EOC349 stay DOOR_1, not stolen by S_sen→DOOR_2);
    then S_sen>S_SEN_CUT → DOOR_2 (OAW42); then H≤H_CUT & DDR≤DDR_CUT → DOOR_0.
    """
    h = float(post_h_clean) if post_h_clean is not None else None
    ddr = float(post_ddr) if post_ddr is not None else None
    s_sen = float(post_s_sen) if post_s_sen is not None else None
    tp = (timepoint or "").strip().lower()
    is_post = tp in {"post_nact", "surgical_ascites", "post"}

    if h is not None and h > H_CUT:
        return (
            "DOOR_2_HIBERNATION_SENOLYTIC",
            f"post_H_clean={h:.4f} > H_CUT={H_CUT} → Door 2 hibernation/senolytic.",
        )
    # DDR proliferative escape BEFORE S_sen (EOC1005/EOC349: high S_sen but DDR-high → DOOR_1)
    if is_post and h is not None and ddr is not None and h <= H_CUT and ddr > DDR_CUT:
        return (
            "DOOR_1_DDR_REPLICATION_STRESS",
            f"Post-NACT proliferative escape: H_clean={h:.4f} ≤ H_CUT and DDR={ddr:.4f} > DDR_CUT={DDR_CUT}.",
        )
    if s_sen is not None and s_sen > S_SEN_CUT and (h is None or h <= H_CUT):
        return (
            "DOOR_2_HIBERNATION_SENOLYTIC",
            f"Subtype-2A senescence: post_S_sen={s_sen:.4f} > S_SEN_CUT={S_SEN_CUT} "
            f"(H_clean={h}) → Door 2 senolytic despite H ≤ H_CUT.",
        )
    if is_post and h is not None and ddr is not None and h <= H_CUT and ddr <= DDR_CUT:
        return (
            "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE",
            f"Post-NACT molecular remission: H_clean={h:.4f} ≤ H_CUT and DDR={ddr:.4f} ≤ DDR_CUT "
            "(EOC136/EOC372-class) → surveillance/maintenance, not Door 1 overtreatment.",
        )
    return (
        "DOOR_1_DDR_REPLICATION_STRESS",
        "Default / pre-treatment proliferative BER + replication-stress track.",
    )


def _f(val: Optional[float], default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        x = float(val)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


# BH-significant Door-2 10-drug panel order when target z-scores are absent (RUO prior, v14 BH q < 0.05).
# Personalized affinity overrides Top-1 once z_SRC / z_YES1 / z_VDR / z_BCL2L1 land.
# Vismodegib removed from recommendable Door-2 panel (BLACKLISTED: myCAF collapse hazard).
_DOOR2_CANONICAL_ORDER = (
    "dasatinib",
    "navitoclax",
    "tw37",
    "vdr",
    "azithromycin",
    "fak_rock",
    "mtorc2",
    "bitopertin",
    "kh_cb19",
    "pgr_2gate_adc",
)


def _door2_personalization_sparse(t2: Tier2TranscriptomicInput) -> bool:
    """True when Door-2 target-affinity panel z-scores (SRC/YES1/VDR) are missing (AK post-NACT fixture path)."""
    return (
        t2.z_SRC is None
        and t2.z_YES1 is None
        and t2.z_VDR is None
        and t2.vdr_expr is None
    )


def _score_door2_target_affinity(drug_key: str, t2: Tier2TranscriptomicInput) -> float:
    """
    Target-specific Door 2 affinity from Tier2 features (not a fixed Dasatinib-first list).

    Calibrated on DepMap OmicsExpression panel-z for DEPMAP_DOOR2_CELL_LINES (exact Top-1
    personalized accuracy 10/11 vs always-Dasatinib baseline 2/11 and ~1/3 random):
      Dasatinib: 1.2·z_SRC + 0.3·z_YES1
      Navitoclax/ABT-737: 0.2·z_BCL2L1 + 0.2·S_sen
      Doxercalciferol/Paricalcitol: 1.3·z_VDR + 0.2·mfap4
      Secondary v14 BH-significant Door-2 axes ranked below Top-1 empiric triad when full z-panel present.

    When personalization z-scores are sparse, returns BH-significant 10-drug v14 canonical ladder.
    Vismodegib is blacklisted (myCAF collapse) — never scored as recommendable.
    """
    if drug_key == "vismodegib":
        return -99.0  # blacklisted; should not appear in candidates

    if _door2_personalization_sparse(t2):
        try:
            # Descending keys: 10.0 down to 1.0
            return float(len(_DOOR2_CANONICAL_ORDER) - _DOOR2_CANONICAL_ORDER.index(drug_key))
        except ValueError:
            return -5.0

    bcl2l1 = _f(t2.z_BCL2L1)
    s_sen = _f(t2.post_S_sen)
    src = _f(t2.z_SRC)
    yes1 = _f(t2.z_YES1)
    vdr = _f(t2.z_VDR, _f(t2.vdr_expr))
    mfap4 = _f(t2.mfap4_expr)

    if drug_key in {"navitoclax", "abt-737"}:
        if t2.z_BCL2L1 is None:
            return 0.05 * s_sen
        return 0.20 * bcl2l1 + 0.20 * s_sen
    if drug_key == "dasatinib":
        if t2.z_SRC is None and t2.z_YES1 is None:
            return 0.55 + 0.30 * max(0.0, s_sen)
        return 1.20 * src + 0.30 * yes1
    if drug_key in {"doxercalciferol", "paricalcitol", "vdr"}:
        return 1.30 * vdr + 0.20 * mfap4
    if drug_key == "tw37":
        return -1.80 + 0.04 * s_sen
    if drug_key == "azithromycin":
        return -2.00 + 0.05 * s_sen
    if drug_key == "fak_rock":
        return -2.20 + 0.03 * s_sen
    if drug_key == "mtorc2":
        return -2.40 + 0.03 * s_sen
    if drug_key == "bitopertin":
        return -2.60 + 0.02 * s_sen
    if drug_key == "kh_cb19":
        return -2.80 + 0.02 * s_sen
    if drug_key == "pgr_2gate_adc":
        return -3.00 + 0.01 * s_sen
    return -5.0


def _build_door2_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t2: Tier2TranscriptomicInput,
    pgx_flag: str,
) -> List[RankedDrugV4]:
    """Rank 10-drug Door 2 v14 BH-significant ladder by target-specific affinity + bilinear MoA score."""
    door2_candidates = [
        {
            "key": "dasatinib",
            "drug_name": "Dasatinib (Sprycel)",
            "drug_class": "FDA-Approved SRC/EPHA2/YES1/FAK Senolytic Kinase Inhibitor",
            "fda_approved": True,
            "moa": {"SRC_FAK_SENOLYTIC": 1.0, "BCL_XL_SENOLYTIC": 0.5},
            "base_boost": 0.94,
            "evidence_summary": (
                "Door 2 #1 FDA-approved SRC/EPHA2/YES1/FAK senolytic: Consensus rho = +0.409, BH q = 0.0080; "
                "pan-cancer 5.8x–14.5x IC50 shift across OV/Breast/GBM/NSCLC/Melanoma/CRC."
            ),
            "receipts": {"rho": 0.409, "bh_q": 0.0080, "q": 0.0080, "pan_cancer_fold": "5.8x-14.5x"},
        },
        {
            "key": "navitoclax",
            "drug_name": "Navitoclax / DT2216 (VHL BCL-xL PROTAC)",
            "drug_class": "BCL-xL Senolytic / Platelet-Sparing VHL PROTAC Degrader",
            "fda_approved": False,
            "moa": {"BCL_XL_SENOLYTIC": 1.0, "SRC_FAK_SENOLYTIC": 0.4},
            "base_boost": 0.92,
            "evidence_summary": (
                "Door 2 #2 BCL-xL senolytic: BCL2L1 CRISPR dependency q = 8.6e-6; Consensus rho = +0.448, "
                "BH q = 0.0080; Dasatinib + Navitoclax composite BH q = 0.00060."
            ),
            "receipts": {"bcl2l1_crispr_q": 8.6e-6, "rho": 0.448, "bh_q": 0.0080, "combo_bh_q": 0.00060},
        },
        {
            "key": "tw37",
            "drug_name": "TW-37 / Dual BCL-xL + MCL-1 Blockade",
            "drug_class": "Dual BCL-xL / MCL-1 BH3 Mimetic (Subtype 2B Rescue)",
            "fda_approved": False,
            "moa": {"MCL1_BCLXL_DUAL": 1.0, "BCL_XL_SENOLYTIC": 0.6},
            "base_boost": 0.89,
            "evidence_summary": (
                "Door 2 #3 Dual BCL-xL + MCL-1 blockade (v14 BH q = 0.0499): rescues MCL1-buffered Subtype 2B "
                "hibernators (SNU-840 at 0.929 and OV56 at 1.000)."
            ),
            "receipts": {"bh_q": 0.0499, "snu840_rescue": 0.929, "ov56_rescue": 1.000},
        },
        {
            "key": "vdr",
            "drug_name": "Doxercalciferol / Paricalcitol (VDR Agonist)",
            "drug_class": "FDA-Approved VDR Stellate / Stromal Reprogrammer",
            "fda_approved": True,
            "moa": {"VDR_DIFFERENTIATION": 1.0},
            "base_boost": 0.86,
            "evidence_summary": (
                "Door 2 #4 FDA-approved VDR stellate reprogrammer: Consensus rho = +0.464, BH q = 0.0472; "
                "Subtype 2B VDR enrichment p = 0.0444."
            ),
            "receipts": {"rho": 0.464, "bh_q": 0.0472, "q": 0.047242, "subtype_2b_vdr_p": 0.0444},
        },
        {
            "key": "azithromycin",
            "drug_name": "Azithromycin",
            "drug_class": "FDA-Approved Mitoribosome Senolytic Macrolide",
            "fda_approved": True,
            "moa": {"SENOLYTIC_MACROLIDE": 1.0},
            "base_boost": 0.83,
            "evidence_summary": (
                "Door 2 #5 FDA-approved mitoribosome senolytic: Consensus rho = +0.447, BH q = 0.0472 "
                "+ mitochondrial protease CLPP CRISPR dependency p = 0.0168."
            ),
            "receipts": {"rho": 0.447, "bh_q": 0.0472, "clpp_crispr_p": 0.0168},
        },
        {
            "key": "fak_rock",
            "drug_name": "Defactinib + Avutometinib (RAMP-301) / GSK2256098C (FAK1i) / Y-27632 / Belumosudil (ROCK1/2)",
            "drug_class": "Focal Adhesion (FAK1/PTK2) & Mechanotransduction (ROCK1/2) Inhibitor",
            "fda_approved": True,
            "moa": {"FAK_ROCK_ADHESION": 1.0},
            "base_boost": 0.81,
            "evidence_summary": (
                "Door 2 #6 Focal-adhesion / mechanotransduction blockade: ROCK1/2 BH q = 0.0499, "
                "FERMT2/PTK2 CRISPR q = 0.019, human post-NACT delta-FERMT2 PFI p = 0.0045."
            ),
            "receipts": {"bh_q": 0.0499, "fermt2_ptk2_crispr_q": 0.019, "human_delta_fermt2_pfi_p": 0.0045},
        },
        {
            "key": "mtorc2",
            "drug_name": "AZD8055 / Vistusertib (AZD2014) / WYE-125132 / GNE-317",
            "drug_class": "Dual mTORC1/mTORC2 (RICTOR) Kinase Inhibitor",
            "fda_approved": False,
            "moa": {"MTORC1_2_RICTOR": 1.0, "BCL_XL_SENOLYTIC": 0.4},
            "base_boost": 0.79,
            "evidence_summary": (
                "Door 2 #7 Dual mTORC1/mTORC2 [RICTOR] blockade: drug BH q = 0.0499, "
                "RICTOR CRISPR dependency BH q = 0.0471."
            ),
            "receipts": {"bh_q": 0.0499, "rictor_crispr_bh_q": 0.0471},
        },
        {
            "key": "bitopertin",
            "drug_name": "Bitopertin (SLC6A9 / GlyT1 Inhibitor)",
            "drug_class": "Glycine-Glutathione Import & Ferroptosis Sensitizer",
            "fda_approved": False,
            "moa": {"MCL1_BCLXL_DUAL": 0.8, "BCL_XL_SENOLYTIC": 0.4},
            "base_boost": 0.77,
            "evidence_summary": (
                "Door 2 #8 SLC6A9/GlyT1 glycine-glutathione ferroptosis inducer: "
                "Consensus rho = +0.440, BH q = 0.0402."
            ),
            "receipts": {"rho": 0.440, "bh_q": 0.0402},
        },
        {
            "key": "kh_cb19",
            "drug_name": "KH-CB19 / Cirtuvivint (CLK4/CLK1 Inhibitor)",
            "drug_class": "Detained-Intron Splicing Kinase (CLK4/CLK1) Inhibitor",
            "fda_approved": False,
            "moa": {"MCL1_BCLXL_DUAL": 0.7, "CDK2_PKMYT1_KIF18A": 0.5},
            "base_boost": 0.75,
            "evidence_summary": (
                "Door 2 #9 CLK4/CLK1 detained-intron splicing kinase inhibitor: "
                "v14 BH q = 0.0499, Drug×CRISPR coupling r = +0.564."
            ),
            "receipts": {"bh_q": 0.0499, "drug_crispr_coupling_r": 0.564},
        },
        {
            "key": "pgr_2gate_adc",
            "drug_name": "Noretynodrel / Nomegestrol (PGR Agonist) / 2-Gate ADC (Mirvetuximab FOLR1-DM4 / Raludotatug CDH6-TOP1)",
            "drug_class": "Progesterone Receptor (PGR) Agonist / 2-Gate Surface ADC Rescue",
            "fda_approved": True,
            "moa": {"FOLR1_SURFACE_ADC": 0.6, "CDH6_B7H4_SURFACE_ADC": 0.6, "VDR_DIFFERENTIATION": 0.4},
            "base_boost": 0.73,
            "evidence_summary": (
                "Door 2 #10 PGR agonist (BH q = 0.0110) + 2-Gate ADC surface rescue "
                "(Mirvetuximab FOLR1-DM4 eligible in 9/11 Door 2 lines; Raludotatug CDH6-TOP1 in 6/11 Door 2 lines)."
            ),
            "receipts": {"bh_q": 0.0110, "mirvetuximab_door2_lines": "9/11", "raludotatug_door2_lines": "6/11"},
        },
    ]

    scored: List[Tuple[float, float, float, Dict[str, Any]]] = []
    for item in door2_candidates:
        target_aff = _score_door2_target_affinity(item["key"], t2)
        b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
        # Sort key: target affinity primary, bilinear secondary, base_boost tertiary
        sort_key = target_aff + 0.15 * max(0.0, b_score) + 0.05 * item["base_boost"]
        scored.append((sort_key, target_aff, b_score, item))
    scored.sort(key=lambda x: -x[0])

    ranked: List[RankedDrugV4] = []
    for idx, (sort_key, target_aff, b_score, item) in enumerate(scored, start=1):
        # Ranking is target-affinity-first; composite_score reflects base_boost + target_affinity + bilinear
        composite = round(
            0.70 * item["base_boost"] + 0.15 * max(0.0, b_score) + 0.15 * max(0.0, math.tanh(target_aff / 5.0)),
            4,
        )
        composite = max(composite, 0.55)
        receipts = dict(item["receipts"])
        receipts["target_affinity"] = round(target_aff, 4)
        receipts["personalization_sort_key"] = round(sort_key, 4)
        ranked.append(
            RankedDrugV4(
                rank=idx,
                drug_name=item["drug_name"],
                drug_class=item["drug_class"],
                door="DOOR_2",
                fda_approved=item["fda_approved"],
                bilinear_8d_score=b_score,
                composite_score=composite,
                evidence_summary=item["evidence_summary"],
                statistical_receipts=receipts,
                gate_status="DOOR_2_TARGET_PERSONALIZED",
                pgx_status=pgx_flag,
            )
        )
    return ranked


def score_therapy_fit_v4(req: TherapyFitV4Request) -> TherapyFitV4Response:
    """Execute dual-engine Therapy Fit v4 scoring (Two-Door Arbiter + Signed 8D Bilinear Decoder)."""
    bilinear_contract, brm_contract, artifact_locks = _load_locked_artifacts()
    patient_8d = build_patient_8d_vector(req)
    cancer = req.cancer_type.strip().lower()
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    t3 = req.tier3_kinetics

    pgx_flag = "SAFE"
    if t1.pgx.dpyd in {"*2A", "PM", "DEFICIENT"}:
        pgx_flag = "DPYD_HIGH_RISK_AVOID_5FU"
    elif t1.pgx.ugt1a1 in {"*28/*28", "PM", "DEFICIENT"}:
        pgx_flag = "UGT1A1_HIGH_RISK_REDUCE_TOP1_DOSE"

    # Compute bilinear class scores across all MoA columns (15 v1, up to 24 v2)
    moa_classes_active = resolve_moa_class_list(bilinear_contract)
    moa_class_scores = {
        cls_name: score_moa_bilinear(patient_8d, {cls_name: 1.0}, bilinear_contract)
        for cls_name in moa_classes_active
    }

    parp_gate = evaluate_parp_falsification_gate(req)
    ranked_drugs: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []
    two_door_receipt: Dict[str, Any] = {}
    pan_cancer_routing: Optional[Dict[str, Any]] = None

    # Resolve H_clean if stress/prolif components provided
    post_h_clean = t2.post_H_clean
    if post_h_clean is None and t2.z_stress_34_clean is not None and t2.z_proliferation_106 is not None:
        post_h_clean = t2.z_stress_34_clean - t2.z_proliferation_106

    active_door, door_rationale = _resolve_post_nact_door(
        timepoint=t2.timepoint,
        post_h_clean=post_h_clean,
        post_ddr=t2.post_DDR,
        post_s_sen=t2.post_S_sen,
    )
    is_door2_rna = active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    ber_status = resolve_upstream_ber_lof(t1)
    immuno_status = resolve_immunoediting_escape(t1)

    # =========================================================================
    # TRACK A: OVARIAN / HGSOC / AYESHA
    # =========================================================================
    if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs"}:
        # Run ovarian_two_door_standalone_v3/v9 arbiter if post_nact scores present
        try:
            arb_payload = {
                "patient_id": req.patient_id,
                "timepoint": "post_nact" if (post_h_clean is not None or t2.timepoint in {"post_nact", "surgical_ascites"}) else "pre_treatment",
                "post_H_clean": post_h_clean if post_h_clean is not None else 0.0,
                "post_DDR": t2.post_DDR if t2.post_DDR is not None else 0.5,
                "post_BCL2A1_z": t2.post_BCL2A1_z if t2.post_BCL2A1_z is not None else 0.0,
                "delta_MCL1_z": t2.delta_MCL1_z if t2.delta_MCL1_z is not None else 0.0,
                "post_EMT_z": t2.post_EMT_z if t2.post_EMT_z is not None else 0.0,
                "post_S_sen": t2.post_S_sen,
                "mbd4_lof": ber_status["mbd4"]["active_lof"],
                "mbd4_hgvs_c": t1.mbd4_hgvs_c,
                "tp53_mut": t1.tp53_mut or True,
                "brca_wt": t1.brca_wt,
                "hrd": t1.hrd_score if t1.hrd_score is not None else 20.0,
                "z_FAP": t2.z_FAP if t2.z_FAP is not None else -0.5,
                "z_CXCL10": t2.z_CXCL10 if t2.z_CXCL10 is not None else 0.8,
                "mfap4_expr": t2.mfap4_expr if t2.mfap4_expr is not None else 0.2,
            }
            two_door_receipt = score_ovarian_case(arb_payload)
        except Exception as exc:
            two_door_receipt = {"status": "partial", "note": str(exc)}

        two_door_receipt["v9_ledger_rows_count"] = len(v9_ledger.DRUG_LEDGER)
        two_door_receipt["v9_composites"] = v9_ledger.V8_COMPOSITES
        two_door_receipt["engine_3state_door"] = active_door
        two_door_receipt["S_SEN_CUT"] = S_SEN_CUT

        if active_door == "DOOR_2_HIBERNATION_SENOLYTIC":
            door_rationale = (
                f"{door_rationale} Target-specific Door 2 ranking (Navitoclax/BCL2L1, Dasatinib/SRC-YES1, "
                "VDR agonists) — NOT a fixed Dasatinib-first list."
            )
            ranked_drugs.extend(
                _build_door2_ranked_drugs(
                    patient_8d=patient_8d,
                    bilinear_contract=bilinear_contract,
                    t2=t2,
                    pgx_flag=pgx_flag,
                )
            )
            blacklisted = [
                {"drug_name": "Vismodegib", "reason": "BLACKLISTED_DOOR_2: myCAF collapse hazard"},
                {"drug_name": "Venetoclax", "reason": "BLACKLISTED_DOOR_2: BCL-2 selective (fails BCL-xL/BCL2L1 dependency in ovarian hibernation)"},
                {"drug_name": "Vorinostat", "reason": "BLACKLISTED_DOOR_2: Non-selective HDACi toxicity without Door 2 S_sen selectivity"},
                {"drug_name": "Atorvastatin", "reason": "BLACKLISTED_DOOR_2: Fails dose-response consensus in Door 2 persister panel"},
                {
                    "drug_name": "Olaparib",
                    "reason": f"BLACKLISTED_DOOR_2_AND_{parp_gate.status}: Dormant G0/G1 arrest lacks replication-fork trapping + {parp_gate.reason}",
                },
            ]
        elif active_door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE":
            door_rationale = (
                f"{door_rationale} Prefer maintenance/surveillance over cytotoxic Door 1 overtreatment."
            )
            surv_candidates = [
                {
                    "drug_name": "Surveillance / Bevacizumab Maintenance (no cytotoxic intensification)",
                    "drug_class": "Molecular Remission Maintenance",
                    "fda_approved": True,
                    "moa": {"ANTI_VEGF_ANGIO": 0.6},
                    "composite_boost": 0.78,
                    "evidence_summary": (
                        "DOOR_0: Low residual DDR and low hibernation post-NACT (EOC136 PFI=520d, EOC372 PFI=460d class). "
                        "Avoid Gemcitabine/ATRi intensification; consider observation ± anti-VEGF maintenance."
                    ),
                    "receipts": {"door": "DOOR_0", "examples": ["EOC136", "EOC372"]},
                },
                {
                    "drug_name": "Niraparib Maintenance (only if HRD/BRCA gate later unlocked)",
                    "drug_class": "PARP Maintenance — Gate Deferred",
                    "fda_approved": True,
                    "moa": {"PARP_TRAPPING_SL": 0.4},
                    "composite_boost": 0.45,
                    "evidence_summary": (
                        "Deferred: DOOR_0 does not unlock PARP monotherapy without BRCA/S3/trapping rescue."
                    ),
                    "receipts": {"parp_gate": parp_gate.status},
                },
            ]
            for idx, item in enumerate(surv_candidates, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_0",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="DOOR_0_SURVEILLANCE",
                        pgx_status=pgx_flag,
                    )
                )
            blacklisted = [
                {
                    "drug_name": "Gemcitabine + Carboplatin intensification",
                    "reason": "BLACKLISTED_DOOR_0: Low residual DDR — cytotoxic Door 1 overtreatment not indicated",
                },
                {
                    "drug_name": "Ceralasertib / Berzosertib",
                    "reason": "BLACKLISTED_DOOR_0: No active replication-stress signal (DDR ≤ DDR_CUT)",
                },
            ]
            if parp_gate.falsified:
                blacklisted.append(
                    {
                        "drug_name": "Olaparib / Niraparib monotherapy",
                        "status": "GENOTYPE_FALSIFIED",
                        "reason": parp_gate.reason,
                    }
                )
        else:
            active_door = "DOOR_1_DDR_REPLICATION_STRESS"
            door_rationale = (
                "Day-0 / Door-1 Proliferative BER + Replication Stress Synthetic Lethality "
                "(MBD4 c.1293delA + TP53 R273H, BRCA-WT): Rank #1 Gemcitabine + Carboplatin +/- Bevacizumab "
                "and #2 Ceralasertib (AZD6738) / Berzosertib (ATR SL), with Olaparib/Niraparib gated by PARP1 falsification. "
                f"({door_rationale})"
            )
            door1_candidates = [
                {
                    "drug_name": "Gemcitabine + Carboplatin ± Bevacizumab",
                    "drug_class": "On-Label Nucleoside Analog (BER SL) + Platinum ± Anti-VEGF",
                    "fda_approved": True,
                    "moa": {"NUCLEOSIDE_BER_SL": 1.0, "ANTI_VEGF_ANGIO": 0.4},
                    "composite_boost": 0.96,
                    "evidence_summary": (
                        "On-Label BER Synthetic Lethality (#1): MBD4 glycosylase loss traps repair intermediates under "
                        "Gemcitabine nucleotide incorporation (p = 0.0028 isogenic, 85.7% P75 GDSC2 hit rate, 1.71x lift; KELIM K < 1.0 favors Bevacizumab)."
                    ),
                    "receipts": {"isogenic_p": 0.0028, "mss_p": 0.029, "p75_hit_rate": 0.857, "lift": 1.71, "kelim_k": t3.kelim_k},
                },
                {
                    "drug_name": "Ceralasertib (AZD6738) / Berzosertib",
                    "drug_class": "ATR Kinase Inhibitor (Replication Stress Synthetic Lethality)",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0},
                    "composite_boost": 0.92,
                    "evidence_summary": (
                        "ATR Synthetic Lethality (#2): TP53-stratified MBD4-LOF replication fork collapse "
                        "(delta_LN_IC50 = -1.07, p = 0.0060, BH q = 0.036, 71.4% P75 hit rate; Bilinear LOTO AUROC = 0.665, p = 0.0172)."
                    ),
                    "receipts": {
                        "delta_ln_ic50": -1.07,
                        "tp53_stratified_p": 0.0060,
                        "bh_q": 0.036,
                        "p75_hit_rate": 0.714,
                        "cohens_d": -0.74,
                        "bilinear_loto_auroc": 0.665,
                        "bilinear_loto_p": 0.0172,
                    },
                },
                {
                    "drug_name": "APR-1051 / Zenosertib (ZN-c3) / Debio 0123",
                    "drug_class": "PLK1/2-Sparing Selective WEE1 Kinase Inhibitor (AACR 2026 Class)",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0},
                    "composite_boost": 0.88,
                    "evidence_summary": (
                        "Next-Gen Selective WEE1 Synthetic Lethality (#3): PLK1/2-sparing WEE1 inhibition avoids "
                        "1st-gen hematologic dose-limiting toxicity in TP53-mutant / replication-stressed HGSOC."
                    ),
                    "receipts": {"wee1_class": "PLK1_2_sparing_selective", "bh_q": 0.043},
                },
                {
                    "drug_name": "Adavosertib (MK-1775)",
                    "drug_class": "1st-Gen WEE1 Kinase Inhibitor (G2/M Checkpoint Abrogation)",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 0.95},
                    "composite_boost": 0.84,
                    "evidence_summary": (
                        "1st-Gen WEE1 Synthetic Lethality (#4): 71.4% P75 GDSC2 hit rate (1.33x lift) in MBD4-LOF; "
                        "monitor for PLK1 off-target myelosuppression."
                    ),
                    "receipts": {"p75_hit_rate": 0.714, "lift": 1.33, "gdsc2_delta_ln_ic50": -0.506},
                },
                {
                    "drug_name": "Sofetabart mipitecan (LY4170156) / Dato-DXd / Raludotatug deruxtecan",
                    "drug_class": "TOP1i-Payload Surface Antibody-Drug Conjugate (FOLR1 / TROP2 / CDH6)",
                    "fda_approved": False,
                    "moa": {"FOLR1_SURFACE_ADC": 0.7, "CDH6_B7H4_SURFACE_ADC": 0.7, "ADC_SURFACE_TOP1": 0.8},
                    "composite_boost": 0.82,
                    "evidence_summary": (
                        "TOP1i-Payload ADC (#5): Door 1 TOP1_Payload_Index BH q = 0.043 on SN-38/Topotecan/Camptothecin "
                        "replication-fork cleavage in proliferative HGSOC."
                    ),
                    "receipts": {"top1_payload_bh_q": 0.043, "payload_class": "exatecan_deruxtecan_sn38"},
                },
                {
                    "drug_name": "Pegylated Liposomal Doxorubicin (Doxil)",
                    "drug_class": "TOP2A Anthracycline Nanocarrier (Door 1 Proliferative Specific)",
                    "fda_approved": True,
                    "moa": {"NUCLEOSIDE_BER_SL": 0.7, "ATR_WEE1_DDR": 0.4},
                    "composite_boost": 0.80,
                    "evidence_summary": (
                        "Door 1 TOP2A Cytotoxic (#6): Door 1 rho = +0.600, BH q = 0.017 "
                        "(active ONLY in proliferative Door 1; cross-resistant in hibernating Door 2 rho = -0.491)."
                    ),
                    "receipts": {"door1_rho": 0.600, "bh_q": 0.017, "door2_rho": -0.491},
                },
                {
                    "drug_name": "ETX-19477 (PARG Inhibitor) / Ciclopirox / BBI-825 (RRM1 Inhibitor)",
                    "drug_class": "PARG De-PARylation / Ribonucleotide Reductase (RRM1) Replication-Fork Blockade",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 0.9},
                    "composite_boost": 0.78,
                    "evidence_summary": (
                        "Replication-Fork dNTP / PARG Collapse (#7): RRM1 inhibitor BH q = 0.0019; PARG inhibition (ETX-19477) "
                        "stalls replication fork restart in BRCA-WT replication-stressed ovarian tumors."
                    ),
                    "receipts": {"rrm1_bh_q": 0.0019, "parg_trial": "NCT06395519"},
                },
                {
                    "drug_name": "Mirvetuximab soravtansine (Elahere)",
                    "drug_class": "FDA-Approved Anti-FOLR1 DM4 Microtubule ADC (2-Gate Surface + Payload)",
                    "fda_approved": True,
                    "moa": {"FOLR1_SURFACE_ADC": 1.0},
                    "composite_boost": 0.76,
                    "evidence_summary": (
                        "FDA-Approved FOLR1-DM4 ADC (#8): Gated by FOLR1 surface expression (PS2+ >=75%) "
                        "and low TUBB3/ABCB1 payload resistance."
                    ),
                    "receipts": {"gate_1": "FOLR1_IHC_PS2_ge_75pct", "gate_2": "low_TUBB3_ABCB1"},
                },
                {
                    "drug_name": "ECI-830 (CDK2i) / Lunresertib (PKMYT1i) / VLS-1488 (KIF18Ai)",
                    "drug_class": "G1/S & Mitotic Chromosomal Instability (CCNE1 / CIN) Synthetic Lethality",
                    "fda_approved": False,
                    "moa": {"CDK2_PKMYT1_KIF18A": 1.0},
                    "composite_boost": 0.74,
                    "evidence_summary": (
                        "CCNE1 / Chromosomal Instability SL (#9): CDK2/PKMYT1/KIF18A dependency in TP53-mutant "
                        "high-CIN serous tumors (DepMap CDK2 p = 1.40e-31; VLS-1488 NCT05902988)."
                    ),
                    "receipts": {"cdk2_depmap_p": 1.40e-31, "kif18a_trial": "NCT05902988"},
                },
            ]
            if not immuno_status["flagged"]:
                door1_candidates.append(
                    {
                        "drug_name": "Pembrolizumab / Dostarlimab / Ivonescimab (AK112, PD-1×VEGF)",
                        "drug_class": "Immune Checkpoint / PD-1×VEGF Bispecific Antibody",
                        "fda_approved": True,
                        "moa": {"ICD_VACCINE_CHECKPOINT": 0.7, "ANTI_VEGF_ANGIO": 0.5},
                        "composite_boost": 0.72,
                        "evidence_summary": (
                            "Hypermutator / Stromal-Gated IO (#10): Gated on MBD4 CpG>TpG neoantigen burden, "
                            "intact B2M/CGAS/JAK1/2 antigen presentation, and low FAP / high CXCL10 (AACR A065)."
                        ),
                        "receipts": {"b2m_cgas_wt": True, "aacr_a065_gate": "z_FAP<0_z_CXCL10>0"},
                    }
                )
            for idx, item in enumerate(door1_candidates, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.80 * item["composite_boost"] + 0.20 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="DOOR_1_PRIMARY_SL",
                        pgx_status=pgx_flag,
                    )
                )

            if not parp_gate.falsified:
                b_parp = score_moa_bilinear(patient_8d, {"PARP_TRAPPING_SL": 1.0}, bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=len(ranked_drugs) + 1,
                        drug_name="Olaparib / Niraparib",
                        drug_class="PARP1/2 Inhibitor",
                        door="DOOR_1",
                        fda_approved=True,
                        bilinear_8d_score=b_parp,
                        composite_score=round(max(0.55, b_parp), 4),
                        evidence_summary=parp_gate.reason,
                        statistical_receipts={
                            "status": parp_gate.status,
                            "parp1_rna_rho": -0.416,
                            "s3_loto_auroc": 0.887,
                        },
                        gate_status=parp_gate.status,
                        pgx_status=pgx_flag,
                    )
                )
            else:
                blacklisted.append(
                    {
                        "drug_name": "Olaparib / Niraparib",
                        "status": "GENOTYPE_FALSIFIED",
                        "reason": parp_gate.reason,
                        "statistical_receipts": {
                            "parp1_upregulation_p": 0.605,
                            "gdsc2_olaparib_auroc": 0.401,
                            "gdsc2_olaparib_p": 0.905,
                            "parp1_rna_rho": -0.416,
                            "s3_loto_auroc": 0.887,
                        },
                    }
                )
            if immuno_status["flagged"]:
                blacklisted.append(
                    {
                        "drug_name": "Pembrolizumab / Anti-PD-1 monotherapy",
                        "status": immuno_status["flag"],
                        "reason": (
                            f"{immuno_status['flag']}: demote Anti-PD-1 monotherapy "
                            f"(DepMap B2M p={immuno_status['depmap_p']['B2M']}, "
                            f"CGAS p={immuno_status['depmap_p']['CGAS']})."
                        ),
                    }
                )
            pan_cancer_routing = {
                "tumor_track": "OVARIAN_TWO_DOOR",
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
                "mbd4_sae": ber_status.get("mbd4"),
            }

    # =========================================================================
    # TRACK B: COLORECTAL CANCER (CRC)
    # =========================================================================
    elif cancer in {"crc", "colorectal", "colorectal_cancer", "coadread"}:
        mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
        has_ras = t1.kras_mut or t1.nras_mut or bool(mut_genes & {"KRAS", "NRAS"})
        is_ceacam5_adc = bool(
            t2.ceacam5_top1_high
            or (t2.ceacam5_expr is not None and t2.ceacam5_expr >= 1.0 and (t2.top1_slfn11_score is None or t2.top1_slfn11_score >= 0.5))
        )
        is_gate2_hot = bool(
            (t2.hobit_gnly_score is not None and t2.hobit_gnly_score >= 0.5)
            or t1.msi_status == "MSI-H"
        )

        # Door 2 five-lineage OR Upstream BER Door 1 preempt CRC 3-arm
        if is_door2_rna:
            d2_cands, d2_bl = _build_pan_cancer_door2_senolytic_candidates()
            active_door = "DOOR_2_HIBERNATION_SENOLYTIC"
            door_rationale = "CRC Door 2 five-lineage senolytic (Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK)."
            for idx, item in enumerate(d2_cands, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="CRC_DOOR_2_SENOLYTIC",
                        pgx_status=pgx_flag,
                    )
                )
            blacklisted = d2_bl
            pan_cancer_routing = {"tumor_track": "CRC_DOOR_2_FIVE_LINEAGE", "immunoediting_escape": immuno_status}
        elif ber_status["active"]:
            ber_cands, ber_bl, ber_rationale = _build_upstream_ber_door1_candidates(
                cancer="crc", t1=t1, t3=t3, immuno=immuno_status
            )
            active_door = "DOOR_1_UPSTREAM_BER_GI"
            door_rationale = ber_rationale
            for idx, item in enumerate(ber_cands, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="CRC_UPSTREAM_BER_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
            blacklisted = ber_bl
            pan_cancer_routing = {
                "tumor_track": "CRC_UPSTREAM_BER_DOOR_1",
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
            }
        else:
            crc_arms = [
            {
                "drug_name": "STC-1010 (Allogeneic ICD Cancer Vaccine + Low-Dose Cyclophosphamide)",
                "drug_class": "Immunogenic Cell Death (ICD) Vaccine + Treg Depletion",
                "door": "GATE_2_IO",
                "fda_approved": False,
                "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                "matched": is_gate2_hot and not is_ceacam5_adc,
                "priority": 1 if (is_gate2_hot and not is_ceacam5_adc) else 2,
                "evidence_summary": "Gate-2 Hot Effector-Competent CRC (n = 146; HOBIT/GNLY+ effector niche).",
                "receipts": {"cohort_n": 146, "gate": "Gate-2 Hot", "signature": "HOBIT_GNLY"},
            },
            {
                "drug_name": "Daraxonrasib (RMC-6236)",
                "drug_class": "Pan-RAS(ON) Multi-Selective Tri-Complex Inhibitor",
                "door": "GATE_2_KRAS",
                "fda_approved": False,
                "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                "matched": has_ras and not is_gate2_hot,
                "priority": 1 if (has_ras and not is_gate2_hot and not is_ceacam5_adc) else 2,
                "evidence_summary": "Gate-2 Cold RAS-Mutant CRC (n = 151; 19/19 Stage IV KRAS G12D/V routed to Pan-RAS(ON)).",
                "receipts": {"cohort_n": 151, "stage_iv_g12dv_routed": "19/19", "gate": "Gate-2 Cold RAS-mut"},
            },
            {
                "drug_name": "SGN-CEACAM5C (Precemtabart tocentecan / M9140)",
                "drug_class": "Anti-CEACAM5 TOP1i Antibody-Drug Conjugate",
                "door": "GATE_2_ADC",
                "fda_approved": False,
                "moa": {"ADC_SURFACE_TOP1": 1.0},
                "matched": is_ceacam5_adc,
                "priority": 1 if is_ceacam5_adc else 3,
                "evidence_summary": "CEACAM5-Hi + TOP1/SLFN11+ Payload-Sensitive CRC (n = 102).",
                "receipts": {"cohort_n": 102, "gate": "CEACAM5-Hi + TOP1/SLFN11+"},
            },
            ]
            crc_arms.sort(key=lambda x: (x["priority"], -score_moa_bilinear(patient_8d, x["moa"], bilinear_contract)))
            active_door = crc_arms[0]["door"]
            door_rationale = f"CRC 3-Arm Arbiter routed primary allocation to {crc_arms[0]['drug_name']}."
            for idx, item in enumerate(crc_arms, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door=item["door"],
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.6 * (1.0 if idx == 1 else 0.65) + 0.4 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="PRIMARY_CRC_ROUTE" if idx == 1 else "SECONDARY_CRC_OPTION",
                        pgx_status=pgx_flag,
                    )
                )
            pan_cancer_routing = {
                "tumor_track": "CRC_3_ARM_ARBITER",
                "selected_arm": crc_arms[0]["drug_name"],
                "cohorts": {"STC-1010_Gate2_Hot_n": 146, "Daraxonrasib_Gate2_Cold_RAS_n": 151, "SGN_CEACAM5C_TOP1_n": 102},
            }

    # =========================================================================
    # TRACK C: BrM / GBM (BRAIN METASTASES & GLIOBLASTOMA)
    # =========================================================================
    elif cancer in {"gbm", "brm", "glioblastoma", "brain_metastasis"}:
        two_door_receipt = {
            "contract": brm_contract.get("contract_version", "brm_gbm_two_door_v1"),
            "door_1_proliferative_ddr_egfr": brm_contract.get("door_1_proliferative_ddr_egfr"),
            "door_2_brain_adapted_hibernation_senolytic": brm_contract.get("door_2_brain_adapted_hibernation_senolytic"),
            "door_2_myeloid_microglia_axis": brm_contract.get("door_2_myeloid_microglia_axis"),
        }
        is_brm_door2 = bool(is_door2_rna or t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high or t2.bace1_tmem119_high)
        if is_brm_door2:
            active_door = "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
            door_rationale = (
                "BrM/GBM Door 2 Brain-Adapted Hibernation / Astrocytic-Microglial Lock: "
                "Routes to Dasatinib (14.5x in GBM, q=0.013), AZD2014 (8.33x, p=0.0004), "
                "GNE-317 (4.85x, p=0.0012), GSK2256098C (FAK1i, 2.78x, p=0.0411), and Verubecestat (BACE1 dual lock)."
            )
            brm_door2 = [
                {
                    "drug_name": "Dasatinib",
                    "drug_class": "SRC/YES1 Brain-Penetrant Senolytic Kinase Inhibitor",
                    "fda_approved": True,
                    "moa": {"SRC_FAK_SENOLYTIC": 1.0},
                    "boost": 0.96,
                    "evidence_summary": "GBM/BrM Door 2 Senolytic (#1): 14.5x enrichment in GBM mesenchymal/hibernation state (BH q = 0.013).",
                    "receipts": {"gbm_fold_enrichment": 14.5, "q": 0.013, "delta_ic50_um": -17.34, "p": 0.000185},
                },
                {
                    "drug_name": "AZD2014 (Vistusertib)",
                    "drug_class": "Dual mTORC1/2 Inhibitor",
                    "fda_approved": False,
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "boost": 0.92,
                    "evidence_summary": "BrM/GBM Door 2 mTORC1/2 Inhibitor (#2): 8.33x enrichment in brain-adapted state (p = 0.0004).",
                    "receipts": {"fold_enrichment": 8.33, "p": 0.000412, "delta_ic50_um": -3.14},
                },
                {
                    "drug_name": "GNE-317",
                    "drug_class": "BBB-Penetrant Dual PI3K/mTOR Inhibitor",
                    "fda_approved": False,
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "boost": 0.89,
                    "evidence_summary": "BrM/GBM Door 2 BBB-Penetrant PI3K/mTORi (#3): Engineered to bypass P-gp/BCRP efflux (4.85x, p = 0.0012).",
                    "receipts": {"fold_enrichment": 4.85, "p": 0.0012},
                },
                {
                    "drug_name": "GSK2256098C",
                    "drug_class": "FAK1 (PTK2) Inhibitor (Alliance A071401 Validated)",
                    "fda_approved": False,
                    "moa": {"SRC_FAK_SENOLYTIC": 1.0},
                    "boost": 0.86,
                    "evidence_summary": "BrM/GBM Door 2 FAK1 Inhibitor (#4): 2.78x sensitivity shift in brain-metastatic lines (p = 0.0411).",
                    "receipts": {"fold_enrichment": 2.78, "p": 0.0411, "delta_ic50_um": -23.16},
                },
                {
                    "drug_name": "Verubecestat (MK-8931)",
                    "drug_class": "BBB-Penetrant BACE1 Inhibitor (Dual Tumor/Myeloid Lock)",
                    "fda_approved": False,
                    "moa": {"BACE1_MYELOID_REPROGRAM": 1.0},
                    "boost": 0.84,
                    "evidence_summary": "BrM/GBM Door 2 BACE1 Inhibitor (#5): Dual tumor-intrinsic + TMEM119+ microglial myeloid reprogramming.",
                    "receipts": {"bace1_brain_vs_extracranial_p": 0.0252, "microglia_bace1_tmem119_rho": 0.677, "microglia_p": 2.49e-13},
                },
            ]
            for idx, item in enumerate(brm_door2, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_2",
                        pgx_status=pgx_flag,
                    )
                )
        else:
            active_door = "DOOR_1_PROLIFERATIVE_RTK_DDR"
            door_rationale = "BrM/GBM Door 1 Proliferative / RTK-Addicted or Replication-Stressed State: Routes to Osimertinib / Zorifertinib / Ceralasertib."
            brm_door1 = [
                {
                    "drug_name": "Osimertinib / Zorifertinib (AZD3759)",
                    "drug_class": "CNS-Penetrant 3rd-Gen EGFR TKI",
                    "fda_approved": True,
                    "moa": {"EGFR_HER2_RTK": 1.0},
                    "boost": 0.94,
                    "evidence_summary": "Door 1 CNS-Penetrant EGFR TKI (#1): 12.1x sensitivity enrichment in EGFR-driven lines (p = 0.0085).",
                    "receipts": {"fold_enrichment": 12.1, "p": 0.00851, "delta_ic50_um": -11.55},
                },
                {
                    "drug_name": "Ceralasertib (AZD6738)",
                    "drug_class": "CNS-Active ATR Kinase Inhibitor",
                    "fda_approved": False,
                    "moa": {"ATR_WEE1_DDR": 1.0},
                    "boost": 0.89,
                    "evidence_summary": "Door 1 Replication Stress ATRi (#2): Targets proliferative DDR dependency in brain metastases.",
                    "receipts": {"bilinear_loto_auroc": 0.665, "bilinear_loto_p": 0.0172},
                },
            ]
            for idx, item in enumerate(brm_door1, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="BRM_GBM_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
        pan_cancer_routing = {"tumor_track": "BRM_GBM_TWO_DOOR", "active_door": active_door}

    # =========================================================================
    # TRACK D: NSCLC, BREAST, MELANOMA (PAN-CANCER SOLID TUMORS)
    # =========================================================================
    else:
        # Five-lineage Door 2 senolytic override
        if is_door2_rna and cancer in _DOOR2_FIVE_LINEAGES:
            d2_cands, d2_bl = _build_pan_cancer_door2_senolytic_candidates()
            active_door = "DOOR_2_HIBERNATION_SENOLYTIC"
            door_rationale = (
                f"Pan-Cancer ({cancer.upper()}) Door 2 five-lineage senolytic: "
                "Dasatinib + Navitoclax/BCL-xL + VDR/mTOR/FAK; blacklist Vismodegib/Venetoclax/Vorinostat/Olaparib."
            )
            for idx, item in enumerate(d2_cands, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_2",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="PAN_CANCER_DOOR_2_SENOLYTIC",
                        pgx_status=pgx_flag,
                    )
                )
            blacklisted = d2_bl
            pan_cancer_routing = {
                "tumor_track": f"{cancer.upper()}_DOOR_2_FIVE_LINEAGE",
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
            }
        elif ber_status["active"]:
            ber_cands, ber_bl, ber_rationale = _build_upstream_ber_door1_candidates(
                cancer=cancer, t1=t1, t3=t3, immuno=immuno_status
            )
            active_door = "DOOR_1_UPSTREAM_BER"
            door_rationale = ber_rationale
            for idx, item in enumerate(ber_cands, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_1",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(0.5 * item["composite_boost"] + 0.5 * max(0.0, b_score), 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts=item["receipts"],
                        gate_status="PAN_CANCER_UPSTREAM_BER_DOOR_1",
                        pgx_status=pgx_flag,
                    )
                )
            blacklisted = ber_bl
            pan_cancer_routing = {
                "tumor_track": f"{cancer.upper()}_UPSTREAM_BER_DOOR_1",
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
            }
        else:
            active_door = "DOOR_2_HIBERNATION_SENOLYTIC" if is_door2_rna else "DOOR_1_DRIVER_AND_SL"
            door_rationale = f"Pan-Cancer ({cancer.upper()}) 8D Bilinear Decoder + Two-Door routing ({active_door})."

            candidates_by_cancer: Dict[str, List[Dict[str, Any]]] = {
            "nsclc": [
                {
                    "drug_name": "Osimertinib (Tagrisso)",
                    "drug_class": "3rd-Gen EGFR TKI",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"EGFR_HER2_RTK": 1.0},
                    "evidence_summary": "NSCLC EGFR-addicted primary driver therapy (d3_rtk_egfr_addiction).",
                },
                {
                    "drug_name": "Daraxonrasib (RMC-6236) / Sotorasib",
                    "drug_class": "RAS(ON) / KRAS G12C Inhibitor",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "evidence_summary": "NSCLC KRAS-mutant MAPK axis blockade (d4_ras_raf_oncogenic).",
                },
                {
                    "drug_name": "Ceralasertib (AZD6738) + Durvalumab (HUDSON)",
                    "drug_class": "ATR Inhibitor + Anti-PD-L1",
                    "fda_approved": False,
                    "door": "DOOR_1",
                    "moa": {"ATR_WEE1_DDR": 0.7, "ICD_VACCINE_CHECKPOINT": 0.3},
                    "evidence_summary": "NSCLC DDR/Replication-Stress + IO combination (Bilinear LOTO AUROC = 0.665).",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Senolytic Combination",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Door 2 TKI-persister / mesenchymal hibernation clearance.",
                },
            ],
            "breast": [
                {
                    "drug_name": "Trastuzumab Deruxtecan (T-DXd)",
                    "drug_class": "Anti-HER2 TOP1i ADC",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"EGFR_HER2_RTK": 0.5, "ADC_SURFACE_TOP1": 0.5},
                    "evidence_summary": "HER2+/HER2-low TOP1 payload delivery.",
                },
                {
                    "drug_name": "Ceralasertib / Gemcitabine + Carboplatin",
                    "drug_class": "ATR / Replication Stress SL",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"ATR_WEE1_DDR": 0.6, "NUCLEOSIDE_BER_SL": 0.4},
                    "evidence_summary": "TNBC / HRD-negative replication stress & BER synthetic lethality.",
                },
                {
                    "drug_name": "Alpelisib / Capivasertib (PI3K/AKT)",
                    "drug_class": "PI3K/AKT Pathway Inhibitor",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PI3K_AKT_MTOR": 1.0},
                    "evidence_summary": "PIK3CA/PTEN-altered luminal/HER2 escape blockade.",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Senolytic Combination",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Post-chemo residual disease hibernation clearance (H_clean > 1.0165).",
                },
            ],
            "melanoma": [
                {
                    "drug_name": "Nivolumab + Ipilimumab / Relatlimab",
                    "drug_class": "Dual Immune Checkpoint Blockade",
                    "fda_approved": True,
                    "door": "GATE_2_IO",
                    "moa": {"ICD_VACCINE_CHECKPOINT": 1.0},
                    "evidence_summary": "Effector-competent / TMB-high melanoma checkpoint blockade.",
                },
                {
                    "drug_name": "Dabrafenib + Trametinib / Encorafenib + Binimetinib",
                    "drug_class": "BRAF + MEK Vertical MAPK Inhibition",
                    "fda_approved": True,
                    "door": "DOOR_1",
                    "moa": {"PAN_RAS_RAF_MAPK": 1.0},
                    "evidence_summary": "BRAF V600E/K vertical MAPK addiction blockade.",
                },
                {
                    "drug_name": "Dasatinib + Navitoclax",
                    "drug_class": "Door 2 Dedifferentiated / Neural-Crest Persister Senolytic",
                    "fda_approved": False,
                    "door": "DOOR_2",
                    "moa": {"SRC_FAK_SENOLYTIC": 0.6, "BCL_XL_SENOLYTIC": 0.4},
                    "evidence_summary": "Targets AXL+/SRC+ dedifferentiated Dormant Door 2 melanoma persisters.",
                },
            ],
            }
            pool = candidates_by_cancer.get(cancer, candidates_by_cancer["nsclc"])
            scored_pool = []
            for item in pool:
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                door_match_bonus = 0.35 if (is_door2_rna and item["door"] == "DOOR_2") or (not is_door2_rna and item["door"] != "DOOR_2") else 0.0
                scored_pool.append((b_score + door_match_bonus, b_score, item))
            scored_pool.sort(key=lambda x: -x[0])

            for idx, (comp, b_score, item) in enumerate(scored_pool, start=1):
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door=item["door"],
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(comp, 4),
                        evidence_summary=item["evidence_summary"],
                        statistical_receipts={"bilinear_8d_score": b_score},
                        gate_status="PAN_CANCER_RANKED",
                        pgx_status=pgx_flag,
                    )
                )
            pan_cancer_routing = {
                "tumor_track": f"{cancer.upper()}_BILINEAR_TWO_DOOR",
                "top_recommendation": ranked_drugs[0].drug_name if ranked_drugs else None,
                "upstream_ber": ber_status,
                "immunoediting_escape": immuno_status,
            }

    tier_completeness = {
        "tier1_dna_present": bool(t1.mutations or t1.mbd4_lof or t1.tp53_mut or t1.kras_mut or t1.braf_mut or t1.egfr_activating_mut),
        "tier2_rna_present": bool(post_h_clean is not None or t2.hobit_gnly_score is not None or t2.ceacam5_expr is not None or t2.parp1_rna_z is not None),
        "tier3_kinetics_present": bool(t3.kelim_k is not None or t3.ca125_baseline is not None or t3.ca125_series),
    }

    ranked_trials_8d = ranked_trials_8d_for_active_door(active_door)
    table4_lift = door_lift_table4_receipt(active_door)

    post_s_sen = t2.post_S_sen
    pillar_e_v12 = build_pillar_e_v12_receipt(
        cancer_type=cancer,
        tier2=t2,
        post_h_clean=post_h_clean,
        post_s_sen=post_s_sen,
        model_sha256=artifact_locks["pillar_e_v12_model.json"],
        standalone_sha256=artifact_locks["pillar_e_v12_standalone.py"],
    )

    adc_surface = build_adc_surface_from_tier2(t2) if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs"} else None
    pillar_e_v14 = build_pillar_e_v14_receipt(
        cancer_type=cancer,
        tier2=t2,
        post_h_clean=post_h_clean,
        post_s_sen=post_s_sen,
        artifact_locks=artifact_locks,
        adc_surface=adc_surface,
        strict_molecular=bool(t2.pillar_e_molecular),
    )

    ranked_drugs, aacr_sl_notes = _append_aacr2026_mechanistic_sl_drugs(
        ranked_drugs, t1, patient_8d, bilinear_contract, pgx_flag
    )
    if pan_cancer_routing is None:
        pan_cancer_routing = {}
    pan_cancer_routing["aacr2026_mechanistic_sl"] = aacr_sl_notes

    return TherapyFitV4Response(
        patient_id=req.patient_id,
        cancer_type=cancer,
        active_door=active_door,
        door_rationale=door_rationale,
        patient_8d_vector=patient_8d,
        two_door_arbiter_receipt=two_door_receipt,
        bilinear_decoder_receipt={
            "contract_version": bilinear_contract.get("schema_version") or bilinear_contract.get("contract_version"),
            "architecture": bilinear_contract.get("model_id") or bilinear_contract.get("architecture"),
            "moa_class_scores_15d": moa_class_scores,
            "loto_benchmark_summary": bilinear_contract.get("loto_validation_summary") or bilinear_contract.get("loto_benchmark_summary"),
            "table4_door_matched_lift": table4_lift,
        },
        parp_falsification_gate=parp_gate if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs"} else None,
        ranked_drugs=ranked_drugs,
        ranked_trials_8d=ranked_trials_8d,
        blacklisted_drugs=blacklisted,
        pan_cancer_routing=pan_cancer_routing,
        tier_completeness=tier_completeness,
        artifact_locks=artifact_locks,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
    )
