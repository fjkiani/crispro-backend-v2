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

# Full 10-gene post_DDR scale (schemas.Tier2TranscriptomicInput). Proxy-4 stays on DDR_CUT.
FULL_POST_DDR_CUT = 0.22866
from api.services.efficacy_orchestrator.drug_scorer import evaluate_molecular_contraindication_gate
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.trials.bilinear_ml_loto import resolve_moa_class_list, resolve_w_moa_matrix
from .schemas import PARP1FalsificationReceipt, TherapyFitV4Request, Tier1GenomicInput, Tier2TranscriptomicInput
from .operator_weight_eval import evaluate_signed_8d
from .v14_artifact_loaders import (
    _load_clinical_gate_catalog,
    resolve_patient_organ_toxicity_holds,
)
from .v14_evo2_tier1_dosage import _extract_tier1_alterations_with_dosage
from .v14_subgates import _f, compute_d7_surface_adc_payload

_BER_AXIS_GENES = frozenset({"MBD4", "MUTYH", "OGG1"})
_HRR_AXIS_GENES = frozenset({"BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "ATM"})
_CIN_AXIS_GENES = frozenset({"CCNE1", "MYC", "ARID1A"})
_TP53_AXIS_GENES = frozenset({"TP53"})

# BriTROC-1 n=98 unbiased OOF receipts + PanCanAtlas 2018 PARP1 MBD4 MSS (verified; debunked 0.887/0.401/0.605 retired).
_PARP_FALSIFICATION_VERIFIED_RECEIPT_FIELDS: Dict[str, Any] = {
    "s3_oof_auroc_n98": 0.7285,
    "clinical_plus_s3_oof_auroc_n98": 0.7442,
    "gdsc2_mbd4_status": "UNTESTABLE_IN_GDSC2",
    "parp1_lof_n": 14,
    "parp1_wt_n": 10057,
    "parp1_mwu_p": 0.0582,
    "parp1_direction": "UP",
    "parp1_tost_p": 0.665,
    "parp1_median_lof": 0.633,
    "parp1_median_wt": 0.114,
    "mbd4_lof_unique_patients_n": 15,
    "biallelic_mss_n": 3,
    "parp1_rna_rho": None,
    "parp1_expr_vs_gdsc2_parp_z_spearman_rho": -0.4163667519753189,
    "s3_threshold": 0.075,
}

_F = _PARP_FALSIFICATION_VERIFIED_RECEIPT_FIELDS

_GENOTYPE_FALSIFIED_REASON = (
    "GENOTYPE_FALSIFIED: MBD4 LoF in BRCA-WT does not confer single-agent PARP synthetic lethality "
    "without genomic HRD evidence (BRCA1/2 or HRR LOF, hrd_score >= 42, or DNA S3 > 0.075). "
    f"Receipts — BriTROC-1 n=98 OOF AUROC S3={_F['s3_oof_auroc_n98']:.4f}, "
    f"clinical+S3={_F['clinical_plus_s3_oof_auroc_n98']:.4f}; "
    f"GDSC2 MBD4 olaparib stratification {_F['gdsc2_mbd4_status']} "
    "(18/21 heterozygous MSI-H passengers, 0 biallelic MSI-H, 1 MSS); "
    f"PanCanAtlas 2018: {_F['mbd4_lof_unique_patients_n']} unique MBD4-LOF patients "
    f"(n={_F['biallelic_mss_n']} somatic biallelic MSS; 0 OV, 0 AML, 0 CRC); "
    f"PARP1 mRNA in all MBD4-LOF (n={_F['parp1_lof_n']}) vs WT (n={_F['parp1_wt_n']:,}): "
    f"MWU p={_F['parp1_mwu_p']:.4f} ({_F['parp1_direction']}, median "
    f"+{_F['parp1_median_lof']:.3f} vs +{_F['parp1_median_wt']:.3f}), TOST p={_F['parp1_tost_p']:.3f}. "
    "PARP1 mRNA alone does not rescue HR-proficient BRCA-WT tumors."
)


def _parp_receipt_kwargs(**overrides: Any) -> Dict[str, Any]:
    fields = dict(_PARP_FALSIFICATION_VERIFIED_RECEIPT_FIELDS)
    fields.update(overrides)
    return fields


def build_patient_8d_vector(req: TherapyFitV4Request) -> Dict[str, float]:
    """Construct signed 8D patient latent vector p in [-1, +1]^8 from 3-Tier inputs.

    Single source of truth for Layer-1 genomics: consumes Layer 1's zygosity- and
    Evo2/SAE-weighted `effective_dosage` tensor (`gene_dosage_weights`) so any recessive
    heterozygous carrier with an intact backup allele (`w_zyg = 0.0`) propagates 0.0
    cleanly into `d1_ddr_rs` and downstream scores.
    """
    t1 = req.tier1_dna
    t2 = req.tier2_rna
    t3 = req.tier3_kinetics

    _altered_l1, _variants_l1, gene_dosage_weights = _extract_tier1_alterations_with_dosage(t1)
    mut_genes = {str(m.get("gene") or "").upper() for m in t1.mutations}

    ber_eff = max((float(gene_dosage_weights.get(g, 0.0)) for g in _BER_AXIS_GENES), default=0.0)
    tp53_eff = max((float(gene_dosage_weights.get(g, 0.0)) for g in _TP53_AXIS_GENES), default=0.0)
    hrr_eff = max((float(gene_dosage_weights.get(g, 0.0)) for g in _HRR_AXIS_GENES), default=0.0)
    cin_eff = max((float(gene_dosage_weights.get(g, 0.0)) for g in _CIN_AXIS_GENES), default=0.0)

    parp_receipt_for_8d = evaluate_parp_falsification_gate(req)
    has_brca = parp_receipt_for_8d.status == "BRCA_MUT_ELIGIBLE"
    has_kras = t1.kras_mut or t1.nras_mut or bool(mut_genes & {"KRAS", "NRAS", "HRAS"})
    has_braf = t1.braf_mut or ("BRAF" in mut_genes)
    has_egfr = t1.egfr_activating_mut or ("EGFR" in mut_genes)
    has_ccne1_cn_or_rna = bool(
        (getattr(t1, "ccne1_cn", None) is not None and float(t1.ccne1_cn) >= 4.0)
        or (_f(t2.z_CCNE1) >= 1.5)
        or (_f(t2.z_KIF18A) >= 1.0)
    )

    rna_unmeasured = (
        t2.post_H_clean is None
        and t2.post_S_sen is None
        and t2.post_DDR is None
        and t2.post_DDR_proxy_4 is None
    )
    vdr = _f(t2.z_VDR, _f(t2.vdr_expr))
    obs = {
        "tp53_eff": tp53_eff,
        "ber_eff": ber_eff,
        "hrr_eff": hrr_eff,
        "cin_eff": cin_eff,
        "has_brca": 1.0 if has_brca else 0.0,
        "hrd_ge_42": 1.0 if (t1.hrd_score is not None and float(t1.hrd_score) >= 42.0) else 0.0,
        "s3_gt": 1.0 if (t1.s3_score is not None and float(t1.s3_score) > 0.075) else 0.0,
        "has_ccne1": 1.0 if has_ccne1_cn_or_rna else 0.0,
        "post_DDR": t2.post_DDR if t2.post_DDR is not None else t2.post_DDR_proxy_4,
        "post_H_clean": t2.post_H_clean,
        "post_S_sen": t2.post_S_sen,
        "h_cut": H_CUT,
        "rna_unmeasured": 1.0 if rna_unmeasured else 0.0,
        "buffer": None if t2.buffer is None else float(t2.buffer),
        "buffer_abs": None if t2.buffer is None else abs(float(t2.buffer)),
        "fak_or_mtor": 1.0 if (t2.fak1_ptk2_high or t2.mtor_pi3k_brain_high) else 0.0,
        "has_rtk": 1.0 if (has_egfr or t1.alk_fusion or t1.ros1_fusion or t1.met_amp_or_ex14 or t1.erbb2_amp_or_mut) else 0.0,
        "z_EPHA2": t2.z_EPHA2,
        "z_SRC": t2.z_SRC,
        "z_FERMT2": t2.z_FERMT2,
        "z_PTK2": t2.z_PTK2,
        "z_FERMT2_f": _f(t2.z_FERMT2),
        "z_PTK2_f": _f(t2.z_PTK2),
        "z_EPHA2_f": _f(t2.z_EPHA2),
        "z_SRC_f": _f(t2.z_SRC),
        "has_ras": 1.0 if (has_kras or has_braf or t1.nf1_loss) else 0.0,
        "msi_or_tmb": 1.0 if (t1.msi_status == "MSI-H" or (t1.tmb_score is not None and float(t1.tmb_score) >= 10.0)) else 0.0,
        "hobit": t2.hobit_gnly_score,
        "aacr_hot": 1.0 if (
            t2.aacr_a065_positive is True
            or (t2.z_FAP is not None and t2.z_CXCL10 is not None and t2.z_FAP < 0 and t2.z_CXCL10 > 0)
        ) else 0.0,
        "z_FAP": t2.z_FAP,
        "mfap4": t2.mfap4_expr,
        "bace": 1.0 if t2.bace1_tmem119_high else 0.0,
        "d7_raw": compute_d7_surface_adc_payload(t2, t1=t1, t3=t3),
        "kelim_low": 1.0 if (t3.kelim_k is not None and float(t3.kelim_k) < 1.0) else 0.0,
        "vdr": vdr,
        "organ_hold": 1.0 if resolve_patient_organ_toxicity_holds(t1, t3) else 0.0,
        "pgx_high": 1.0 if (
            t1.pgx.dpyd in {"*2A", "PM", "DEFICIENT"} or t1.pgx.ugt1a1 in {"*28/*28", "PM", "DEFICIENT"}
        ) else 0.0,
    }
    matrix = _load_clinical_gate_catalog()["signed_8d_operator_matrix"]
    return evaluate_signed_8d(matrix, obs)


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


def resolve_parp1_rnf144a_trapping(t2: Tier2TranscriptomicInput) -> Dict[str, Any]:
    """One catalog equation: trap_logit = p1_z + rnf144a_weight * min(0, rnf_z)."""
    cal = _load_clinical_gate_catalog()["parp1_rnf144a_gdsc2_trapping_calibration"]
    op = cal.get("trapping_operator") or {}
    if t2.trapping_index is not None and math.isfinite(float(t2.trapping_index)):
        logit = float(t2.trapping_index)
        return {
            "p1_expr": _f(t2.parp1_expr_log2tpm) if t2.parp1_expr_log2tpm is not None else None,
            "p1_z": t2.parp1_rna_z,
            "rnf_z": None,
            "trap_logit": logit,
            "gate_active": True,
            "rescue_logit_min": float(op.get("rescue_logit_min", 0.5)),
            "parp1_expr_min": float(op.get("parp1_expr_min", PARP1_EXPR_MIN_FOR_TRAP)),
        }
    if t2.parp1_expr_log2tpm is None and t2.parp1_rna_z is None:
        return {
            "p1_expr": None,
            "p1_z": None,
            "rnf_z": None,
            "trap_logit": None,
            "gate_active": False,
            "rescue_logit_min": float(op.get("rescue_logit_min", 0.5)),
            "parp1_expr_min": float(op.get("parp1_expr_min", PARP1_EXPR_MIN_FOR_TRAP)),
        }
    p1 = float(t2.parp1_expr_log2tpm) if t2.parp1_expr_log2tpm is not None else None
    if t2.parp1_rna_z is not None:
        p1_z = float(t2.parp1_rna_z)
    elif p1 is not None:
        p1_z = _panel_z(p1, float(cal["parp1_log2tpm_mean"]), float(cal["parp1_log2tpm_sd"]))
    else:
        p1_z = 0.0
    rnf_z = 0.0
    if t2.rnf144a_expr_log2tpm is not None:
        rnf_z = _panel_z(
            float(t2.rnf144a_expr_log2tpm),
            float(cal["rnf144a_log2tpm_mean"]),
            float(cal["rnf144a_log2tpm_sd"]),
        )
    trap_logit = float(p1_z) + float(cal["rnf144a_weight"]) * min(0.0, rnf_z)
    p1_min = float(op.get("p1_z_active_min", 0.5))
    rnf_max = float(op.get("rnf_z_active_max", -0.5))
    gate_active = (
        t2.parp1_expr_log2tpm is not None
        and t2.rnf144a_expr_log2tpm is not None
        and p1_z > p1_min
        and rnf_z < rnf_max
    )
    return {
        "p1_expr": p1,
        "p1_z": p1_z,
        "rnf_z": rnf_z,
        "trap_logit": trap_logit,
        "gate_active": gate_active,
        "rescue_logit_min": float(op.get("rescue_logit_min", 0.5)),
        "parp1_expr_min": float(op.get("parp1_expr_min", PARP1_EXPR_MIN_FOR_TRAP)),
    }


def _rnf144a_gate_active(t2: Tier2TranscriptomicInput) -> bool:
    return bool(resolve_parp1_rnf144a_trapping(t2)["gate_active"])


def _resolve_trapping_index(t2: Tier2TranscriptomicInput) -> Optional[float]:
    logit = resolve_parp1_rnf144a_trapping(t2).get("trap_logit")
    return None if logit is None else float(logit)


_HRR_LOF_GENES = {"BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "BRIP1", "BARD1", "ATM"}


def _has_genomic_hrd_evidence(t1: Tier1GenomicInput) -> bool:
    """PARP1 mRNA cannot rescue an HR-proficient BRCA-WT tumor by itself.

    HRR gene names are evidence only when Layer-1 dosage is strictly positive.
    A zero-dosage BRCA mutation record (benign K3326Ter, haplosufficient monoallelic
    carrier) overrides a stale brca*_mut / brca_wt flag.
    """
    if t1.hrd_score is not None and float(t1.hrd_score) >= 42.0:
        return True
    if t1.s3_score is not None and float(t1.s3_score) > 0.075:
        return True
    _anchors, _raw, gene_dosage_weights = _extract_tier1_alterations_with_dosage(t1)
    weights = gene_dosage_weights if isinstance(gene_dosage_weights, dict) else {}
    if any(float(weights.get(g, 0.0)) > 0.0 for g in _HRR_LOF_GENES):
        return True
    zero_dosage_brca = False
    for mut in t1.mutations or []:
        if not isinstance(mut, dict):
            continue
        gene = str(mut.get("gene") or "").strip().upper()
        if gene in {"BRCA1", "BRCA2"} and float(weights.get(gene, 0.0)) <= 0.0:
            zero_dosage_brca = True
    if zero_dosage_brca:
        return False
    if t1.brca1_mut or t1.brca2_mut or (not t1.brca_wt):
        return True
    return False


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
            **_parp_receipt_kwargs(),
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
            **_parp_receipt_kwargs(),
        )
    if t1.s3_score is not None and t1.s3_score > 0.075:
        s3_oof = _PARP_FALSIFICATION_VERIFIED_RECEIPT_FIELDS["s3_oof_auroc_n98"]
        return PARP1FalsificationReceipt(
            status="RESCUED_BY_S3_DNA",
            falsified=False,
            reason=(
                f"DNA S3 score ({t1.s3_score:.4f} > 0.075) rescues homologous recombination deficiency "
                f"(BriTROC-1 n=98 unbiased S3 OOF AUROC = {s3_oof:.4f})."
            ),
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
            **_parp_receipt_kwargs(),
        )

    genomic_hrd = _has_genomic_hrd_evidence(t1)
    trap = resolve_parp1_rnf144a_trapping(t2)
    trapping = trap.get("trap_logit")
    if genomic_hrd and trapping is not None:
        expr = trap.get("p1_expr")
        parp1_ok = expr is None or float(expr) >= float(trap["parp1_expr_min"])
        if float(trapping) >= float(trap["rescue_logit_min"]) and parp1_ok and bool(trap["gate_active"]):
            return PARP1FalsificationReceipt(
                status="RESCUED_BY_PARP1_RNA",
                falsified=False,
                reason=(
                    f"PARP1-RNF144A trap_logit = {float(trapping):.3f} ≥ {float(trap['rescue_logit_min'])} "
                    f"(p1_z + rnf144a_weight * min(0, rnf_z)) AND genomic HRD evidence; "
                    f"parp1_expr={t2.parp1_expr_log2tpm}, rnf144a_expr={t2.rnf144a_expr_log2tpm}."
                ),
                patient_s3_score=t1.s3_score,
                patient_parp1_rna_z=t2.parp1_rna_z,
                **_parp_receipt_kwargs(),
            )

    if genomic_hrd and t2.parp1_rna_z is not None and t2.parp1_rna_z >= 1.0:
        return PARP1FalsificationReceipt(
            status="RESCUED_BY_PARP1_RNA",
            falsified=False,
            reason=(
                f"High PARP1 RNA expression (z = {t2.parp1_rna_z:.2f}) "
                "rescues PARP trapping only because genomic HRD evidence is also present "
                "(BRCA/HRR LOF, hrd_score >= 42, or s3_score > 0.075)."
            ),
            patient_s3_score=t1.s3_score,
            patient_parp1_rna_z=t2.parp1_rna_z,
            **_parp_receipt_kwargs(),
        )

    return PARP1FalsificationReceipt(
        status="GENOTYPE_FALSIFIED",
        falsified=True,
        reason=_GENOTYPE_FALSIFIED_REASON,
        patient_s3_score=t1.s3_score,
        patient_parp1_rna_z=t2.parp1_rna_z,
        **_parp_receipt_kwargs(),
    )


def _post_platinum_documented(t3: Any, timepoint: str) -> bool:
    if timepoint in {"post_nact", "surgical_ascites", "post", "relapse"}:
        return True
    if t3 is None:
        return False
    cycles = getattr(t3, "prior_platinum_cycles", None)
    if cycles is not None and int(cycles) >= 3:
        return True
    sens = str(getattr(t3, "platinum_sensitivity", "") or "unknown").strip().lower()
    return sens in {"sensitive", "intermediate", "resistant", "refractory"}


def _resolve_post_nact_door(
    *,
    timepoint: Optional[str],
    post_h_clean: Optional[float],
    post_ddr: Optional[float],
    post_s_sen: Optional[float],
    t3: Any = None,
    post_ddr_is_proxy: bool = False,
) -> Tuple[str, str, Optional[str]]:
    """Explicit post-NACT routing. Third value is the unmeasured Door-2 persister flag.

    `DDR_CUT` (0.05212375) applies only to `post_DDR_proxy_4`. A full `post_DDR`
    score uses `FULL_POST_DDR_CUT` (0.22866) so EOC136 (0.1791) and EOC372 (0.1647)
    stay on Door 0 on both scales.
    """
    h = float(post_h_clean) if post_h_clean is not None else None
    ddr = float(post_ddr) if post_ddr is not None else None
    s_sen = float(post_s_sen) if post_s_sen is not None else None
    tp = (timepoint or "").strip().lower()
    is_post = tp in {"post_nact", "surgical_ascites", "post"}
    ddr_cut = DDR_CUT if post_ddr_is_proxy else FULL_POST_DDR_CUT

    if h is not None and h > H_CUT:
        return (
            "DOOR_2_HIBERNATION_SENOLYTIC",
            f"post_H_clean={h:.4f} > H_CUT={H_CUT} → Door 2 hibernation/senolytic.",
            None,
        )
    if is_post and h is not None and ddr is not None and h <= H_CUT and ddr > ddr_cut:
        return (
            "DOOR_1_DDR_REPLICATION_STRESS",
            f"Post-NACT proliferative escape: H_clean={h:.4f} ≤ H_CUT and DDR={ddr:.4f} > ddr_cut={ddr_cut} "
            f"({'proxy_4' if post_ddr_is_proxy else 'full_post_DDR'}).",
            None,
        )
    if s_sen is not None and s_sen > S_SEN_CUT and (h is None or h <= H_CUT):
        return (
            "DOOR_2_HIBERNATION_SENOLYTIC",
            f"Subtype-2A senescence: post_S_sen={s_sen:.4f} > S_SEN_CUT={S_SEN_CUT} "
            f"(H_clean={h}) → Door 2 senolytic despite H ≤ H_CUT.",
            None,
        )
    if is_post and h is not None and ddr is not None and h <= H_CUT and ddr <= ddr_cut:
        return (
            "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE",
            f"Post-NACT molecular remission: H_clean={h:.4f} ≤ H_CUT and DDR={ddr:.4f} ≤ ddr_cut={ddr_cut} "
            f"({'proxy_4' if post_ddr_is_proxy else 'full_post_DDR'}; EOC136/EOC372-class) "
            "→ surveillance/maintenance, not Door 1 overtreatment.",
            None,
        )
    if h is None and _post_platinum_documented(t3, tp):
        return (
            "DOOR_1_DDR_REPLICATION_STRESS",
            "Post-platinum Door 1 remains active. Door 2 persister compartment is unmeasured "
            "(26/29 human NACT shift). post_H_clean is not on file.",
            "UNMEASURED_POST_PLATINUM_90PCT_PRIOR",
        )
    return (
        "DOOR_1_DDR_REPLICATION_STRESS",
        "Default / pre-treatment proliferative BER + replication-stress track.",
        None,
    )
