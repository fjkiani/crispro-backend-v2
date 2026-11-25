"""
Ensembl VEP HGVS -> GRCh38 Variant Resolution & VCF Indel Left-Padding (RUO).

Resolves coding (`c.`) or protein (`p.`) HGVS notations to allele-complete GRCh38
VCF coordinates (`chrom`, `pos`, `ref`, `alt`) with full HTTP receipts, strand
reconciliation against the Ensembl reference genome, and VCF left-padding for
deletions and insertions.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote as url_quote

import httpx

_VALID_BASES = frozenset({"A", "C", "G", "T"})
_VEP_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}
_BASE_CACHE: Dict[Tuple[str, int, int, str], str] = {}


def _norm_asm(asm: str) -> str:
    return "GRCh38" if str(asm or "GRCh38").lower() in ("grch38", "hg38", "38") else "GRCh37"


def _comp_seq(seq: str) -> str:
    """Reverse-complement a genomic/transcript DNA string."""
    table = {"A": "T", "T": "A", "C": "G", "G": "C"}
    return "".join(table.get(b, b) for b in reversed((seq or "").upper()))


def _clean_chrom(chrom: str) -> str:
    c = (chrom or "").strip()
    if c.lower().startswith("chr"):
        c = c[3:]
    return c


async def _fetch_region_seq(
    *,
    chrom: str,
    start_1based: int,
    end_1based: int,
    assembly: str,
    timeout_s: float = 30.0,
) -> Dict[str, Any]:
    """Fetch reference sequence at `chrom:start..end` (1-based closed) from Ensembl REST."""
    chrom_c = _clean_chrom(chrom)
    asm = _norm_asm(assembly)
    cache_key = (chrom_c, int(start_1based), int(end_1based), asm)
    if cache_key in _BASE_CACHE:
        return {
            "ok": True,
            "status": 200,
            "url": f"cache://ensembl/{chrom_c}:{start_1based}..{end_1based}?{asm}",
            "response": {"seq": _BASE_CACHE[cache_key]},
            "cache_layer": "memory",
        }

    url = (
        f"https://rest.ensembl.org/sequence/region/human/"
        f"{url_quote(chrom_c)}:{int(start_1based)}..{int(end_1based)}"
        f"?coord_system_version={url_quote(asm)}"
    )
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        r = await client.get(url, headers={"Content-Type": "application/json"})
        status = int(r.status_code)
        body_text = (r.text or "")[:500]
        if status >= 400:
            return {
                "ok": False,
                "status": status,
                "url": url,
                "error": body_text,
            }
        try:
            data = r.json() or {}
        except Exception:
            data = {}
        seq = str(data.get("seq") or "").upper()
        if seq:
            _BASE_CACHE[cache_key] = seq
        return {
            "ok": True,
            "status": status,
            "url": url,
            "response": {"seq": seq},
            "cache_layer": "miss",
        }


async def _fetch_single_base(*, chrom: str, pos_1based: int, assembly: str) -> Dict[str, Any]:
    return await _fetch_region_seq(
        chrom=chrom,
        start_1based=int(pos_1based),
        end_1based=int(pos_1based),
        assembly=assembly,
    )


def _normalize_ensembl_alleles(
    *,
    chrom: str,
    pos_1based: int,
    end_1based: Optional[int],
    ref: Optional[str],
    alt: Optional[str],
) -> Dict[str, Any]:
    """Normalize Ensembl VEP `allele_string` shapes without inventing bases."""
    ref_s = (ref or "").strip().upper()
    alt_s = (alt or "").strip().upper()
    is_del = alt_s in ("-", "") and len(ref_s) >= 1 and set(ref_s) <= _VALID_BASES
    is_ins = ref_s in ("-", "") and len(alt_s) >= 1 and set(alt_s) <= _VALID_BASES
    return {
        "chrom": _clean_chrom(chrom),
        "pos": int(pos_1based),
        "end": int(end_1based if end_1based is not None else pos_1based),
        "ref": ref_s if ref_s else None,
        "alt": alt_s if alt_s else None,
        "needs_left_padding_for_deletion": bool(is_del and len(ref_s) == 1),
        "needs_vcf_left_padding": bool(is_del or is_ins),
        "indel_kind": "deletion" if is_del else ("insertion" if is_ins else None),
    }


async def resolve_hgvs_to_grch38(*, hgvs: str, timeout_s: float = 30.0) -> Dict[str, Any]:
    """
    Resolve HGVS -> GRCh38 coords using Ensembl VEP HGVS endpoint.
    Returns receipt-backed `{chrom, pos, ref, alt}` and normalization metadata.
    """
    hgvs_clean = str(hgvs or "").strip()
    if not hgvs_clean:
        return {"ok": False, "status": 400, "url": "", "error": "empty_hgvs"}

    cache_key = (hgvs_clean, "GRCh38")
    if cache_key in _VEP_CACHE:
        cached = dict(_VEP_CACHE[cache_key])
        cached["cache_layer"] = "memory"
        return cached

    url = f"https://rest.ensembl.org/vep/human/hgvs/{url_quote(hgvs_clean, safe='')}?content-type=application/json"
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        try:
            r = await client.get(url, headers={"Content-Type": "application/json"})
            r.raise_for_status()
            data = r.json()
        except httpx.HTTPStatusError as e:
            status = int(e.response.status_code) if e.response is not None else 502
            body = (e.response.text or "")[:500] if e.response is not None else ""
            return {
                "ok": False,
                "status": status,
                "url": url,
                "error": body or f"Ensembl VEP HGVS resolution failed ({status})",
            }
        except Exception as e:
            return {"ok": False, "status": 502, "url": url, "error": str(e)}

    if not isinstance(data, list) or not data:
        return {"ok": False, "status": 502, "url": url, "error": "empty_response"}

    d0 = data[0] or {}
    chrom = str(d0.get("seq_region_name") or "")
    pos = int(d0.get("start") or 0)
    end = int(d0.get("end") or pos)
    strand = int(d0.get("strand") or 1)
    assembly = str(d0.get("assembly_name") or "GRCh38")
    allele = str(d0.get("allele_string") or "")
    ref, alt = None, None
    try:
        parts = allele.split("/")
        if len(parts) == 2:
            ref, alt = parts[0].upper(), parts[1].upper()
    except Exception:
        ref, alt = None, None

    norm = _normalize_ensembl_alleles(
        chrom=chrom,
        pos_1based=pos,
        end_1based=end,
        ref=ref,
        alt=alt,
    )

    normalization_extras: Dict[str, Any] = {"vep_strand": strand}
    try:
        ref_s = norm.get("ref")
        alt_s = norm.get("alt")
        if isinstance(ref_s, str) and ref_s not in ("-", "") and set(ref_s) <= _VALID_BASES and pos > 0:
            span_end = pos + len(ref_s) - 1
            ref_receipt = await _fetch_region_seq(
                chrom=norm["chrom"],
                start_1based=pos,
                end_1based=span_end,
                assembly=assembly,
                timeout_s=timeout_s,
            )
            if ref_receipt.get("ok"):
                fetched = str(((ref_receipt.get("response") or {}).get("seq") or "")).upper()
                normalization_extras["reference_base"] = fetched
                if fetched and fetched != ref_s and _comp_seq(ref_s) == fetched:
                    normalization_extras["strand_complement_applied"] = True
                    normalization_extras["original_ref"] = ref_s
                    normalization_extras["original_alt"] = alt_s
                    norm["ref"] = fetched
                    if isinstance(alt_s, str) and alt_s not in ("-", "") and set(alt_s) <= _VALID_BASES:
                        norm["alt"] = _comp_seq(alt_s)
                elif fetched and fetched != ref_s:
                    normalization_extras["ref_mismatch_vs_reference"] = True
            else:
                normalization_extras["reference_base_fetch_failed"] = True
                normalization_extras["reference_base_receipt"] = ref_receipt
        elif norm.get("indel_kind") == "insertion" and strand == -1 and isinstance(alt_s, str) and set(alt_s) <= _VALID_BASES:
            # Note: Ensembl VEP reports genomic-strand allele_string when strand=1 on the VEP feature;
            # only reverse-complement if VEP explicitly reported feature strand == -1.
            normalization_extras["strand_complement_applied"] = True
            normalization_extras["original_alt"] = alt_s
            norm["alt"] = _comp_seq(alt_s)
    except Exception as e:
        normalization_extras["reference_base_check_error"] = str(e)

    out = {
        "ok": True,
        "status": 200,
        "url": url,
        "cache_layer": "miss",
        "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "response": {
            "assembly": assembly,
            "chrom": norm["chrom"],
            "pos": norm["pos"],
            "end": norm["end"],
            "ref": norm["ref"],
            "alt": norm["alt"],
            "most_severe_consequence": d0.get("most_severe_consequence"),
            "allele_string": allele,
            "normalization": {
                "needs_left_padding_for_deletion": norm["needs_left_padding_for_deletion"],
                "needs_vcf_left_padding": norm["needs_vcf_left_padding"],
                "indel_kind": norm["indel_kind"],
                **normalization_extras,
            },
        },
    }
    _VEP_CACHE[cache_key] = out
    return out


async def left_pad_vcf_indel(
    *,
    chrom: str,
    pos_1based: int,
    end_1based: Optional[int] = None,
    ref: Optional[str],
    alt: Optional[str],
    assembly: str = "GRCh38",
    timeout_s: float = 30.0,
) -> Dict[str, Any]:
    """
    Convert an Ensembl-style deletion (`REF='ATG', ALT='-'`) or insertion (`REF='-', ALT='ATG'`)
    into a standard VCF left-padded representation (`REF/ALT` both >=1 base in `{A,C,G,T}`).

    - Deletion at `pos`: anchor at `left_pos = pos - 1`; `new_ref = left_base + deleted_ref`, `new_alt = left_base`.
    - Insertion between `end` and `start` (Ensembl convention `start = end + 1` for insertions):
      anchor at `anchor_pos = min(pos, end)` (or `pos - 1` if `end` omitted);
      `new_ref = anchor_base`, `new_alt = anchor_base + inserted_alt`.
    """
    ref_s = (ref or "").strip().upper()
    alt_s = (alt or "").strip().upper()
    chrom_c = _clean_chrom(chrom)
    asm = _norm_asm(assembly)

    if alt_s in ("-", "") and len(ref_s) >= 1 and set(ref_s) <= _VALID_BASES:
        if int(pos_1based) <= 1:
            return {"ok": False, "error": "pos_too_small_for_left_padding"}
        left_pos = int(pos_1based) - 1
        left_receipt = await _fetch_single_base(chrom=chrom_c, pos_1based=left_pos, assembly=asm)
        if not left_receipt.get("ok"):
            return {"ok": False, "error": "left_base_fetch_failed", "receipt": left_receipt}
        left_base = str(((left_receipt.get("response") or {}).get("seq") or "")).upper()
        if len(left_base) != 1 or left_base not in _VALID_BASES:
            return {"ok": False, "error": "left_base_invalid", "receipt": left_receipt}
        return {
            "ok": True,
            "new_variant": {
                "chrom": chrom_c,
                "pos": left_pos,
                "ref": f"{left_base}{ref_s}",
                "alt": left_base,
                "assembly": asm,
            },
            "receipt": {"left_base": left_receipt},
        }

    if ref_s in ("-", "") and len(alt_s) >= 1 and set(alt_s) <= _VALID_BASES:
        anchor_pos = min(int(pos_1based), int(end_1based)) if end_1based else max(1, int(pos_1based) - 1)
        anchor_receipt = await _fetch_single_base(chrom=chrom_c, pos_1based=anchor_pos, assembly=asm)
        if not anchor_receipt.get("ok"):
            return {"ok": False, "error": "anchor_base_fetch_failed", "receipt": anchor_receipt}
        anchor_base = str(((anchor_receipt.get("response") or {}).get("seq") or "")).upper()
        if len(anchor_base) != 1 or anchor_base not in _VALID_BASES:
            return {"ok": False, "error": "anchor_base_invalid", "receipt": anchor_receipt}
        return {
            "ok": True,
            "new_variant": {
                "chrom": chrom_c,
                "pos": anchor_pos,
                "ref": anchor_base,
                "alt": f"{anchor_base}{alt_s}",
                "assembly": asm,
            },
            "receipt": {"anchor_base": anchor_receipt},
        }

    return {"ok": False, "error": "not_ensembl_indel_shape"}


async def left_pad_single_base_deletion(
    *,
    chrom: str,
    pos_1based: int,
    deleted_base_ref: str,
    assembly: str = "GRCh38",
) -> Dict[str, Any]:
    """Backward-compatible helper for 1bp Ensembl deletions."""
    deleted = (deleted_base_ref or "").upper()
    if len(deleted) != 1:
        return {"ok": False, "error": "deleted_base_ref_must_be_len1"}
    return await left_pad_vcf_indel(
        chrom=chrom,
        pos_1based=pos_1based,
        ref=deleted,
        alt="-",
        assembly=assembly,
    )


async def resolve_with_vep_normalized(
    *,
    gene: Optional[str],
    hgvs_c: Optional[str] = None,
    hgvs_p: Optional[str] = None,
    assembly: str = "GRCh38",
    timeout_s: float = 30.0,
) -> Dict[str, Any]:
    """
    Resolve `gene + hgvs_c` (preferred) or `gene + hgvs_p` to allele-complete GRCh38 VCF
    coordinates (`chrom`, `pos`, `ref`, `alt`), automatically applying VCF left-padding
    for deletions/insertions and validating nucleotide alleles.
    """
    asm = _norm_asm(assembly)
    if asm != "GRCh38":
        return {"resolved": False, "failure_code": "VEP_GRCH38_ONLY", "assembly": asm}

    gene_s = str(gene or "").strip().upper()
    candidates = []
    for raw in (hgvs_c, hgvs_p):
        s = str(raw or "").strip()
        if not s:
            continue
        if ":" in s:
            candidates.append(s)
        elif gene_s:
            candidates.append(f"{gene_s}:{s}")

    if not candidates:
        return {"resolved": False, "failure_code": "NO_HGVS_INPUT", "gene": gene_s, "assembly": asm}

    last_err: Dict[str, Any] = {}
    for hgvs_query in candidates:
        vep = await resolve_hgvs_to_grch38(hgvs=hgvs_query, timeout_s=timeout_s)
        if not vep.get("ok"):
            last_err = {
                "resolved": False,
                "failure_code": "VEP_HTTP_ERROR",
                "gene": gene_s,
                "hgvs_attempted": hgvs_query,
                "vep_receipt": vep,
            }
            continue

        resp = vep.get("response") or {}
        norm = resp.get("normalization") or {}
        if norm.get("ref_mismatch_vs_reference"):
            last_err = {
                "resolved": False,
                "failure_code": "VEP_REF_MISMATCH",
                "gene": gene_s,
                "hgvs_attempted": hgvs_query,
                "vep_receipt": vep,
            }
            continue

        chrom = resp.get("chrom")
        pos = resp.get("pos")
        end = resp.get("end")
        ref = resp.get("ref")
        alt = resp.get("alt")
        pad_receipt = None

        if norm.get("needs_vcf_left_padding"):
            pad_receipt = await left_pad_vcf_indel(
                chrom=str(chrom),
                pos_1based=int(pos),
                end_1based=int(end) if end is not None else None,
                ref=ref,
                alt=alt,
                assembly=str(resp.get("assembly") or "GRCh38"),
                timeout_s=timeout_s,
            )
            if not pad_receipt.get("ok"):
                last_err = {
                    "resolved": False,
                    "failure_code": "VEP_INDEL_LEFT_PAD_FAILED",
                    "gene": gene_s,
                    "hgvs_attempted": hgvs_query,
                    "vep_receipt": vep,
                    "pad_receipt": pad_receipt,
                }
                continue
            nv = pad_receipt.get("new_variant") or {}
            chrom = nv.get("chrom")
            pos = nv.get("pos")
            ref = nv.get("ref")
            alt = nv.get("alt")

        ref_u = str(ref or "").upper()
        alt_u = str(alt or "").upper()
        if (
            not chrom
            or not pos
            or not ref_u
            or not alt_u
            or ref_u == alt_u
            or not (set(ref_u) <= _VALID_BASES)
            or not (set(alt_u) <= _VALID_BASES)
        ):
            last_err = {
                "resolved": False,
                "failure_code": "VEP_ALLELES_INCOMPLETE",
                "gene": gene_s,
                "hgvs_attempted": hgvs_query,
                "vep_receipt": vep,
            }
            continue

        return {
            "resolved": True,
            "gene": gene_s,
            "hgvs_resolved": hgvs_query,
            "chrom": _clean_chrom(str(chrom)),
            "pos": int(pos),
            "ref": ref_u,
            "alt": alt_u,
            "assembly": "GRCh38",
            "build": "hg38",
            "most_severe_consequence": resp.get("most_severe_consequence"),
            "source": "ensembl_vep_hgvs",
            "source_endpoint": vep.get("url"),
            "cache_layer": vep.get("cache_layer", "miss"),
            "retrieved_utc": vep.get("retrieved_utc"),
            "coordinates_were_not_guessed": True,
            "vep_receipt": vep,
            "left_pad_receipt": pad_receipt,
        }

    return last_err or {"resolved": False, "failure_code": "VEP_UNRESOLVED", "gene": gene_s}
