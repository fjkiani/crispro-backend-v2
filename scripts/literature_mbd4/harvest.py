from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

import requests
import yaml
from bs4 import BeautifulSoup

from .diffbot_client import fetch_article
from .util import DownloadResult, download_file, ensure_dir, iter_links_with_ext


DEFAULT_EXTS = ("xlsx", "xls", "csv", "tsv", "txt", "zip", "pdf", "gz", "tgz")


@dataclass(frozen=True)
class Source:
    key: str
    topic: str
    citation: Dict[str, Any]
    pmc_url: Optional[str]
    publisher_url: Optional[str]
    known_urls: List[str]
    include_all_rows: bool


def load_sources(seed_yaml_path: Path) -> List[Source]:
    data = yaml.safe_load(seed_yaml_path.read_text())
    sources = []
    for src in data.get("sources", []):
        sources.append(
            Source(
                key=str(src["key"]),
                topic=str(src.get("topic") or ""),
                citation=dict(src.get("citation") or {}),
                pmc_url=src.get("pmc_url"),
                publisher_url=src.get("publisher_url"),
                known_urls=list(src.get("known_urls") or []),
                include_all_rows=bool(src.get("include_all_rows", False)),
            )
        )
    return sources


def _extract_links_bs4(html: str, base_url: str, exts: Iterable[str]) -> List[str]:
    exts_lc = {e.lower().lstrip(".") for e in exts}
    soup = BeautifulSoup(html, "lxml")
    out: List[str] = []
    for a in soup.find_all("a", href=True):
        href = a.get("href")
        if not href:
            continue
        abs_url = urljoin(base_url, href)
        path = urlparse(abs_url).path.lower()
        if any(path.endswith("." + ext) for ext in exts_lc):
            out.append(abs_url)
    return out


def _pmcid_from_any(pmc_url: str) -> Optional[str]:
    m = re.search(r"(PMC\d+)", pmc_url)
    return m.group(1) if m else None


def resolve_pmcid_from_doi(doi: str) -> Optional[str]:
    """
    Resolve DOI -> PMCID using NCBI's idconv service.
    This is best-effort and only used to unlock PMC OA package + supplements.
    """
    doi = (doi or "").strip()
    if not doi:
        return None
    try:
        r = requests.get(
            "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/",
            params={
                "ids": doi,
                "format": "json",
                "tool": "crispro-literature-harvester",
                "email": "devnull@example.invalid",
            },
            timeout=30,
            headers={"User-Agent": "crispro-literature-harvester/1.0"},
        )
        if r.status_code >= 400:
            return None
        js = r.json() or {}
        rec = (js.get("records") or [{}])[0] or {}
        pmcid = rec.get("pmcid") or ""
        if pmcid and str(pmcid).startswith("PMC"):
            return str(pmcid)
        return None
    except Exception:
        return None


def discover_springer_mediaobjects(seed_urls: List[str], *, exts: Iterable[str] = DEFAULT_EXTS) -> List[str]:
    """
    Springer/Nature family often hosts supplements under static-content.springer.com/.../MediaObjects/.
    If we have *any* MediaObjects URL, we can reliably enumerate MOESM files.
    """
    exts_lc = [e.lower().lstrip(".") for e in exts]
    media_urls = [u for u in seed_urls if isinstance(u, str) and "static-content.springer.com/esm/" in u and "/MediaObjects/" in u]
    if not media_urls:
        return []

    # Pick the first anchor and derive prefix + filename template.
    anchor = media_urls[0]
    try:
        parsed = urlparse(anchor)
        prefix = anchor[: anchor.rfind("/") + 1]
        fname = Path(parsed.path).name
    except Exception:
        return []

    # Example fname: 41698_2022_326_MOESM1_ESM.pdf
    m = re.match(r"(.+_MOESM)(\d+)(_ESM)\.(\w+)$", fname, flags=re.IGNORECASE)
    if not m:
        return []
    base, _, tail, _ = m.groups()

    # Enumerate a reasonable range; most papers keep MOESM <= 15.
    candidates: List[str] = []
    for i in range(1, 21):
        for ext in exts_lc:
            candidates.append(f"{prefix}{base}{i}{tail}.{ext}")

    # Validate existence cheaply (GET with streaming, no full download).
    found: List[str] = []
    for u in candidates:
        try:
            r = requests.get(u, timeout=20, stream=True, headers={"User-Agent": "crispro-literature-harvester/1.0"})
            if r.status_code >= 400:
                continue
            ctype = (r.headers.get("content-type") or "").lower()
            # Avoid HTML error pages
            if "text/html" in ctype:
                continue
            found.append(u)
        except Exception:
            continue
    return sorted(set(found))


def canonicalize_pmc_base(pmc_url: str) -> str:
    """
    Prefer the pmc subdomain for stable attachment downloads.
    """
    pmcid = _pmcid_from_any(pmc_url) or ""
    if pmcid:
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
    # fallback: leave as-is
    return pmc_url


