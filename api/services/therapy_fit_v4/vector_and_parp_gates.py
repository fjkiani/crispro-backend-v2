"""Signed 8D patient vector, MoA bilinear scoring, and PARP falsification gates."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from .artifact_locks import (
    _MOA_ALIAS_MAP,
    PARP1_EXPR_MIN_FOR_TRAP,
    PARP1_GDSC2_MU,
    PARP1_GDSC2_SD,
    RNF144A_GDSC2_MU,
    RNF144A_GDSC2_SD,
    S_SEN_CUT,
    TRAPPING_INDEX_CUT,
)
from .genomic_resolvers import _clamp, _mut_genes, resolve_mbd4_lof_status
from .two_door_arbiter import DDR_CUT, H_CUT
from api.services.efficacy_orchestrator.drug_scorer import evaluate_molecular_contraindication_gate
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.trials.bilinear_ml_loto import resolve_moa_class_list, resolve_w_moa_matrix
from .schemas import PARP1FalsificationReceipt, TherapyFitV4Request, Tier2TranscriptomicInput
from .v14_subgates import _f, compute_d7_surface_adc_payload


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

    d7 = compute_d7_surface_adc_payload(t2)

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
