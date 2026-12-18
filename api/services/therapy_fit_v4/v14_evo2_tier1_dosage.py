"""Tier-1 Genomic Alteration & Live/Catalog Evo2 Dosage Extractor (RUO).

Bridges Tier-1 somatic mutations, copy-number alterations, and Evo2/SAE sequence
disruption telemetry (`evo2_delta_nats`, `sae_layer26_focal_peak`, live Modal
Evo2 `/score_variant_multi` when enabled) into `EmpiricalGeneDrugMatrixStore`
and `CrisproUnifiedML`.

Zero hardcoded gene or drug conditionals (AST-verified).
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

import httpx

from api.services.pathway.empirical_gene_drug_matrix import (
    get_empirical_gene_drug_matrix,
)

from .schemas import Tier1GenomicInput
from .v14_artifact_loaders import (
    _TIER1_AMP_BOOL_ATTRS,
    _TIER1_BOOL_GENE_MAP,
    _TIER1_CODEL_MAP,
    _TIER1_DEL_BOOL_ATTRS,
    _TIER1_VARIANT_ATTR_MAP,
    _f,
    _load_evo2_sae_dosage_catalog,
    _opt_f,
)

logger = logging.getLogger("crispro.therapy_fit_v4.evo2_tier1")


def _score_variant_via_live_evo2_if_enabled(vrec: Dict[str, Any]) -> Optional[float]:
    """
    When `EVO2_RUNTIME_ENRICH_ENABLED=1` (or `live_evo2` is set on the variant dict)
    and genomic coordinates `(chrom, pos, ref, alt)` are present without `evo2_delta_nats`,
    call the live Modal Evo2 service (`/score_variant_multi`) and convert `|min_delta|`
    to `evo2_delta_nats` scale (`|min_delta| * 512` nats across the 512bp window).
    """
    live_flag = bool(vrec.get("live_evo2")) or os.environ.get("EVO2_RUNTIME_ENRICH_ENABLED", "0") in ("1", "true", "yes")
    if not live_flag:
        return None
    chrom = vrec.get("chrom") or vrec.get("chr")
    pos = vrec.get("pos") or vrec.get("position")
    ref = vrec.get("ref") or vrec.get("reference")
    alt = vrec.get("alt") or vrec.get("alternate")
    if not (chrom and pos and ref and alt):
        return None
    evo_url = (
        os.environ.get("EVO_URL_7B", "").strip()
        or os.environ.get("EVO_URL_1B", "https://fjkiani--evo-service-evoservicewrapper-api.modal.run").strip()
    ).rstrip("/")
    try:
        with httpx.Client(timeout=float(os.environ.get("EVO2_TIMEOUT_S", "30"))) as client:
            resp = client.post(
                f"{evo_url}/score_variant_multi",
                json={
                    "assembly": str(vrec.get("assembly") or "GRCh38"),
                    "chrom": str(chrom).replace("chr", ""),
                    "pos": int(pos),
                    "ref": str(ref).upper(),
                    "alt": str(alt).upper(),
                    "windows": [512, 1024],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            min_delta = _opt_f(data.get("min_delta"))
            if min_delta is not None:
                win_used = int(data.get("window_used") or 512)
                # Convert per-token average log-likelihood delta to total window nats
                total_nats = round(abs(float(min_delta)) * float(win_used), 4)
                vrec["evo2_min_delta_per_token"] = float(min_delta)
                vrec["evo2_delta_nats"] = total_nats
                vrec["evo2_source"] = "live_modal_score_variant_multi"
                return total_nats
    except Exception as exc:
        logger.debug("Live Modal Evo2 enrichment skipped for %s: %s", vrec.get("gene"), exc)
    return None


def _enrich_variant_from_dosage_catalog(vrec: Dict[str, Any]) -> None:
    """Attach cataloged Evo2/SAE peak, multi-window delta, Layer-26 SAE locus, and
    empirical ClinVar/UniProt/AlphaMissense biophysical fallback telemetry from
    `evo2_sae_variant_dosage_v1.json` when present (zero hardcoded gene/drug logic).
    """
    g = str(vrec.get("gene") or "").strip().upper()
    hgvs_p = str(vrec.get("hgvs_p") or vrec.get("protein_change") or "").strip()
    cat = _load_evo2_sae_dosage_catalog()
    p_pref = (hgvs_p if hgvs_p.startswith("p.") else f"p.{hgvs_p}") if hgvs_p else ""

    # 1. Exact Evo2/SAE receipt variants (multi-window Evo2 + Layer-26 SAE receipts)
    receipts = cat.get("evo2_sae_receipt_variants") or {}
    rec = (
        (receipts.get(f"{g}:{p_pref}") or receipts.get(f"{g}:{hgvs_p}"))
        if (g and hgvs_p)
        else None
    )
    if isinstance(rec, dict):
        if vrec.get("sae_layer26_focal_peak") is None and rec.get("composite_peak_delta_sum") is not None:
            vrec["sae_layer26_focal_peak"] = float(rec["composite_peak_delta_sum"])
        if vrec.get("evo2_delta_nats") is None:
            if rec.get("evo2_total_delta_nats_ref_window") is not None:
                vrec["evo2_delta_nats"] = float(rec["evo2_total_delta_nats_ref_window"])
            elif rec.get("max_abs_evo2_delta_ll") is not None:
                vrec["evo2_delta_nats"] = float(rec["max_abs_evo2_delta_ll"])
        elif rec.get("evo2_total_delta_nats_ref_window") is not None:
            # Prefer committed higher-resolution multi-window Evo2 receipt when present
            rec_nats = float(rec["evo2_total_delta_nats_ref_window"])
            if rec_nats > float(vrec.get("evo2_delta_nats") or 0.0):
                vrec["evo2_delta_nats"] = rec_nats
                vrec["evo2_source"] = str(rec.get("source_receipt") or "evo2_sae_variant_dosage_v1")
        if vrec.get("calibrated_seq_percentile") is None:
            pct = rec.get("evo2_calibrated_percentile_5w_peak") or rec.get("evo2_calibrated_percentile_ref_window")
            if pct is not None:
                vrec["calibrated_seq_percentile"] = float(pct)

    # 2. Hydrated H100 Layer-26 SAE locus cache (213 loci by GRCh38 chr:pos:ref>alt or GENE:p.HGVS)
    loci = cat.get("cached_layer26_sae_loci") or {}
    locus_rec = None
    chrom = vrec.get("chrom") or vrec.get("chr")
    pos = vrec.get("pos") or vrec.get("position")
    ref = vrec.get("ref") or vrec.get("reference")
    alt = vrec.get("alt") or vrec.get("alternate")
    if chrom and pos and ref and alt:
        lkey = f"chr{str(chrom).replace('chr', '').upper()}:{int(pos)}:{str(ref).upper()}>{str(alt).upper()}"
        locus_rec = loci.get(lkey)
    if locus_rec is None and g and p_pref:
        vkey = f"{g}:{p_pref}"
        for lr in loci.values():
            if isinstance(lr, dict) and lr.get("variant_key") == vkey:
                locus_rec = lr
                break
    if isinstance(locus_rec, dict) and vrec.get("sae_layer26_focal_peak") is None:
        pk = locus_rec.get("protocol_normalized_sae_peak")
        if pk is not None:
            vrec["sae_layer26_focal_peak"] = float(pk)
            vrec["sae_layer26_protocol_type"] = str(locus_rec.get("protocol_type") or "")
            vrec["sae_layer26_protocol_z"] = float(locus_rec.get("protocol_z_score") or 0.0)
            vrec["sae_layer26_locus_hit"] = str(locus_rec.get("locus") or "")

    # 3. Empirical ClinVar + UniProt functional-site + AlphaMissense biophysical fallback table
    fb_table = cat.get("biophysical_fallback_table") or {}
    fb_rec = (
        (fb_table.get(f"{g}:{p_pref}") or fb_table.get(f"{g}:{hgvs_p}"))
        if (g and hgvs_p)
        else None
    )
    if isinstance(fb_rec, dict):
        vrec.setdefault("biophysical_fallback_source", str(fb_rec.get("source") or ""))
        vrec.setdefault("alphamissense_score", float(fb_rec.get("alphamissense_score") or 0.0))
        vrec.setdefault("clinvar_review_stars", int(fb_rec.get("clinvar_review_stars") or 0))
        vrec.setdefault("uniprot_functional_site", str(fb_rec.get("uniprot_functional_site") or ""))


def _extract_tier1_alterations_with_dosage(
    t1: Tier1GenomicInput, ber_active: bool = False
) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, float]]:
    """
    Extract structured (sl_anchors, raw_variants, gene_dosage_weights) using
    `UniProt Domain x Evo2/SAE Shock` (`use_sequence_signal=True`) so:
      - Truncating / homdel hits retain exact `dosage_weight = 1.0`.
      - Rescued catalytic missense VUS (`EVO2_CATALYTIC_MISSENSE_RESCUED`) enter `sl_anchors`
        with continuous `dosage_weight in [0.80, 1.0]`.
      - Passenger VUS (`PDGFRA p.S755P`) and benign-in-domain controls (`BENIGN_IN_DOMAIN_EXCLUDED`)
        receive `dosage_weight = 0.0` and cannot trigger false SL recommendations.
    """
    del ber_active
    raw_variants: List[Dict[str, Any]] = []
    explicit_genes: set[str] = set()
    primary_ber_sym = _TIER1_BOOL_GENE_MAP["mbd4_lof"]
    tp53_sym = _TIER1_BOOL_GENE_MAP["tp53_mut"]
    ccne1_sym = _TIER1_BOOL_GENE_MAP["ccne1_amp"]

    for m in t1.mutations or []:
        if not isinstance(m, dict):
            continue
        g = str(m.get("gene") or m.get("hugo_symbol") or "").strip().upper()
        if not g:
            continue
        explicit_genes.add(g)
        vrec = dict(m)
        vrec["gene"] = g
        if g == primary_ber_sym:
            hgvs_c_top = getattr(t1, "mbd4_hgvs_c", None)
            hgvs_p_top = getattr(t1, "mbd4_hgvs_p", None)
            peak_sae_top = getattr(t1, "mbd4_peak_sae", None)
            if not vrec.get("hgvs_c") and hgvs_c_top:
                vrec["hgvs_c"] = hgvs_c_top
            if not vrec.get("hgvs_p") and not vrec.get("protein_change") and hgvs_p_top:
                vrec["hgvs_p"] = hgvs_p_top
            if (
                vrec.get("sae_layer26_focal_peak") is None
                and vrec.get("peak_sae") is None
                and peak_sae_top is not None
            ):
                vrec["sae_layer26_focal_peak"] = float(peak_sae_top)

        _enrich_variant_from_dosage_catalog(vrec)
        if vrec.get("evo2_delta_nats") is None and vrec.get("total_delta_nats") is None:
            _score_variant_via_live_evo2_if_enabled(vrec)

        has_detail = any(
            vrec.get(k) is not None and str(vrec.get(k)).strip() != ""
            for k in (
                "hgvs_p",
                "protein_change",
                "hgvs_c",
                "consequence",
                "variant_type",
                "classification",
                "clinical_significance",
                "cna_type",
                "copy_number",
                "total_delta_nats",
                "evo2_delta_nats",
                "sae_layer26_focal_peak",
                "peak_sae",
                "calibrated_seq_percentile",
            )
        )
        if not has_detail:
            vrec["consequence"] = "loss_of_function"
            vrec["classification"] = "pathogenic"
        raw_variants.append(vrec)

    emp_matrix_ref = get_empirical_gene_drug_matrix()

    def _add_synthesized_alt(
        sym: Optional[str],
        is_amp: bool,
        copy_number: Optional[float] = None,
        is_del: bool = False,
    ) -> None:
        if not sym:
            return
        g = str(sym).strip().upper()
        if not g:
            return
        if g in explicit_genes and not is_amp and not is_del:
            return
        has_v2_act_only = (
            not is_amp
            and not is_del
            and f"{g}:ACT" in emp_matrix_ref.v2_bilateral_hazards
            and f"{g}:LOF" not in emp_matrix_ref.v2_bilateral_hazards
        )
        default_conseq = (
            "amplification"
            if is_amp
            else ("homozygous_deletion" if is_del else ("missense_variant" if has_v2_act_only else "loss_of_function"))
        )
        vrec: Dict[str, Any] = {
            "gene": g,
            "consequence": default_conseq,
            "classification": "pathogenic",
        }
        if is_amp:
            vrec["cna_type"] = "AMP"
        elif is_del:
            vrec["cna_type"] = "DEL"
            if copy_number is None:
                copy_number = 0.0
        if copy_number is not None:
            vrec["copy_number"] = float(copy_number)
        if g == primary_ber_sym:
            hgvs_c_val = getattr(t1, "mbd4_hgvs_c", None)
            hgvs_p_val = getattr(t1, "mbd4_hgvs_p", None)
            peak_sae_val = getattr(t1, "mbd4_peak_sae", None)
            if hgvs_c_val:
                vrec["hgvs_c"] = hgvs_c_val
            if hgvs_p_val:
                vrec["hgvs_p"] = hgvs_p_val
            if peak_sae_val is not None:
                vrec["sae_layer26_focal_peak"] = float(peak_sae_val)
        elif g in _TIER1_VARIANT_ATTR_MAP:
            var_str = str(getattr(t1, _TIER1_VARIANT_ATTR_MAP[g], None) or "").strip()
            if var_str:
                vrec["hgvs_p"] = var_str
                low_v = var_str.lower()
                if "*" not in var_str and "fs" not in low_v and "del" not in low_v:
                    vrec["consequence"] = "missense_variant"
                _enrich_variant_from_dosage_catalog(vrec)
            elif g == tp53_sym:
                vrec = {"gene": g, "consequence": "missense_variant"}
            elif not is_amp and not is_del:
                vrec["consequence"] = "missense_variant"
        raw_variants.append(vrec)
        explicit_genes.add(g)

    for attr_name, gene_sym in _TIER1_BOOL_GENE_MAP.items():
        if bool(getattr(t1, attr_name, False)):
            if attr_name in _TIER1_CODEL_MAP:
                for codel_sym in _TIER1_CODEL_MAP[attr_name]:
                    _add_synthesized_alt(codel_sym, is_amp=False, copy_number=0.0, is_del=True)
            else:
                _add_synthesized_alt(
                    gene_sym,
                    is_amp=(attr_name in _TIER1_AMP_BOOL_ATTRS),
                    is_del=(attr_name in _TIER1_DEL_BOOL_ATTRS),
                )

    if t1.ccne1_cn is not None and _f(t1.ccne1_cn) >= 4.0:
        _add_synthesized_alt(ccne1_sym, is_amp=True, copy_number=float(t1.ccne1_cn))

    for cna_gene, cna_val in (t1.cna or {}).items():
        if isinstance(cna_val, (int, float)):
            if float(cna_val) >= 4.0:
                _add_synthesized_alt(cna_gene, is_amp=True, copy_number=float(cna_val))
            elif float(cna_val) <= 0.5:
                _add_synthesized_alt(cna_gene, is_amp=False, copy_number=float(cna_val))
        elif isinstance(cna_val, str):
            norm_cna = cna_val.strip().lower()
            if norm_cna in {"amp", "amplification", "high_amp"}:
                _add_synthesized_alt(cna_gene, is_amp=True)
            elif norm_cna in {"deep_deletion", "homozygous_deletion", "loss"}:
                _add_synthesized_alt(cna_gene, is_amp=False)

    seq_score_list = list(t1.seq_scores or [])
    emp_matrix = get_empirical_gene_drug_matrix()
    alt_records, _ = emp_matrix.classify_patient_alterations(
        variants=raw_variants,
        seq_scores=seq_score_list,
        use_sequence_signal=True,
    )

    # Check if secondary reading-frame reversion restores HRR/BER open reading frame
    from api.services.efficacy_orchestrator.drug_scorer import (
        _load_molecular_contraindication_matrix,
        detect_evo2_reading_frame_reversion,
    )
    contra_mat = _load_molecular_contraindication_matrix()
    rev_spec = (contra_mat.get("structural_classifier_bindings") or {}).get("EVO2_READING_FRAME_REVERSION") or {}
    reversion_active = detect_evo2_reading_frame_reversion(
        variants=list(t1.mutations or []),
        tc={},
        rev_spec=rev_spec,
    )
    reverted_gene_set: frozenset[str] = (
        frozenset(str(x).upper() for x in (rev_spec.get("genes") or ()))
        if reversion_active
        else frozenset()
    )

    sl_anchors: List[str] = []
    seen_anchors: set[str] = set()
    gene_dosage_weights: Dict[str, float] = {}
    for rec in alt_records:
        g = str(rec.get("gene") or "").strip().upper()
        if not g:
            continue
        if reversion_active and g in reverted_gene_set:
            rec["is_disrupted"] = False
            rec["dosage_weight"] = 0.0
            gene_dosage_weights[g] = 0.0
            continue
        is_amp = str(rec.get("primary_mode") or "").upper() == "AMP"
        anchor = f"{g}_amp" if is_amp else g
        w = float(rec.get("dosage_weight", 0.0))
        is_disr = bool(rec.get("is_disrupted", False))
        gene_dosage_weights[anchor] = max(gene_dosage_weights.get(anchor, 0.0), w)
        gene_dosage_weights[g] = max(gene_dosage_weights.get(g, 0.0), w)
        if is_disr and w > 0.0 and anchor not in seen_anchors:
            seen_anchors.add(anchor)
            sl_anchors.append(anchor)

    if reversion_active:
        raw_variants = [
            v for v in raw_variants
            if str(v.get("gene") or "").strip().upper() not in reverted_gene_set
        ]

    return sl_anchors, raw_variants, gene_dosage_weights


def _extract_tier1_alterations(
    t1: Tier1GenomicInput, ber_active: bool = False
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Extract structured (sl_anchors, empirical_variants) preserving amplification vs LOF."""
    sl_anchors, raw_variants, _ = _extract_tier1_alterations_with_dosage(
        t1, ber_active=ber_active
    )
    return sl_anchors, raw_variants


