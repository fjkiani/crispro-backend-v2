"""Post-routing assembly: pillars, trials, claim8, and TherapyFitV4Response."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.trials.door_matched_lift import (
    door_lift_table4_receipt,
    ranked_trials_8d_for_active_door,
)
from api.services.trials.moa_609_ranker import rank_trials_609_signed8d

from .genomic_resolvers import _append_aacr2026_mechanistic_sl_drugs
from .ml_regime_fusion import _fuse_ml_and_claim8_two_regime
from .ovarian_two_door_track import is_ovarian_cancer_type
from .pillar_e_v12_integration import build_pillar_e_v12_receipt
from .pillar_e_v14_integration import build_adc_surface_from_tier2, build_pillar_e_v14_receipt
from .schemas import (
    PARP1FalsificationReceipt,
    RankedDrugV4,
    TherapyFitV4Request,
    TherapyFitV4Response,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from .v14_artifact_loaders import (
    _load_clinical_gate_catalog,
    apply_patient_clinical_gates_to_ranked_drug,
    partition_drugs_by_clinical_phase,
)


def _sae_next_hit_trajectory(
    t1: Tier1GenomicInput,
    ranked_drugs: List[RankedDrugV4],
) -> Optional[Dict[str, Any]]:
    """Score the patient's own variants against the regimens that actually ranked."""
    policy = (_load_clinical_gate_catalog() or {}).get("sae_next_hit_policy") or {}
    ddr_genes = {str(g).strip().upper() for g in (policy.get("ddr_or_reversion_genes") or []) if g}
    mutations = [m for m in (t1.mutations or []) if isinstance(m, dict)]
    emp = get_empirical_gene_drug_matrix()
    rev_genes = {
        str(g).strip().upper()
        for g in ((getattr(emp, "reversion_binding_spec", None) or {}).get("genes") or [])
        if g
    }
    relevant: List[Dict[str, Any]] = []
    for mut in mutations:
        gene = str(mut.get("gene") or "").strip().upper()
        reverted = bool(mut.get("reversion") or mut.get("is_reversion") or mut.get("restores_reading_frame"))
        if gene and (gene in ddr_genes or gene in rev_genes or reverted):
            relevant.append(mut)
    if not relevant:
        return None
    top_n = int(policy.get("top_n_regimens") or 5)
    regimen_hazards: List[Dict[str, Any]] = []
    seen: set[Tuple[str, ...]] = set()
    for drug in ranked_drugs[:top_n]:
        receipts = drug.statistical_receipts if isinstance(drug.statistical_receipts, dict) else {}
        raw_drugs = receipts.get("canonical_drugs") or [receipts.get("canonical_drug")]
        names = [str(n).strip() for n in raw_drugs if n]
        if not names:
            continue
        mode = str(receipts.get("regimen_combination_mode") or "monotherapy")
        key = tuple(names) + (mode,)
        if key in seen:
            continue
        seen.add(key)
        regimen_hazards.append(
            {
                "drug_name": drug.drug_name,
                "canonical_drugs": names,
                "regimen_combination_mode": mode,
                "hazard": emp.compute_noisy_or_regimen_hazard(
                    variants=relevant,
                    seq_scores=list(getattr(t1, "seq_scores", None) or []),
                    drug_names=names,
                    regimen_mode=mode,
                ),
            }
        )
    return {
        "v2_therapy_switch_hazards": {
            "artifact_sha256": emp.multigene_v2_canonical_sha256,
            "source_variant_genes": sorted({str(m.get("gene") or "").strip().upper() for m in relevant}),
            "regimen_hazards": regimen_hazards,
        }
    }


def _min_recommendable_composite_score() -> float:
    """Catalog floor. Scores at or below it do not pad a ranked list."""
    raw = (_load_clinical_gate_catalog() or {}).get("min_recommendable_composite_score", 0.15)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.15
from .v14_subgates import compute_v14_orthogonal_subgates


def _therapy_is_combination(drug: RankedDrugV4) -> bool:
    receipts = drug.statistical_receipts if isinstance(drug.statistical_receipts, dict) else {}
    return str(receipts.get("regimen_combination_mode") or "").strip().lower() == "combination"


