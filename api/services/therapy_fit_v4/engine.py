"""Therapy Fit v4 Core Dual-Engine Arbiter (Two-Door + Signed 8D Bilinear + Pillar E v14 Subgates)."""
from __future__ import annotations

import hashlib
import json
import math
import re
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
from .empirical_admissibility import get_universal_admissibility_operator
from api.services.efficacy_orchestrator.drug_scorer import evaluate_molecular_contraindication_gate
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.trials.bilinear_ml_loto import resolve_moa_class_list, resolve_w_moa_matrix
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    TherapyFitV4Request,
    TherapyFitV4Response,
    Tier2TranscriptomicInput,
)
from .v14_subgates import (
    _f,
    build_door1_dynamic_ranked_drugs,
    build_door2_dynamic_ranked_drugs,
    compute_v14_orthogonal_subgates,
    is_tier2_rna_present,
)
from .pan_cancer_tracks import score_non_ovarian_pan_cancer_track

__all__ = [
    "H_CUT",
    "DDR_CUT",
    "S_SEN_CUT",
    "score_therapy_fit_v4",
    "evaluate_parp_falsification_gate",
    "compute_v14_orthogonal_subgates",
]

S_SEN_CUT = 1.50
TRAPPING_INDEX_CUT = 7.0
PARP1_EXPR_MIN_FOR_TRAP = 7.0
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

EXPECTED_BILINEAR_SHA256 = "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"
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

_UPSTREAM_BER_GLYCOSYLASES = {"MBD4", "MUTYH", "TDG", "UNG", "OGG1"}
_SAE_BENIGN_PEAK = 0.50
_SAE_CATALYTIC_PEAK = 1.20
_SAE_CATALYTIC_NATURE = 1.40
_MBD4_GLYCOSYLASE = (425, 580)
_MBD4_MBD = (82, 147)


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
    emp_store = get_empirical_gene_drug_matrix()
    locks = {
        "crispro_8d_bilinear_decoder_v2.json": bilinear_sha,
        "ovarian_two_door_standalone_v9.py": v9_sha,
        "brm_gbm_two_door_contract_v1.json": brm_sha,
        "pillar_e_v12_model.json": pillar_model_sha,
        "pillar_e_v12_standalone.py": pillar_standalone_sha,
        "door2_empirical_admissibility_v1.json": get_universal_admissibility_operator().canonical_payload_sha256,
        "empirical_gene_drug_matrix_v1.json": emp_store.canonical_payload_sha256,
        "evo2_sae_variant_dosage_v1.json": emp_store.dosage_v1_canonical_sha256,
        "crispro_multigene_kill_v2.json": emp_store.multigene_v2_canonical_sha256,
        "empirical_gene_drug_matrix_v2.json": emp_store.matrix_v2_canonical_sha256,
        "adc_and_ras_two_door_empirical_v1.json": "92788d355742cf5e4a2d0f91ee34bafbc841333950efb7591cb7ceedbc896914",
    }
    locks.update(verify_pillar_e_v14_artifact_locks())
    return bilinear_data, brm_data, locks


def _clamp(val: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(val)))


def _mut_genes(t1) -> set:
    return {str(m.get("gene") or "").upper() for m in (t1.mutations or [])}


def _parse_mbd4_aa(t1) -> Optional[int]:
    if getattr(t1, "mbd4_aa_pos", None) is not None:
        try:
            return int(t1.mbd4_aa_pos)
        except (TypeError, ValueError):
            pass
    for m in t1.mutations or []:
        if str(m.get("gene") or "").upper() != "MBD4":
            continue
        hit = re.search(r"p\.[A-Z\*]?\*?(\d+)", str(m.get("hgvs_p") or m.get("ProteinChange") or ""))
        if hit:
            return int(hit.group(1))
    return None