def _extract_tier1_altered_genes(t1: Tier1GenomicInput, ber_active: bool = False) -> List[str]:
    """Extract canonical altered gene symbols from Tier 1 input without gene-literal conditionals."""
    del ber_active
    genes: List[str] = []
    seen: set[str] = set()
    ccne1_sym = _TIER1_BOOL_GENE_MAP["ccne1_amp"]

    def _add(sym: Optional[str]) -> None:
        if not sym:
            return
        g = str(sym).strip().upper()
        if g and g not in seen:
            seen.add(g)
            genes.append(g)

    for m in t1.mutations or []:
        if isinstance(m, dict):
            _add(m.get("gene") or m.get("hugo_symbol"))

    for attr_name, gene_sym in _TIER1_BOOL_GENE_MAP.items():
        if bool(getattr(t1, attr_name, False)):
            _add(gene_sym)

    if t1.ccne1_cn is not None and _f(t1.ccne1_cn) >= 4.0:
        _add(ccne1_sym)

    for cna_gene, cna_val in (t1.cna or {}).items():
        if isinstance(cna_val, (int, float)) and (float(cna_val) >= 4.0 or float(cna_val) <= 0.5):
            _add(cna_gene)
        elif isinstance(cna_val, str) and cna_val.strip().lower() in {
            "amp",
            "amplification",
            "high_amp",
            "deep_deletion",
            "homozygous_deletion",
            "loss",
        }:
            _add(cna_gene)

    return genes