def rewrite_pmc_attachment_url(url: str, pmc_url: str) -> str:
    """
    NCBI often surfaces attachments via /articles/instance/<id>/bin/... which 404s.
    Rewrite to the canonical PMC attachments path when possible.
    """
    pmcid = _pmcid_from_any(pmc_url)
    if not pmcid:
        return url
    # instance -> pmc attachments
    m = re.search(r"/articles/instance/\d+/bin/([^/?#]+)", url)
    if m:
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/bin/{m.group(1)}"
    # rewrite www.ncbi.nlm.nih.gov/pmc/articles/PMC... to pmc subdomain
    url = url.replace("https://www.ncbi.nlm.nih.gov/pmc/articles/", "https://pmc.ncbi.nlm.nih.gov/articles/")
    return url


def discover_pmc_supplements(pmc_url: str, *, exts: Iterable[str] = DEFAULT_EXTS) -> List[str]:
    base = canonicalize_pmc_base(pmc_url)
    r = requests.get(base, timeout=30, headers={"User-Agent": "crispro-literature-harvester/1.0"})
    r.raise_for_status()
    html = r.text
    links = set(_extract_links_bs4(html, base, exts))
    # Some PMC pages list "bin/" attachments in non-obvious nodes; regex pass helps.
    links.update(iter_links_with_ext(html, base, exts))
    # Normalize / dedupe.
    rewritten = {rewrite_pmc_attachment_url(u, pmc_url) for u in links if u.startswith("http")}
    return sorted(rewritten)


def discover_pmc_oa_assets(pmc_url: str, *, exts: Iterable[str] = DEFAULT_EXTS) -> List[str]:
    """
    Use NCBI's PMC Open Access utility (oa.fcgi) to obtain a machine-readable
    list of available OA assets (often including supplementary files).

    This avoids guessing /bin/ links that may 404.
    """
    pmcid = _pmcid_from_any(pmc_url)
    if not pmcid:
        return []

    exts_lc = {e.lower().lstrip(".") for e in exts}
    oa_url = "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi"
    r = requests.get(
        oa_url,
        params={"id": pmcid},
        timeout=30,
        headers={"User-Agent": "crispro-literature-harvester/1.0"},
    )
    if r.status_code >= 400:
        return []

    # oa.fcgi responds with XML.
    try:
        root = ET.fromstring(r.text)
    except Exception:
        return []

    links: set[str] = set()
    # Common shapes:
    # - <record><link href="..."/></record>
    # - <records><record>...</record></records>
    for link in root.findall(".//link"):
        href = link.attrib.get("href") or ""
        if not href:
            continue
        # oa.fcgi frequently returns ftp:// links (requests can't fetch ftp).
        # Rewrite to https on the same host (works for NCBI's public FTP).
        if href.startswith("ftp://ftp.ncbi.nlm.nih.gov/"):
            href = "https://ftp.ncbi.nlm.nih.gov/" + href[len("ftp://ftp.ncbi.nlm.nih.gov/") :]
        # normalize protocol-relative or relative hrefs
        if href.startswith("//"):
            href = "https:" + href
        if href.startswith("/"):
            href = urljoin("https://pmc.ncbi.nlm.nih.gov/", href)
        if not href.startswith("http"):
            continue
        path = urlparse(href).path.lower()
        if any(path.endswith("." + ext) for ext in exts_lc):
            links.add(href)
        # keep archive packages too (we may expand extraction later)
        if path.endswith(".tgz") or path.endswith(".tar.gz"):
            links.add(href)

    # Rewrite any instance/bin patterns to the canonical pmc subdomain when possible.
    rewritten = {rewrite_pmc_attachment_url(u, pmc_url) for u in links}
    return sorted(rewritten)


def discover_nature_supplements(article_url: str, *, exts: Iterable[str] = DEFAULT_EXTS) -> List[str]:
    """
    Best-effort discovery of Nature/Springer supplementary assets.
    We intentionally keep this permissive: gather any link ending in expected extensions,
    plus any 'MediaObjects' ESM endpoints embedded in the page.
    """
    links: set[str] = set()
    html: str = ""
    try:
        r = requests.get(article_url, timeout=30, headers={"User-Agent": "crispro-literature-harvester/1.0"})
        r.raise_for_status()
        html = r.text
        links.update(_extract_links_bs4(html, article_url, exts))
        links.update(iter_links_with_ext(html, article_url, exts))
    except Exception:
        html = ""

    # Diffbot fallback: often captures JS-rendered supplement links.
    try:
        art = fetch_article(article_url)
        if art and art.html:
            links.update(_extract_links_bs4(art.html, article_url, exts))
            links.update(iter_links_with_ext(art.html, article_url, exts))
    except Exception:
        pass

    # Nature pages sometimes embed ESM urls in JSON blobs without .pdf/.xlsx suffix.
    # Capture common MediaObjects patterns and keep them if they look like downloadable files.
    for m in re.finditer(r"(https?://[^\"']*MediaObjects/[^\"']+)", html or ""):
        u = m.group(1)
        if any(u.lower().endswith("." + e.lower()) for e in exts):
            links.add(u)
        else:
            # Keep if it looks like an ESM binary (ends with /bin/... or contains MOESM)
            if ("_ESM" in u) or ("/bin/" in u):
                links.add(u)

    return sorted({u for u in links if u.startswith("http")})


