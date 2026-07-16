"""
Variant resolution helpers (RUO).

Goal: resolve HGVS -> GRCh38 allele-complete coordinates with receipts.
Used to ensure "true scoring" paths can call Evo2 with auditable inputs.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import quote as url_quote

import httpx


def _norm_asm(asm: str) -> str:
    return "GRCh38" if str(asm).lower() in ("grch38", "hg38") else "GRCh37"

def _comp_base(b: str) -> str:
    """
    Complement a single DNA base (A<->T, C<->G). Returns input unchanged if not A/C/G/T.
    """
    b = (b or "").upper()
    table = {"A": "T", "T": "A", "C": "G", "G": "C"}
    return table.get(b, b)


def _clean_chrom(chrom: str) -> str:
    c = (chrom or "").strip()
    if c.lower().startswith("chr"):
        c = c[3:]
    return c


async def _fetch_single_base(*, chrom: str, pos_1based: int, assembly: str) -> Dict[str, Any]:
    """
    Fetch the reference base at (chrom, pos) from Ensembl REST with a receipt.
    """
    chrom = _clean_chrom(chrom)
    assembly = _norm_asm(assembly)
    url = (
        f"https://rest.ensembl.org/sequence/region/human/"
        f"{url_quote(chrom)}:{int(pos_1based)}..{int(pos_1based)}"
        f"?coord_system_version={url_quote(assembly)}"
    )
    async with httpx.AsyncClient(timeout=30) as client:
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
        return {
            "ok": True,
            "status": status,
            "url": url,
            "response": {"seq": seq},
        }


def _normalize_ensembl_alleles(
    *,
    chrom: str,
    pos_1based: int,
    ref: Optional[str],
    alt: Optional[str],
) -> Dict[str, Any]:
    """
    Normalize common Ensembl VEP allele_string shapes.
    NOTE: We do NOT invent alleles. Any normalization that requires padding must be
    done with an explicit reference-base fetch receipt.
    """
    ref_s = (ref or "").upper()
    alt_s = (alt or "").upper()
    return {
        "chrom": _clean_chrom(chrom),
        "pos": int(pos_1based),
        "ref": ref_s if ref_s else None,
        "alt": alt_s if alt_s else None,
        "needs_left_padding_for_deletion": bool(alt_s in ("-", "") and len(ref_s) == 1),
    }


async def resolve_hgvs_to_grch38(*, hgvs: str) -> Dict[str, Any]:
    """
    Resolve HGVS -> GRCh38 coords using Ensembl VEP HGVS endpoint.
    Returns receipt-backed {chrom,pos,ref,alt} and a normalization plan.
    """
    url = f"https://rest.ensembl.org/vep/human/hgvs/{url_quote(hgvs, safe='')}?content-type=application/json"
    async with httpx.AsyncClient(timeout=30) as client:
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
    assembly = str(d0.get("assembly_name") or "GRCh38")
    allele = str(d0.get("allele_string") or "")
    ref, alt = None, None
    try:
        parts = allele.split("/")
        if len(parts) == 2:
            ref, alt = parts[0].upper(), parts[1].upper()
    except Exception:
        ref, alt = None, None

    norm = _normalize_ensembl_alleles(chrom=chrom, pos_1based=pos, ref=ref, alt=alt)

    # Ensembl VEP HGVS sometimes reports alleles in transcript orientation for genes on the minus strand.
    # We reconcile by checking the fetched genomic reference base at (chrom,pos); if it matches the
    # complement of the VEP-reported REF, we complement REF (and ALT if applicable).
    normalization_extras: Dict[str, Any] = {}
    try:
        ref_s = norm.get("ref")
        alt_s = norm.get("alt")
        if isinstance(ref_s, str) and len(ref_s) == 1 and ref_s in ("A", "C", "G", "T") and pos > 0:
            ref_base_receipt = await _fetch_single_base(chrom=norm["chrom"], pos_1based=pos, assembly=assembly)
            if ref_base_receipt.get("ok"):
                fetched = str(((ref_base_receipt.get("response") or {}).get("seq") or "")).upper()
                normalization_extras["reference_base"] = fetched
                if fetched and fetched != ref_s and _comp_base(ref_s) == fetched:
                    # Apply strand-complement correction
                    normalization_extras["strand_complement_applied"] = True
                    normalization_extras["original_ref"] = ref_s
                    normalization_extras["original_alt"] = alt_s
                    norm["ref"] = fetched
                    if isinstance(alt_s, str) and len(alt_s) == 1 and alt_s in ("A", "C", "G", "T"):
                        norm["alt"] = _comp_base(alt_s)
                elif fetched and fetched != ref_s:
                    normalization_extras["ref_mismatch_vs_reference"] = True
            else:
                normalization_extras["reference_base_fetch_failed"] = True
                normalization_extras["reference_base_receipt"] = ref_base_receipt
    except Exception as e:
        normalization_extras["reference_base_check_error"] = str(e)

    return {
        "ok": True,
        "status": 200,
        "url": url,
        "response": {
            "assembly": assembly,
            "chrom": norm["chrom"],
            "pos": norm["pos"],
            "ref": norm["ref"],
            "alt": norm["alt"],
            "most_severe_consequence": d0.get("most_severe_consequence"),
            "allele_string": allele,
            "normalization": {
                "needs_left_padding_for_deletion": norm["needs_left_padding_for_deletion"],
                **normalization_extras,
            },
        },
    }


async def left_pad_single_base_deletion(
    *,
    chrom: str,
    pos_1based: int,
    deleted_base_ref: str,
    assembly: str = "GRCh38",
) -> Dict[str, Any]:
    """
    Convert a 1bp deletion (Ensembl-style ALT='-' or '') into a VCF-style left-padded allele:
      new_pos = pos-1
      ref = left_base + deleted_base
      alt = left_base
    """
    deleted = (deleted_base_ref or "").upper()
    if len(deleted) != 1:
        return {"ok": False, "error": "deleted_base_ref_must_be_len1"}
    if int(pos_1based) <= 1:
        return {"ok": False, "error": "pos_too_small_for_left_padding"}

    left_pos = int(pos_1based) - 1
    left_base_receipt = await _fetch_single_base(chrom=chrom, pos_1based=left_pos, assembly=assembly)
    if not left_base_receipt.get("ok"):
        return {"ok": False, "error": "left_base_fetch_failed", "receipt": left_base_receipt}
    left_base = str(((left_base_receipt.get("response") or {}).get("seq") or "")).upper()
    if len(left_base) != 1:
        return {"ok": False, "error": "left_base_invalid", "receipt": left_base_receipt}

    return {
        "ok": True,
        "new_variant": {
            "chrom": _clean_chrom(chrom),
            "pos": left_pos,
            "ref": f"{left_base}{deleted}",
            "alt": left_base,
            "assembly": _norm_asm(assembly),
        },
        "receipt": {"left_base": left_base_receipt},
    }