def _like_with_like_monotherapies(
    ranked_drugs: List[RankedDrugV4],
    combinations: List[RankedDrugV4],
) -> List[RankedDrugV4]:
    """Rank single agents, including combo constituents, so a doublet cannot hide a weaker platinum."""
    monos: List[RankedDrugV4] = [d for d in ranked_drugs if not _therapy_is_combination(d)]
    seen = {d.drug_name.lower() for d in monos}
    for combo in combinations:
        per = (combo.statistical_receipts or {}).get("v2_per_drug_hazards") or {}
        if not isinstance(per, dict):
            continue
        for drug, haz in per.items():
            if not isinstance(haz, dict):
                continue
            label = str(drug)
            if label.lower() in seen or any(label.lower() in n.lower() for n in seen):
                continue
            pk = float(haz.get("p_kill") or 0.0)
            monos.append(
                RankedDrugV4(
                    rank=0,
                    drug_name=label,
                    drug_class="constituent_monotherapy",
                    door=combo.door,
                    fda_approved=False,
                    bilinear_8d_score=0.0,
                    composite_score=pk,
                    evidence_summary="Like-with-like constituent monotherapy hazard from the parent regimen.",
                    statistical_receipts={
                        "p_kill_v2": pk,
                        "h_plus_v2": haz.get("h_plus"),
                        "platinum_component_weight": haz.get("platinum_component_weight"),
                        "source": "constituent_monotherapy",
                    },
                    gate_status="CONSTITUENT_MONOTHERAPY",
                    scoring_engine_source="crispro_multigene_kill_v2_constituent",
                )
            )
            seen.add(label.lower())
    monos.sort(key=lambda d: (-float(d.composite_score), d.drug_name))
    return [RankedDrugV4(**{**d.model_dump(), "rank": i}) for i, d in enumerate(monos, start=1)]


def _build_clinical_readiness_summary(
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    *,
    rna_present: bool,
) -> Dict[str, Any]:
    """Enumerate unmeasured inputs; never fabricate HRD/TMB/CA-125/RNA when absent."""
    next_required: List[Dict[str, str]] = []
    if t1.hrd_score is None or t1.tmb_score is None:
        next_required.append(
            {
                "assay": "Somatic CGP/NGS",
                "targets": "HRD score, TMB, TOP1/CCNE1 CNA",
                "why": "Door-1/2 routing, PARP falsification, and ADC/CCNE1 context require measured somatic profiling.",
            }
        )
    if not rna_present:
        next_required.append(
            {
                "assay": "Post-Cycle-4 biopsy or ascites/fluid RNA",
                "targets": "H_clean, S_sen, post_DDR, SLFN11",
                "why": "Tier-2 two-door softmax and Door-2 anvil scheduling require transcriptomic thermometers.",
            }
        )
    if t3.ca125_baseline is None and not t3.ca125_series:
        next_required.append(
            {
                "assay": "Serial CA-125",
                "targets": ">=2 timepoints with treatment dates",
                "why": "KELIM / resistance Prophet Signal-3 needs kinetics, not a single snapshot.",
            }
        )
    next_required.append(
        {
            "assay": "Marrow and renal monitoring",
            "targets": "platelets, eGFR, urine protein",
            "why": "Gates Gem/ATR marrow caution (homozygous MANS) and documents bevacizumab proteinuria hold.",
        }
    )
    return {
        "tier2_rna_present": rna_present,
        "hrd_measured": t1.hrd_score is not None,
        "tmb_measured": t1.tmb_score is not None,
        "ca125_kinetics_measured": bool(t3.ca125_series and len(t3.ca125_series) >= 2),
        "next_required_assays": next_required,
    }