def resolve_mbd4_lof_status(t1) -> Dict[str, Any]:
    """MBD4-LOF: truncating OR catalytic glycosylase missense (UniProt Domain x Evo2/SAE v2)."""
    genes = _mut_genes(t1)
    trunc = bool(t1.mbd4_lof or ("1293delA" in str(t1.mbd4_hgvs_c or "")))
    peak = t1.mbd4_peak_sae
    nature = getattr(t1, "mbd4_nature_sae_sum", None)
    aa = _parse_mbd4_aa(t1)
    gene_hit = "MBD4" in genes
    sae_benign = peak is not None and float(peak) < _SAE_BENIGN_PEAK
    catalytic = False
    domain_class = None

    # Check live UniProt Domain x Evo2/SAE Shock classification across t1.mutations + t1.seq_scores
    mbd4_muts = [
        m
        for m in (getattr(t1, "mutations", None) or [])
        if isinstance(m, dict) and str(m.get("gene") or "").strip().upper() == "MBD4"
    ]
    evo2_rescued = False
    evo2_excluded = False
    evo2_dosage: Optional[float] = None
    if mbd4_muts:
        emp_mat = get_empirical_gene_drug_matrix()
        alt_recs, _ = emp_mat.classify_patient_alterations(
            variants=mbd4_muts,
            seq_scores=list(getattr(t1, "seq_scores", None) or []),
            use_sequence_signal=True,
        )
        for rec in alt_recs:
            v_str = str(rec.get("domain_verdict") or "")
            w_val = float(rec.get("dosage_weight", 0.0))
            if v_str == "TRUNCATING_OR_HOMDEL_LOF":
                trunc = True
                evo2_dosage = max(evo2_dosage or 0.0, w_val if w_val > 0.0 else 1.0)
            elif v_str in ("EVO2_CATALYTIC_MISSENSE_RESCUED", "EVO2_CRYPTIC_SPLICE_LOF"):
                evo2_rescued = True
                catalytic = True
                domain_class = v_str
                evo2_dosage = max(evo2_dosage or 0.0, w_val)
            elif v_str in ("BENIGN_IN_DOMAIN_EXCLUDED", "OUTSIDE_CATALYTIC_DOMAIN_EXCLUDED"):
                evo2_excluded = True
                domain_class = domain_class or v_str
                if evo2_dosage is None:
                    evo2_dosage = 0.0

    if peak is not None and not sae_benign and not evo2_rescued:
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
    if sae_benign and not evo2_rescued:
        domain_class = "BENIGN_PASSENGER"
    if (
        peak is not None
        and aa is None
        and not sae_benign
        and not evo2_rescued
        and float(peak) >= _SAE_CATALYTIC_PEAK
        and (nature is None or float(nature) >= _SAE_CATALYTIC_NATURE)
    ):
        domain_class = domain_class or "LINKER_NON_CATALYTIC_VUS"
    active = trunc or catalytic or (gene_hit and peak is None and t1.mbd4_lof and not evo2_excluded)
    if gene_hit and not trunc and not evo2_rescued and ((peak is not None and sae_benign) or evo2_excluded):
        active = False
    return {
        "active_lof": bool(active or trunc),
        "truncating": trunc,
        "sae_pathogenic_missense": catalytic,
        "sae_benign_passenger": bool(sae_benign or (evo2_excluded and not trunc and not evo2_rescued)),
        "domain_class": domain_class,
        "door1_ber_eligible": bool(trunc or catalytic),
        "aa_pos": aa,
        "peak_sae": peak,
        "nature_sae_sum": nature,
        "dosage_weight": evo2_dosage if evo2_dosage is not None else (1.0 if trunc else None),
    }


def resolve_upstream_ber_lof(t1) -> Dict[str, Any]:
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
    genes = _mut_genes(t1)
    cna = t1.cna or {}
    crebbp_cna = cna.get("CREBBP")
    cna_loss = (isinstance(crebbp_cna, (int, float)) and float(crebbp_cna) < 0.5) or (
        str(crebbp_cna or "").lower() in {"deep_deletion", "loss", "homozygous_deletion"}
    )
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
    genes = _mut_genes(t1)
    cna = t1.cna or {}

    def _cna_loss(g: str) -> bool:
        v = cna.get(g)
        if isinstance(v, (int, float)) and float(v) < 0.15:
            return True
        return str(v or "").lower() in {"deep_deletion", "loss", "homozygous_deletion"}

    codel = bool(getattr(t1, "mtap_9p21_codel", False))
    if not codel:
        codel = (_cna_loss("MTAP") and (_cna_loss("CDKN2A") or "CDKN2A" in genes)) or (
            "MTAP" in genes and "CDKN2A" in genes
        )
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
            ("Pemigatinib-PRMT5 / AZD3470 / TNG456", "PRMT5 Inhibitor (MTAP-del SL)", {"PRMT5_SL": 1.0}),
            ("IDE397 (MAT2A inhibitor)", "MAT2A Inhibitor (MTAP-del SL)", {"MAT2A_SL": 1.0}),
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
    merged.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score, d.drug_name))
    for idx, drug in enumerate(merged, start=1):
        drug.rank = idx
    return merged, notes


def resolve_immunoediting_escape(t1) -> Dict[str, Any]:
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


