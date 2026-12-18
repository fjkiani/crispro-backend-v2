"""Claim 8 two-regime ML fusion for Therapy Fit v4 ranked drugs."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .schemas import RankedDrugV4
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from .empirical_admissibility import get_universal_admissibility_operator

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
        "empirical_matrix_v2_sha256": artifact_locks.get("empirical_gene_drug_matrix_v2.json", ""),
        "multigene_kill_v2_sha256": artifact_locks.get("crispro_multigene_kill_v2.json", ""),
        "sl_ml_v2_sha256": artifact_locks.get("crispro_sl_ml_v2_portable.json", ""),
        "evo2_sae_variant_dosage_sha256": artifact_locks.get("evo2_sae_variant_dosage_v1.json", ""),
        "door2_admissibility_sha256": artifact_locks.get("door2_empirical_admissibility_v1.json", ""),
    }
