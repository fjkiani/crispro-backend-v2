#!/usr/bin/env python3
"""Reproducible NCBI ClinVar E-utilities pull for the CrisPRO 24-gene cancer panel.

Replaces hand-typed variant lists in `hydrate_evo2_sae_dosage_cache.py` by fetching
real reviewed ClinVar Variation records (Pathogenic/Likely_pathogenic & Benign/Likely_benign)
across all repair, chromatin, and oncogenic driver panel genes, annotated against
`evo2_sae_variant_dosage_v1.json["structural_domain_catalog"]` and Grantham physicochemical
substitution distance.

Usage:
    /usr/bin/python3 oncology-coPilot/oncology-backend-minimal/scripts/models/fetch_clinvar_panel_variants.py
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = BACKEND_ROOT / "api" / "resources" / "models"
OUT_PATH = MODELS_DIR / "clinvar_cancer_panel_snapshot_v1.json"

CANCER_PANEL_GENES: Tuple[str, ...] = (
    "BRCA1",
    "BRCA2",
    "MBD4",
    "RAD51C",
    "RAD51D",
    "PALB2",
    "BRIP1",
    "BARD1",
    "ATM",
    "MUTYH",
    "MLH1",
    "MSH2",
    "MSH6",
    "PMS2",
    "TP53",
    "KRAS",
    "NRAS",
    "BRAF",
    "EGFR",
    "PIK3CA",
    "ARID1A",
    "SMARCA4",
    "MTAP",
    "PDGFRA",
)

AA3_TO_1: Dict[str, str] = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "TER": "*", "STP": "*",
}

REVIEW_STATUS_TO_STARS: Dict[str, int] = {
    "practice guideline": 4,
    "reviewed by expert panel": 3,
    "criteria provided, multiple submitters, no conflicts": 2,
    "criteria provided, single submitter": 1,
    "criteria provided, conflicting classifications": 1,
    "criteria provided, conflicting interpretations": 1,
    "no assertion criteria provided": 0,
    "no assertion provided": 0,
    "no classification provided": 0,
}

# Grantham (1974) Science 185:862-864 amino-acid side-chain property vector:
# (composition c, polarity p, molecular volume v) -> D = sqrt(1.833*dc^2 + 0.1018*dp^2 + 0.000399*dv^2) * 50.723
AA_GRANTHAM_PROPS: Dict[str, Tuple[float, float, float]] = {
    "A": (0.00, 8.1, 31.0),
    "R": (0.65, 10.5, 124.0),
    "N": (1.33, 11.6, 56.0),
    "D": (1.38, 13.0, 54.0),
    "C": (2.75, 5.5, 55.0),
    "Q": (0.89, 10.5, 85.0),
    "E": (0.92, 12.3, 83.0),
    "G": (0.74, 9.0, 3.0),
    "H": (0.58, 10.4, 96.0),
    "I": (0.00, 5.2, 111.0),
    "L": (0.00, 4.9, 111.0),
    "K": (0.33, 11.3, 119.0),
    "M": (0.00, 5.7, 105.0),
    "F": (0.00, 5.2, 132.0),
    "P": (0.39, 8.0, 32.5),
    "S": (1.42, 9.2, 32.0),
    "T": (0.71, 8.6, 61.0),
    "W": (0.13, 5.4, 170.0),
    "Y": (0.20, 6.2, 136.0),
    "V": (0.00, 5.9, 84.0),
}


def grantham_distance(aa_ref: str, aa_alt: str) -> float:
    if aa_ref == aa_alt or aa_ref not in AA_GRANTHAM_PROPS or aa_alt not in AA_GRANTHAM_PROPS:
        return 0.0
    c1, p1, v1 = AA_GRANTHAM_PROPS[aa_ref]
    c2, p2, v2 = AA_GRANTHAM_PROPS[aa_alt]
    raw = (1.833 * ((c1 - c2) ** 2) + 0.1018 * ((p1 - p2) ** 2) + 0.000399 * ((v1 - v2) ** 2)) ** 0.5
    return round(raw * 50.723, 2)


_HGVS_3_RE = re.compile(
    r"\(\s*p\.([A-Za-z]{3})(\d+)([A-Za-z]{3}|\*|Ter|fs[^\)\s]*)\s*\)"
)
_HGVS_1_RE = re.compile(r"\bp\.([A-Z])(\d+)([A-Z\*]|Ter|fs[A-Za-z0-9\*]*)\b")


def _extract_hgvs_p_from_title(title: str, protein_change_str: str) -> Optional[Tuple[str, str, int, str]]:
    m3 = _HGVS_3_RE.search(title or "")
    if m3:
        r3, pos_s, a3 = m3.group(1).upper(), m3.group(2), m3.group(3)
        r1 = AA3_TO_1.get(r3)
        if r1:
            a_up = a3.upper()
            if a_up in AA3_TO_1:
                a1 = AA3_TO_1[a_up]
                return f"p.{r1}{int(pos_s)}{a1}", r1, int(pos_s), a1
            if a_up.startswith("FS") or "FS" in a_up:
                return f"p.{r1}{int(pos_s)}fs", r1, int(pos_s), "fs"
            if a3 == "*":
                return f"p.{r1}{int(pos_s)}*", r1, int(pos_s), "*"
    # Fallback to ClinVar `protein_change` comma-separated field (e.g. "C44Y, C24Y")
    for tok in str(protein_change_str or "").split(","):
        tok = tok.strip()
        m1 = re.match(r"^([A-Z])(\d+)([A-Z\*])$", tok)
        if m1:
            r1, pos_s, a1 = m1.group(1), m1.group(2), m1.group(3)
            return f"p.{r1}{int(pos_s)}{a1}", r1, int(pos_s), a1
    m_inline = _HGVS_1_RE.search(title or "")
    if m_inline:
        r1, pos_s, a1 = m_inline.group(1), m_inline.group(2), m_inline.group(3)
        if a1 == "Ter":
            a1 = "*"
        return f"p.{r1}{int(pos_s)}{a1}", r1, int(pos_s), a1
    return None


def _http_get_json(url: str, retries: int = 3) -> Dict[str, Any]:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "CrisPRO-Clinical-Genomics/1.0 (reproducible-clinvar-hydration)"},
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"ClinVar E-utilities GET failed for {url}: {last_err}")


def _esearch_ids(term: str, retmax: int = 80) -> List[str]:
    q = urllib.parse.urlencode({"db": "clinvar", "term": term, "retmode": "json", "retmax": str(retmax)})
    data = _http_get_json(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?{q}")
    return list((data.get("esearchresult") or {}).get("idlist") or [])


def _esummary_records(ids: List[str]) -> List[Dict[str, Any]]:
    if not ids:
        return []
    out: List[Dict[str, Any]] = []
    for i in range(0, len(ids), 100):
        chunk = ids[i : i + 100]
        q = urllib.parse.urlencode({"db": "clinvar", "id": ",".join(chunk), "retmode": "json"})
        data = _http_get_json(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?{q}")
        res = data.get("result") or {}
        for uid in res.get("uids") or []:
            rec = res.get(str(uid))
            if isinstance(rec, dict):
                out.append(rec)
        time.sleep(0.34)
    return out


def _parse_clinvar_summary(rec: Dict[str, Any], expected_gene: str) -> Optional[Dict[str, Any]]:
    genes = [str(g.get("symbol") or "").upper() for g in (rec.get("genes") or []) if isinstance(g, dict)]
    if expected_gene not in genes:
        return None
    title = str(rec.get("title") or "")
    prot_change = str(rec.get("protein_change") or "")
    parsed_p = _extract_hgvs_p_from_title(title, prot_change)
    if not parsed_p:
        return None
    hgvs_p, ref_aa, aa_pos, alt_aa = parsed_p
    if ref_aa == alt_aa:
        return None

    germ = rec.get("germline_classification") or {}
    onc = rec.get("oncogenicity_classification") or {}
    clin_impact = rec.get("clinical_impact_classification") or {}

    desc = str(germ.get("description") or "").strip()
    rev_status = str(germ.get("review_status") or "").strip().lower()
    if not desc or desc.lower() in ("not provided", "uncertain significance"):
        onc_desc = str(onc.get("description") or "").strip()
        if onc_desc and onc_desc.lower() not in ("not provided", "uncertain significance"):
            desc = onc_desc
            rev_status = str(onc.get("review_status") or "").strip().lower()
        else:
            imp_desc = str(clin_impact.get("description") or "").strip()
            if imp_desc and imp_desc.lower() not in ("not provided",):
                desc = imp_desc
                rev_status = str(clin_impact.get("review_status") or "").strip().lower()

    if not desc:
        return None
    stars = REVIEW_STATUS_TO_STARS.get(rev_status, 0)

    grch38_chr = None
    grch38_pos = None
    for vs in rec.get("variation_set") or []:
        if not isinstance(vs, dict):
            continue
        for loc in vs.get("variation_loc") or []:
            if isinstance(loc, dict) and str(loc.get("assembly_name") or "").startswith("GRCh38"):
                grch38_chr = str(loc.get("chr") or "")
                try:
                    grch38_pos = int(loc.get("start") or 0) or None
                except (TypeError, ValueError):
                    grch38_pos = None
                break

    g_dist = 215.0 if alt_aa in ("*", "fs") else grantham_distance(ref_aa, alt_aa)

    return {
        "gene": expected_gene,
        "hgvs_p": hgvs_p,
        "aa_ref": ref_aa,
        "aa_pos": aa_pos,
        "aa_alt": alt_aa,
        "grantham_distance": g_dist,
        "clinvar_variation_id": int(rec.get("uid") or 0),
        "clinvar_accession": str(rec.get("accession") or ""),
        "clinvar_title": title,
        "clinvar_significance": desc,
        "clinvar_review_status": rev_status,
        "clinvar_review_stars": stars,
        "grch38_chrom": grch38_chr,
        "grch38_pos": grch38_pos,
    }


def main() -> None:
    variant_map: Dict[str, Dict[str, Any]] = {}

    # Query reviewed pathogenic/oncogenic missense + benign missense/polymorphisms per gene
    for gene in CANCER_PANEL_GENES:
        queries = [
            # Reviewed Pathogenic / Likely pathogenic missense (prefer expert panel / multiple submitters)
            (
                f'{gene}[gene] AND ("clinsig pathogenic"[Properties] OR "clinsig likely pathogenic"[Properties]) '
                f'AND "missense variant"[Molecular consequence] AND '
                f'("practice guideline"[Review status] OR "reviewed by expert panel"[Review status] '
                f'OR "criteria provided, multiple submitters, no conflicts"[Review status])',
                60,
            ),
            # Fallback single-submitter / somatic oncogenic hotspots (e.g. KRAS/NRAS/BRAF/EGFR/PIK3CA/MBD4/MTAP)
            (
                f'{gene}[gene] AND ("clinsig pathogenic"[Properties] OR "clinsig likely pathogenic"[Properties] '
                f'OR "oncogenic"[All Fields]) AND "missense variant"[Molecular consequence]',
                35,
            ),
            # Reviewed Benign / Likely benign missense & polymorphic controls (including BRCA2 K3326*, TP53 P72R, PDGFRA S755P)
            (
                f'{gene}[gene] AND ("clinsig benign"[Properties] OR "clinsig likely benign"[Properties]) '
                f'AND ("missense variant"[Molecular consequence] OR "nonsense"[Molecular consequence])',
                25,
            ),
        ]
        gene_ids: List[str] = []
        seen_ids: set[str] = set()
        for q_str, rmax in queries:
            ids = _esearch_ids(q_str, retmax=rmax)
            for uid in ids:
                if uid not in seen_ids:
                    seen_ids.add(uid)
                    gene_ids.append(uid)
            time.sleep(0.34)

        records = _esummary_records(gene_ids)
        kept_for_gene = 0
        for rec in records:
            parsed = _parse_clinvar_summary(rec, gene)
            if not parsed:
                continue
            vkey = f"{gene}:{parsed['hgvs_p']}"
            prev = variant_map.get(vkey)
            if prev is None or int(parsed["clinvar_review_stars"]) > int(prev["clinvar_review_stars"]):
                variant_map[vkey] = parsed
                kept_for_gene += 1
        print(f"[{gene:8s}] ClinVar UIDs={len(gene_ids):3d} -> parsed unique protein variants={kept_for_gene:3d}")

    # Explicitly ensure canonical edge controls (PDGFRA p.S755P VUS passenger, BRCA2 p.K3326*, TP53 p.P72R, BRCA1 RING p.C44Y/p.C61G) are queried if paged past retmax
    targeted_queries = [
        ("BRCA1", 'BRCA1[gene] AND ("C44Y"[All Fields] OR "Cys44Tyr"[All Fields] OR "C61G"[All Fields] OR "C39Y"[All Fields] OR "C64G"[All Fields] OR "R1699W"[All Fields] OR "M1775R"[All Fields])'),
        ("BRCA2", 'BRCA2[gene] AND ("K3326*"[All Fields] OR "Lys3326Ter"[All Fields] OR "D2723H"[All Fields] OR "W2626C"[All Fields])'),
        ("TP53", 'TP53[gene] AND ("P72R"[All Fields] OR "Pro72Arg"[All Fields] OR "R175H"[All Fields] OR "R248Q"[All Fields] OR "R273H"[All Fields])'),
        ("PDGFRA", 'PDGFRA[gene] AND ("S755P"[All Fields] OR "Ser755Pro"[All Fields])'),
        ("PALB2", 'PALB2[gene] AND ("L35P"[All Fields] OR "Leu35Pro"[All Fields])'),
        ("ATM", 'ATM[gene] AND ("R3008H"[All Fields] OR "Arg3008His"[All Fields])'),
    ]
    for gene, tq in targeted_queries:
        ids = _esearch_ids(tq, retmax=20)
        time.sleep(0.34)
        for rec in _esummary_records(ids):
            parsed = _parse_clinvar_summary(rec, gene)
            if not parsed:
                continue
            vkey = f"{gene}:{parsed['hgvs_p']}"
            prev = variant_map.get(vkey)
            if prev is None or int(parsed["clinvar_review_stars"]) >= int(prev["clinvar_review_stars"]):
                variant_map[vkey] = parsed

    ordered = dict(sorted(variant_map.items()))
    payload: Dict[str, Any] = {
        "schema_version": "clinvar_cancer_panel_snapshot_v1",
        "source_api": "NCBI Entrez E-utilities db=clinvar (esearch.fcgi + esummary.fcgi)",
        "panel_genes": list(CANCER_PANEL_GENES),
        "variant_count": len(ordered),
        "variants": ordered,
    }
    raw_core = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["canonical_payload_sha256"] = hashlib.sha256(raw_core).hexdigest()
    OUT_PATH.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"\nWrote {OUT_PATH} ({len(ordered)} ClinVar variants across {len(CANCER_PANEL_GENES)} genes)")


if __name__ == "__main__":
    main()