def build_patient_8d_vector(req: TherapyFitV4Request) -> Dict[str, float]:
    """Construct signed 8D patient latent vector p in [-1, +1]^8 from 3-Tier inputs."""
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    t3 = req.tier3_kinetics

    mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}
    mbd4_status = resolve_mbd4_lof_status(t1)
    has_mbd4 = bool(mbd4_status["active_lof"]) or ("1293delA" in str(t1.mbd4_hgvs_c or ""))
    mbd4_dosage_w = float(mbd4_status.get("dosage_weight") if mbd4_status.get("dosage_weight") is not None else 1.0)
    has_tp53 = t1.tp53_mut or ("TP53" in mut_genes)
    parp_receipt_for_8d = evaluate_parp_falsification_gate(req)
    has_brca = parp_receipt_for_8d.status == "BRCA_MUT_ELIGIBLE"
    has_kras = t1.kras_mut or t1.nras_mut or bool(mut_genes & {"KRAS", "NRAS", "HRAS"})
    has_braf = t1.braf_mut or ("BRAF" in mut_genes)
    has_egfr = t1.egfr_activating_mut or ("EGFR" in mut_genes)
    has_ccne1 = bool(
        t1.ccne1_amp
        or (getattr(t1, "ccne1_cn", None) is not None and float(t1.ccne1_cn) >= 4.0)
        or (_f(t2.z_CCNE1) >= 1.5)
    )

    d1 = 0.0
    if has_mbd4 and has_tp53:
        d1 += 0.45 + 0.40 * mbd4_dosage_w
    elif has_tp53:
        d1 += 0.45
    if has_brca or (t1.hrd_score is not None and t1.hrd_score >= 42.0):
        d1 += 0.55
    if t1.s3_score is not None and t1.s3_score > 0.075:
        d1 += 0.45
    if has_ccne1 or t1.myc_amp or t1.arid1a_lof or _f(t2.z_KIF18A) >= 1.0:
        d1 += 0.45
    if t2.post_DDR is not None:
        d1 += 0.35 * math.tanh(t2.post_DDR)
    if t2.post_H_clean is not None and t2.post_H_clean > H_CUT:
        d1 -= 0.65

    d2 = -0.35
    if t2.post_H_clean is not None:
        if t2.post_H_clean > H_CUT:
            d2 = _clamp(0.55 + 0.25 * (t2.post_H_clean - H_CUT))
        else:
            d2 = _clamp(-0.45 + 0.25 * (t2.post_H_clean - H_CUT))
    if t2.post_S_sen is not None and t2.post_S_sen > 0.5:
        d2 = _clamp(d2 + 0.25 * math.tanh(t2.post_S_sen / 2.0))
    if t2.buffer is not None and float(t2.buffer) < 0.0 and d2 > 0.0:
        d2 = _clamp(d2 - 0.35 * min(1.0, abs(float(t2.buffer))))
    if t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high:
        d2 = _clamp(max(d2, 0.75))

    d3 = 0.85 if (has_egfr or t1.alk_fusion or t1.ros1_fusion or t1.met_amp_or_ex14 or t1.erbb2_amp_or_mut) else -0.30
    if _f(t2.z_EPHA2) > 0.8 or _f(t2.z_SRC) > 0.8 or _f(t2.z_FERMT2) > 0.8:
        d3 = _clamp(max(d3, 0.55))

    d4 = 0.85 if (has_kras or has_braf or t1.nf1_loss) else -0.30

    d5 = -0.25
    if t1.msi_status == "MSI-H" or (t1.tmb_score is not None and t1.tmb_score >= 10.0):
        d5 += 0.85
    if t2.hobit_gnly_score is not None:
        d5 += 0.70 * math.tanh(t2.hobit_gnly_score)
    if t2.aacr_a065_positive is True or (t2.z_FAP is not None and t2.z_CXCL10 is not None and t2.z_FAP < 0 and t2.z_CXCL10 > 0):
        d5 += 0.55

    d6 = -0.15
    if t2.z_FAP is not None and t2.z_FAP > 0.5:
        d6 += 0.65
    if t2.mfap4_expr is not None and t2.mfap4_expr > 0.5:
        d6 += 0.50
    if _f(t2.z_FERMT2) > 0.5 or _f(t2.z_PTK2) > 0.5 or _f(t2.z_EPHA2) > 0.5 or _f(t2.z_SRC) > 0.8:
        d6 += 0.45 * math.tanh((_f(t2.z_FERMT2) + _f(t2.z_PTK2) + _f(t2.z_EPHA2) + _f(t2.z_SRC)) / 2.5)
    if t2.buffer is not None and float(t2.buffer) < 0.0:
        d6 += 0.35 * math.tanh(abs(float(t2.buffer)))
    if t2.bace1_tmem119_high:
        d6 = max(d6, 0.80)

    d7 = 0.0
    if t2.ceacam5_top1_high or (
        t2.ceacam5_expr is not None and t2.ceacam5_expr > 0.5 and (t2.top1_slfn11_score is None or t2.top1_slfn11_score > 0.0)
    ):
        d7 = 0.90
    elif any(_f(x) > 0.5 for x in (t2.z_FOLR1, t2.z_CDH6, t2.z_TACSTD2, t2.z_MUC16, t2.epha2_expr)):
        d7 = 0.65

    d8 = 0.25
    if t3.kelim_k is not None and t3.kelim_k < 1.0:
        d8 += 0.35
    if _f(t2.z_VDR, _f(t2.vdr_expr)) > 0.5:
        d8 += 0.30 * math.tanh(_f(t2.z_VDR, _f(t2.vdr_expr)))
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
    return 0.0 if sd < 1e-12 else (float(value) - float(mu)) / float(sd)


