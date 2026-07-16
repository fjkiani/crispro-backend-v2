from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import urljoin, urlparse

import requests


USER_AGENT = os.environ.get(
    "LIT_HARVEST_USER_AGENT",
    "crispro-literature-harvester/1.0 (+https://example.invalid; RUO; contact=dev)",
)


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sniff_magic(path: Path, n: int = 8) -> bytes:
    try:
        with path.open("rb") as f:
            return f.read(n)
    except Exception:
        return b""


def is_probably_valid_download(path: Path, url: str) -> bool:
    """
    Heuristic validity check to avoid treating 1-2KB HTML error pages as PDFs/XLSX.
    """
    if not path.exists() or path.stat().st_size == 0:
        return False

    ext = path.suffix.lower().lstrip(".")
    magic = _sniff_magic(path, 8)

    if ext == "pdf":
        # PDFs should start with %PDF and usually exceed a few KB.
        return magic.startswith(b"%PDF") and path.stat().st_size > 10_000
    if ext == "xlsx":
        # XLSX is a zip container.
        return magic.startswith(b"PK\x03\x04") and path.stat().st_size > 5_000
    if ext == "xls":
        # Legacy OLE.
        return magic.startswith(b"\xD0\xCF\x11\xE0") and path.stat().st_size > 5_000
    if ext in {"csv", "tsv", "txt"}:
        return path.stat().st_size > 10
    if ext == "zip":
        return magic.startswith(b"PK\x03\x04") and path.stat().st_size > 100
    # Unknown: accept if not tiny.
    return path.stat().st_size > 100


def _try_solve_pmc_pow(html: str) -> Optional[dict]:
    """
    PMC protects some downloads with a lightweight proof-of-work challenge.
    If present, return {cookie_name, cookie_value}.
    """
    m_ch = re.search(r'POW_CHALLENGE\s*=\s*"([^"]+)"', html)
    m_diff = re.search(r'POW_DIFFICULTY\s*=\s*"(\d+)"', html)
    m_name = re.search(r'POW_COOKIE_NAME\s*=\s*"([^"]+)"', html)
    if not (m_ch and m_diff and m_name):
        return None
    challenge = m_ch.group(1)
    try:
        difficulty = int(m_diff.group(1))
    except Exception:
        difficulty = 4
    cookie_name = m_name.group(1)

    prefix = "0" * max(1, difficulty)
    nonce = 0
    while True:
        h = hashlib.sha256((challenge + str(nonce)).encode("utf-8")).hexdigest()
        if h.startswith(prefix):
            break
        nonce += 1
        if nonce > 5_000_000:
            return None
    return {"cookie_name": cookie_name, "cookie_value": f"{challenge},{nonce}"}
def safe_filename_from_url(url: str, default: str = "download.bin") -> str:
    parsed = urlparse(url)
    name = Path(parsed.path).name or default
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    if not name:
        name = default
    return name


def iter_links_with_ext(html: str, base_url: str, exts: Iterable[str]) -> list[str]:
    # Lightweight regex-based link extraction (BeautifulSoup used in caller for robustness).
    exts_lc = {e.lower().lstrip(".") for e in exts}
    out: list[str] = []
    for m in re.finditer(r'href\s*=\s*"([^"]+)"', html, flags=re.IGNORECASE):
        href = m.group(1)
        try:
            abs_url = urljoin(base_url, href)
        except Exception:
            continue
        path = urlparse(abs_url).path.lower()
        for ext in exts_lc:
            if path.endswith("." + ext):
                out.append(abs_url)
                break
    return out


@dataclass(frozen=True)
class DownloadResult:
    url: str
    path: Path
    sha256: str
    size_bytes: int
    status: str  # downloaded|skipped|failed
    http_status: Optional[int] = None
    error: Optional[str] = None


def download_file(url: str, dest_dir: Path, *, timeout_s: int = 60, max_retries: int = 2) -> DownloadResult:
    ensure_dir(dest_dir)
    fname = safe_filename_from_url(url)
    dest = dest_dir / fname

    # If already exists, keep it (idempotent) and return checksum.
    if dest.exists() and is_probably_valid_download(dest, url):
        return DownloadResult(
            url=url,
            path=dest,
            sha256=sha256_file(dest),
            size_bytes=dest.stat().st_size,
            status="skipped",
        )
    # If exists but looks invalid, retry download.
    if dest.exists() and dest.stat().st_size > 0 and not is_probably_valid_download(dest, url):
        try:
            dest.rename(dest.with_suffix(dest.suffix + ".invalid"))
        except Exception:
            pass

    headers = {"User-Agent": USER_AGENT}
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            sess = requests.Session()
            r = sess.get(url, headers=headers, stream=True, timeout=timeout_s, allow_redirects=True)
            try:
                if r.status_code >= 400:
                    return DownloadResult(
                        url=url,
                        path=dest,
                        sha256="",
                        size_bytes=0,
                        status="failed",
                        http_status=r.status_code,
                        error=f"HTTP {r.status_code}",
                    )

                # If this is PMC POW HTML, solve and retry once.
                ctype = (r.headers.get("content-type") or "").lower()
                if "text/html" in ctype:
                    try:
                        html = r.content.decode("utf-8", errors="ignore")
                    except Exception:
                        html = ""
                    pow_cookie = _try_solve_pmc_pow(html)
                    if pow_cookie:
                        host = urlparse(url).hostname or ""
                        sess.cookies.set(pow_cookie["cookie_name"], pow_cookie["cookie_value"], domain=host, path="/")
                        r.close()
                        r = sess.get(url, headers=headers, stream=True, timeout=timeout_s, allow_redirects=True)
                        ctype = (r.headers.get("content-type") or "").lower()
                        if r.status_code >= 400:
                            return DownloadResult(
                                url=url,
                                path=dest,
                                sha256="",
                                size_bytes=0,
                                status="failed",
                                http_status=r.status_code,
                                error=f"HTTP {r.status_code} after POW",
                            )

                tmp = dest.with_suffix(dest.suffix + ".partial")
                h = hashlib.sha256()
                size = 0
                with tmp.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        f.write(chunk)
                        h.update(chunk)
                        size += len(chunk)
                tmp.replace(dest)
                if not is_probably_valid_download(dest, url):
                    try:
                        dest.rename(dest.with_suffix(dest.suffix + ".invalid"))
                    except Exception:
                        pass
                    return DownloadResult(
                        url=url,
                        path=dest,
                        sha256="",
                        size_bytes=0,
                        status="failed",
                        http_status=r.status_code,
                        error="Downloaded payload failed validity sniff (likely HTML error page / blocked)",
                    )
                return DownloadResult(url=url, path=dest, sha256=h.hexdigest(), size_bytes=size, status="downloaded", http_status=r.status_code)
            finally:
                try:
                    r.close()
                except Exception:
                    pass
        except Exception as e:
            last_err = str(e)
            if attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            break
    return DownloadResult(url=url, path=dest, sha256="", size_bytes=0, status="failed", error=last_err)

