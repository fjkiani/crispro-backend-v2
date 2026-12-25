r"""Door-1 Dynamic Drug Scorer — De-Circularized v2 Noisy-OR ML + Evo2 Dosage Fusion (RUO).

Combines:
  1. De-circularized Stage-2 v2 Bilateral Noisy-OR Multi-Gene Selective Kill (`crispro_multigene_kill_v2.json`) weighted by continuous Evo2/SAE dosage $d(v) \cdot w_{\text{zyg}} \in [0, 1]$
  2. Stage-2 De-Confounded Empirical Matrix (`empirical_gene_drug_matrix_v2.json`)
  3. 3-Gate ADC (`adc_and_ras_two_door_empirical_v1.json`: Mailbox × Epithelial-Bomb × Stromal-Wall)
  4. Stage-2B Pillar E v14 (`pillar_e_v14_model.json`) when Tier-2 RNA is present
  5. Signed 8D×24 Bilinear Decoder (`crispro_8d_bilinear_decoder_v2.json`) when Tier-2 RNA is present
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.ml.crispro_unified_ml import get_crispro_unified_ml
from api.services.efficacy_orchestrator.drug_scorer import (
    evaluate_molecular_contraindication_gate,
)
from api.services.pathway.empirical_gene_drug_matrix import (
    resolve_gene_drug_empirical_signal,
)

from .operator_weight_eval import apply_door1_head_steps
from .pillar_e_v14_integration import (
    _load_pillar_model as _load_v14_model,
    _load_v14_module,
    build_molecular_inputs_v14,
)
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .v14_artifact_loaders import (
    _CIN_MITOTIC_MOA_KEY,
    _CIN_TRANSCRIPTOMIC_ATTRS,
    _load_adc_ras_empirical_model,
    _door1_candidate_meta_index,
    _load_clinical_gate_catalog,
    _opt_f,
    _sigmoid,
    apply_patient_clinical_gates_to_ranked_drug,
    normalize_drug_catalog_key,
)
from .v14_evo2_tier1_dosage import (
    _extract_tier1_alterations_with_dosage,
)
from .v14_orthogonal_subgates import (
    compute_v14_orthogonal_subgates,
    evaluate_bevacizumab_add_on_gate,
)


def _score_door1_candidate_from_artifacts(
    *,
    canonical_drug: str,
    canonical_drugs: Optional[Tuple[str, ...]] = None,
    regimen_combination_mode: str = "monotherapy",
    v14_drug: Optional[str],
    altered_genes: List[str],
    variants: List[Dict[str, Any]],
    gene_dosage_weights: Optional[Dict[str, float]] = None,
    v14_prob_by_drug: Dict[str, float],
    b_score: float,
    moa: Optional[Dict[str, float]] = None,
    adc_antigens: Optional[Tuple[str, ...]],
    adc_payload_key: Optional[str],
    subgates: Dict[str, Any],
    gate_status_override: Optional[str] = None,
    t1: Optional[Tier1GenomicInput] = None,
    t2: Optional[Tier2TranscriptomicInput] = None,
    t3: Optional[Tier3KineticsInput] = None,
) -> Tuple[float, str, str, Dict[str, Any]]:
    """Compute Door-1 composite score strictly from trained SL ML, empirical matrix, v2 Noisy-OR, Pillar E v14, and signed 8D bilinear."""
    cat = _load_clinical_gate_catalog()
    trap_cal = cat["parp1_rnf144a_gdsc2_trapping_calibration"]
    s3_cal = cat["macintyre_s3_hrd_calibration"]

    warnings: List[str] = []
    b_prob = _sigmoid(float(b_score))
    head_spec = cat.get("door1_head_combiner") or {}
    adc_b_weight = float(head_spec.get("adc_bilinear_weight") or 0.0)
    signed_b_contrib = round(adc_b_weight * (b_prob - 0.5), 6)
    drug_keys: Tuple[str, ...] = canonical_drugs if canonical_drugs else (canonical_drug,)
    is_combo_regimen = str(regimen_combination_mode or "monotherapy").strip().lower() == "combination"

    # Pure surface ADC path: enforce IHC-negative mailbox gate BEFORE expression scoring, and fail closed
    # (NOT_ASSESSABLE_MISSING_INPUT) when target antigen RNA is unmeasured.
    if adc_antigens:
        neg_antigens = dict(subgates.get("negative_surface_antigens") or {})
        antigen_syms = [
            (str(ag)[2:] if str(ag).lower().startswith("z_") else str(ag)).strip().upper()
            for ag in adc_antigens
        ]
        blocked_antigens = [sym for sym in antigen_syms if sym in neg_antigens]
        measured_pairs = [
            (sym, float(subgates[ag]))
            for ag, sym in zip(adc_antigens, antigen_syms)
            if subgates.get(ag) is not None and sym not in neg_antigens
        ]
        if blocked_antigens and not measured_pairs:
            block_flag = str(neg_antigens[blocked_antigens[0]])
            warnings.append(block_flag)
            return (
                0.0,
                block_flag,
                "surface_antigen_ihc_negative_gate",
                {
                    "status": "CONTRAINDICATED",
                    "target_antigens": antigen_syms,
                    "blocked_antigens": blocked_antigens,
                    "p_kill_v2": 0.0,
                    "g_contra": 0.0,
                    "g_contra_v2": 0.0,
                    "contradiction_score_v2": 1.0,
                    "warnings": warnings,
                    "signed_bilinear_contribution": 0.0,
                },
            )
        # Per-drug IHC cutoff (catalog `min_ihc_pct`, e.g. Elahere PS2+ >=75%) applied to measured IHC %.
        cand_meta = _door1_candidate_meta_index().get(normalize_drug_catalog_key(canonical_drug)) or {}
        drug_min_ihc = _opt_f(cand_meta.get("min_ihc_pct"))
        ag_schema = cat.get("surface_antigen_gate_schema") or {}
        ihc_pct_by_sym: Dict[str, float] = {}
        for sym in antigen_syms:
            pct_attr = str((ag_schema.get(sym) or {}).get("ihc_pct_attr") or "")
            pct_val = _opt_f(getattr(t1, pct_attr, None)) if (t1 is not None and pct_attr) else None
            if pct_val is not None:
                ihc_pct_by_sym[sym] = pct_val
        if drug_min_ihc is not None and ihc_pct_by_sym:
            below = [sym for sym, pct in ihc_pct_by_sym.items() if pct < drug_min_ihc]
            if below and len(below) == len(ihc_pct_by_sym):
                block_flag = f"{below[0]}_IHC_BELOW_DRUG_CUTOFF"
                warnings.append(block_flag)
                return (
                    0.0,
                    block_flag,
                    "surface_antigen_per_drug_ihc_cutoff_gate",
                    {
                        "status": "CONTRAINDICATED",
                        "target_antigens": antigen_syms,
                        "blocked_antigens": below,
                        "measured_ihc_pct": {k: round(v, 2) for k, v in ihc_pct_by_sym.items()},
                        "drug_min_ihc_pct": drug_min_ihc,
                        "p_kill_v2": 0.0,
                        "g_contra": 0.0,
                        "g_contra_v2": 0.0,
                        "contradiction_score_v2": 1.0,
                        "warnings": warnings,
                        "signed_bilinear_contribution": 0.0,
                    },
                )
        ihc_confirmed = bool(
            drug_min_ihc is not None and any(pct >= drug_min_ihc for pct in ihc_pct_by_sym.values())
        )
        measured_antigens = [val for _sym, val in measured_pairs]
        measured_syms = [sym for sym, _val in measured_pairs]
        if not measured_antigens:
            unmeasured_status = str(cand_meta.get("unmeasured_gate_status") or "NOT_ASSESSABLE_MISSING_INPUT")
            warnings.extend([unmeasured_status, "UNMEASURED_RNA_BIOMARKER"])
            return (
                0.0,
                unmeasured_status,
                "pillar_e_v14_surface_adc_missing_rna",
                {
                    "status": "NOT_ASSESSABLE_MISSING_INPUT",
                    "required_antigens": list(adc_antigens),
                    "target_antigens": antigen_syms,
                    "warnings": warnings,
                    "signed_bilinear_contribution": signed_b_contrib,
                },
            )
        antigen_z = max(measured_antigens)
        payload_z = _opt_f(subgates.get(adc_payload_key)) if adc_payload_key else None
        wall_pen = float(_opt_f(subgates.get("Stromal_Wall_Penalty")) or 0.0)
        adc_op_w = _load_adc_ras_empirical_model()["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]
        w_g1 = float(adc_op_w["gate1_mailbox_antigen_weight_door1_logit"])
        w_g2 = float(adc_op_w["gate2_bomb_payload_weight_door1_logit"])
        w_g3 = float(adc_op_w["gate3_stromal_wall_penalty_weight_door1_logit"])
        w_diff = float(adc_op_w["gate2_top1_vs_dm4_differential_weight"])
        w_base_prob = float(adc_op_w["door1_adc_base_prob_weight"])
        w_bil_prob = float(adc_op_w["door1_adc_bilinear_prob_weight"])
        alt_payload_key = "DM4_Taxane_Index" if adc_payload_key == "TOP1_Payload_Index" else "TOP1_Payload_Index"
        alt_payload_z = _opt_f(subgates.get(alt_payload_key))
        diff_term = 0.0
        if payload_z is None:
            warnings.append("UNMEASURED_PAYLOAD_INDEX_ANTIGEN_ONLY")
            adc_logit = antigen_z - w_g3 * wall_pen
        else:
            if alt_payload_z is not None:
                diff_term = w_diff * (payload_z - alt_payload_z)
            adc_logit = w_g1 * antigen_z + w_g2 * payload_z + diff_term - w_g3 * wall_pen
        base_prob = _sigmoid(adc_logit)
        comp = round(w_base_prob * base_prob + w_bil_prob * b_prob, 4)
        # RNA-only ADC with moderate antigen z and no confirmatory IHC is damped below verified DNA SL.
        damp_cfg = cat.get("adc_unconfirmed_ihc_rna_damping") or {}
        rna_damped = False
        if damp_cfg and not ihc_confirmed and antigen_z <= float(damp_cfg["moderate_rna_z_ceiling"]):
            comp = round(
                min(comp * float(damp_cfg["unconfirmed_moderate_rna_scale"]), float(damp_cfg["unconfirmed_moderate_rna_cap"])),
                4,
            )
            warnings.append(str(damp_cfg["warning_flag"]))
            rna_damped = True
        return (
            comp,
            "DOOR_1_ADC_BIOMARKER_MEASURED",
            "pillar_e_v14_surface_payload+adc_3gate_empirical_v1+crispro_8d_bilinear_v2",
            {
                "status": "ASSESSABLE",
                "target_antigens": antigen_syms,
                "measured_adc_antigens": measured_syms,
                "max_antigen_z": round(antigen_z, 4),
                "ihc_confirmed": ihc_confirmed,
                "measured_ihc_pct": {k: round(v, 2) for k, v in ihc_pct_by_sym.items()},
                "drug_min_ihc_pct": drug_min_ihc,
                "rna_only_unconfirmed_damped": rna_damped,
                "payload_index": round(payload_z, 4) if payload_z is not None else None,
                "stromal_wall_penalty": round(wall_pen, 4),
                "adc_3gate_operator": {
                    "gate1_mailbox_z": round(antigen_z, 4),
                    "gate2_bomb_index": round(payload_z, 4) if payload_z is not None else None,
                    "gate2_payload_differential": round(diff_term, 4),
                    "gate3_stromal_wall_penalty": round(wall_pen, 4),
                    "z_SLFN11_resid": _opt_f(subgates.get("z_SLFN11_resid")),
                },
                "warnings": warnings,
                "signed_bilinear_contribution": signed_b_contrib,
            },
        )

    # De-circularized v2 Noisy-OR Multi-Gene Selective Kill (`crispro_multigene_kill_v2.json`) weighted by Evo2/SAE dosage w_g in [0, 1]
    ml = get_crispro_unified_ml()
    dosage_map = gene_dosage_weights or {}
    sl_dosage_used: Dict[str, float] = {
        g: round(float(w_g), 6)
        for g in altered_genes
        for w_g in [float(dosage_map.get(g, 1.0))]
        if w_g > 0.0
    }

    live_seq_scores = list((t1.seq_scores if t1 is not None else None) or [])
    v2_kill = ml.score_multigene_kill_v2(
        variants=variants,
        seq_scores=live_seq_scores,
        candidate_drugs=drug_keys,
        tumor_purity=_opt_f(getattr(t1, "tumor_purity", None)) if t1 is not None else None,
        regimen_mode=regimen_combination_mode,
    )
    h_plus_v2 = float(v2_kill.get("h_plus") or 0.0)
    h_minus_v2 = float(v2_kill.get("h_minus") or 0.0)
    p_kill_v2 = float(v2_kill.get("p_kill") or 0.0)
    contra_v2 = float(v2_kill.get("contradiction_score") or 0.0)
    g_contra_v2 = float(v2_kill.get("g_contra") if v2_kill.get("g_contra") is not None else 1.0)

    emp_net: Optional[float] = None
    if variants:
        emp_net_per_drug: List[float] = []
        for d_tok in drug_keys:
            emp_sig = resolve_gene_drug_empirical_signal(
                variants=variants,
                seq_scores=live_seq_scores,
                drug={"name": d_tok},
                use_sequence_signal=True,
            )
            sup = float(emp_sig.get("support_score", 0.0))
            con = float(emp_sig.get("contradiction_score", 0.0))
            if sup > 0.0 or con > 0.0:
                emp_net_per_drug.append(sup - con)
        if emp_net_per_drug:
            pos_nets = [n_v for n_v in emp_net_per_drug if n_v > 0.0]
            if is_combo_regimen and pos_nets:
                net_surv = 1.0
                for n_v in pos_nets:
                    net_surv *= max(0.0, 1.0 - min(0.98, n_v))
                emp_net = 1.0 - net_surv
            else:
                emp_net = max(emp_net_per_drug)

    # Trained Stage-2B Pillar E v14 probability when drug has a true v14 head (never proxy-substituted)
    v14_prob: Optional[float] = v14_prob_by_drug.get(v14_drug) if v14_drug else None
    v14_head_status = "v14_head_unavailable" if v14_drug is None else ("assessed" if v14_prob is not None else "missing_rna_panel")

    # Measured mitotic CIN transcriptomic sub-gate (Door1B_CDK2_PKMYT1_CIN_Specific)
    cin_rna_prob: Optional[float] = None
    cin_weight = float((moa or {}).get(_CIN_MITOTIC_MOA_KEY, 0.0))
    if t2 is not None and cin_weight > 0.0:
        cin_vals = [
            float(v)
            for v in (_opt_f(getattr(t2, attr, None)) for attr in _CIN_TRANSCRIPTOMIC_ATTRS)
            if v is not None
        ]
        if cin_vals:
            mean_cin_z = sum(cin_vals) / float(len(cin_vals))
            cin_scale = float(head_spec.get("cin_sigmoid_scale") or 2.5)
            cin_rna_prob = _sigmoid(cin_scale * mean_cin_z)

    sources: List[str] = []

    if gate_status_override == "RESCUED_BY_PARP1_RNA" and t2 is not None:
        from .vector_and_parp_gates import resolve_parp1_rnf144a_trapping

        trap = resolve_parp1_rnf144a_trapping(t2)
        trap_logit = trap.get("trap_logit")
        if trap_logit is None:
            trap_logit = 0.0
        rescue_comps = [_sigmoid(float(trap_logit))]
        sources.append("gdsc2_parp1_rnf144a_trapping_gate")
        if v14_prob is not None:
            rescue_comps.append(v14_prob)
            sources.append("pillar_e_v14_model")
        primary_prob = max(p_kill_v2, sum(rescue_comps) / float(len(rescue_comps)))
    elif gate_status_override == "RESCUED_BY_S3_DNA" and t1 is not None and t1.s3_score is not None:
        s3_logit = (float(t1.s3_score) - float(s3_cal["s3_center"])) / float(s3_cal["s3_scale"])
        s3_w = float(head_spec.get("s3_component_weight") or 0.65)
        s3_comps = [s3_w * _sigmoid(s3_logit)]
        sources.append("macintyre_s3_hrd_loto_model")
        if v14_prob is not None:
            s3_comps.append(v14_prob)
            sources.append("pillar_e_v14_model")
        primary_prob = max(p_kill_v2, sum(s3_comps) / float(len(s3_comps)))
    else:
        io_w = float((moa or {}).get("Anti_PD1_PDL1", 0.0))
        msi_s = str(getattr(t1, "msi_status", "") or "").strip().upper() if t1 is not None else ""
        tmb_raw = _opt_f(getattr(t1, "tmb_score", None)) if t1 is not None else None
        cxcl10_v = _opt_f(getattr(t2, "z_CXCL10", None)) if t2 is not None else None
        hobit_v = _opt_f(getattr(t2, "hobit_gnly_score", None)) if t2 is not None else None
        tmb_min = float(head_spec.get("tmb_min") or 10.0)
        measured_io = (
            msi_s in ("MSI-H", "MSI_H", "MSI-HIGH")
            or (tmb_raw is not None and tmb_raw >= tmb_min)
            or (cxcl10_v is not None and cxcl10_v >= float(head_spec.get("cxcl10_min") or 1.5))
            or (hobit_v is not None and hobit_v >= float(head_spec.get("hobit_min") or 0.5))
        )
        primary_prob, head_sources, head_warnings = apply_door1_head_steps(
            {
                "p_kill_v2": p_kill_v2,
                "g_contra_v2": g_contra_v2,
                "contra_v2": contra_v2,
                "cin_rna_prob": cin_rna_prob,
                "cin_weight": cin_weight,
                "rs_chek1_z": _opt_f(subgates.get("Door1B_ATR_WEE1_RS_Specific")),
                "atr_wee1_w": float((moa or {}).get("ATR_WEE1_Inhibitor", 0.0)),
                "slfn11_resid_z": _opt_f(subgates.get("z_SLFN11_resid")),
                "dna_fork_w": max(
                    float((moa or {}).get("FOLFOX_Oxaliplatin", 0.0)),
                    float((moa or {}).get("PARP_Inhibitor", 0.0)),
                ),
                "v14_prob": v14_prob,
                "b_prob": b_prob,
                "h_clean": subgates.get("H_clean"),
                "s_sen": subgates.get("S_sen"),
                "io_w": io_w,
                "measured_io": measured_io,
            },
            head_spec,
        )
        sources.extend(head_sources)
        warnings.extend(head_warnings)

    loao_role = str(head_spec.get("sl_ml_loao_role") or "diagnostic_telemetry_only")
    loao_w = float(head_spec.get("sl_ml_loao_composite_weight") or 0.0)
    sl_ml_weight_clamped_reason: Optional[str] = None
    portable = getattr(ml, "sl_v2_portable", None) or {}
    prov = portable.get("provenance") if isinstance(portable, dict) else None
    use_portable = portable if isinstance(portable, dict) else {}
    provenance_ok = isinstance(prov, dict) and bool(prov) and use_portable.get("n_positive") is not None
    if loao_w > 0.0 and not provenance_ok:
        sl_ml_weight_clamped_reason = "PORTABLE_ARTIFACT_MISSING_PROVENANCE"
        loao_w = 0.0
    sl_ml_by_gene: Dict[str, float] = {}
    if loao_role != "omit":
        for g in altered_genes:
            if float(dosage_map.get(g, 1.0)) <= 0.0:
                continue
            gene_scores: List[float] = []
            for d_tok in drug_keys:
                pred_v2 = ml.predict_sl_v2(g, d_tok)
                if pred_v2 is not None and pred_v2.get("score_ensemble") is not None:
                    gene_scores.append(float(pred_v2["score_ensemble"]))
            if gene_scores:
                sl_ml_by_gene[str(g)] = round(max(gene_scores), 6)
    sl_ml_loao_score: Optional[float] = (
        round(max(sl_ml_by_gene.values()), 6) if sl_ml_by_gene else None
    )

    if primary_prob > 0.0:
        w_b = float(head_spec.get("bilinear_weight_if_primary") or 0.0)
    else:
        w_b = float(head_spec.get("bilinear_weight_if_zero") or 0.0)
    signed_b_contrib = round(w_b * (b_prob - 0.5), 6)
    loao_term = loao_w * float(sl_ml_loao_score or 0.0)
    comp = round(max(0.0, min(1.0, primary_prob + signed_b_contrib + loao_term)), 5)

    sources.append("crispro_8d_bilinear_decoder_v2")
    return (
        comp,
        "DOOR_1_PRIMARY_SL",
        "+".join(sources),
        {
            "regimen_combination_mode": regimen_combination_mode,
            "calibrated_response_prob": round(primary_prob, 6),
            "sl_ml_loao_score": sl_ml_loao_score,
            "sl_ml_loao_role": loao_role,
            "sl_ml_loao_composite_weight": loao_w,
            "sl_ml_weight_clamped_reason": sl_ml_weight_clamped_reason,
            "sl_ml_by_gene": sl_ml_by_gene,
            "sl_ml_model_version": "crispro_sl_ml_v2_portable" if sl_ml_by_gene else None,
            "sl_ml_portable_sha256": ml.verified_shas.get("sl_v2_portable") if sl_ml_by_gene else None,
            "sl_dosage_weights": sl_dosage_used,
            "empirical_net_signal": round(emp_net, 6) if emp_net is not None else None,
            "h_plus_v2": round(h_plus_v2, 4),
            "h_minus_v2": round(h_minus_v2, 4),
            "p_kill_v2": round(p_kill_v2, 4),
            "contradiction_score_v2": round(contra_v2, 4),
            "g_contra_v2": round(g_contra_v2, 4),
            "v2_cumulative_hazard_h_plus": round(h_plus_v2, 6),
            "v2_noisy_or_p_kill": round(p_kill_v2, 6),
            "v2_per_drug_hazards": v2_kill.get("per_drug_hazards"),
            "combo_gamma_applied": v2_kill.get("combo_gamma_applied"),
            "v2_genomic_bin_contributions": v2_kill.get("genomic_bin_contributions"),
            "pillar_e_v14_prob": round(v14_prob, 6) if v14_prob is not None else None,
            "v14_head_status": v14_head_status,
            "cin_rna_prob": round(cin_rna_prob, 6) if cin_rna_prob is not None else None,
            "signed_bilinear_contribution": signed_b_contrib,
            "warnings": warnings,
        },
    )


def build_door1_dynamic_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    parp_gate: PARP1FalsificationReceipt,
    ber_active: bool,
    immuno_flagged: bool,
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
    stage: str = "IVB",
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """Rank Door-1 candidates strictly from SHA-locked catalog + SL ML + empirical matrix + Pillar E v14 + 8D bilinear."""
    cat = _load_clinical_gate_catalog()
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=ber_active)
    bev_gate = evaluate_bevacizumab_add_on_gate(
        stage=stage,
        t2=t2,
        t3=t3,
        h_clean=sg["H_clean"],
        s_sen=sg["S_sen"],
        t1=t1,
    )
    sg["bevacizumab_add_on_gate"] = bev_gate
    sg["bevacizumab_gate"] = bev_gate

    altered_genes, variants, gene_dosage_weights = _extract_tier1_alterations_with_dosage(
        t1, ber_active=ber_active
    )

    v14_prob_by_drug: Dict[str, float] = {}
    if sg["H_clean"] is not None and sg["S_sen"] is not None:
        pe14 = _load_v14_module()
        m14 = _load_v14_model()
        try:
            mol14 = build_molecular_inputs_v14(
                t2,
                post_h_clean=float(sg["H_clean"]),
                post_s_sen=float(sg["S_sen"]),
                strict=True,
                menu="all28",
            )
            for row in pe14.predict(
                mol14,
                drugs=m14["training_menus"]["all28"],
                head="v14_unified_all28_logistic_positive",
                model=m14,
                explain=False,
            ):
                v14_prob_by_drug[str(row["drug"])] = float(row["probability"])
        except ValueError:
            v14_prob_by_drug = {}

    bev_decision = str(bev_gate["decision"])
    icon7_gem_receipts = dict(cat["icon7_bevacizumab_gate_audit"]["gem_carbo_icon7_receipts"])
    s3_auroc = float(cat["macintyre_s3_hrd_calibration"]["s3_loto_auroc"])

    altered_upper = {
        str(g).strip().upper()
        for g in altered_genes
        if float(gene_dosage_weights.get(g, 1.0)) > 0.0
    }
    provisional: List[RankedDrugV4] = []
    for raw_spec in cat["door1_candidates"]:
        cond = str(raw_spec.get("condition") or "always")
        if cond == "immuno_intact" and immuno_flagged:
            continue
        if cond == "parp_not_falsified" and parp_gate.falsified:
            continue
        if cond == "requires_co_alteration_groups":
            req_groups = raw_spec.get("required_alteration_groups") or []
            if not req_groups or not all(
                any(str(gene_sym).strip().upper() in altered_upper for gene_sym in grp)
                for grp in req_groups
            ):
                continue

        if raw_spec.get("bevacizumab_modulated"):
            name_map = raw_spec["drug_name_by_bev_decision"]
            cls_map = raw_spec["drug_class_by_bev_decision"]
            moa_map = raw_spec["moa_by_bev_decision"]
            drug_name = str(name_map.get(bev_decision, name_map["DEFAULT"]))
            drug_class = str(cls_map.get(bev_decision, cls_map["DEFAULT"]))
            moa_dict = dict(moa_map.get(bev_decision, moa_map["DEFAULT"]))
            ev_summary = str(raw_spec["evidence_summary_template"]).format(bev_decision=bev_decision)
            extra_rec: Dict[str, Any] = {
                "kelim_k": t3.kelim_k,
                "bevacizumab_gate_decision": bev_decision,
                "bevacizumab_gate_status": bev_gate["status"],
                "mesenchymal_rebound_watch": bev_gate["mesenchymal_rebound_watch"],
            }
            extra_rec.update(icon7_gem_receipts)
            gate_override = None
        elif cond == "parp_not_falsified":
            drug_name = str(raw_spec["drug_name"])
            drug_class = str(raw_spec["drug_class"])
            moa_dict = dict(raw_spec.get("moa") or {})
            ev_summary = parp_gate.reason
            extra_rec = {
                "parp_gate_status": parp_gate.status,
                "s3_loto_auroc": s3_auroc,
            }
            gate_override = parp_gate.status
        else:
            drug_name = str(raw_spec["drug_name"])
            drug_class = str(raw_spec["drug_class"])
            moa_dict = dict(raw_spec.get("moa") or {})
            ev_summary = str(raw_spec["evidence_summary"])
            extra_rec = dict(raw_spec.get("extra_receipts") or {})
            gate_override = raw_spec.get("gate_status_override")

        cand_drugs_raw = raw_spec.get("canonical_drugs")
        cand_drugs_tup: Optional[Tuple[str, ...]] = (
            tuple(str(x) for x in cand_drugs_raw) if cand_drugs_raw else None
        )
        adc_raw = raw_spec.get("adc_antigens")
        adc_tup: Optional[Tuple[str, ...]] = tuple(str(x) for x in adc_raw) if adc_raw else None

        b_score = float(score_moa_bilinear_fn(patient_8d, moa_dict, bilinear_contract))
        comp, g_status, eng_src, receipts = _score_door1_candidate_from_artifacts(
            canonical_drug=str(raw_spec["canonical_drug"]),
            canonical_drugs=cand_drugs_tup,
            regimen_combination_mode=str(raw_spec.get("regimen_combination_mode") or "monotherapy"),
            v14_drug=raw_spec.get("v14_drug"),
            altered_genes=altered_genes,
            variants=variants,
            gene_dosage_weights=gene_dosage_weights,
            v14_prob_by_drug=v14_prob_by_drug,
            b_score=b_score,
            moa=moa_dict,
            adc_antigens=adc_tup,
            adc_payload_key=raw_spec.get("adc_payload_key"),
            subgates=sg,
            gate_status_override=gate_override,
            t1=t1,
            t2=t2,
            t3=t3,
        )
        merged_receipts = dict(receipts)
        merged_receipts.update(extra_rec)
        merged_receipts.setdefault("canonical_drug", str(raw_spec["canonical_drug"]))
        merged_receipts.setdefault(
            "canonical_drugs",
            list(cand_drugs_tup or (str(raw_spec["canonical_drug"]),)),
        )
        if "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB" in (receipts.get("warnings") or []):
            comp = 0.0
            gate_override = "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB"
            merged_receipts["assay_locked_score"] = None
            merged_receipts["assay_lock_reason"] = (
                "Anti-PD-1 withheld until somatic TMB >= 10 or MSI-H is measured. "
                "PD-L1 CPS is not a substitute (KEYNOTE-100 ovarian ORR ~17% at CPS>=10)."
            )
        transfer_scale = _opt_f(raw_spec.get("proxy_class_transfer_scale"))
        if transfer_scale is not None and comp > 0.0:
            comp = round(comp * float(transfer_scale), 4)
            merged_receipts["proxy_class_transfer_scale"] = float(transfer_scale)
            merged_receipts["proxy_class_transfer_sources"] = list(cand_drugs_tup or ())
        final_gate_status = gate_override or g_status
        contra_vars = list(t1.mutations or []) + [
            v for v in variants if v not in (t1.mutations or [])
        ]
        primary_moa_keys = [k for k, v_w in moa_dict.items() if float(v_w or 0.0) >= 0.90]
        contra = evaluate_molecular_contraindication_gate(
            drug={
                "name": " ".join(cand_drugs_tup or (drug_name,)),
                "moa": f"{drug_class} {' '.join(primary_moa_keys)} {drug_name}",
            },
            variants=contra_vars,
        )
        if bool(contra.get("contraindicated")):
            comp = round(comp * float(contra.get("gate_multiplier", 0.0)), 4)
            final_gate_status = str(contra.get("code") or final_gate_status)
            merged_receipts["molecular_contraindication_gate"] = contra
        ranked_row = apply_patient_clinical_gates_to_ranked_drug(
            RankedDrugV4(
                rank=0,
                drug_name=drug_name,
                drug_class=drug_class,
                door="DOOR_1",
                fda_approved=bool(raw_spec["fda_approved"]),
                bilinear_8d_score=round(b_score, 4),
                composite_score=comp,
                evidence_summary=ev_summary,
                statistical_receipts=merged_receipts,
                gate_status=final_gate_status,
                pgx_status=pgx_flag or "SAFE",
                calibrated_response_prob=(
                    merged_receipts.get("calibrated_response_prob")
                    if merged_receipts.get("calibrated_response_prob") is not None
                    else merged_receipts.get("pillar_e_v14_prob")
                ),
                scoring_engine_source=eng_src,
            ),
            canonical_key=str(raw_spec["canonical_drug"]),
            t1=t1,
            t3=t3,
            subgates=sg,
            adc_targeted=bool(adc_tup),
        )
        provisional.append(ranked_row)

    provisional.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score))
    top_10 = provisional[:10]
    for idx, drug in enumerate(top_10, start=1):
        drug.rank = idx
    return top_10, sg
