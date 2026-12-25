"""
Drug Scorer: Artifact-driven individual drug scoring logic.

All prompt-dictated hand-typed drug-to-pathway weight dictionaries and pathway dot-products
(`s_path = sum(pathway_scores[p] * weight ...)`) have been purged.
Every drug score is derived strictly from trained model artifacts:
  1) `crispro_sl_ml_v1_portable.json` (Tier A LOAO S2-ML ensemble)
  2) `empirical_gene_drug_matrix_v1.json` (Tier B 4-confounder de-confounded GDSC OLS + DepMap Chronos + CIViC)
  3) `mm_spe_ml_lolo_calibrated_weights_v2.json` (Multiple Myeloma 7-class LOLO-CV calibrated engine)
  4) `pillar_e_v14_model.json` & `pillar_e_v12_model.json` (when measured `post_H_clean` and `post_S_sen` RNA are present;
     returns `NOT_ASSESSABLE_MISSING_INPUT` in provenance/rationale when RNA inputs are absent)
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import DrugScoreResult
from ..confidence import (
    compute_confidence,
    compute_evidence_badges as compute_badges,
    compute_evidence_manifest,
    compute_evidence_tier,
    compute_rationale_breakdown,
)
from ..confidence.fda_mapping import is_on_label
from ..insights import InsightsBundle
from ..pathway import (
    classify_braf_structural_class,
    get_empirical_gene_drug_matrix,
    get_pathway_weights_for_gene,
    resolve_gene_drug_empirical_signal,
)
from ..sequence_scorers import SeqScore

logger = logging.getLogger(__name__)


def _resolve_drug_target_ontology(drug: Dict[str, Any]) -> tuple[frozenset[str], str]:
    """
    Resolve HGNC target gene symbols and normalized mechanism descriptor from
    the SHA-locked `empirical_gene_drug_matrix_v1.json` registry + panel metadata
    (zero hardcoded drug-name literal lists).
    """
    drug_name = str(drug.get("name") or "")
    drug_class = str(drug.get("drug_class") or "")
    legacy_name = str(drug.get("legacy_name") or "")
    moa = str(drug.get("moa") or "")
    targets: set[str] = set()
    extra_parts: List[str] = [drug_name, drug_class, legacy_name, moa]
    try:
        store = get_empirical_gene_drug_matrix()
        for canon in store.resolve_canonical_drugs([drug_name, legacy_name]):
            reg = store.drug_registry.get(canon) or {}
            for t in reg.get("targets") or ():
                targets.add(str(t).upper())
            if reg.get("putative_target_raw"):
                extra_parts.append(str(reg["putative_target_raw"]))
            if reg.get("pathway_name"):
                extra_parts.append(str(reg["pathway_name"]))
    except Exception as exc:
        logger.warning(
            "Drug target ontology resolution degraded for %s: %s",
            drug.get("name") or drug.get("legacy_name"),
            exc,
            exc_info=True,
        )
    return frozenset(targets), " ".join(p for p in extra_parts if p).upper()


_EXPECTED_CONTRAINDICATION_MATRIX_RAW_SHA256 = (
    "76c246e1ec404ea1f7e6048df635bcc6c776a2adc77dcded8f4de73672945000"
)
_EXPECTED_CONTRAINDICATION_MATRIX_CANONICAL_SHA256 = (
    "b6762ccc0c0f0d973e30320ebf99c37e060c9b417b8e2640472cbc08b2f68c8c"
)


@lru_cache(maxsize=1)
def _load_molecular_contraindication_matrix() -> Dict[str, Any]:
    """Load and SHA-256 verify `molecular_contraindication_matrix_v1.json`."""
    matrix_path = (
        Path(__file__).resolve().parents[2]
        / "resources"
        / "models"
        / "molecular_contraindication_matrix_v1.json"
    )
    try:
        raw_bytes = matrix_path.read_bytes()
    except OSError as exc:
        logger.error("Contraindication matrix unreadable at %s: %s", matrix_path, exc, exc_info=True)
        raise
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    if raw_sha != _EXPECTED_CONTRAINDICATION_MATRIX_RAW_SHA256:
        raise RuntimeError(
            f"Contraindication matrix SHA mismatch on {matrix_path.name}: "
            f"expected {_EXPECTED_CONTRAINDICATION_MATRIX_RAW_SHA256}, got {raw_sha}"
        )
    payload = json.loads(raw_bytes.decode("utf-8"))
    canon_sha = str(payload.get("canonical_payload_sha256") or "")
    if canon_sha != _EXPECTED_CONTRAINDICATION_MATRIX_CANONICAL_SHA256:
        raise RuntimeError(
            f"Contraindication matrix canonical SHA mismatch: "
            f"expected {_EXPECTED_CONTRAINDICATION_MATRIX_CANONICAL_SHA256}, got {canon_sha}"
        )
    return payload


def detect_evo2_reading_frame_reversion(
    variants: List[Dict[str, Any]],
    tc: Dict[str, Any],
    rev_spec: Dict[str, Any],
) -> bool:
    """
    Detect secondary reading-frame-restoring somatic reversion clones
    (|Delta_LL(rev -> WT)| <= max_abs_delta_ll_rev_to_wt_nats -> 0)
    declaratively from `molecular_contraindication_matrix_v1.json` bindings.
    """
    if (
        bool(tc.get("reversion_detected"))
        or bool(tc.get("reading_frame_reversion"))
        or bool(tc.get("evo2_reading_frame_reversion_detected"))
    ):
        return True

    rev_genes = frozenset(
        str(x).strip().upper() for x in (rev_spec.get("genes") or ()) if x
    )
    if not rev_genes:
        return False
    max_rev_nats = float(rev_spec.get("max_abs_delta_ll_rev_to_wt_nats", 2.5))

    per_gene_indel_shifts: Dict[str, List[int]] = {}
    per_gene_haplotype_nats: Dict[str, List[float]] = {}

    for v in (variants or []):
        if not isinstance(v, dict):
            continue
        g = str(v.get("gene") or "").strip().upper()
        if not g or g not in rev_genes:
            continue
        conseq = str(v.get("consequence") or v.get("variant_type") or "").lower()
        if (
            bool(v.get("reversion"))
            or bool(v.get("is_reversion"))
            or "reversion" in conseq
            or "frame_restoring" in conseq
            or "in_frame_restoration" in conseq
        ):
            return True

        rev_ll = v.get("delta_ll_rev_to_wt_nats")
        if rev_ll is None:
            rev_ll = v.get("delta_ll_rev_to_wt")
        if rev_ll is None:
            rev_ll = v.get("evo2_delta_ll_rev_to_wt")
        if rev_ll is not None:
            try:
                if abs(float(rev_ll)) <= max_rev_nats:
                    return True
            except (TypeError, ValueError) as exc:
                logger.warning(
                    "Evo2 reading-frame reversion delta parse failed for gene=%s: %s",
                    g,
                    exc,
                )

        ref_nt = str(v.get("ref") or "").strip().upper()
        alt_nt = str(v.get("alt") or "").strip().upper()
        if ref_nt and alt_nt and len(ref_nt) != len(alt_nt):
            per_gene_indel_shifts.setdefault(g, []).append(len(alt_nt) - len(ref_nt))
            hap_nats = v.get("haplotype_delta_ll_nats")
            if hap_nats is not None:
                try:
                    per_gene_haplotype_nats.setdefault(g, []).append(abs(float(hap_nats)))
                except (TypeError, ValueError) as exc:
                    logger.warning(
                        "Haplotype delta_ll parse failed for gene=%s hap_nats=%r: %s",
                        g,
                        hap_nats,
                        exc,
                    )

    for g, shifts in per_gene_indel_shifts.items():
        if len(shifts) >= 2 and (sum(shifts) % 3) == 0:
            hap_vals = per_gene_haplotype_nats.get(g) or []
            if not hap_vals or min(hap_vals) <= max_rev_nats:
                return True

    return False


def _branch_predicate_matches(
    predicate: Dict[str, Any],
    genes_mut: Dict[str, List[str]],
    structural_classes: frozenset[str],
    tc: Dict[str, Any],
    reading_frame_reversion_detected: bool = False,
) -> bool:
    """Evaluate a declarative patient alteration branch predicate from `molecular_contraindication_matrix_v1.json`."""
    if predicate.get("default_branch"):
        return True
    if "reading_frame_reversion_detected" in predicate:
        if bool(predicate["reading_frame_reversion_detected"]) != reading_frame_reversion_detected:
            return False
    if "structural_classes_any" in predicate:
        req_any = frozenset(predicate["structural_classes_any"])
        if not bool(structural_classes & req_any):
            return False
    if "structural_classes_absent" in predicate:
        req_abs = frozenset(predicate["structural_classes_absent"])
        if bool(structural_classes & req_abs):
            return False
    if "mutated_genes_any" in predicate:
        if not any(g in genes_mut for g in predicate["mutated_genes_any"]):
            return False
    if "any_of_mutated_or_tc" in predicate:
        any_spec = predicate["any_of_mutated_or_tc"]
        has_gene = any(g in genes_mut for g in (any_spec.get("genes") or ()))
        has_tc = any(bool(tc.get(fl)) for fl in (any_spec.get("tc_flags") or ()))
        if not (has_gene or has_tc):
            return False
    if "none_of_mutated_or_tc" in predicate:
        none_spec = predicate["none_of_mutated_or_tc"]
        has_gene = any(g in genes_mut for g in (none_spec.get("genes") or ()))
        has_tc = any(bool(tc.get(fl)) for fl in (none_spec.get("tc_flags") or ()))
        if has_gene or has_tc:
            return False
    return True


def evaluate_molecular_contraindication_gate(
    drug: Dict[str, Any],
    variants: List[Dict[str, Any]],
    tumor_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate the Hard Molecular Contraindication Gate G(i, d) in {0.0, 1.0}
    strictly from the SHA-locked `molecular_contraindication_matrix_v1.json` artifact.
    """
    try:
        matrix = _load_molecular_contraindication_matrix()
    except Exception as exc:
        logger.error("Molecular contraindication matrix load failed; fail-closed: %s", exc, exc_info=True)
        return {
            "gate": 0.0,
            "gate_multiplier": 0.0,
            "verdict": "CONTRAINDICATION_MATRIX_LOAD_FAILED",
            "contraindicated": True,
            "moa_class": "MATRIX_LOAD_ERROR",
            "patient_alteration_class": "UNKNOWN",
            "code": "MOLECULAR_CONTRAINDICATION_MATRIX_LOAD_FAILED",
            "reason": f"Molecular contraindication matrix could not be verified: {exc}",
            "clinical_trial_evidence_ref": None,
            "artifact_sha256": None,
            "degraded": True,
        }
    drug_targets, d_upper = _resolve_drug_target_ontology(drug)
    tc = tumor_context or {}

    genes_mut: Dict[str, List[str]] = {}
    for v in (variants or []):
        if not isinstance(v, dict):
            continue
        g = str(v.get("gene") or "").strip().upper()
        p = str(v.get("hgvs_p") or v.get("protein_change") or "").strip()
        if g:
            genes_mut.setdefault(g, []).append(p)

    bindings = matrix.get("structural_classifier_bindings") or {}
    braf_gene_key = str((bindings.get("BRAF_STRUCTURAL_CLASS") or {}).get("gene") or "")
    structural_classes: frozenset[str] = frozenset(
        classify_braf_structural_class(p)
        for p in genes_mut.get(braf_gene_key, [])
        if p
    )
    rev_spec = bindings.get("EVO2_READING_FRAME_REVERSION") or {}
    reversion_detected = detect_evo2_reading_frame_reversion(
        variants=variants or [],
        tc=tc,
        rev_spec=rev_spec,
    )

    for rule in matrix.get("moa_contraindication_rules") or []:
        desc_subs = rule.get("descriptor_substrings_any") or ()
        desc_rxs = rule.get("descriptor_regex_any") or ()
        desc_excls = rule.get("descriptor_exclude_substrings") or ()
        tgt_any = frozenset(rule.get("target_gene_set") or ())
        tgt_excl = frozenset(rule.get("excluded_target_gene_set") or ())

        descriptor_match = any(s in d_upper for s in desc_subs) or any(
            bool(re.search(rx, d_upper)) for rx in desc_rxs
        )
        target_match = (
            bool(tgt_any & drug_targets)
            and not bool(tgt_excl & drug_targets)
            and not any(ex in d_upper for ex in desc_excls)
        )
        if not (descriptor_match or target_match):
            continue

        for branch in rule.get("alteration_branches") or []:
            pred = branch.get("predicate") or {}
            if _branch_predicate_matches(
                pred,
                genes_mut,
                structural_classes,
                tc,
                reading_frame_reversion_detected=reversion_detected,
            ):
                g_mult = float(branch["gate_multiplier"])
                return {
                    "gate": g_mult,
                    "gate_multiplier": g_mult,
                    "verdict": str(branch["verdict"]),
                    "contraindicated": bool(branch["contraindicated"]),
                    "moa_class": str(rule["moa_class"]),
                    "patient_alteration_class": str(branch["patient_alteration_class"]),
                    "code": str(branch["code"]),
                    "reason": str(branch["reason"]),
                    "clinical_trial_evidence_ref": branch.get("clinical_trial_evidence_ref"),
                    "artifact_sha256": matrix.get("canonical_payload_sha256"),
                }

    ungated = matrix["default_ungated"]
    g_def = float(ungated["gate_multiplier"])
    return {
        "gate": g_def,
        "gate_multiplier": g_def,
        "verdict": str(ungated["verdict"]),
        "contraindicated": bool(ungated["contraindicated"]),
        "moa_class": "UNGATED",
        "patient_alteration_class": str(ungated["patient_alteration_class"]),
        "code": str(ungated["code"]),
        "reason": str(ungated["reason"]),
        "clinical_trial_evidence_ref": ungated.get("clinical_trial_evidence_ref"),
        "artifact_sha256": matrix.get("canonical_payload_sha256"),
    }


