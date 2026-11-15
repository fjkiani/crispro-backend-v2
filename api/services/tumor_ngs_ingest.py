"""
Deterministic Level-2 NGS JSON / variant-list ingestion → TumorContext.

Accepts Foundation/Tempus-style report_json OR a flat variant payload
(somatic mutations, CNAs, TMB/MSI/HRD, optional expression / CA-125 history).
Fail-closed on empty/malformed payloads (caller raises HTTP 422).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from api.schemas.tumor_context import (
    CopyNumberAlteration,
    HRDMetrics,
    MSIMetrics,
    QCMetrics,
    SomaticMutation,
    TMBMetrics,
    TumorContext,
)

_VARIANT_CLASS_MAP = {
    "missense": "missense",
    "nonsense": "nonsense",
    "frameshift": "frameshift",
    "splice": "splice",
    "inframe_indel": "inframe_indel",
    "inframe": "inframe_indel",
    "indel": "inframe_indel",
    "stop_gained": "nonsense",
    "stop gained": "nonsense",
    "fs": "frameshift",
}

_CNA_ALIASES = {
    "ccne1_amp": ("CCNE1", "amplification"),
    "ccne1_amplification": ("CCNE1", "amplification"),
    "erbb2_amp": ("ERBB2", "amplification"),
    "her2_amp": ("ERBB2", "amplification"),
    "erbb2_amplification": ("ERBB2", "amplification"),
    "del_17p": ("TP53", "deletion"),  # 17p / del(17p) → TP53 locus deletion flag
    "del17p": ("TP53", "deletion"),
    "17p_del": ("TP53", "deletion"),
    "tp53_del": ("TP53", "deletion"),
}


class NGSIngestError(ValueError):
    """Raised for empty/malformed NGS payloads (map to HTTP 422)."""


def _as_dict(payload: Any) -> Dict[str, Any]:
    if payload is None:
        return {}
    if isinstance(payload, dict):
        return payload
    raise NGSIngestError("report_json must be a JSON object")


def _normalize_variant_class(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = str(raw).strip().lower().replace("-", "_")
    return _VARIANT_CLASS_MAP.get(key) or _VARIANT_CLASS_MAP.get(key.replace("_", " "))


def _normalize_pathogenicity(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = str(raw).strip().lower().replace(" ", "_")
    allowed = {
        "pathogenic": "pathogenic",
        "likely_pathogenic": "likely_pathogenic",
        "vus": "VUS",
        "variant_of_uncertain_significance": "VUS",
        "likely_benign": "likely_benign",
        "benign": "benign",
    }
    return allowed.get(key)


def _normalize_zygosity(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = str(raw).strip().lower()
    if key in {"heterozygous", "het", "monoallelic"}:
        return "heterozygous"
    if key in {"homozygous", "hom"}:
        return "homozygous"
    if key in {"hemizygous"}:
        return "hemizygous"
    return None


def _parse_mutation(raw: Dict[str, Any]) -> Optional[SomaticMutation]:
    gene = (raw.get("gene") or raw.get("symbol") or "").strip()
    if not gene:
        return None
    hgvs_p = raw.get("hgvs_p") or raw.get("protein_change") or raw.get("hgvsp")
    if isinstance(hgvs_p, str) and hgvs_p.startswith("p."):
        hgvs_p = hgvs_p[2:]
    vaf = raw.get("vaf")
    if vaf is not None:
        try:
            vaf = float(vaf)
            if vaf > 1.0 and vaf <= 100.0:
                vaf = vaf / 100.0
        except (TypeError, ValueError):
            vaf = None
    mut = SomaticMutation(
        gene=gene.upper(),
        hgvs_p=hgvs_p,
        hgvs_c=raw.get("hgvs_c") or raw.get("hgvsc"),
        variant_class=_normalize_variant_class(
            raw.get("variant_class") or raw.get("variant_type") or raw.get("consequence")
        ),
        vaf=vaf,
        zygosity=_normalize_zygosity(raw.get("zygosity")),
        pathogenicity=_normalize_pathogenicity(raw.get("pathogenicity") or raw.get("classification")),
        hotspot=raw.get("hotspot") if isinstance(raw.get("hotspot"), bool) else None,
        domain=raw.get("domain"),
    )
    # Preserve allele coords in a side channel for Therapy Fit consumers via model_extra-like dict
    # by attaching to a plain dict later — SomaticMutation is strict; stash on return via wrapper.
    return mut


def _mutation_extras(raw: Dict[str, Any]) -> Dict[str, Any]:
    extras: Dict[str, Any] = {}
    for key in ("chrom", "chr", "chromosome", "pos", "position", "ref", "alt", "consequence"):
        if raw.get(key) is not None:
            extras[key if key not in {"chr", "chromosome", "position"} else {
                "chr": "chrom", "chromosome": "chrom", "position": "pos"
            }.get(key, key)] = raw.get(key)
    if "chrom" not in extras and raw.get("chrom"):
        extras["chrom"] = raw["chrom"]
    return extras


def _parse_cna_list(items: Any) -> List[CopyNumberAlteration]:
    out: List[CopyNumberAlteration] = []
    if not items:
        return out
    if isinstance(items, dict):
        # Flag map: {CCNE1_amp: true, del_17p: true, ...}
        for key, val in items.items():
            if not val:
                continue
            alias = _CNA_ALIASES.get(str(key).strip().lower())
            if alias:
                gene, ctype = alias
                out.append(CopyNumberAlteration(gene=gene, type=ctype))  # type: ignore[arg-type]
            elif isinstance(val, dict) and val.get("gene"):
                ctype = str(val.get("type") or val.get("alteration") or "").lower()
                if "amp" in ctype:
                    ctype = "amplification"
                elif "del" in ctype or "loss" in ctype:
                    ctype = "deletion"
                else:
                    continue
                out.append(
                    CopyNumberAlteration(
                        gene=str(val["gene"]).upper(),
                        type=ctype,  # type: ignore[arg-type]
                        copy_number_estimate=val.get("copy_number_estimate") or val.get("copy_number"),
                        log2_ratio=val.get("log2_ratio"),
                    )
                )
        return out
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            gene = (item.get("gene") or "").strip().upper()
            ctype = str(item.get("type") or item.get("alteration") or "").lower()
            if not gene:
                # allow shorthand name field
                name = str(item.get("name") or item.get("event") or "").lower()
                alias = _CNA_ALIASES.get(name)
                if alias:
                    gene, ctype = alias
                else:
                    continue
            if "amp" in ctype:
                ctype = "amplification"
            elif "del" in ctype or "loss" in ctype:
                ctype = "deletion"
            else:
                continue
            out.append(
                CopyNumberAlteration(
                    gene=gene,
                    type=ctype,  # type: ignore[arg-type]
                    copy_number_estimate=item.get("copy_number_estimate") or item.get("copy_number"),
                    log2_ratio=item.get("log2_ratio"),
                    focality=item.get("focality"),
                )
            )
    return out


def _extract_root(report_json: Dict[str, Any]) -> Dict[str, Any]:
    """Unwrap nested tumor_context / report envelopes."""
    if "tumor_context" in report_json and isinstance(report_json["tumor_context"], dict):
        nested = dict(report_json["tumor_context"])
        # bubble report-level metadata
        for k in ("report_source", "report_date", "panel_name", "panel_version", "specimen_type"):
            if k in report_json and k not in nested:
                nested[k] = report_json[k]
        return nested
    return report_json


def _msi_status(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().upper().replace(" ", "")
    if s in {"MSI-H", "MSIH", "MSI_HIGH", "HIGH"}:
        return "MSI-H"
    if s in {"MSS", "MSI-L", "MSIL", "STABLE"}:
        return "MSS"
    return None


def normalize_ngs_payload(
    report_json: Optional[Dict[str, Any]],
    report_source: str,
    *,
    somatic_mutations: Optional[List[Dict[str, Any]]] = None,
    copy_number_alterations: Optional[Any] = None,
    tmb: Optional[float] = None,
    msi_status: Optional[str] = None,
    hrd_score: Optional[float] = None,
    expression_data: Optional[Dict[str, Any]] = None,
    ca125_history: Optional[List[Any]] = None,
) -> Tuple[TumorContext, Dict[str, Any]]:
    """
    Build L2 TumorContext from report_json and/or flat fields.

    Returns:
        (tumor_context, provenance)
    """
    root = _extract_root(_as_dict(report_json)) if report_json else {}

    mut_raw: List[Dict[str, Any]] = []
    for src in (
        somatic_mutations,
        root.get("somatic_mutations"),
        root.get("mutations"),
        root.get("variants"),
    ):
        if isinstance(src, list) and src:
            mut_raw = [m for m in src if isinstance(m, dict)]
            break

    cna_raw = copy_number_alterations
    if cna_raw is None:
        cna_raw = root.get("copy_number_alterations") or root.get("cnas") or root.get("cna")

    # Allow CNA flags at root (CCNE1_amp etc.)
    if cna_raw is None:
        flag_map = {k: v for k, v in root.items() if str(k).lower() in _CNA_ALIASES}
        if flag_map:
            cna_raw = flag_map

    tmb_val = tmb if tmb is not None else root.get("tmb")
    if tmb_val is None:
        tmb_val = root.get("tmb_score")
    msi_val = _msi_status(msi_status if msi_status is not None else root.get("msi_status") or root.get("msi"))
    hrd_val = hrd_score if hrd_score is not None else root.get("hrd_score")
    if hrd_val is None and isinstance(root.get("hrd"), dict):
        hrd_val = root["hrd"].get("score")

    expr = expression_data if expression_data is not None else root.get("expression_data") or root.get("expression")
    ca125 = ca125_history if ca125_history is not None else root.get("ca125_history") or root.get("ca125_series")

    mutations: List[SomaticMutation] = []
    allele_coords: List[Dict[str, Any]] = []
    for raw in mut_raw:
        mut = _parse_mutation(raw)
        if mut is None:
            continue
        mutations.append(mut)
        extras = _mutation_extras(raw)
        if extras:
            allele_coords.append({"gene": mut.gene, "hgvs_p": mut.hgvs_p, **extras})

    cnas = _parse_cna_list(cna_raw)

    has_signal = bool(mutations or cnas or tmb_val is not None or msi_val is not None or hrd_val is not None)
    if not has_signal:
        raise NGSIngestError(
            "Empty/malformed NGS payload: require at least one of "
            "somatic_mutations, copy_number_alterations, tmb, msi_status, or hrd_score"
        )

    completeness = TumorContext.calculate_completeness(
        {
            "tmb": tmb_val,
            "msi_status": msi_val,
            "hrd_score": hrd_val,
            "somatic_mutations": mutations,
        }
    )

    source_lit = "Foundation" if "foundation" in str(report_source).lower() else (
        "Tempus" if "tempus" in str(report_source).lower() else "Foundation"
    )

    specimen = root.get("specimen_type")
    if specimen not in {None, "primary", "metastasis", "ascites", "biopsy"}:
        specimen = None

    tmb_metrics = None
    if tmb_val is not None:
        try:
            tmb_f = float(tmb_val)
            tmb_metrics = TMBMetrics(
                value=tmb_f,
                method=root.get("tmb_method") or "DNA",
                category="high" if tmb_f >= 10 else ("intermediate" if tmb_f >= 5 else "low"),
            )
        except (TypeError, ValueError) as exc:
            raise NGSIngestError(f"Invalid tmb value: {tmb_val}") from exc

    msi_metrics = None
    if msi_val:
        msi_metrics = MSIMetrics(status=msi_val, method=root.get("msi_method") or "NGS")  # type: ignore[arg-type]

    hrd_metrics = None
    if hrd_val is not None:
        try:
            hrd_f = float(hrd_val)
            hrd_metrics = HRDMetrics(
                score=hrd_f,
                category="high" if hrd_f >= 42 else "low",
                brca_biallelic_loss=root.get("brca_biallelic_loss"),
            )
        except (TypeError, ValueError) as exc:
            raise NGSIngestError(f"Invalid hrd_score: {hrd_val}") from exc

    qc = None
    if any(root.get(k) is not None for k in ("tumor_purity", "purity", "ploidy", "mean_coverage")):
        purity = root.get("tumor_purity", root.get("purity"))
        qc = QCMetrics(
            tumor_purity=float(purity) if purity is not None else None,
            ploidy=float(root["ploidy"]) if root.get("ploidy") is not None else None,
            mean_coverage=int(root["mean_coverage"]) if root.get("mean_coverage") is not None else None,
        )

    tumor_context = TumorContext(
        somatic_mutations=mutations,
        copy_number_alterations=cnas,
        fusions=[],
        tmb=float(tmb_val) if tmb_val is not None else None,
        msi_status=msi_val,  # type: ignore[arg-type]
        hrd_score=float(hrd_val) if hrd_val is not None else None,
        tmb_metrics=tmb_metrics,
        msi_metrics=msi_metrics,
        hrd_metrics=hrd_metrics,
        qc=qc,
        level="L2",
        priors_used=False,
        completeness_score=completeness,
        tumor_context_source=source_lit,  # type: ignore[arg-type]
        specimen_type=specimen,  # type: ignore[arg-type]
        report_date=root.get("report_date"),
        panel_name=root.get("panel_name"),
        panel_version=root.get("panel_version"),
    )

    canonical = tumor_context.model_dump() if hasattr(tumor_context, "model_dump") else tumor_context.dict()
    digest_src = json.dumps(canonical, sort_keys=True, default=str)
    report_hash = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()

    provenance: Dict[str, Any] = {
        "source": report_source,
        "report_hash": f"sha256:{report_hash}",
        "parsed_at": datetime.now(timezone.utc).isoformat(),
        "parser_version": "v1.0-deterministic",
        "confidence_version": "v1.0",
        "level": "L2",
        "n_somatic_mutations": len(mutations),
        "n_cnas": len(cnas),
        "allele_coords": allele_coords,
        "therapy_fit_v4_ready": True,
    }
    if expr is not None:
        provenance["expression_data"] = expr
    if ca125 is not None:
        provenance["ca125_history"] = ca125

    return tumor_context, provenance