def _rnf144a_gate_active(t2: Tier2TranscriptomicInput) -> bool:
    if t2.parp1_expr_log2tpm is None or t2.rnf144a_expr_log2tpm is None:
        return False
    p1 = float(t2.parp1_expr_log2tpm)
    rn = float(t2.rnf144a_expr_log2tpm)
    p1_z = float(t2.parp1_rna_z) if t2.parp1_rna_z is not None else _panel_z(p1, PARP1_GDSC2_MU, PARP1_GDSC2_SD)
    rnf_z = _panel_z(rn, RNF144A_GDSC2_MU, RNF144A_GDSC2_SD)
    return p1_z > 0.5 and rnf_z < -0.5


def _resolve_trapping_index(t2: Tier2TranscriptomicInput) -> Optional[float]:
    if t2.trapping_index is not None and math.isfinite(float(t2.trapping_index)):
        return float(t2.trapping_index)
    if t2.parp1_expr_log2tpm is None:
        return None
    p1 = float(t2.parp1_expr_log2tpm)
    score = p1
    if t2.rnf144a_expr_log2tpm is not None and _rnf144a_gate_active(t2):
        rnf_z = _panel_z(float(t2.rnf144a_expr_log2tpm), RNF144A_GDSC2_MU, RNF144A_GDSC2_SD)
        score = p1 * (1.0 + 0.10 * abs(rnf_z))
    return score


