"""Door-2 Dynamic Drug Scorer — Pillar E v14 + v12 + Signed 8D Bilinear + Evo2 v2 Hazard Bridge (RUO).

Ranks the 8 AUTHORIZED_DOOR2 candidates from SHA-locked Pillar E v14 + v12 + signed 8D bilinear,
and attaches the patient's Evo2-weighted v2 Noisy-OR MoA hazards (`v2_moa24_hazards` & `evo2_gene_dosage_weights`)
into Door-2 statistical receipts so Tier-1 somatic sequence disruption is never orphaned in Door 2.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from api.ml.crispro_unified_ml import get_crispro_unified_ml

from .empirical_admissibility import (
    get_statistical_admissibility_operator,
    get_universal_admissibility_operator,
)
from .pillar_e_v12_integration import (
    _load_pillar_model as _load_v12_model,
    build_molecular_inputs as build_molecular_inputs_v12,
)
from .pillar_e_v14_integration import (
    _load_pillar_model as _load_v14_model,
    _load_v14_module,
    build_adc_surface_from_tier2,
    build_molecular_inputs_v14,
)
from .resources import pillar_e_v12_standalone as _pillar_e_v12_mod
from .schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .v14_artifact_loaders import (
    _BCL2A1_SENSITIVE_GATES,
    _extract_head_regression_params,
    _load_clinical_gate_catalog,
    _opt_f,
    _sigmoid,
    apply_patient_clinical_gates_to_ranked_drug,
    normalize_door2_candidate_meta,
)
from .v14_evo2_tier1_dosage import _extract_tier1_alterations_with_dosage
from .v14_orthogonal_subgates import compute_v14_orthogonal_subgates


def _door2_adc_targeted(moa_dict: Dict[str, Any]) -> bool:
    return any("ADC" in str(k).upper() for k in (moa_dict or {}))


def _door2_wrap_ranked(
    drug: RankedDrugV4,
    *,
    canonical_key: str,
    moa_dict: Dict[str, Any],
    t1: Tier1GenomicInput,
    t3: Tier3KineticsInput,
    subgates: Dict[str, Any],
) -> RankedDrugV4:
    return apply_patient_clinical_gates_to_ranked_drug(
        drug,
        canonical_key=canonical_key,
        t1=t1,
        t3=t3,
        subgates=subgates,
        adc_targeted=_door2_adc_targeted(moa_dict),
    )


def _door2_composite_from_ml(ridge_score: float, b_prob: float) -> float:
    """Compute ML-primary Door 2 composite strictly from Pillar E v14 ridge score + signed 8D bilinear."""
    base_prob = _sigmoid(2.0 * ridge_score)
    return round(0.97 * base_prob + 0.03 * b_prob, 4)


def _is_drug_rna_measured(t2: Tier2TranscriptomicInput, meta: Dict[str, Any]) -> bool:
    """Return True iff at least one required primary RNA biomarker for this Door-2 candidate is measured."""
    req_pairs = meta.get("required_rna_biomarkers") or []
    if not req_pairs:
        return True
    mol_map = t2.pillar_e_molecular or {}
    for pair in req_pairs:
        attr_name = str(pair[0])
        mol_key = str(pair[1])
        if _opt_f(getattr(t2, attr_name, None)) is not None or _opt_f(mol_map.get(mol_key)) is not None:
            return True
    return False


def build_door2_dynamic_ranked_drugs(
    *,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    pgx_flag: str,
    score_moa_bilinear_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
) -> Tuple[List[RankedDrugV4], Dict[str, Any]]:
    """Rank the 8 AUTHORIZED_DOOR2 candidates strictly from SHA-locked Pillar E v14 + v12 + signed 8D bilinear + Evo2 v2 hazards."""
    cat = _load_clinical_gate_catalog()
    door2_meta_map: Dict[str, Dict[str, Any]] = {
        k: normalize_door2_candidate_meta(k, v)
        for k, v in (cat.get("door2_candidates_meta") or {}).items()
    }
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=False)
    adm_op = get_universal_admissibility_operator()
    stat_adm_op = get_statistical_admissibility_operator()
    sg["inadmissible_door2_drugs"] = adm_op.inadmissible_benchmark_records()

    pe14 = _load_v14_module()
    m14 = _load_v14_model()
    m12 = _load_v12_model()
    v14_ridge_params = _extract_head_regression_params(m14, "v14_unified_all28_ridge_positive")
    v14_log_params = _extract_head_regression_params(m14, "v14_unified_all28_logistic_positive")
    v12_log_params = _extract_head_regression_params(m12, "v12_sparse_all28_logistic_q75")

    all28_drugs: List[str] = list(m14["training_menus"]["all28"])
    authorized_keys: List[str] = [
        d
        for d in all28_drugs
        if adm_op.evaluate_compound(d).admissible_door2
        and stat_adm_op.evaluate_compound(d).statistically_admissible
    ]

    h_clean = sg["H_clean"]
    s_sen = sg["S_sen"]
    missing_rna = (not sg["tier2_rna_present"]) or (h_clean is None) or (s_sen is None)
    v2_moa24_map: Dict[str, float] = sg.get("v2_moa24_hazards") or {}
    evo2_dosage_map: Dict[str, float] = sg.get("evo2_gene_dosage_weights") or {}
    _, tier1_variants, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=False)
    live_seq_scores = list((t1.seq_scores if t1 is not None else None) or [])
    ml_v2 = get_crispro_unified_ml()

    v14_ridge_by_drug: Dict[str, Dict[str, Any]] = {}
    v14_log_by_drug: Dict[str, Dict[str, Any]] = {}
    v12_prob_by_drug: Dict[str, float] = {}

    if not missing_rna:
        surface = build_adc_surface_from_tier2(t2)
        mol14 = build_molecular_inputs_v14(
            t2,
            post_h_clean=float(h_clean),
            post_s_sen=float(s_sen),
            strict=False,
            menu="all28",
        )
        for row in pe14.predict(
            mol14,
            drugs=authorized_keys,
            head="v14_unified_all28_ridge_positive",
            model=m14,
            explain=True,
            surface=surface if surface else None,
        ):
            v14_ridge_by_drug[str(row["drug"])] = row
        for row in pe14.predict(
            mol14,
            drugs=authorized_keys,
            head="v14_unified_all28_logistic_positive",
            model=m14,
            explain=False,
        ):
            v14_log_by_drug[str(row["drug"])] = row

        if "v12_sparse_all28_logistic_q75" in m12.get("models", {}):
            menu12 = m12["models"]["v12_sparse_all28_logistic_q75"].get("menu", "all28")
            mol12 = build_molecular_inputs_v12(
                t2,
                post_h_clean=float(h_clean),
                post_s_sen=float(s_sen),
                menu=menu12,
            )
            v12_menu_set = set(m12.get("training_menus", m12.get("menus", {})).get(menu12, []))
            v12_cands = [d for d in authorized_keys if d in v12_menu_set]
            if v12_cands:
                for row in _pillar_e_v12_mod.predict(
                    mol12,
                    drugs=v12_cands,
                    head="v12_sparse_all28_logistic_q75",
                    model=m12,
                ):
                    v12_prob_by_drug[str(row["drug"])] = float(row["probability"])

    ranked: List[RankedDrugV4] = []
    for dkey in authorized_keys:
        meta = door2_meta_map[dkey]
        adm_verdict = adm_op.evaluate_compound(dkey)
        b_score = float(score_moa_bilinear_fn(patient_8d, meta["moa"], bilinear_contract))
        b_prob = _sigmoid(b_score)
        signed_b_contrib = round(0.03 * (b_prob - 0.5), 6)

        # Compute Evo2-weighted v2 somatic hazard alignment across this Door-2 candidate's MoA channels
        moa_weights = meta.get("moa") or {}
        evo2_v2_moa_hazard = round(
            sum(float(w_m) * float(v2_moa24_map.get(m_k, 0.0)) for m_k, w_m in moa_weights.items()),
            6,
        )
        v2_kill = ml_v2.score_multigene_kill_v2(
            variants=tier1_variants,
            seq_scores=live_seq_scores,
            candidate_drugs=(dkey, str(meta["drug_name"])),
            tumor_purity=_opt_f(getattr(t1, "tumor_purity", None)) if t1 is not None else None,
            regimen_mode="monotherapy",
        )
        h_plus_v2 = float(v2_kill.get("h_plus") or 0.0)
        h_minus_v2 = float(v2_kill.get("h_minus") or 0.0)
        p_kill_v2 = float(v2_kill.get("p_kill") or 0.0)
        contra_v2 = float(v2_kill.get("contradiction_score") or 0.0)
        g_contra_v2 = float(v2_kill.get("g_contra") if v2_kill.get("g_contra") is not None else 1.0)
        if h_plus_v2 == 0.0 and evo2_v2_moa_hazard > 0.0:
            h_plus_v2 = float(evo2_v2_moa_hazard)
            p_kill_v2 = float(1.0 - (1.0 / (1.0 + evo2_v2_moa_hazard)))

        drug_rna_measured = (not missing_rna) and _is_drug_rna_measured(t2, meta)
        if not drug_rna_measured:
            req_genes = [str(p[1]) for p in (meta.get("required_rna_biomarkers") or [])]
            warn_list = ["NOT_ASSESSABLE_MISSING_INPUT"]
            if missing_rna:
                warn_list.append("MISSING_POST_H_CLEAN_OR_S_SEN")
            else:
                warn_list.append("UNMEASURED_RNA_BIOMARKER")
            ranked.append(
                _door2_wrap_ranked(
                    RankedDrugV4(
                        rank=0,
                        drug_name=meta["drug_name"],
                        drug_class=meta["drug_class"],
                        door="DOOR_2",
                        fda_approved=bool(meta["fda_approved"]),
                        bilinear_8d_score=round(b_score, 4),
                        composite_score=0.0,
                        evidence_summary=f"NOT_ASSESSABLE_MISSING_INPUT (requires measured {', '.join(req_genes)} RNA): {meta['fdr_family_note']}",
                        statistical_receipts={
                            "status": "NOT_ASSESSABLE_MISSING_INPUT",
                            "canonical_drug": dkey,
                            "admissible": bool(adm_verdict.admissible_door2),
                            "required_rna_genes": req_genes,
                            "rho_H_clean": adm_verdict.metrics.get("rho_H_clean"),
                            "rho_S_sen": adm_verdict.metrics.get("rho_S_sen"),
                            "n_ovarian_donors": adm_verdict.metrics.get("n_ovarian_donors"),
                            "family1_35drug_rho": meta["family1_35drug_rho"],
                            "family1_35drug_bh_q": meta["family1_35drug_bh_q"],
                            "family2_full_library_bh_q": meta["family2_full_library_bh_q"],
                            "prism_matched_vs_venetoclax_bh_q": meta["prism_matched_vs_venetoclax_bh_q"],
                            "fdr_pass_prespecified": meta["fdr_pass_prespecified"],
                            "fdr_status": meta.get("fdr_status"),
                            "platelet_profile": meta.get("platelet_profile"),
                            "h_plus_v2": round(h_plus_v2, 4),
                            "h_minus_v2": round(h_minus_v2, 4),
                            "p_kill_v2": round(p_kill_v2, 4),
                            "contradiction_score_v2": round(contra_v2, 4),
                            "g_contra_v2": round(g_contra_v2, 4),
                            "v2_moa24_hazards": v2_moa24_map,
                            "evo2_v2_moa_hazard": evo2_v2_moa_hazard,
                            "evo2_gene_dosage_weights": evo2_dosage_map,
                            "signed_bilinear_contribution": signed_b_contrib,
                            "warnings": warn_list,
                        },
                        gate_status="NOT_ASSESSABLE_MISSING_INPUT",
                        pgx_status=pgx_flag or "SAFE",
                        calibrated_response_prob=None,
                        scoring_engine_source="pillar_e_v14_missing_input",
                    ),
                    canonical_key=dkey,
                    moa_dict=meta.get("moa") or {},
                    t1=t1,
                    t3=t3,
                    subgates=sg,
                )
            )
            continue

        ridge_row = v14_ridge_by_drug[dkey]
        log_row = v14_log_by_drug[dkey]
        ridge_score = float(ridge_row["score"])
        v14_prob = float(log_row["probability"])
        v12_prob = v12_prob_by_drug.get(dkey)

        row_warnings = list(ridge_row.get("warnings_and_flags") or [])
        active_gate = str(ridge_row.get("active_mechanistic_gate") or "")
        if (
            _opt_f(t2.post_BCL2A1_z) is not None
            and float(t2.post_BCL2A1_z) > 1.0
            and active_gate in _BCL2A1_SENSITIVE_GATES
        ):
            row_warnings.append("BH3_ESCAPE_BCL2A1_HIGH")

        comp = _door2_composite_from_ml(ridge_score, b_prob)

        ranked.append(
            _door2_wrap_ranked(
                RankedDrugV4(
                    rank=0,
                    drug_name=meta["drug_name"],
                    drug_class=meta["drug_class"],
                    door="DOOR_2",
                    fda_approved=bool(meta["fda_approved"]),
                    bilinear_8d_score=round(b_score, 4),
                    composite_score=comp,
                    evidence_summary=(
                        f"Pillar E v14 ({ridge_row.get('active_mechanistic_gate')}) artifact-ranked Door 2 candidate. "
                        f"{meta['fdr_family_note']}"
                    ),
                    statistical_receipts={
                        "status": "ASSESSABLE",
                        "canonical_drug": dkey,
                        "admissible": bool(adm_verdict.admissible_door2),
                        "rho_H_clean": adm_verdict.metrics.get("rho_H_clean"),
                        "rho_S_sen": adm_verdict.metrics.get("rho_S_sen"),
                        "n_ovarian_donors": adm_verdict.metrics.get("n_ovarian_donors"),
                        "v14_ridge_score": round(ridge_score, 6),
                        "v14_logistic_prob": round(v14_prob, 6),
                        "v12_all28_q75_prob": round(v12_prob, 6) if v12_prob is not None else None,
                        "v14_ridge_head_params": v14_ridge_params,
                        "v14_logistic_head_params": v14_log_params,
                        "v12_q75_head_params": v12_log_params,
                        "active_mechanistic_gate": ridge_row.get("active_mechanistic_gate"),
                        "driver_breakdown": ridge_row.get("driver_breakdown"),
                        "family1_35drug_rho": meta["family1_35drug_rho"],
                        "family1_35drug_bh_q": meta["family1_35drug_bh_q"],
                        "family2_full_library_bh_q": meta["family2_full_library_bh_q"],
                        "prism_matched_vs_venetoclax_bh_q": meta["prism_matched_vs_venetoclax_bh_q"],
                        "fdr_pass_prespecified": meta["fdr_pass_prespecified"],
                        "fdr_status": meta.get("fdr_status"),
                        "platelet_profile": meta.get("platelet_profile"),
                        "posthoc_13drug_panel_label": "POST_HOC_EXPLORATORY_SUBSET_SUMMARY_ONLY",
                        "h_plus_v2": round(h_plus_v2, 4),
                        "h_minus_v2": round(h_minus_v2, 4),
                        "p_kill_v2": round(p_kill_v2, 4),
                        "contradiction_score_v2": round(contra_v2, 4),
                        "g_contra_v2": round(g_contra_v2, 4),
                        "evo2_v2_moa_hazard": evo2_v2_moa_hazard,
                        "evo2_gene_dosage_weights": evo2_dosage_map,
                        "signed_bilinear_contribution": signed_b_contrib,
                        "warnings": row_warnings,
                    },
                    gate_status="DOOR_2_TARGET_PERSONALIZED",
                    pgx_status=pgx_flag or "SAFE",
                    calibrated_response_prob=round(v14_prob, 4),
                    scoring_engine_source="pillar_e_v14_model+pillar_e_v12_model+crispro_8d_bilinear_v2+evo2_sae_dosage_v1",
                ),
                canonical_key=dkey,
                moa_dict=meta.get("moa") or {},
                t1=t1,
                t3=t3,
                subgates=sg,
            )
        )

    # Catalog-declared proxy candidates (not screened in PRISM) inherit a scaled composite from their
    # PRISM-trained head drug; only emitted when the head row was itself assessable.
    head_rows = {
        str((r.statistical_receipts or {}).get("canonical_drug")): r
        for r in ranked
        if (r.statistical_receipts or {}).get("status") == "ASSESSABLE"
    }
    for pkey, pmeta in door2_meta_map.items():
        head_key = pmeta.get("proxy_prism_head_drug")
        scale = _opt_f(pmeta.get("proxy_transfer_scale"))
        if not head_key or scale is None or pkey in authorized_keys or head_key not in head_rows:
            continue
        head_row = head_rows[head_key]
        if not _is_drug_rna_measured(t2, pmeta):
            continue
        p_b_score = float(score_moa_bilinear_fn(patient_8d, pmeta["moa"], bilinear_contract))
        p_rec = dict(head_row.statistical_receipts or {})
        p_rec.update(
            {
                "canonical_drug": pkey,
                "proxy_prism_head_drug": head_key,
                "proxy_transfer_scale": float(scale),
                "head_composite_score": head_row.composite_score,
                "signed_bilinear_contribution": round(0.03 * (_sigmoid(p_b_score) - 0.5), 6),
                "platelet_profile": pmeta.get("platelet_profile"),
                "fdr_pass_prespecified": pmeta.get("fdr_pass_prespecified"),
                "fdr_status": pmeta.get("fdr_status"),
                "family1_35drug_bh_q": pmeta.get("family1_35drug_bh_q"),
                "family2_full_library_bh_q": pmeta.get("family2_full_library_bh_q"),
                "fdr_family_note": pmeta.get("fdr_family_note"),
            }
        )
        ranked.append(
            _door2_wrap_ranked(
                RankedDrugV4(
                    rank=0,
                    drug_name=pmeta["drug_name"],
                    drug_class=pmeta["drug_class"],
                    door="DOOR_2",
                    fda_approved=bool(pmeta["fda_approved"]),
                    bilinear_8d_score=round(p_b_score, 4),
                    composite_score=round(float(head_row.composite_score) * float(scale), 4),
                    evidence_summary=(
                        f"Proxy-transfer from PRISM-trained {head_key} (scale {scale}). {pmeta.get('fdr_family_note', '')}"
                    ),
                    statistical_receipts=p_rec,
                    gate_status="DOOR_2_TARGET_PERSONALIZED",
                    pgx_status=pgx_flag or "SAFE",
                    calibrated_response_prob=head_row.calibrated_response_prob,
                    scoring_engine_source="pillar_e_v14_proxy_transfer+crispro_8d_bilinear_v2",
                ),
                canonical_key=pkey,
                moa_dict=pmeta.get("moa") or {},
                t1=t1,
                t3=t3,
                subgates=sg,
            )
        )

    ranked.sort(key=lambda d: (-d.composite_score, -d.bilinear_8d_score, d.drug_name))
    for idx, drug in enumerate(ranked, start=1):
        drug.rank = idx
    return ranked, sg