def _gate_ranked_drugs_for_response(
    ranked: List[RankedDrugV4],
    *,
    t1: Tier1GenomicInput,
    t3: Tier3KineticsInput,
    subgates: Dict[str, Any],
    cancer_type: str = "",
) -> Tuple[List[RankedDrugV4], List[RankedDrugV4], List[Dict[str, Any]]]:
    out: List[RankedDrugV4] = []
    for rd in ranked:
        receipts = rd.statistical_receipts if isinstance(rd.statistical_receipts, dict) else {}
        if receipts.get("clinical_phase_source"):
            out.append(rd)
            continue
        dkey = str(receipts.get("canonical_drug") or rd.drug_name or "").lower()
        adc_targeted = "ADC" in (rd.drug_class or "").upper()
        out.append(
            apply_patient_clinical_gates_to_ranked_drug(
                rd,
                canonical_key=dkey,
                t1=t1,
                t3=t3,
                subgates=subgates,
                adc_targeted=adc_targeted,
                cancer_type=cancer_type,
            )
        )
    # Zero-kill or contraindicated regimens are not rankable therapy options: expel them to the blacklist.
    eligible: List[RankedDrugV4] = []
    not_assessable: List[RankedDrugV4] = []
    expelled: List[Dict[str, Any]] = []
    for rd in out:
        receipts = rd.statistical_receipts if isinstance(rd.statistical_receipts, dict) else {}
        g_contra = receipts.get("g_contra")
        contraindicated = g_contra is not None and float(g_contra) <= 0.0
        if str(rd.gate_status or "").upper().startswith("NOT_ASSESSABLE") and float(rd.composite_score) <= 0.0:
            not_assessable.append(rd)
        elif 0.0 < float(rd.composite_score) < _min_recommendable_composite_score():
            expelled.append(
                {
                    "drug_name": rd.drug_name,
                    "status": "BELOW_MIN_RECOMMENDABLE_COMPOSITE",
                    "reason": (
                        f"Expelled from ranking: composite_score={float(rd.composite_score):.4f} "
                        f"< min_recommendable_composite_score={_min_recommendable_composite_score():.2f}"
                    ),
                    "composite_score": float(rd.composite_score),
                    "door": rd.door,
                    "statistical_receipts": receipts,
                }
            )
        elif float(rd.composite_score) <= 0.0 or contraindicated:
            expelled.append(
                {
                    "drug_name": rd.drug_name,
                    "status": str(rd.gate_status or ("CONTRAINDICATED" if contraindicated else "ZERO_COMPOSITE")),
                    "reason": (
                        f"Expelled from ranking: composite_score={float(rd.composite_score):.4f}"
                        + (f", g_contra={float(g_contra):.4f}" if g_contra is not None else "")
                    ),
                    "composite_score": float(rd.composite_score),
                    "door": rd.door,
                }
            )
        else:
            eligible.append(rd)
    eligible.sort(key=lambda d: (-float(d.composite_score), -float(d.bilinear_8d_score), str(d.drug_name)))
    ranked_out = [
        RankedDrugV4(**{**item.model_dump(), "rank": idx})
        for idx, item in enumerate(eligible, start=1)
    ]
    return ranked_out, not_assessable, expelled