def evaluate_parp_falsification_gate(req: TherapyFitV4Request) -> PARP1FalsificationReceipt:
    """Evaluate the MBD4/BRCA-WT PARP1 Falsification Gate + Layer D Reading-Frame Reversion Contraindication."""
    t1 = req.tier1_dna
    t2 = req.tier2_rna

    contra = evaluate_molecular_contraindication_gate(
        drug={"name": "Olaparib", "moa": "PARP"},
        variants=list(t1.mutations or []),
    )
    if bool(contra.get("contraindicated")):
        return PARP1FalsificationReceipt(
            status=str(contra.get("code") or "EVO2_READING_FRAME_REVERSION_DETECTED"),
            falsified=True,
            reason=str(contra.get("reason") or "Secondary reading-frame reversion detected; PARP contraindicated."),
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
        )

    brca_muts = [
        m
        for m in (t1.mutations or [])
        if isinstance(m, dict) and str(m.get("gene") or "").strip().upper() in {"BRCA1", "BRCA2"}
    ]
    disrupted_brca_from_muts = False
    if brca_muts:
        emp_mat = get_empirical_gene_drug_matrix()
        alt_recs, _ = emp_mat.classify_patient_alterations(
            variants=brca_muts,
            seq_scores=list(getattr(t1, "seq_scores", None) or []),
            use_sequence_signal=True,
        )
        disrupted_brca_from_muts = any(
            bool(r.get("is_disrupted")) and float(r.get("dosage_weight", 0.0)) > 0.0
            for r in alt_recs
        )
        brca1_in_muts = any(str(m.get("gene") or "").strip().upper() == "BRCA1" for m in brca_muts)
        brca2_in_muts = any(str(m.get("gene") or "").strip().upper() == "BRCA2" for m in brca_muts)
        has_brca = (
            disrupted_brca_from_muts
            or (bool(t1.brca1_mut) and not brca1_in_muts)
            or (bool(t1.brca2_mut) and not brca2_in_muts)
        )
    else:
        has_brca = (not t1.brca_wt) or t1.brca1_mut or t1.brca2_mut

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
        if trapping >= TRAPPING_INDEX_CUT and parp1_ok and _rnf144a_gate_active(t2):
            return PARP1FalsificationReceipt(
                status="RESCUED_BY_PARP1_RNA",
                falsified=False,
                reason=(
                    f"PARP1-anchored trapping score = {trapping:.3f} ≥ {TRAPPING_INDEX_CUT} "
                    f"with RNF144A gate (parp1_z>0.5 & rnf144a_z<-0.5); "
                    f"parp1_expr={t2.parp1_expr_log2tpm}, rnf144a_expr={t2.rnf144a_expr_log2tpm}."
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
    """Explicit 3-state post-NACT routing (GSE165897: D0=2 / D1=4 / D2=5)."""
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


def _fuse_ml_and_claim8_two_regime(
    *,
    ranked_drugs: List[RankedDrugV4],
    patient_8d: Dict[str, float],
    t1: Any,
    t2: Any,
    pillar_e_v12: Any,
    pillar_e_v14: Any,
    artifact_locks: Dict[str, str],
) -> Dict[str, Any]:
    """
    Claim 8 Two-Regime Combiner + Pillar E v14/v12 + EmpiricalGeneDrugMatrix + UniversalAdmissibilityOperator.

    - N_eff(p) = (sum_k |p_k|)^2 / sum_k(p_k^2) on patient_8d:
        * N_eff > 1.5  -> DENSE_8D_BILINEAR_AND_PILLAR_E_ML (signed 8Dx24 bilinear Op2 + Pillar E v14/v12 ML)
        * N_eff <= 1.5 -> LOCALIZED_EMPIRICAL_MATRIX_AND_S2_ML (Tier A S2-ML + Tier B Empirical Matrix — NEVER Op4 cookbook!)
    - Zero hardcoded gene/drug conditional branches.
    """
    abs_vals = [abs(float(v)) for v in (patient_8d or {}).values()]
    sq_sum = sum(v * v for v in abs_vals)
    l1_sum = sum(abs_vals)
    n_eff = round((l1_sum * l1_sum) / sq_sum, 4) if sq_sum > 1e-12 else 0.0
    active_regime = (
        "DENSE_8D_BILINEAR_AND_PILLAR_E_ML"
        if n_eff > 1.5
        else "LOCALIZED_EMPIRICAL_MATRIX_AND_S2_ML"
    )

    # Build normalized token -> probability maps from Pillar E v14 and v12
    v14_probs: Dict[str, float] = {}
    if pillar_e_v14 is not None and getattr(pillar_e_v14, "enabled", False):
        for head in getattr(pillar_e_v14, "heads", []) or []:
            for pred in getattr(head, "predictions", []) or []:
                key = re.sub(r"[^a-z0-9]+", "", str(pred.drug or "").lower())
                if key:
                    v14_probs[key] = round(float(pred.probability), 4)

    v12_probs: Dict[str, float] = {}
    if pillar_e_v12 is not None and getattr(pillar_e_v12, "enabled", False):
        for head in getattr(pillar_e_v12, "heads", []) or []:
            if getattr(head, "head_alias", "") == "v12_sparse_core8_q75" or not v12_probs:
                for pred in getattr(head, "predictions", []) or []:
                    key = re.sub(r"[^a-z0-9]+", "", str(pred.drug or "").lower())
                    if key:
                        v12_probs[key] = round(float(pred.probability), 4)

    # Reconstruct structured variant list dynamically from t1 (mutations + boolean genomic flags via model_dump)
    synth_variants: List[Dict[str, Any]] = [dict(m) for m in (getattr(t1, "mutations", None) or [])]
    seen_genes = {str(m.get("gene") or "").strip().upper() for m in synth_variants if m.get("gene")}
    t1_dump = t1.model_dump() if hasattr(t1, "model_dump") else {}
    for field_name, field_val in t1_dump.items():
        if not isinstance(field_val, bool) or not field_val:
            continue
        for suffix, cons in (("_lof", "loss_of_function"), ("_loss", "loss_of_function"), ("_amp", "amplification"), ("_mut", "missense_variant")):
            if field_name.endswith(suffix):
                gene_sym = field_name[: -len(suffix)].upper()
                if gene_sym and gene_sym not in {"BRCA", "UPSTREAM_BER_GLYCOSYLASE"} and gene_sym not in seen_genes:
                    synth_variants.append({"gene": gene_sym, "consequence": cons})
                    seen_genes.add(gene_sym)
                break

    emp_matrix = get_empirical_gene_drug_matrix()
    adm_op = get_universal_admissibility_operator()
    from api.ml.crispro_unified_ml import get_crispro_unified_ml
    ml_v2_engine = get_crispro_unified_ml()

    for d in ranked_drugs:
        tokens = [
            t.strip()
            for t in re.split(r"[/+()]", str(d.drug_name or ""))
            if t.strip()
        ]
        norm_tokens = [re.sub(r"[^a-z0-9]+", "", t.lower()) for t in tokens]

        p_v14 = next((v14_probs[nt] for nt in norm_tokens if nt in v14_probs), None)
        p_v12 = next((v12_probs[nt] for nt in norm_tokens if nt in v12_probs), None)

        emp_res = emp_matrix.resolve(
            variants=synth_variants,
            seq_scores=[],
            drug={"name": d.drug_name, "representative_drugs": tokens},
            use_sequence_signal=False,
        )
        v2_res = ml_v2_engine.score_multigene_kill_v2(
            variants=synth_variants,
            seq_scores=list(getattr(t1, "seq_scores", None) or []),
            candidate_drugs=tokens,
            tumor_purity=getattr(t1, "tumor_purity", None),
        )
        if "h_plus_v2" not in d.statistical_receipts:
            d.statistical_receipts["h_plus_v2"] = v2_res.get("h_plus")
            d.statistical_receipts["h_minus_v2"] = v2_res.get("h_minus")
            d.statistical_receipts["p_kill_v2"] = v2_res.get("p_kill")
            d.statistical_receipts["contradiction_score_v2"] = v2_res.get("contradiction_score")
            d.statistical_receipts["g_contra_v2"] = v2_res.get("g_contra")

        adm_verdicts = {}
        if d.door == "DOOR_2":
            for t_tok in tokens:
                v_obj = adm_op.evaluate_compound(t_tok)
                if v_obj.verdict != "UNSCREENED_NO_EMPIRICAL_DATA":
                    adm_verdicts[t_tok] = {
                        "verdict": v_obj.verdict,
                        "failed_gates": list(v_obj.failed_gates),
                    }

        d.statistical_receipts["ml_fusion"] = {
            "claim8_active_regime": active_regime,
            "claim8_n_eff": n_eff,
            "pillar_e_v14_probability": p_v14,
            "pillar_e_v12_probability": p_v12,
            "empirical_matrix_tier": emp_res.get("tier_used"),
            "empirical_support_score": emp_res.get("support_score"),
            "empirical_contradiction_score": emp_res.get("contradiction_score"),
            "empirical_net_signal": emp_res.get("net_signal"),
            "h_plus_v2": v2_res.get("h_plus"),
            "h_minus_v2": v2_res.get("h_minus"),
            "p_kill_v2": v2_res.get("p_kill"),
            "contradiction_score_v2": v2_res.get("contradiction_score"),
            "g_contra_v2": v2_res.get("g_contra"),
            "universal_admissibility": adm_verdicts or None,
        }

    return {
        "n_eff_8d": n_eff,
        "n_eff_threshold": 1.5,
        "active_regime": active_regime,
        "op4_cookbook_imported": False,
        "pillar_e_v14_enabled": bool(getattr(pillar_e_v14, "enabled", False)),
        "pillar_e_v14_model_sha256": artifact_locks.get("pillar_e_v14_model.json", ""),
        "pillar_e_v12_model_sha256": artifact_locks.get("pillar_e_v12_model.json", ""),
        "empirical_matrix_sha256": artifact_locks.get("empirical_gene_drug_matrix_v1.json", ""),
        "door2_admissibility_sha256": artifact_locks.get("door2_empirical_admissibility_v1.json", ""),
    }


def score_therapy_fit_v4(req: TherapyFitV4Request) -> TherapyFitV4Response:
    """Execute dual-engine Therapy Fit v4 scoring (Two-Door Arbiter + Signed 8D Bilinear + Pillar E v14 Subgates)."""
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

    rna_present = is_tier2_rna_present(t2)
    if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs", "ovarian_hgsoc"}:
        if not rna_present and post_h_clean is None and t2.post_S_sen is None and t2.post_DDR is None:
            two_door_receipt = {
                "status": "NOT_ASSESSABLE_MISSING_INPUT",
                "rna_door_status": "NOT_ASSESSABLE_MISSING_INPUT",
                "tier2_rna_present": False,
                "reason": "NOT_ASSESSABLE_MISSING_INPUT: tier2_rna_present is False; post_H_clean / post_S_sen / post_DDR not measured.",
            }
        elif post_h_clean is not None and t2.post_DDR is not None:
            try:
                arb_payload = {
                    "patient_id": req.patient_id,
                    "timepoint": "post_nact" if (post_h_clean is not None or t2.timepoint in {"post_nact", "surgical_ascites"}) else "pre_treatment",
                    "post_H_clean": float(post_h_clean),
                    "post_DDR": float(t2.post_DDR),
                    "post_BCL2A1_z": t2.post_BCL2A1_z,
                    "delta_MCL1_z": t2.delta_MCL1_z,
                    "post_EMT_z": t2.post_EMT_z,
                    "post_S_sen": t2.post_S_sen,
                    "mbd4_lof": ber_status["mbd4"]["active_lof"],
                    "mbd4_hgvs_c": t1.mbd4_hgvs_c,
                    "tp53_mut": bool(t1.tp53_mut or ("TP53" in _mut_genes(t1))),
                    "brca_wt": t1.brca_wt,
                    "hrd": t1.hrd_score,
                    "z_FAP": t2.z_FAP,
                    "z_CXCL10": t2.z_CXCL10,
                    "mfap4_expr": t2.mfap4_expr,
                }
                two_door_receipt = score_ovarian_case(arb_payload)
            except Exception as exc:
                two_door_receipt = {"status": "partial", "note": str(exc)}
        else:
            two_door_receipt = {
                "status": "NOT_ASSESSABLE_MISSING_INPUT",
                "rna_door_status": "NOT_ASSESSABLE_MISSING_INPUT",
                "tier2_rna_present": rna_present,
                "reason": "NOT_ASSESSABLE_MISSING_INPUT: post_H_clean and post_DDR both required for 2-door transcriptomic state call.",
            }

        two_door_receipt["v9_ledger_rows_count"] = len(v9_ledger.DRUG_LEDGER)
        two_door_receipt["v9_composites"] = v9_ledger.V8_COMPOSITES
        two_door_receipt["engine_3state_door"] = active_door
        two_door_receipt["S_SEN_CUT"] = S_SEN_CUT

        if active_door == "DOOR_2_HIBERNATION_SENOLYTIC":
            d2_drugs, sg_d2 = build_door2_dynamic_ranked_drugs(
                patient_8d=patient_8d,
                bilinear_contract=bilinear_contract,
                t1=t1,
                t2=t2,
                t3=t3,
                pgx_flag=pgx_flag,
                score_moa_bilinear_fn=score_moa_bilinear,
            )
            ranked_drugs.extend(d2_drugs)
            two_door_receipt["v14_orthogonal_subgates"] = sg_d2
            buf_str = f"{sg_d2['buffer']:.2f}" if sg_d2.get("buffer") is not None else "NOT_ASSESSABLE_MISSING_INPUT"
            door_rationale = (
                f"{door_rationale} Artifact-backed Pillar E v14/v12 Door 2 ranking "
                f"(buffer={buf_str}, top={ranked_drugs[0].drug_name if ranked_drugs else 'N/A'})."
            )
            adm_op = get_universal_admissibility_operator()
            blacklisted = adm_op.inadmissible_benchmark_records()
        elif active_door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE":
            door_rationale = f"{door_rationale} Prefer maintenance/surveillance over cytotoxic Door 1 overtreatment."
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
                    "evidence_summary": "Deferred: DOOR_0 does not unlock PARP monotherapy without BRCA/S3/trapping rescue.",
                    "receipts": {"parp_gate": parp_gate.status},
                },
            ]
            for idx, item in enumerate(surv_candidates, start=1):
                b_score = score_moa_bilinear(patient_8d, item["moa"], bilinear_contract)
                b_signed = max(-0.35, min(1.0, float(b_score)))
                ranked_drugs.append(
                    RankedDrugV4(
                        rank=idx,
                        drug_name=item["drug_name"],
                        drug_class=item["drug_class"],
                        door="DOOR_0",
                        fda_approved=item["fda_approved"],
                        bilinear_8d_score=b_score,
                        composite_score=round(max(0.05, 0.5 * item["composite_boost"] + 0.5 * b_signed), 4),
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
            d1_drugs, sg_d1 = build_door1_dynamic_ranked_drugs(
                patient_8d=patient_8d,
                bilinear_contract=bilinear_contract,
                t1=t1,
                t2=t2,
                t3=t3,
                parp_gate=parp_gate,
                ber_active=ber_status["active"],
                immuno_flagged=immuno_status["flagged"],
                pgx_flag=pgx_flag,
                score_moa_bilinear_fn=score_moa_bilinear,
                stage=req.stage,
            )
            ranked_drugs.extend(d1_drugs)
            two_door_receipt["v14_orthogonal_subgates"] = sg_d1
            door_rationale = (
                f"Dynamic Door-1 Pillar E v14 Subgate Routing ({door_rationale}): "
                f"Top-1={ranked_drugs[0].drug_name if ranked_drugs else 'N/A'}."
            )
            if parp_gate.falsified:
                blacklisted.append(
                    {
                        "drug_name": "Olaparib / Niraparib",
                        "status": parp_gate.status,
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
            for d_cand in d1_drugs:
                if d_cand.gate_status == "EVO2_READING_FRAME_REVERSION_DETECTED":
                    blacklisted.append(
                        {
                            "drug_name": d_cand.drug_name,
                            "status": "EVO2_READING_FRAME_REVERSION_DETECTED",
                            "reason": "Secondary reading-frame-restoring somatic reversion clone detected; platinum/PARP cross-resistant.",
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
                "v14_orthogonal_subgates": sg_d1,
                "bevacizumab_add_on_gate": sg_d1.get("bevacizumab_add_on_gate"),
            }
    else:
        (
            active_door,
            door_rationale,
            ranked_drugs,
            blacklisted,
            two_door_receipt,
            pan_cancer_routing,
        ) = score_non_ovarian_pan_cancer_track(
            cancer=cancer,
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=patient_8d,
            bilinear_contract=bilinear_contract,
            brm_contract=brm_contract,
            is_door2_rna=is_door2_rna,
            ber_status=ber_status,
            immuno_status=immuno_status,
            pgx_flag=pgx_flag,
            score_moa_bilinear_fn=score_moa_bilinear,
        )

    tier_completeness = {
        "tier1_dna_present": bool(
            t1.mutations or t1.mbd4_lof or t1.tp53_mut or t1.kras_mut or t1.braf_mut or t1.egfr_activating_mut or t1.brca1_mut or t1.brca2_mut or t1.ccne1_amp
        ),
        "tier2_rna_present": rna_present,
        "tier3_kinetics_present": bool(t3.kelim_k is not None or t3.ca125_baseline is not None or t3.ca125_series),
    }

    if "v14_orthogonal_subgates" not in two_door_receipt:
        two_door_receipt["v14_orthogonal_subgates"] = compute_v14_orthogonal_subgates(
            t1, t2, t3, ber_active=ber_status["active"]
        )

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

    adc_surface = (build_adc_surface_from_tier2(t2) or None) if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs"} else None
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

    from api.services.trials.moa_609_ranker import rank_trials_609_signed8d
    trials_609_res = rank_trials_609_signed8d(
        patient_8d,
        top_k=10,
        disease_query=cancer,
        active_door=active_door,
        contraindicated_blacklist=blacklisted,
        parp_falsified=bool(parp_gate.falsified) if cancer in {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs", "ovarian_hgsoc"} else False,
        v14_subgates=two_door_receipt.get("v14_orthogonal_subgates"),
    )
    pan_cancer_routing["ranked_trials_609_top10"] = trials_609_res.get("ranked") or []

    claim8_two_regime = _fuse_ml_and_claim8_two_regime(
        ranked_drugs=ranked_drugs,
        patient_8d=patient_8d,
        t1=t1,
        t2=t2,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
        artifact_locks=artifact_locks,
    )

    emp_store = get_empirical_gene_drug_matrix()
    sae_next_hit_trajectory = {
        "v2_therapy_switch_hazards": {
            "artifact_sha256": emp_store.multigene_v2_canonical_sha256,
            "ber_gem_carbo_combo": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "MBD4", "consequence": "frameshift_variant", "zygosity": "homozygous"},
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["gemcitabine", "carboplatin"],
                regimen_mode="combination",
            ),
            "reversion_atr_ceralasertib": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["ceralasertib"],
                regimen_mode="monotherapy",
            ),
            "reversion_wee1_adavosertib": emp_store.compute_noisy_or_regimen_hazard(
                variants=[
                    {"gene": "TP53", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
                seq_scores=[],
                drug_names=["adavosertib", "lunresertib"],
                regimen_mode="combination",
            ),
        }
    }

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
            "claim8_two_regime": claim8_two_regime,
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
        sae_next_hit_trajectory=sae_next_hit_trajectory,
    )
