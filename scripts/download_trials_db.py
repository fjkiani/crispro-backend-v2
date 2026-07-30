#!/usr/bin/env python3
"""
Download clinical_trials.db from GitHub LFS during Render build.
No git-lfs installation needed — uses GitHub's raw LFS content API.

Usage:
    python scripts/download_trials_db.py

Environment variables (optional):
    TRIALS_DB_URL       - Override download URL completely
    GITHUB_LFS_REPO     - GitHub repo (default: fjkiani/crispro-backend-v2)
    SQLITE_DB_PATH      - Override output path
"""
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path

REPO = os.getenv("GITHUB_LFS_REPO", "fjkiani/crispro-backend-v2")
BRANCH = "main"

# Derived paths
HERE = Path(__file__).resolve().parent.parent
DATA_DIR = HERE / "data"
OUTPUT_PATH = Path(os.getenv("SQLITE_DB_PATH", str(DATA_DIR / "clinical_trials.db")))

# GitHub LFS media URL — serves actual file bytes, no git-lfs client needed
LFS_URL = (
    os.getenv("TRIALS_DB_URL")
    or f"https://media.githubusercontent.com/media/{REPO}/refs/heads/{BRANCH}/data/clinical_trials.db"
)

MIN_SIZE_BYTES = 10 * 1024 * 1024  # 10MB minimum for a real populated DB
# If no explicit TRIALS_DB_URL is set, failure is non-fatal (trial refresh populates at startup)
IS_EXPLICIT_URL = bool(os.getenv("TRIALS_DB_URL"))


def check_existing():
    if OUTPUT_PATH.exists():
        size = OUTPUT_PATH.stat().st_size
        if size >= MIN_SIZE_BYTES:
            print(f"✅ clinical_trials.db already present ({size / 1e6:.1f} MB) — skipping download")
            return True
        else:
            print(f"⚠️  Existing file too small ({size} bytes) — re-downloading")
    return False


def download():
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(f"⬇️  Downloading clinical_trials.db from:\n   {LFS_URL}")
    print(f"   → {OUTPUT_PATH}")

    tmp_path = OUTPUT_PATH.with_suffix(".db.tmp")
    try:
        req = urllib.request.Request(LFS_URL, headers={"User-Agent": "render-build/1.0"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            total = int(resp.headers.get("Content-Length", 0))
            downloaded = 0
            chunk = 65536  # 64KB chunks
            with open(tmp_path, "wb") as f:
                while True:
                    data = resp.read(chunk)
                    if not data:
                        break
                    f.write(data)
                    downloaded += len(data)
                    if total:
                        pct = downloaded / total * 100
                        mb = downloaded / 1e6
                        print(f"\r   {pct:.1f}% ({mb:.1f} MB)", end="", flush=True)
        print()

        size = tmp_path.stat().st_size
        if size < MIN_SIZE_BYTES:
            # Peek at content — might be HTML error page
            with open(tmp_path, "rb") as f:
                header = f.read(256)
            tmp_path.unlink(missing_ok=True)
            print(f"⚠️  Downloaded file is too small ({size} bytes). Content peek: {header[:100]}")
            if IS_EXPLICIT_URL:
                print("   TRIALS_DB_URL was set but returned a small file — check the URL.")
                sys.exit(1)
            else:
                print("   Using fallback GitHub URL which may not have the full DB.")
                print("   Trial refresh script will populate DB at startup.")
                sys.exit(0)  # Non-fatal — let startup populate

        tmp_path.rename(OUTPUT_PATH)
        print(f"✅ clinical_trials.db ({size / 1e6:.1f} MB) saved to {OUTPUT_PATH}")

    except urllib.error.HTTPError as e:
        tmp_path.unlink(missing_ok=True)
        print(f"⚠️  HTTP {e.code}: {e.reason} — download failed")
        print(f"   URL: {LFS_URL}")
        if IS_EXPLICIT_URL:
            print("   TRIALS_DB_URL was set — this is a hard failure.")
            sys.exit(1)
        else:
            print("   Using default GitHub LFS URL (may not exist).")
            print("   Trial refresh script will populate DB at startup — continuing.")
            sys.exit(0)  # Non-fatal
    except Exception as e:
        tmp_path.unlink(missing_ok=True)
        print(f"⚠️  Download error: {e}")
        if IS_EXPLICIT_URL:
            sys.exit(1)
        else:
            print("   Non-fatal — trial refresh will populate DB at startup.")
            sys.exit(0)


if __name__ == "__main__":
    if check_existing():
        sys.exit(0)
    download()