def finalize_therapy_fit_v4_score(
    *,
    req: TherapyFitV4Request,
    cancer: str,
    patient_8d: Dict[str, float],
    t1: Tier1GenomicInput,
    t2: Tier2TranscriptomicInput,
    t3: Tier3KineticsInput,
    artifact_locks: Dict[str, str],
    bilinear_contract: Dict[str, Any],
    moa_class_scores: Dict[str, float],
    parp_gate: PARP1FalsificationReceipt,
    pgx_flag: str,
    active_door: str,
    door_rationale: str,
    ranked_drugs: List[RankedDrugV4],
    blacklisted: List[Dict[str, Any]],
    two_door_receipt: Dict[str, Any],
    pan_cancer_routing: Optional[Dict[str, Any]],
    post_h_clean: Optional[float],
    ber_status: Dict[str, Any],
    rna_present: bool,
) -> TherapyFitV4Response:
    tier_completeness = {
        "tier1_dna_present": bool(
            t1.mutations
            or t1.mbd4_lof
            or t1.tp53_mut
            or t1.kras_mut
            or t1.braf_mut
            or t1.egfr_activating_mut
            or t1.brca1_mut
            or t1.brca2_mut
            or t1.ccne1_amp
        ),
        "tier2_rna_present": rna_present,
        "tier3_kinetics_present": bool(t3.kelim_k is not None or t3.ca125_baseline is not None or t3.ca125_series),
    }

    if "v14_orthogonal_subgates" not in two_door_receipt:
        two_door_receipt["v14_orthogonal_subgates"] = compute_v14_orthogonal_subgates(
            t1, t2, t3, ber_active=ber_status["active"], cancer_type=cancer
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

    adc_surface = (build_adc_surface_from_tier2(t2) or None) if is_ovarian_cancer_type(cancer) else None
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
        ranked_drugs,
        t1,
        patient_8d,
        bilinear_contract,
        pgx_flag,
        active_door=active_door,
    )
    if pan_cancer_routing is None:
        pan_cancer_routing = {}
    pan_cancer_routing["aacr2026_mechanistic_sl"] = aacr_sl_notes

    trial_subgates = two_door_receipt.get("v14_orthogonal_subgates")
    if isinstance(trial_subgates, dict) and req.breast_subtype:
        trial_subgates = {**trial_subgates, "patient_breast_subtype": req.breast_subtype}
    trials_609_res = rank_trials_609_signed8d(
        patient_8d,
        top_k=10,
        disease_query=cancer,
        active_door=active_door,
        contraindicated_blacklist=blacklisted,
        parp_falsified=bool(parp_gate.falsified) if is_ovarian_cancer_type(cancer) else False,
        v14_subgates=trial_subgates,
        patient_country=req.patient_country,
        patient_location=req.patient_location,
    )
    pan_cancer_routing["ranked_trials_609_top10"] = trials_609_res.get("ranked") or []
    pan_cancer_routing["international_only_trials_609"] = trials_609_res.get("international_only_trials") or []

    claim8_two_regime = _fuse_ml_and_claim8_two_regime(
        ranked_drugs=ranked_drugs,
        patient_8d=patient_8d,
        t1=t1,
        t2=t2,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
        artifact_locks=artifact_locks,
    )

    subgates = (two_door_receipt or {}).get("v14_orthogonal_subgates")
    if not isinstance(subgates, dict):
        subgates = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=False)
    ranked_drugs_out, not_assessable_drugs, expelled_drugs = _gate_ranked_drugs_for_response(
        ranked_drugs, t1=t1, t3=t3, subgates=subgates, cancer_type=cancer
    )
    sae_next_hit_trajectory = _sae_next_hit_trajectory(t1, ranked_drugs_out)
    blacklisted = [dict(b) if isinstance(b, dict) else b for b in blacklisted]
    by_bl_name = {str(b.get("drug_name")): b for b in blacklisted if isinstance(b, dict)}
    for e in expelled_drugs:
        existing = by_bl_name.get(e["drug_name"])
        if existing is None:
            blacklisted.append(e)
        else:
            existing.setdefault("composite_score", e["composite_score"])
            existing.setdefault("door", e["door"])
    for b in blacklisted:
        if isinstance(b, dict):
            b.setdefault("composite_score", 0.0)
            b.setdefault("door", "CONTRAINDICATED")
    bedside_clinical_drugs, preclinical_mechanistic_probes, exploratory_fdr_failed_drugs = partition_drugs_by_clinical_phase(
        ranked_drugs_out, cancer_type=cancer
    )
    ranked_combinations = [d for d in ranked_drugs_out if _therapy_is_combination(d)]
    ranked_monotherapies = _like_with_like_monotherapies(ranked_drugs_out, ranked_combinations)
    hammer_protocol = (two_door_receipt or {}).get("hammer_and_anvil_protocol")
    kill_chain_bridge = req.kill_chain_signals or (two_door_receipt or {}).get("kill_chain_bridge")
    clinical_readiness = _build_clinical_readiness_summary(t1, t2, t3, rna_present=rna_present)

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
            "loto_benchmark_summary": bilinear_contract.get("loto_validation_summary")
            or bilinear_contract.get("loto_benchmark_summary"),
            "table4_door_matched_lift": table4_lift,
            "claim8_two_regime": claim8_two_regime,
        },
        parp_falsification_gate=parp_gate if is_ovarian_cancer_type(cancer) else None,
        ranked_drugs=ranked_drugs_out,
        bedside_clinical_drugs=bedside_clinical_drugs,
        preclinical_mechanistic_probes=preclinical_mechanistic_probes,
        exploratory_fdr_failed_drugs=exploratory_fdr_failed_drugs,
        ranked_monotherapies=ranked_monotherapies,
        ranked_combinations=ranked_combinations,
        hammer_and_anvil_protocol=hammer_protocol if isinstance(hammer_protocol, dict) else None,
        clinical_readiness_summary=clinical_readiness,
        kill_chain_bridge=kill_chain_bridge if isinstance(kill_chain_bridge, dict) else None,
        ranked_trials_8d=ranked_trials_8d,
        blacklisted_drugs=blacklisted,
        not_assessable_drugs=not_assessable_drugs,
        pan_cancer_routing=pan_cancer_routing,
        tier_completeness=tier_completeness,
        artifact_locks=artifact_locks,
        pillar_e_v12=pillar_e_v12,
        pillar_e_v14=pillar_e_v14,
        sae_next_hit_trajectory=sae_next_hit_trajectory,
    )