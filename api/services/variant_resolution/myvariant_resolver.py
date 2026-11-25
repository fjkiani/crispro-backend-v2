"""
MyVariant.info dynamic coordinate resolver.

Purpose
-------
Evo2 scores genomic sequence. It cannot score a protein-level string. A mutation
that arrives as {"gene": "KRAS", "hgvs_p": "p.G12D"} carries no chromosome, no
position and no alleles, so the orchestrator's allele-completeness filter drops
it before any engine is called and the run returns zero drugs with
engine_used="none". That is the correct behaviour for an unresolvable variant and
the wrong behaviour for a resolvable one.

This module resolves the protein change to GRCh38 genomic coordinates by querying
MyVariant.info, so the payload that reaches Evo2 is allele-complete.

Design rules
------------
1. FAIL CLOSED. Every failure path returns resolved=False with a machine-readable
   code. The resolver never guesses a coordinate, never falls back to a
   hardcoded variant table, and never returns a partially populated coordinate.
2. AMBIGUITY IS FAILURE. A protein change can be produced by more than one
   nucleotide change. If the query returns more than one distinct
   (chrom, pos, ref, alt) the resolver refuses to pick one.
3. VERIFY, DO NOT TRUST THE SEARCH RANK. The returned record must contain the
   requested gene symbol and an exact match to the requested protein change in
   its hgvsp list. A high-scoring text hit is not evidence of identity.
4. SNV ONLY. Evo2's delta-only fast path is single-base. A resolved record whose
   ref or alt is not a single A/C/G/T base is rejected rather than reshaped.
5. ASSEMBLY IS CROSS-CHECKED. When both vcf.position and dbnsfp.<build>.start are
   present they must agree, otherwise the record is rejected as inconsistent.
6. CACHED. Resolution is deterministic per (gene, protein change, assembly), so
   results are memoised in-process and on disk. A board demo must not depend on a
   third-party API answering on the day.

Verified reference case: KRAS p.G12D -> chr12:25245350 C>T (GRCh38), c.35G>A,
_id chr12:g.25245350C>T.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

MYVARIANT_QUERY_URL = os.getenv("MYVARIANT_QUERY_URL", "https://myvariant.info/v1/query")

_RESOLVER_ENABLED = os.getenv("MYVARIANT_RESOLVE_ENABLED", "1") in ("1", "true", "yes")
_TIMEOUT_S = float(os.getenv("MYVARIANT_TIMEOUT_SECONDS", "20"))
_CACHE_TTL_S = int(os.getenv("MYVARIANT_CACHE_TTL_SECONDS", str(30 * 24 * 3600)))
_CACHE_DIR = Path(
    os.getenv("MYVARIANT_CACHE_DIR", str(Path(os.getenv("EVO_CACHE_DIR", str(Path.home() / ".cache" / "oncology_evo"))) / "myvariant"))
)

_VALID_BASE = {"A", "C", "G", "T"}

_ASSEMBLY_ALIASES = {
    "grch38": ("hg38", "GRCh38"),
    "hg38": ("hg38", "GRCh38"),
    "38": ("hg38", "GRCh38"),
    "grch37": ("hg19", "GRCh37"),
    "hg19": ("hg19", "GRCh37"),
    "37": ("hg19", "GRCh37"),
}

_FIELDS = ",".join([
    "_id",
    "dbnsfp.genename",
    "dbnsfp.hgvsp",
    "dbnsfp.hgvsc",
    "dbnsfp.chrom",
    "dbnsfp.ref",
    "dbnsfp.alt",
    "dbnsfp.hg19.start",
    "dbnsfp.hg38.start",
    "vcf",
])

_AA3_TO_1 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q",
    "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K",
    "MET": "M", "PHE": "F", "PRO": "P", "SER": "S", "THR": "T", "TRP": "W",
    "TYR": "Y", "VAL": "V", "TER": "*", "SEC": "U", "PYL": "O",
}

_memory_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}


class ResolutionError(Exception):
    """Raised only by callers that opt into strict mode; the resolver itself returns codes."""


# --------------------------------------------------------------------------- #
# normalisation
# --------------------------------------------------------------------------- #

def normalise_protein_change(raw: Any) -> Optional[str]:
    """
    Normalise a protein-change string to the 'p.X###Y' one-letter form.

    Accepts 'p.G12D', 'G12D', 'p.Gly12Asp', 'Gly12Asp'. Returns None when the
    string is empty or does not look like a substitution. Deliberately narrow:
    frameshift, deletion and insertion notations are not handled and must not be
    silently coerced into something that looks like an SNV.
    """
    s = str(raw or "").strip()
    if not s:
        return None
    if s.lower().startswith("p."):
        s = s[2:]
    s = s.strip()
    if not s:
        return None

    # three-letter form, e.g. Gly12Asp
    import re

    m3 = re.fullmatch(r"([A-Za-z]{3})(\d+)([A-Za-z]{3})", s)
    if m3:
        a1 = _AA3_TO_1.get(m3.group(1).upper())
        a2 = _AA3_TO_1.get(m3.group(3).upper())
        if a1 and a2:
            return "p.%s%s%s" % (a1, m3.group(2), a2)
        return None

    m1 = re.fullmatch(r"([A-Za-z\*])(\d+)([A-Za-z\*])", s)
    if m1:
        return "p.%s%s%s" % (m1.group(1).upper(), m1.group(2), m1.group(3).upper())

    return None


def _protein_change_variants(one_letter: str) -> List[str]:
    """Both accepted spellings of a normalised change, for exact-match verification."""
    import re

    m = re.fullmatch(r"p\.([A-Z\*])(\d+)([A-Z\*])", one_letter)
    if not m:
        return [one_letter]
    inv = {v: k.capitalize() for k, v in _AA3_TO_1.items()}
    a1, num, a2 = m.group(1), m.group(2), m.group(3)
    out = [one_letter]
    if a1 in inv and a2 in inv:
        out.append("p.%s%s%s" % (inv[a1], num, inv[a2]))
    return out


# --------------------------------------------------------------------------- #
# cache
# --------------------------------------------------------------------------- #

def _cache_key(gene: str, protein_change: str, assembly_tag: str) -> str:
    return hashlib.sha256(
        ("myvariant|%s|%s|%s" % (gene.upper(), protein_change.upper(), assembly_tag)).encode()
    ).hexdigest()


def _cache_get(key: str) -> Optional[Dict[str, Any]]:
    hit = _memory_cache.get(key)
    if hit and (time.time() - hit[0]) < _CACHE_TTL_S:
        out = dict(hit[1])
        out["cache_layer"] = "memory"
        return out
    path = _CACHE_DIR / ("%s.json" % key)
    try:
        if path.exists() and (time.time() - path.stat().st_mtime) < _CACHE_TTL_S:
            with open(path, "r") as fh:
                payload = json.load(fh)
            _memory_cache[key] = (time.time(), payload)
            out = dict(payload)
            out["cache_layer"] = "disk"
            return out
    except Exception:
        pass
    return None


def _cache_put(key: str, value: Dict[str, Any]) -> None:
    try:
        _memory_cache[key] = (time.time(), value)
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(_CACHE_DIR / ("%s.json" % key), "w") as fh:
            json.dump(value, fh)
    except Exception:
        # A cache write must never fail a resolution.
        pass


# --------------------------------------------------------------------------- #
# resolution
# --------------------------------------------------------------------------- #

def _fail(code: str, gene: str, protein_change: Any, assembly: str, **extra) -> Dict[str, Any]:
    out = {
        "resolved": False,
        "failure_code": code,
        "gene": gene,
        "protein_change_requested": protein_change,
        "assembly": assembly,
        "source": "myvariant.info",
        "coordinates_were_not_guessed": True,
    }
    out.update(extra)
    return out


def _extract_candidates(hits: List[Dict[str, Any]], build_tag: str) -> List[Dict[str, Any]]:
    """Pull (chrom, pos, ref, alt, hgvsp list, gene list) out of raw MyVariant hits."""
    cands = []
    for h in hits or []:
        db = h.get("dbnsfp") or {}
        vcf = h.get("vcf") or {}
        chrom = db.get("chrom") or vcf.get("chrom")
        ref = str(vcf.get("ref") or db.get("ref") or "").upper()
        alt = str(vcf.get("alt") or db.get("alt") or "").upper()

        pos_vcf = vcf.get("position")
        pos_build = (db.get(build_tag) or {}).get("start") if isinstance(db.get(build_tag), dict) else None
        try:
            pos_vcf = int(pos_vcf) if pos_vcf is not None else None
        except Exception:
            pos_vcf = None
        try:
            pos_build = int(pos_build) if pos_build is not None else None
        except Exception:
            pos_build = None

        genes = db.get("genename")
        genes = genes if isinstance(genes, list) else ([genes] if genes else [])
        hgvsp = db.get("hgvsp")
        hgvsp = hgvsp if isinstance(hgvsp, list) else ([hgvsp] if hgvsp else [])

        cands.append({
            "_id": h.get("_id"),
            "chrom": str(chrom) if chrom is not None else None,
            "pos_vcf": pos_vcf,
            "pos_build": pos_build,
            "ref": ref,
            "alt": alt,
            "genes": [str(g).upper() for g in genes],
            "hgvsp": [str(p).strip() for p in hgvsp],
            "hgvsc": db.get("hgvsc"),
        })
    return cands


async def resolve_hgvs_p(
    gene: Any,
    hgvs_p: Any,
    assembly: str = "GRCh38",
    timeout_s: Optional[float] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """
    Resolve gene + protein change to genomic coordinates on the requested assembly.

    Returns a dict. On success:
        {"resolved": True, "chrom": "12", "pos": 25245350, "ref": "C", "alt": "T",
         "assembly": "GRCh38", "hgvs_c": "c.35G>A", "myvariant_id": "chr12:g.25245350C>T",
         "protein_change_normalised": "p.G12D", ...}
    On failure: {"resolved": False, "failure_code": "...", ...} and never a coordinate.
    """
    gene_s = str(gene or "").strip().upper()
    asm_key = str(assembly or "GRCh38").strip().lower()
    build_tag, assembly_label = _ASSEMBLY_ALIASES.get(asm_key, ("hg38", "GRCh38"))

    if not _RESOLVER_ENABLED:
        return _fail("RESOLVER_DISABLED", gene_s, hgvs_p, assembly_label)
    if not gene_s:
        return _fail("NOT_ATTEMPTED_NO_GENE", gene_s, hgvs_p, assembly_label)

    pc = normalise_protein_change(hgvs_p)
    if not pc:
        return _fail(
            "NOT_ATTEMPTED_UNPARSEABLE_PROTEIN_CHANGE", gene_s, hgvs_p, assembly_label,
            detail="only single amino-acid substitutions are resolvable here",
        )

    key = _cache_key(gene_s, pc, build_tag)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    accepted_spellings = {s.upper() for s in _protein_change_variants(pc)}
    query = 'dbnsfp.genename:%s AND dbnsfp.hgvsp:"%s"' % (gene_s, pc)
    params = {"q": query, "fields": _FIELDS, "size": 25, "assembly": build_tag}

    try:
        if client is None:
            async with httpx.AsyncClient(timeout=timeout_s or _TIMEOUT_S) as c:
                resp = await c.get(MYVARIANT_QUERY_URL, params=params)
        else:
            resp = await client.get(MYVARIANT_QUERY_URL, params=params, timeout=timeout_s or _TIMEOUT_S)
    except Exception as exc:
        return _fail("HTTP_ERROR", gene_s, hgvs_p, assembly_label,
                     detail="%s: %s" % (type(exc).__name__, exc), query=query)

    if resp.status_code != 200:
        return _fail("HTTP_ERROR", gene_s, hgvs_p, assembly_label,
                     detail="status %s" % resp.status_code, query=query)

    try:
        body = resp.json()
    except Exception:
        return _fail("HTTP_ERROR", gene_s, hgvs_p, assembly_label,
                     detail="non-JSON response", query=query)

    cands = _extract_candidates(body.get("hits") or [], build_tag)

    # Rule 3: identity must be verified on the record, not inferred from rank.
    verified = [
        c for c in cands
        if gene_s in c["genes"]
        and any(p.upper() in accepted_spellings for p in c["hgvsp"])
    ]
    if not verified:
        return _fail("NO_HIT", gene_s, hgvs_p, assembly_label,
                     protein_change_normalised=pc, query=query,
                     hits_returned=len(cands),
                     detail="no record both carries the gene symbol and lists this exact protein change")

    # Rule 5: assembly cross-check before the distinctness test.
    consistent = []
    for c in verified:
        pos = c["pos_vcf"] if c["pos_vcf"] is not None else c["pos_build"]
        if pos is None or not c["chrom"] or not c["ref"] or not c["alt"]:
            continue
        if c["pos_vcf"] is not None and c["pos_build"] is not None and c["pos_vcf"] != c["pos_build"]:
            continue
        c = dict(c)
        c["pos"] = pos
        consistent.append(c)
    if not consistent:
        return _fail("INCOMPLETE_OR_INCONSISTENT_RECORD", gene_s, hgvs_p, assembly_label,
                     protein_change_normalised=pc, query=query,
                     detail="matching record lacked a complete coordinate or its vcf/build positions disagreed")

    # Rule 2: ambiguity is failure.
    distinct = sorted({(c["chrom"], c["pos"], c["ref"], c["alt"]) for c in consistent})
    if len(distinct) > 1:
        return _fail("AMBIGUOUS_MULTIPLE_COORDINATES", gene_s, hgvs_p, assembly_label,
                     protein_change_normalised=pc, query=query,
                     candidates=[{"chrom": d[0], "pos": d[1], "ref": d[2], "alt": d[3]} for d in distinct],
                     detail="this protein change maps to more than one nucleotide change; the resolver will not choose")

    chrom, pos, ref, alt = distinct[0]

    # Rule 4: SNV only.
    if len(ref) != 1 or len(alt) != 1 or ref not in _VALID_BASE or alt not in _VALID_BASE:
        return _fail("NOT_SNV", gene_s, hgvs_p, assembly_label,
                     protein_change_normalised=pc, query=query,
                     observed_ref=ref, observed_alt=alt,
                     detail="resolved record is not a single-nucleotide substitution")

    rec = next(c for c in consistent if (c["chrom"], c["pos"], c["ref"], c["alt"]) == distinct[0])
    out = {
        "resolved": True,
        "gene": gene_s,
        "protein_change_requested": str(hgvs_p),
        "protein_change_normalised": pc,
        "chrom": str(chrom).replace("chr", ""),
        "pos": int(pos),
        "ref": ref,
        "alt": alt,
        "assembly": assembly_label,
        "build": build_tag,
        "hgvs_c": rec.get("hgvsc"),
        "myvariant_id": rec.get("_id"),
        "source": "myvariant.info",
        "source_endpoint": MYVARIANT_QUERY_URL,
        "query": query,
        "records_verified": len(verified),
        "distinct_coordinates": 1,
        "retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "coordinates_were_not_guessed": True,
        "cache_layer": "miss",
    }
    _cache_put(key, out)
    return out


def _is_allele_complete(m: Dict[str, Any]) -> bool:
    """True when chrom, 1-based pos, and VCF-normalized A/C/G/T ref!=alt alleles exist."""
    try:
        chrom = m.get("chrom")
        pos = m.get("pos")
        ref = str(m.get("ref") or "").upper()
        alt = str(m.get("alt") or "").upper()
        if not chrom or pos in (None, ""):
            return False
        int(pos)
        return (
            len(ref) >= 1
            and len(alt) >= 1
            and ref != alt
            and (set(ref) <= _VALID_BASE)
            and (set(alt) <= _VALID_BASE)
        )
    except Exception:
        return False


async def resolve_mutations(
    mutations: Optional[List[Dict[str, Any]]],
    assembly: str = "GRCh38",
    timeout_s: Optional[float] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Resolve every coordinate-free mutation in a mutations array.

    1) Mutations that are already allele-complete (SNVs or VCF left-padded indels)
       are passed through untouched - caller-supplied coordinates are never overwritten.
    2) Single-AA missense substitutions try `myvariant.info` (`dbnsfp.hgvsp`) first.
    3) Any remaining coordinate-free mutation with `hgvs_c` or `hgvs_p` (indels,
       frameshifts, nonsense, splice, or missense absent/ambiguous in dbNSFP) falls
       back to Ensembl VEP GRCh38 + reference-verified VCF left-padding.
    4) Unresolvable variants fail closed (returned unchanged and recorded in `failures`).

    Returns (mutations_out, receipt).
    """
    from .vep_resolver import resolve_with_vep_normalized

    receipt: Dict[str, Any] = {
        "resolver": "myvariant.info+ensembl_vep_hgvs",
        "enabled": bool(_RESOLVER_ENABLED),
        "assembly_requested": assembly,
        "n_input": len(mutations or []),
        "n_already_complete": 0,
        "n_attempted": 0,
        "n_resolved": 0,
        "n_failed": 0,
        "resolutions": [],
        "failures": [],
        "policy": "fail closed; coordinates are never guessed and never overwritten",
    }

    out: List[Dict[str, Any]] = []
    for m in (mutations or []):
        if not isinstance(m, dict):
            out.append(m)
            continue
        if _is_allele_complete(m):
            receipt["n_already_complete"] += 1
            out.append(m)
            continue

        gene = m.get("gene") or m.get("symbol")
        prot = m.get("hgvs_p") or m.get("protein_change") or m.get("aa_change")
        hgvs_c = m.get("hgvs_c") or m.get("coding_change") or m.get("variant")
        if not prot and not hgvs_c:
            receipt["n_failed"] += 1
            receipt["failures"].append({
                "gene": gene,
                "failure_code": "NOT_ATTEMPTED_NO_HGVS",
            })
            out.append(m)
            continue

        receipt["n_attempted"] += 1
        res: Dict[str, Any] = {"resolved": False}
        if prot:
            res = await resolve_hgvs_p(gene, prot, assembly=assembly, timeout_s=timeout_s)

        if res.get("resolved"):
            enriched = dict(m)
            enriched["chrom"] = res["chrom"]
            enriched["pos"] = res["pos"]
            enriched["ref"] = res["ref"]
            enriched["alt"] = res["alt"]
            enriched["build"] = res["assembly"]
            enriched.setdefault("hgvs_c", res.get("hgvs_c"))
            enriched.setdefault("consequence", "missense_variant")
            enriched["coordinate_resolution"] = {
                "source": res["source"],
                "myvariant_id": res.get("myvariant_id"),
                "protein_change_normalised": res.get("protein_change_normalised"),
                "assembly": res["assembly"],
                "retrieved_utc": res.get("retrieved_utc"),
                "cache_layer": res.get("cache_layer"),
                "distinct_coordinates": res.get("distinct_coordinates"),
            }
            receipt["n_resolved"] += 1
            receipt["resolutions"].append({
                "gene": res["gene"],
                "protein_change": res.get("protein_change_normalised"),
                "chrom": res["chrom"], "pos": res["pos"], "ref": res["ref"], "alt": res["alt"],
                "assembly": res["assembly"], "source": res["source"],
                "myvariant_id": res.get("myvariant_id"),
                "cache_layer": res.get("cache_layer"),
            })
            out.append(enriched)
            continue

        # Fallback: Ensembl VEP GRCh38 (`hgvs_c` preferred, then `hgvs_p`) + VCF left-padding
        if _RESOLVER_ENABLED:
            vep_res = await resolve_with_vep_normalized(
                gene=gene,
                hgvs_c=hgvs_c,
                hgvs_p=prot,
                assembly=assembly,
                timeout_s=float(timeout_s or 30.0),
            )
            if vep_res.get("resolved"):
                enriched = dict(m)
                enriched["chrom"] = vep_res["chrom"]
                enriched["pos"] = vep_res["pos"]
                enriched["ref"] = vep_res["ref"]
                enriched["alt"] = vep_res["alt"]
                enriched["build"] = vep_res["assembly"]
                if vep_res.get("most_severe_consequence"):
                    enriched.setdefault("consequence", vep_res["most_severe_consequence"])
                enriched["coordinate_resolution"] = {
                    "source": vep_res["source"],
                    "hgvs_resolved": vep_res.get("hgvs_resolved"),
                    "assembly": vep_res["assembly"],
                    "retrieved_utc": vep_res.get("retrieved_utc"),
                    "cache_layer": vep_res.get("cache_layer"),
                    "most_severe_consequence": vep_res.get("most_severe_consequence"),
                    "left_padded": bool(vep_res.get("left_pad_receipt")),
                }
                receipt["n_resolved"] += 1
                receipt["resolutions"].append({
                    "gene": vep_res["gene"],
                    "hgvs_resolved": vep_res.get("hgvs_resolved"),
                    "chrom": vep_res["chrom"],
                    "pos": vep_res["pos"],
                    "ref": vep_res["ref"],
                    "alt": vep_res["alt"],
                    "assembly": vep_res["assembly"],
                    "source": vep_res["source"],
                    "cache_layer": vep_res.get("cache_layer"),
                })
                out.append(enriched)
                continue
            res = {**res, "vep_fallback": vep_res}

        receipt["n_failed"] += 1
        receipt["failures"].append(res)
        out.append(m)

    return out, receipt
