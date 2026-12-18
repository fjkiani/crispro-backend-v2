"""Genomic / BER / AACR2026 mechanistic resolvers for Therapy Fit v4."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .artifact_locks import (
    _MBD4_GLYCOSYLASE,
    _MBD4_MBD,
    _SAE_BENIGN_PEAK,
    _SAE_CATALYTIC_NATURE,
    _SAE_CATALYTIC_PEAK,
    _UPSTREAM_BER_GLYCOSYLASES,
)
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix

from .schemas import RankedDrugV4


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
            zyg_w = float(rec.get("zygosity_weight", 1.0))
            if zyg_w <= 0.0 or w_val <= 0.0:
                # Recessive monoallelic carrier with intact backup copy (w_zyg = 0.0) or benign/excluded variant:
                # strictly propagate 0.0 effective dosage — NEVER override back to 1.0 or trunc=True.
                trunc = False
                evo2_excluded = True
                domain_class = str(rec.get("zygosity_status") or v_str or "MONOALLELIC_CARRIER_NO_LOH")
                if evo2_dosage is None:
                    evo2_dosage = 0.0
                continue
            if v_str == "TRUNCATING_OR_HOMDEL_LOF":
                trunc = True
                evo2_dosage = max(evo2_dosage or 0.0, w_val)
            elif v_str in (
                "EVO2_CATALYTIC_MISSENSE_RESCUED",
                "EVO2_CATALYTIC_MISSENSE_MODERATE_RESCUED",
                "BIOPHYSICAL_CATALYTIC_MISSENSE_RESCUED",
                "EVO2_CRYPTIC_SPLICE_LOF",
            ):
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


_UPSTREAM_BER_GATE_STATUSES = frozenset({"UPSTREAM_BER_DOOR_1_GI", "UPSTREAM_BER_DOOR_1"})


def _append_aacr2026_mechanistic_sl_drugs(
    ranked_drugs: List[RankedDrugV4],
    t1,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    pgx_flag: Optional[str],
    *,
    active_door: Optional[str] = None,
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    from .vector_and_parp_gates import score_moa_bilinear

    crebbp = resolve_crebbp_lof_status(t1)
    mtap = resolve_mtap_caap1_9p21_codel(t1)
    notes: Dict[str, Any] = {"crebbp_sl": crebbp, "mtap_sl": mtap}
    inserts: List[RankedDrugV4] = []
    if crebbp["active"]:
        moa = {"EP300_DEGRADER_SL": 0.75, "CHROMATIN_DDR": 0.25}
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

    def _rank_key(drug: RankedDrugV4) -> tuple:
        # CRC Gate-2 IO hot (STC-1010) must stay above upstream BER when finalize re-sorts merged list.
        io_hot_tier = (
            0
            if drug.door == "GATE_2_IO" and drug.gate_status == "GATE_2_IO_HOT_ELIGIBLE"
            else 1
        )
        ber_tier = (
            0
            if active_door in {"DOOR_1_UPSTREAM_BER_GI", "DOOR_1_UPSTREAM_BER"}
            and drug.gate_status in _UPSTREAM_BER_GATE_STATUSES
            else 1
        )
        return (io_hot_tier, ber_tier, -drug.composite_score, -drug.bilinear_8d_score, drug.drug_name)

    merged.sort(key=_rank_key)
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
