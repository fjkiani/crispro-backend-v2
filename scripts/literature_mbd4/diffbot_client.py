from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests
from dotenv import load_dotenv


def _load_env_preferring_key(key: str) -> None:
    """
    Load the closest .env files that actually define `key=...`.
    Cursor workspaces often have multiple .envs (repo root, subprojects).
    """
    try:
        from pathlib import Path

        here = Path(__file__).resolve()
        for parent in [here] + list(here.parents):
            env_path = parent / ".env"
            if not env_path.exists():
                continue
            try:
                txt = env_path.read_text(errors="ignore")
            except Exception:
                continue
            if f"{key}=" in txt:
                load_dotenv(env_path)
    except Exception:
        # Best-effort only; never fail import due to dotenv scanning.
        pass


_load_env_preferring_key("DIFFBOT_TOKEN")
DIFFBOT_TOKEN = os.environ.get("DIFFBOT_TOKEN", "").strip()


@dataclass(frozen=True)
class DiffbotArticle:
    url: str
    title: Optional[str]
    site_name: Optional[str]
    html: str
    text: str
    raw: Dict[str, Any]


def fetch_article(url: str, *, timeout_s: int = 30) -> Optional[DiffbotArticle]:
    """
    Best-effort Diffbot fetch for a URL. Returns HTML+text when available.
    Requires DIFFBOT_TOKEN in the environment.
    """
    if not DIFFBOT_TOKEN:
        return None

    api_url = "https://api.diffbot.com/v3/article"
    params = {
        "token": DIFFBOT_TOKEN,
        "url": url,
        "fields": "title,siteName,html,text,tags",
    }
    r = requests.get(api_url, params=params, timeout=timeout_s)
    if r.status_code >= 400:
        return None
    js = r.json() or {}
    obj = (js.get("objects") or [None])[0]
    if not obj:
        return None
    return DiffbotArticle(
        url=url,
        title=obj.get("title"),
        site_name=obj.get("siteName"),
        html=obj.get("html") or "",
        text=obj.get("text") or "",
        raw=obj,
    )

