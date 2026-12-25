"""Ovarian HGSOC two-door track (v9 ledger + Pillar E v14 dynamic ranking)."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from .artifact_locks import S_SEN_CUT
from .empirical_admissibility import get_universal_admissibility_operator
from .genomic_resolvers import _mut_genes
from .resources import ovarian_two_door_standalone_v9 as v9_ledger
from .schemas import PARP1FalsificationReceipt, RankedDrugV4, TherapyFitV4Request
from .two_door_arbiter import score_ovarian_case
from .v14_subgates import (
    build_door1_dynamic_ranked_drugs,
    build_door2_dynamic_ranked_drugs,
    is_tier2_rna_present,
)

_OVARIAN_CANCERS = frozenset(
    {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs", "ovarian_hgsoc"}
)


def is_ovarian_cancer_type(cancer: str) -> bool:
    return cancer.strip().lower() in _OVARIAN_CANCERS


def run_ovarian_two_door_track(
    *,
    req: TherapyFitV4Request,
    t1,
    t2,
    t3,
    patient_8d: Dict[str, float],
    bilinear_contract: Dict[str, Any],
    parp_gate: PARP1FalsificationReceipt,
    ber_status: Dict[str, Any],
    immuno_status: Dict[str, Any],
    pgx_flag: str,
    active_door: str,
    door_rationale: str,
    post_h_clean: Optional[float],
    score_moa_bilinear_fn: Callable[..., float],
) -> Tuple[str, str, List[RankedDrugV4], List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    ranked_drugs: List[RankedDrugV4] = []
    blacklisted: List[Dict[str, Any]] = []
    two_door_receipt: Dict[str, Any] = {}
    rna_present = is_tier2_rna_present(t2)
    effective_post_ddr = t2.post_DDR if t2.post_DDR is not None else t2.post_DDR_proxy_4

    if not rna_present and post_h_clean is None and t2.post_S_sen is None and effective_post_ddr is None:
        two_door_receipt = {
            "status": "NOT_ASSESSABLE_MISSING_INPUT",
            "rna_door_status": "NOT_ASSESSABLE_MISSING_INPUT",
            "tier2_rna_present": False,
            "reason": "NOT_ASSESSABLE_MISSING_INPUT: tier2_rna_present is False; post_H_clean / post_S_sen / post_DDR not measured.",
        }
    elif post_h_clean is not None and effective_post_ddr is not None:
        try:
            arb_payload = {
                "patient_id": req.patient_id,
                "timepoint": "post_nact" if (post_h_clean is not None or t2.timepoint in {"post_nact", "surgical_ascites"}) else "pre_treatment",
                "post_H_clean": float(post_h_clean),
                "post_DDR": float(effective_post_ddr),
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
            score_moa_bilinear_fn=score_moa_bilinear_fn,
        )
        ranked_drugs.extend(d2_drugs)
        two_door_receipt["v14_orthogonal_subgates"] = sg_d2
        buf_str = f"{sg_d2['buffer']:.2f}" if sg_d2.get("buffer") is not None else "NOT_ASSESSABLE_MISSING_INPUT"
        door_rationale = (
            f"{door_rationale} Artifact-backed Pillar E v14/v12 Door 2 ranking "
            f"(buffer={buf_str}, top={ranked_drugs[0].drug_name if ranked_drugs else 'N/A'})."
        )
        blacklisted = list(get_universal_admissibility_operator().inadmissible_benchmark_records())
        if parp_gate.falsified:
            blacklisted.append(
                {
                    "drug_name": "Olaparib / Niraparib",
                    "status": parp_gate.status,
                    "reason": parp_gate.reason,
                }
            )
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
            b_score = score_moa_bilinear_fn(patient_8d, item["moa"], bilinear_contract)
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
            score_moa_bilinear_fn=score_moa_bilinear_fn,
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
                        "s3_oof_auroc_n98": parp_gate.s3_oof_auroc_n98,
                        "clinical_plus_s3_oof_auroc_n98": parp_gate.clinical_plus_s3_oof_auroc_n98,
                        "gdsc2_mbd4_status": parp_gate.gdsc2_mbd4_status,
                        "parp1_mwu_p": parp_gate.parp1_mwu_p,
                        "parp1_direction": parp_gate.parp1_direction,
                        "parp1_tost_p": parp_gate.parp1_tost_p,
                        "parp1_lof_n": parp_gate.parp1_lof_n,
                        "parp1_wt_n": parp_gate.parp1_wt_n,
                        "mbd4_lof_unique_patients_n": parp_gate.mbd4_lof_unique_patients_n,
                        "biallelic_mss_n": parp_gate.biallelic_mss_n,
                        "parp1_expr_vs_gdsc2_parp_z_spearman_rho": (
                            parp_gate.parp1_expr_vs_gdsc2_parp_z_spearman_rho
                        ),
                        "parp1_rho_provenance": parp_gate.parp1_rho_provenance,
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

    if not rna_present and not any("DT2216" in d.drug_name for d in ranked_drugs):
        ranked_drugs.append(
            RankedDrugV4(
                rank=0,
                drug_name="DT2216 (VHL-Recruiting Platelet-Sparing BCL-XL [BCL2L1] PROTAC)",
                drug_class="BCL2L1 degrader",
                door="DOOR_2",
                fda_approved=False,
                bilinear_8d_score=0.0,
                composite_score=0.0,
                evidence_summary=(
                    "Door 2 persister compartment is visible but not scored until post-cycle-4 "
                    "RNA (H_clean / S_sen) and 14-21d post-nadir platelets >= 100k are measured. "
                    "NCT06964009."
                ),
                statistical_receipts={
                    "canonical_drug": "dt2216",
                    "nct": "NCT06964009",
                    "assay_locked_score": None,
                    "execution_gates": [
                        "post_cycle4_rna_H_clean_S_sen",
                        "platelets_14_21d_post_nadir_gte_100k",
                    ],
                },
                gate_status="NOT_ASSESSABLE_NEEDS_POST_CYCLE4_RNA",
            )
        )

    active_subgates = two_door_receipt.get("v14_orthogonal_subgates") or {}
    pan_cancer_routing = {
        "tumor_track": "OVARIAN_TWO_DOOR",
        "upstream_ber": ber_status,
        "immunoediting_escape": immuno_status,
        "mbd4_sae": ber_status.get("mbd4"),
        "v14_orthogonal_subgates": active_subgates,
        "bevacizumab_add_on_gate": active_subgates.get("bevacizumab_add_on_gate"),
    }
    two_door_receipt["hammer_and_anvil_protocol"] = {
        "active_door": active_door,
        "phase_a_hammer_proliferative": {
            "door": "DOOR_1_DDR_REPLICATION_STRESS",
            "active": active_door == "DOOR_1_DDR_REPLICATION_STRESS",
            "rationale": "Door 1 proliferative DDR/replication-stress strike on dividing clones.",
        },
        "phase_b_anvil_persister_sweep": {
            "door": "DOOR_2_HIBERNATION_SENOLYTIC",
            "active": active_door == "DOOR_2_HIBERNATION_SENOLYTIC",
            "status": (
                "AWAITING_POST_CYCLE4_RNA"
                if not rna_present
                else ("ACTIVE" if active_door == "DOOR_2_HIBERNATION_SENOLYTIC" else "INACTIVE")
            ),
            "drug": "DT2216",
            "nct": "NCT06964009",
            "require_platelet_recovery_post_nadir": True,
            "execution_gates": [
                "post_cycle4_rna_H_clean_S_sen",
                "platelets_14_21d_post_nadir_gte_100k",
            ],
            "rationale": "Door 2 dormant persister senolytic sweep after marrow recovery.",
        },
    }
    return active_door, door_rationale, ranked_drugs, blacklisted, two_door_receipt, pan_cancer_routing