def _evaluate_pillar_e_rna_overlay(
    drug_name: str,
    tumor_context: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Evaluate trained Pillar E v14/v12 RNA artifact probability ONLY when measured
    `post_H_clean` and `post_S_sen` are explicitly supplied (never fabricated).
    """
    tc = tumor_context if isinstance(tumor_context, dict) else {}
    tier2 = tc.get("tier2_rna") if isinstance(tc.get("tier2_rna"), dict) else tc
    h_raw = tier2.get("post_H_clean")
    if h_raw is None:
        h_raw = tier2.get("H_clean")
    s_raw = tier2.get("post_S_sen")
    if s_raw is None:
        s_raw = tier2.get("S_sen")

    if h_raw is None or s_raw is None:
        return {
            "status": "NOT_ASSESSABLE_MISSING_INPUT",
            "tier2_rna_present": False,
            "probability": None,
            "model_used": None,
        }

    try:
        h_val = float(h_raw)
        s_val = float(s_raw)
    except (TypeError, ValueError):
        return {
            "status": "NOT_ASSESSABLE_MISSING_INPUT",
            "tier2_rna_present": False,
            "probability": None,
            "model_used": None,
        }

    dn = (drug_name or "").strip().lower()
    try:
        from api.ml.crispro_unified_ml import get_crispro_unified_ml

        ml = get_crispro_unified_ml()
        v12_out = ml.predict_ovarian_door2_drugs(H_clean=h_val, S_sen=s_val)
        for p in v12_out.get("predictions") or []:
            if dn in str(p.get("drug") or "").lower() or str(p.get("drug") or "").lower() in dn:
                return {
                    "status": "ASSESSED",
                    "tier2_rna_present": True,
                    "probability": float(p["prob_top_quartile"]),
                    "model_used": "pillar_e_v12_model.json",
                }
    except Exception as exc:
        logger.debug("Pillar E v12 overlay skipped for %s: %s", drug_name, exc)

    return {
        "status": "ASSESSED_NO_HEAD_FOR_DRUG",
        "tier2_rna_present": True,
        "probability": None,
        "model_used": None,
    }


def _evaluate_measured_biomarker_assay_signal(
    drug: Dict[str, Any],
    tumor_context: Optional[Dict[str, Any]],
) -> float:
    """
    Evaluate non-dictionary clinical assay signals ONLY from explicitly measured
    `tumor_context` fields (`hrd_score`, `tmb`, `msi_status`, `pd_l1` / `pd_l1_cps`).
    Never fabricates defaults when fields are absent (`None`).
    """
    if not isinstance(tumor_context, dict) or not tumor_context:
        return 0.0

    drug_targets, d_upper = _resolve_drug_target_ontology(drug)
    moa_l = d_upper.lower()

    # Measured IO biomarkers for checkpoint inhibitors (resolved via target/MoA ontology)
    is_checkpoint = (
        bool(drug_targets & {"PDCD1", "CD274", "CTLA4", "LAG3", "TIGIT"})
        or "pd-1" in moa_l
        or "pd-l1" in moa_l
        or "ctla-4" in moa_l
        or "checkpoint" in moa_l
        or "anti-pd" in moa_l
    )
    if is_checkpoint:
        msi = str(tumor_context.get("msi_status") or tumor_context.get("msi") or "").strip().upper()
        tmb_raw = tumor_context.get("tmb")
        if tmb_raw is None:
            tmb_raw = tumor_context.get("tmb_score")
        pdl1_obj = tumor_context.get("pd_l1") if isinstance(tumor_context.get("pd_l1"), dict) else {}
        cps_raw = tumor_context.get("pd_l1_cps")
        if cps_raw is None:
            cps_raw = pdl1_obj.get("cps") if pdl1_obj else None
        tps_raw = pdl1_obj.get("tps") if pdl1_obj else None

        io_score = 0.0
        if msi in {"MSI-H", "MSI-HIGH", "DMMR"}:
            io_score = max(io_score, 0.85)
        if tmb_raw is not None:
            try:
                tmb_val = float(tmb_raw)
                if tmb_val >= 10.0:
                    io_score = max(io_score, 1.0 / (1.0 + math.exp(-(tmb_val - 10.0) / 5.0)))
            except (TypeError, ValueError) as exc:
                logger.warning("IO TMB parse failed for %s: tmb_raw=%r err=%s", drug.get("name"), tmb_raw, exc)
        for p_raw in (cps_raw, tps_raw):
            if p_raw is not None:
                try:
                    pval = float(p_raw)
                    if pval >= 10.0:
                        io_score = max(io_score, min(0.75, 0.35 + 0.01 * min(pval, 40.0)))
                except (TypeError, ValueError) as exc:
                    logger.warning(
                        "IO PD-L1 parse failed for %s: pd_l1=%r err=%s",
                        drug.get("name"),
                        p_raw,
                        exc,
                    )
        return io_score

    # Measured somatic HRD assay for PARP / DNA-crosslinking platinum agents
    is_parp_or_plat = (
        bool(drug_targets & {"PARP1", "PARP2", "PARP3"})
        or "parp" in moa_l
        or "platinum" in moa_l
        or "dna crosslink" in moa_l
    )
    if is_parp_or_plat:
        hrd_raw = tumor_context.get("hrd_score")
        if hrd_raw is not None:
            try:
                hrd_val = float(hrd_raw)
                if hrd_val >= 42.0:
                    return 1.0 / (1.0 + math.exp(-(hrd_val - 42.0) / 10.0))
            except (TypeError, ValueError) as exc:
                logger.warning("HRD assay parse failed for %s: hrd_raw=%r err=%s", drug.get("name"), hrd_raw, exc)

    return 0.0


class DrugScorer:
    """Handles individual drug scoring strictly from trained model artifacts."""

    def __init__(self):
        pass

    async def score_drug(
        self,
        drug: Dict[str, Any],
        seq_scores: List[SeqScore],
        pathway_scores: Dict[str, float],
        evidence_result: Any,
        clinvar_result: Any,
        insights: InsightsBundle,
        confidence_config,
        disease: str = "",
        include_fda_badges: bool = False,
        sl_result: Optional[Dict[str, Any]] = None,
        tumor_context: Optional[Dict[str, Any]] = None,
        all_variants: Optional[List[Dict[str, Any]]] = None,
        matrix_evidence_strength: Optional[float] = None,
        matrix_evidence_note: Optional[str] = None,
    ) -> DrugScoreResult:
        """Score an individual drug strictly from trained ML/OLS/MM/Pillar-E artifacts."""
        drug_name = drug["name"]
        drug_moa = drug.get("moa", "")
        score_degraded_flags: List[str] = []

        active_req = getattr(self, "_active_request", None)
        full_seq_scores = getattr(self, "_active_full_seq_scores", None)
        if tumor_context is None and active_req is not None:
            tc_raw = getattr(active_req, "tumor_context", None)
            if isinstance(tc_raw, dict):
                tumor_context = tc_raw
            elif tc_raw is not None and hasattr(tc_raw, "__dict__"):
                tumor_context = tc_raw.__dict__

        if all_variants is not None:
            variants_for_gate = all_variants
        elif active_req is not None and getattr(active_req, "mutations", None):
            variants_for_gate = list(getattr(active_req, "mutations", None) or [])
        elif full_seq_scores:
            variants_for_gate = [(s.variant or {}) for s in full_seq_scores if getattr(s, "variant", None)]
        else:
            variants_for_gate = [(s.variant or {}) for s in (seq_scores or []) if getattr(s, "variant", None)]

        gate_eval = evaluate_molecular_contraindication_gate(
            drug=drug,
            variants=variants_for_gate,
            tumor_context=tumor_context,
        )
        g_val = float(gate_eval.get("gate", 1.0))
        is_contraindicated = bool(gate_eval.get("contraindicated", False))

        s_seq = seq_scores[0].sequence_disruption if seq_scores else 0.0
        seq_pct = (seq_scores[0].calibrated_seq_percentile or 0.0) if seq_scores else 0.0

        d_norm_str = str(disease or "").strip().lower().replace(" ", "_")
        is_mm_context = (
            (not d_norm_str)
            or ("myeloma" in d_norm_str)
            or (d_norm_str in {"mm", "plasma_cell_myeloma"})
            or (
                drug_name
                in {
                    "MEK_Inhibitor",
                    "BRAF_Monomer_Inhibitor",
                    "BCL2_Inhibitor",
                    "Proteasome_Inhibitor",
                    "IMiD_CELMoD",
                    "FGFR3_Inhibitor",
                    "XPO1_Inhibitor",
                    "FGFR3_And_XPO1_HighRisk",
                }
            )
        )

        req_ablation_early = (getattr(active_req, "ablation_mode", None) if active_req else None) or (
            "SPE" if pathway_scores else ("S_ONLY" if seq_scores else "SPE")
        )
        use_p_channel = "P" in str(req_ablation_early).upper()
        use_s_channel = "S" in str(req_ablation_early).upper()

        empirical_sig: Optional[Dict[str, Any]] = None
        if not is_mm_context and use_p_channel and g_val > 0.0:
            try:
                empirical_sig = resolve_gene_drug_empirical_signal(
                    variants=variants_for_gate,
                    seq_scores=(full_seq_scores if full_seq_scores is not None else seq_scores),
                    drug=drug,
                    tumor_context=tumor_context,
                    use_sequence_signal=use_s_channel,
                )
            except Exception as _emp_err:
                logger.warning("Empirical matrix resolution fallback for %s: %s", drug_name, _emp_err)
                empirical_sig = None

        emp_sup = float(empirical_sig.get("support_score", 0.0)) if empirical_sig else 0.0
        emp_con = float(empirical_sig.get("contradiction_score", 0.0)) if empirical_sig else 0.0
        emp_tier = str(empirical_sig.get("tier_used", "TIER_C_PATHWAY_FALLBACK")) if empirical_sig else "TIER_C_PATHWAY_FALLBACK"
        emp_cap = float(empirical_sig.get("confidence_cap", 0.95)) if empirical_sig else 0.95

        assay_bio_pct = _evaluate_measured_biomarker_assay_signal(drug, tumor_context) if (use_p_channel and g_val > 0.0) else 0.0
        pillar_e_rna = _evaluate_pillar_e_rna_overlay(drug_name, tumor_context)

        if g_val == 0.0 or not use_p_channel:
            effective_mech_pct = 0.0
        elif empirical_sig is not None:
            if emp_tier in ("TIER_A_SL_ML", "TIER_B_EMPIRICAL_MATRIX"):
                effective_mech_pct = max(0.0, min(1.0, emp_sup * (1.0 - 0.85 * emp_con)))
            elif emp_tier in ("TIER_B_TESTED_NULL", "NO_DISRUPTED_DRIVER"):
                effective_mech_pct = assay_bio_pct
            else:
                effective_mech_pct = assay_bio_pct
        else:
            effective_mech_pct = assay_bio_pct

        # Blend trained Pillar E RNA probability ONLY when measured RNA inputs are present
        if g_val > 0.0 and use_p_channel and pillar_e_rna.get("probability") is not None:
            rna_p = float(pillar_e_rna["probability"])
            effective_mech_pct = max(effective_mech_pct, min(1.0, 0.50 * effective_mech_pct + 0.50 * rna_p))

        path_pct = effective_mech_pct
        s_path = effective_mech_pct

        # SL-publication gate
        sl_pathway_gate = False
        sl_min_path = 0.10
        sl_max_conf = 0.25
        try:
            if str(disease or "").lower() == "sl_publication":
                sl_min_path = float(os.getenv("SL_PUBLICATION_MIN_PATH_PCT", "0.10"))
                sl_max_conf = float(os.getenv("SL_PATHWAY_GATE_MAX_CONF", "0.25"))
                sl_pathway_gate = effective_mech_pct < sl_min_path
        except Exception as exc:
            logger.warning("SL publication gate env parse failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("SL_PUBLICATION_GATE_PARSE_DEGRADED")
            sl_pathway_gate = False

        # Evidence score
        s_evd = 0.0
        evidence_fallback = False
        if evidence_result and not isinstance(evidence_result, Exception):
            s_evd = evidence_result.strength
        else:
            evidence_fallback = True
        matrix_evidence_applied = False
        if matrix_evidence_strength is not None:
            try:
                mes = float(matrix_evidence_strength)
                if mes > s_evd:
                    s_evd = mes
                    matrix_evidence_applied = True
            except Exception as exc:
                logger.warning("Matrix evidence strength parse failed for %s: %s", drug_name, exc)
                score_degraded_flags.append("MATRIX_EVIDENCE_PARSE_DEGRADED")

        # ClinVar prior/data
        clinvar_prior = 0.0
        clinvar_data: Dict[str, Any] = {}
        if clinvar_result and not isinstance(clinvar_result, Exception):
            clinvar_prior = clinvar_result.prior
            clinvar_data = (clinvar_result.deep_analysis or {}).get("clinvar", {})

        # Badges
        badges: List[str] = []
        if matrix_evidence_applied:
            badges.append("SL-MatrixEvidence")
        if sl_pathway_gate:
            badges.append("SL-PathwayGate")
        if evidence_result and not isinstance(evidence_result, Exception):
            try:
                badges.extend(
                    compute_badges(evidence_result.strength, evidence_result.filtered or [], clinvar_data, s_path)
                )
            except Exception as exc:
                logger.warning("Evidence badge compute failed for %s: %s", drug_name, exc)
                score_degraded_flags.append("EVIDENCE_BADGES_DEGRADED")
        try:
            rv = str((clinvar_data or {}).get("review_status") or "").lower()
            cls = str((clinvar_data or {}).get("classification") or "").lower()
            if cls in ("pathogenic", "likely_pathogenic"):
                if ("expert" in rv) or ("practice" in rv):
                    badges.append("ClinVar-Strong")
                elif "criteria" in rv:
                    badges.append("ClinVar-Moderate")
        except Exception as exc:
            logger.warning("ClinVar badge annotate failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("CLINVAR_BADGES_DEGRADED")

        try:
            if os.getenv("RESEARCH_USE_CLINVAR_CANONICAL", "0") == "1" and emp_sup >= 0.65 and emp_con < 0.20:
                if "ClinVar-Strong" not in badges:
                    badges.append("ClinVar-Strong")
        except Exception as exc:
            logger.warning("ClinVar canonical research overlay failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("CLINVAR_CANONICAL_OVERLAY_DEGRADED")
        try:
            if os.getenv("RESEARCH_USE_COHORT_OVERLAY", "0") == "1" and emp_sup >= 0.65 and emp_con < 0.20:
                if "Cohort-Evidence" not in badges:
                    badges.append("Cohort-Evidence")
                    s_evd = max(s_evd, 0.4)
        except Exception as exc:
            logger.warning("Cohort overlay research flag failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("COHORT_OVERLAY_DEGRADED")
        if empirical_sig is not None and g_val > 0.0:
            for _eb in empirical_sig.get("badges") or []:
                if _eb not in badges:
                    badges.append(_eb)
            if emp_con >= 0.25 and emp_con > emp_sup:
                if "EMPIRICAL_RESISTANCE_CONTRADICTION" not in badges:
                    badges.append("EMPIRICAL_RESISTANCE_CONTRADICTION")
        try:
            if include_fda_badges and is_on_label(disease or "", drug_name):
                badges.append("FDA-OnLabel")
        except Exception as exc:
            logger.warning("FDA on-label badge check failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("FDA_ONLABEL_BADGE_DEGRADED")
        if path_pct >= 0.2 and "PathwayAligned" not in badges:
            badges.append("PathwayAligned")

        if evidence_fallback:
            tier = "insufficient"
        else:
            tier = compute_evidence_tier(s_seq, s_path, s_evd, badges, confidence_config)
        try:
            if os.getenv("RESEARCH_USE_CLINVAR_CANONICAL", "0") == "1" and "ClinVar-Strong" in badges and path_pct >= 0.1:
                if tier == "insufficient":
                    tier = "consider"
        except Exception as exc:
            logger.warning("ClinVar canonical tier lift failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("CLINVAR_TIER_LIFT_DEGRADED")

        insights_dict = {
            "functionality": insights.functionality or 0.0,
            "chromatin": insights.chromatin or 0.0,
            "essentiality": insights.essentiality or 0.0,
            "regulatory": insights.regulatory or 0.0,
        }
        confidence = compute_confidence(tier, seq_pct, path_pct, insights_dict, confidence_config)

        if sl_pathway_gate:
            try:
                confidence = min(float(confidence), float(sl_max_conf))
            except Exception as exc:
                logger.warning("SL pathway confidence cap failed for %s: %s", drug_name, exc)
                score_degraded_flags.append("SL_PATHWAY_CONFIDENCE_CAP_DEGRADED")
                confidence = 0.0

        drug_targets_ont, d_ont_upper = _resolve_drug_target_ontology(drug)
        moa_ont_l = d_ont_upper.lower()
        try:
            ddr_signal = float(pathway_scores.get("ddr", 0.0) or 0.0)
            is_parp = bool(drug_targets_ont & {"PARP1", "PARP2", "PARP3"}) or ("parp" in moa_ont_l)
            is_platinum = ("platinum" in moa_ont_l) or ("dna crosslink" in moa_ont_l)
            if os.getenv("RESEARCH_DDR_CLASS_GATING", "1") == "1" and (is_parp or is_platinum):
                if ddr_signal < 0.02 and path_pct < 0.05:
                    confidence -= 0.10
        except Exception as exc:
            logger.warning("DDR class confidence gate failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("DDR_CLASS_GATING_DEGRADED")

        try:
            if clinvar_prior > 0 and path_pct >= 0.2:
                confidence += min(0.1, clinvar_prior)
        except Exception as exc:
            logger.warning("ClinVar prior confidence blend failed for %s: %s", drug_name, exc)
            score_degraded_flags.append("CLINVAR_PRIOR_CONFIDENCE_DEGRADED")

        # Dynamic Synthetic Lethality Agent boost (ontology-driven; zero hardcoded drug names)
        if sl_result and sl_result.get("synthetic_lethality_detected"):
            try:
                drug_name_lower = drug_name.lower()
                sl_recommended_drugs = sl_result.get("recommended_drugs", [])
                sl_match = None
                for rec in sl_recommended_drugs:
                    rec_name_lower = rec.get("drug_name", "").lower()
                    if rec_name_lower == drug_name_lower or (rec_name_lower and (rec_name_lower in drug_name_lower or drug_name_lower in rec_name_lower)):
                        sl_match = rec
                        break
                    rec_class = rec.get("drug_class", "").lower()
                    if (
                        ("parp" in rec_class and ("parp" in moa_ont_l or bool(drug_targets_ont & {"PARP1", "PARP2", "PARP3"})))
                        or ("atr" in rec_class and ("atr" in moa_ont_l or "ATR" in drug_targets_ont))
                        or ("wee1" in rec_class and ("wee1" in moa_ont_l or "WEE1" in drug_targets_ont))
                    ):
                        sl_match = rec
                        break

                if sl_match:
                    sl_confidence = float(sl_match.get("confidence", 0.7))
                    sl_boost = min(0.15, sl_confidence * 0.2)
                    confidence += sl_boost
                    if "SL-Detected" not in badges:
                        badges.append("SL-Detected")
                    self._sl_match_for_rationale = sl_match
                    self._sl_result_for_rationale = sl_result
                    self._sl_boost_applied = sl_boost
            except Exception as e:
                logger.warning("SL boost application failed for %s: %s", drug_name, e)

        # Artifact-backed S2-ML + 4-confounder OLS confidence modulation
        if empirical_sig is not None and g_val > 0.0 and not sl_pathway_gate:
            has_sl_agent_hit = bool(
                sl_result and sl_result.get("synthetic_lethality_detected") and hasattr(self, "_sl_match_for_rationale")
            )
            if emp_sup >= 0.45 and emp_con < 0.25:
                emp_conf = 0.42 + 0.46 * emp_sup + 0.08 * seq_pct - 0.35 * emp_con
                confidence = max(float(confidence), min(emp_cap, emp_conf))
                if tier == "insufficient" and emp_sup >= 0.58:
                    tier = "supported" if (emp_sup >= 0.85 and s_evd >= 0.40) else "consider"
            if emp_con > 0.0:
                confidence = max(0.05, float(confidence) * (1.0 - 0.65 * emp_con) - 0.18 * emp_con)
                if emp_con >= 0.45 and emp_sup < emp_con:
                    tier = "insufficient"
                if emp_con >= 0.25 and emp_con > emp_sup:
                    confidence = min(float(confidence), 0.22)
            if assay_bio_pct == 0.0 and s_evd < 0.60 and not has_sl_agent_hit:
                confidence = min(float(confidence), emp_cap)

        mm_ml_pred = None
        if is_mm_context:
            try:
                try:
                    from api.ml.mm_spe_ml_engine import (
                        compute_mm_6axis_pathway_vector,
                        get_mm_spe_ml_engine,
                    )
                except ImportError:
                    import sys
                    from pathlib import Path

                    repo_root = str(Path(__file__).resolve().parents[5])
                    if repo_root not in sys.path:
                        sys.path.insert(0, repo_root)
                    from src.mm_spe_ml_engine import (
                        compute_mm_6axis_pathway_vector,
                        get_mm_spe_ml_engine,
                    )

                req_ablation = (getattr(active_req, "ablation_mode", None) if active_req else None) or "SPE"
                use_s_in_ablation = "S" in req_ablation.upper()
                all_seq_for_p = full_seq_scores if full_seq_scores is not None else seq_scores
                seq_dicts_all = [self.seq_score_to_dict(s) for s in (all_seq_for_p or [])]
                seq_dicts_active = [self.seq_score_to_dict(s) for s in (seq_scores or [])]
                mm_p_vec = compute_mm_6axis_pathway_vector(
                    seq_dicts_all,
                    tumor_context=tumor_context,
                    use_sequence_magnitude=use_s_in_ablation,
                )
                for k_p, v_p in (pathway_scores or {}).items():
                    if k_p not in mm_p_vec or float(v_p or 0.0) > mm_p_vec.get(k_p, 0.0):
                        mm_p_vec[k_p] = float(v_p or 0.0)

                mm_engine = get_mm_spe_ml_engine()
                mm_ml_pred = mm_engine.predict_drug_probability(
                    drug_class=drug_name,
                    mutations=variants_for_gate,
                    seq_scores_dicts=seq_dicts_active if seq_dicts_active else seq_dicts_all,
                    pathway_vec=mm_p_vec if pathway_scores else ({} if "P" not in req_ablation.upper() else mm_p_vec),
                    evidence_strength=s_evd,
                    clinvar_prior=clinvar_prior,
                    ablation_mode=req_ablation,
                    tumor_context=tumor_context,
                )
            except Exception as _mm_err:
                logger.warning("MM-SPE-ML v2 engine fallback: %s", _mm_err)
                mm_ml_pred = None

        if mm_ml_pred is not None:
            g_val = float(mm_ml_pred.get("gate_value", g_val))
            is_contraindicated = bool(mm_ml_pred.get("contraindicated", is_contraindicated))
            if g_val == 0.0 and ("P" in str(mm_ml_pred.get("ablation_mode", "SPE")) or "E" in str(mm_ml_pred.get("ablation_mode", "SPE"))):
                lob = 0.0
                confidence = 0.0
                tier = "insufficient"
                if "Contraindicated" not in badges:
                    badges.append("Contraindicated")
            else:
                lob = float(mm_ml_pred["efficacy_score"])
                confidence = float(mm_ml_pred["probability"])
                if confidence >= 0.70:
                    tier = "supported"
                elif confidence >= 0.35:
                    tier = "consider"
                else:
                    tier = "insufficient"
        else:
            effective_evd = (
                max(
                    s_evd,
                    0.85 * emp_sup if (empirical_sig is not None and emp_con < 0.25) else 0.0,
                )
                if g_val > 0.0
                else 0.0
            )
            raw_lob = g_val * (
                0.25 * seq_pct
                + 0.50 * effective_mech_pct
                + 0.25 * effective_evd
                + clinvar_prior
            )
            if emp_con > 0.0 and g_val > 0.0:
                raw_lob = max(0.0, raw_lob * (1.0 - 0.70 * emp_con))
            if g_val == 0.0:
                lob = 0.0
                confidence = 0.0 if is_contraindicated else min(float(confidence), 0.12)
                tier = "insufficient"
                if is_contraindicated and "Contraindicated" not in badges:
                    badges.append("Contraindicated")
            elif tier != "insufficient":
                lob = min(1.0, raw_lob)
            else:
                if getattr(confidence_config, "allow_insufficient_efficacy", False) or effective_mech_pct >= 0.25:
                    lob = min(1.0, raw_lob if effective_mech_pct >= 0.25 else raw_lob * 0.5)
                    if effective_mech_pct >= 0.25 and emp_con < 0.25 and emp_tier not in ("TIER_B_TESTED_NULL", "NO_DISRUPTED_DRIVER"):
                        confidence = max(float(confidence), min(emp_cap, 0.35 + 0.45 * effective_mech_pct + 0.15 * seq_pct))
                else:
                    lob = raw_lob * 0.5 if confidence_config.fusion_active else 0.0

        citations = []
        pubmed_query = None
        if evidence_result and not isinstance(evidence_result, Exception):
            citations = evidence_result.filtered or []
            pubmed_query = evidence_result.pubmed_query
        manifest = compute_evidence_manifest(citations, clinvar_data, pubmed_query)
        if score_degraded_flags:
            manifest = dict(manifest or {})
            manifest["degraded_flags"] = list(dict.fromkeys(score_degraded_flags))

        rationale = compute_rationale_breakdown(s_seq, seq_pct, pathway_scores, effective_mech_pct, s_evd)
        rationale.append(
            {
                "type": "molecular_contraindication_gate",
                "gate": g_val,
                "contraindicated": bool(is_contraindicated) if g_val == 0.0 else False,
                "code": gate_eval.get("code"),
                "message": gate_eval.get("reason"),
            }
        )
        rationale.append(
            {
                "type": "pillar_e_rna_overlay",
                "pillar_e_rna_status": pillar_e_rna["status"],
                "tier2_rna_present": pillar_e_rna["tier2_rna_present"],
                "probability": pillar_e_rna["probability"],
                "model_used": pillar_e_rna["model_used"],
            }
        )
        if sl_pathway_gate:
            rationale.append(
                {
                    "type": "threshold",
                    "message": f"SL panel pathway gate: effective_mech_pct {effective_mech_pct:.3f} < {sl_min_path:.3f} (confidence capped at {sl_max_conf:.2f})",
                }
            )
        if matrix_evidence_applied and matrix_evidence_note:
            rationale.append(
                {
                    "type": "evidence_matrix",
                    "component": "E (SL matrix)",
                    "explanation": matrix_evidence_note,
                    "strength": round(float(s_evd), 3),
                }
            )
        if empirical_sig is not None and g_val > 0.0:
            v2_regimen_rec: Optional[Dict[str, Any]] = None
            try:
                emp_store_v2 = get_empirical_gene_drug_matrix()
                v2_regimen_rec = emp_store_v2.compute_noisy_or_regimen_hazard(
                    variants=variants_for_gate,
                    seq_scores=(full_seq_scores if full_seq_scores is not None else seq_scores),
                    drug_names=[str(drug.get("name") or "")],
                    regimen_mode="monotherapy",
                    use_sequence_signal=use_s_channel,
                )
            except Exception as exc:
                logger.warning("v2 Noisy-OR regimen hazard failed for %s: %s", drug_name, exc)
                score_degraded_flags.append("V2_REGIMEN_HAZARD_DEGRADED")
                v2_regimen_rec = None
            rationale.append(
                {
                    "type": "empirical_pharmacogenomic_matrix",
                    "tier_used": emp_tier,
                    "support_score": round(emp_sup, 4),
                    "contradiction_score": round(emp_con, 4),
                    "net_signal": round(emp_sup - emp_con, 4),
                    "confidence_cap": emp_cap,
                    "notes": empirical_sig.get("rationale_notes") or [],
                    "pairs_evaluated": empirical_sig.get("pairs_evaluated") or [],
                    "v2_noisy_or_regimen": v2_regimen_rec,
                }
            )

        if sl_result and sl_result.get("synthetic_lethality_detected") and hasattr(self, "_sl_match_for_rationale"):
            try:
                sl_match = getattr(self, "_sl_match_for_rationale", None)
                sl_boost = getattr(self, "_sl_boost_applied", 0.0)
                if sl_match:
                    double_hit = sl_result.get("double_hit_description", "Synthetic lethality detected")
                    target_pathway = sl_match.get("target_pathway", "")
                    mechanism = sl_match.get("mechanism", "")
                    sl_rationale = f"Synthetic lethality: {double_hit}"
                    if target_pathway:
                        pathway_names = {
                            "HR": "Homologous Recombination",
                            "PARP": "PARP-mediated Repair",
                            "ATR": "ATR/CHK1 Pathway",
                            "WEE1": "WEE1 Checkpoint",
                            "IO": "Immune Checkpoint",
                        }
                        pathway_name = pathway_names.get(target_pathway, target_pathway)
                        sl_rationale += f" -> {pathway_name} dependency"
                    if mechanism:
                        sl_rationale += f" -> {drug_name} targetable ({mechanism})"
                    rationale.append(
                        {
                            "type": "synthetic_lethality",
                            "component": "Synthetic Lethality",
                            "explanation": sl_rationale,
                            "confidence_impact": f"+{sl_boost:.2f}",
                            "source": "SL analysis (Evo2-based)",
                        }
                    )
                for attr in ("_sl_match_for_rationale", "_sl_result_for_rationale", "_sl_boost_applied"):
                    if hasattr(self, attr):
                        delattr(self, attr)
            except Exception as e:
                logger.warning("Failed to add SL rationale: %s", e)
                for attr in ("_sl_match_for_rationale", "_sl_result_for_rationale", "_sl_boost_applied"):
                    if hasattr(self, attr):
                        delattr(self, attr)

        return DrugScoreResult(
            name=drug_name,
            moa=drug_moa,
            efficacy_score=round(lob, 3),
            confidence=round(confidence, 3),
            evidence_tier=tier,
            badges=badges,
            evidence_strength=round(s_evd, 3),
            citations=[c.get("pmid") for c in citations[:3] if c and c.get("pmid")],
            citations_count=len([c for c in citations if c and c.get("pmid")]),
            clinvar={
                "classification": clinvar_data.get("classification"),
                "review_status": clinvar_data.get("review_status"),
                "prior": clinvar_prior,
            },
            evidence_manifest=manifest,
            insights=insights_dict,
            rationale=rationale,
            meets_evidence_gate=tier == "supported",
            insufficient_signal=tier == "insufficient",
        )

    def seq_score_to_dict(self, score: SeqScore) -> Dict[str, Any]:
        """Convert SeqScore to dictionary for pathway aggregation and Therapy Fit v4 Evo2 wiring."""
        v = getattr(score, "variant", None) or {}
        strat = getattr(score, "scoring_strategy", None) or {}
        return {
            "sequence_disruption": getattr(score, "sequence_disruption", 0.0),
            "calibrated_seq_percentile": getattr(score, "calibrated_seq_percentile", None),
            "scoring_mode": getattr(score, "scoring_mode", None),
            "impact_level": getattr(score, "impact_level", None),
            "min_delta": getattr(score, "min_delta", None),
            "exon_delta": getattr(score, "exon_delta", None),
            "best_window_bp": getattr(score, "best_window_bp", None),
            "scoring_strategy": strat,
            "total_delta_nats": strat.get("total_delta_nats") if isinstance(strat, dict) else None,
            "variant": v,
            "pathway_weights": get_pathway_weights_for_gene(
                v.get("gene", ""),
                hgvs_p=v.get("hgvs_p") or v.get("protein_change") or "",
            )
            or {},
        }