def harvest_all(
    *,
    seed_yaml_path: Path,
    out_root: Path,
    exts: Iterable[str] = DEFAULT_EXTS,
) -> Dict[str, Any]:
    """
    Downloads discovered supplements + known anchors.
    Writes a per-source manifest JSON under raw/<source_key>/manifest.json.
    """
    sources = load_sources(seed_yaml_path)
    out_root = ensure_dir(out_root)
    raw_root = ensure_dir(out_root / "raw")

    run_manifest: Dict[str, Any] = {"seed_yaml": str(seed_yaml_path), "sources": []}

    for src in sources:
        src_dir = ensure_dir(raw_root / src.key)
        discovered: List[str] = []

        # Best-effort DOI -> PMCID resolution to unlock PMC OA package and supplements.
        pmc_url = src.pmc_url
        if not pmc_url:
            doi = str((src.citation or {}).get("doi") or "").strip()
            pmcid = resolve_pmcid_from_doi(doi) if doi else None
            if pmcid:
                pmc_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"

        if src.pmc_url:
            try:
                discovered.extend(discover_pmc_supplements(src.pmc_url, exts=exts))
            except Exception as e:
                discovered.append(f"DISCOVERY_ERROR_PMC::{src.pmc_url}::{e}")
            try:
                discovered.extend(discover_pmc_oa_assets(src.pmc_url, exts=exts))
            except Exception as e:
                discovered.append(f"DISCOVERY_ERROR_PMC_OA::{src.pmc_url}::{e}")
        # If we resolved a PMC url from DOI, use it too.
        if pmc_url and (pmc_url != src.pmc_url):
            try:
                discovered.extend(discover_pmc_supplements(pmc_url, exts=exts))
            except Exception as e:
                discovered.append(f"DISCOVERY_ERROR_PMC_RESOLVED::{pmc_url}::{e}")
            try:
                discovered.extend(discover_pmc_oa_assets(pmc_url, exts=exts))
            except Exception as e:
                discovered.append(f"DISCOVERY_ERROR_PMC_OA_RESOLVED::{pmc_url}::{e}")

        if src.publisher_url:
            try:
                discovered.extend(discover_nature_supplements(src.publisher_url, exts=exts))
            except Exception as e:
                discovered.append(f"DISCOVERY_ERROR_PUBLISHER::{src.publisher_url}::{e}")

        # Springer MediaObjects enumeration (works even when publisher DOM hides assets).
        try:
            discovered.extend(discover_springer_mediaobjects(list(src.known_urls) + discovered, exts=exts))
        except Exception:
            pass

        urls = []
        for u in list(src.known_urls) + discovered:
            if not u or not isinstance(u, str):
                continue
            if u.startswith("DISCOVERY_ERROR_"):
                continue
            if not u.startswith("http"):
                continue
            # Apply PMC attachment rewrite globally (safe no-op for non-PMC)
            if src.pmc_url:
                u = rewrite_pmc_attachment_url(u, src.pmc_url)
            elif pmc_url:
                u = rewrite_pmc_attachment_url(u, pmc_url)
            urls.append(u)
        urls = sorted(set(urls))

        downloads: List[Dict[str, Any]] = []
        for u in urls:
            res: DownloadResult = download_file(u, src_dir)
            downloads.append(
                {
                    "url": res.url,
                    "path": str(res.path),
                    "sha256": res.sha256,
                    "size_bytes": res.size_bytes,
                    "status": res.status,
                    "http_status": res.http_status,
                    "error": res.error,
                }
            )

        manifest = {
            "key": src.key,
            "topic": src.topic,
            "citation": src.citation,
            "pmc_url": src.pmc_url,
            "publisher_url": src.publisher_url,
            "known_urls": src.known_urls,
            "discovered_url_count": len(urls),
            "downloads": downloads,
        }
        (src_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
        run_manifest["sources"].append(
            {
                "key": src.key,
                "dir": str(src_dir),
                "downloaded": sum(1 for d in downloads if d["status"] == "downloaded"),
                "skipped": sum(1 for d in downloads if d["status"] == "skipped"),
                "failed": sum(1 for d in downloads if d["status"] == "failed"),
            }
        )

    ensure_dir(out_root / "out")
    (out_root / "out" / "harvest_run_manifest.json").write_text(json.dumps(run_manifest, indent=2, sort_keys=True))
    return run_manifest

