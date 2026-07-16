"""
🔱 Operation TRIAL-HARDEN — CT.gov API v2 Client
Shared client with production-grade safety:
- Exponential backoff retries (3 attempts)
- Rate limiting (3 req/sec)
- Checkpointing for resume
- Changed-since filtering
"""
import httpx
import json
import time
import hashlib
import os
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List

API_BASE = "https://clinicaltrials.gov/api/v2/studies"
CHECKPOINT_DIR = Path("data")
MAX_RETRIES = 3
BASE_BACKOFF = 1.0  # seconds
MAX_BACKOFF = 10.0
MIN_REQUEST_INTERVAL = 0.34  # ~3 req/sec


class CTGovClient:
    """Production-grade ClinicalTrials.gov API v2 client."""

    def __init__(self, checkpoint_name: str = "default"):
        self.checkpoint_name = checkpoint_name
        self.checkpoint_file = CHECKPOINT_DIR / f".ctgov_checkpoint_{checkpoint_name}.json"
        self._last_request_time = 0.0
        self.stats = {"requests": 0, "retries": 0, "studies_fetched": 0}

    # ── Rate Limiter ─────────────────────────────────────────
    def _rate_limit(self):
        """Enforce minimum interval between requests."""
        now = time.time()
        elapsed = now - self._last_request_time
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request_time = time.time()

    # ── Retry with Backoff ───────────────────────────────────
    def _request_with_retry(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """GET with exponential backoff retries."""
        for attempt in range(MAX_RETRIES):
            self._rate_limit()
            try:
                with httpx.Client(timeout=30.0) as client:
                    resp = client.get(API_BASE, params=params)
                    self.stats["requests"] += 1

                    if resp.status_code == 429:  # Rate limited
                        wait = min(BASE_BACKOFF * (2 ** attempt), MAX_BACKOFF)
                        print(f"  ⚠️ Rate limited (429). Backing off {wait:.1f}s...")
                        time.sleep(wait)
                        self.stats["retries"] += 1
                        continue

                    resp.raise_for_status()
                    return resp.json()

            except httpx.TimeoutException:
                wait = min(BASE_BACKOFF * (2 ** attempt), MAX_BACKOFF)
                print(f"  ⚠️ Timeout (attempt {attempt+1}/{MAX_RETRIES}). Backing off {wait:.1f}s...")
                time.sleep(wait)
                self.stats["retries"] += 1

            except httpx.HTTPStatusError as e:
                if e.response.status_code >= 500:
                    wait = min(BASE_BACKOFF * (2 ** attempt), MAX_BACKOFF)
                    print(f"  ⚠️ Server error {e.response.status_code} (attempt {attempt+1}). Backing off {wait:.1f}s...")
                    time.sleep(wait)
                    self.stats["retries"] += 1
                else:
                    print(f"  ❌ Client error {e.response.status_code}: {e.response.text[:200]}")
                    return {}

            except Exception as e:
                print(f"  ❌ Unexpected error: {e}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(BASE_BACKOFF * (2 ** attempt))
                    self.stats["retries"] += 1

        print(f"  ❌ Failed after {MAX_RETRIES} attempts")
        return {}

    # ── Checkpointing ────────────────────────────────────────
    def save_checkpoint(self, data: Dict[str, Any]):
        """Save progress checkpoint."""
        data["timestamp"] = datetime.utcnow().isoformat()
        self.checkpoint_file.write_text(json.dumps(data, indent=2))

    def load_checkpoint(self, max_age_hours: int = 1) -> Optional[Dict[str, Any]]:
        """Load checkpoint if fresh enough."""
        if not self.checkpoint_file.exists():
            return None
        try:
            data = json.loads(self.checkpoint_file.read_text())
            ts = datetime.fromisoformat(data.get("timestamp", "2000-01-01"))
            if datetime.utcnow() - ts > timedelta(hours=max_age_hours):
                print(f"  ℹ️ Checkpoint expired ({max_age_hours}h). Starting fresh.")
                return None
            return data
        except Exception:
            return None

    def clear_checkpoint(self):
        """Remove checkpoint file."""
        if self.checkpoint_file.exists():
            self.checkpoint_file.unlink()

    # ── Changed-Since Filter ─────────────────────────────────
    def get_last_refresh_date(self, db_path: str = "data/clinical_trials.db") -> Optional[str]:
        """Get the most recent last_refreshed_at from DB for changed-since queries."""
        try:
            import sqlite3
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT MAX(last_refreshed_at) FROM trials WHERE last_refreshed_at IS NOT NULL")
            row = cur.fetchone()
            conn.close()
            if row and row[0]:
                # Convert to CT.gov format: MM/DD/YYYY
                dt = datetime.fromisoformat(row[0].replace(" ", "T"))
                return dt.strftime("%m/%d/%Y")
        except Exception:
            pass
        return None

    # ── Main Fetch Methods ───────────────────────────────────
    def fetch_all_pages(
        self,
        query_params: Dict[str, str],
        max_studies: int = 1500,
        use_changed_since: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all pages for a query with retry, rate limiting, and checkpointing.
        Returns list of raw study dicts from CT.gov API.
        """
        params = {
            "format": "json",
            "pageSize": 50,
            "countTotal": "true",
            **query_params,
        }

        # Changed-since optimization
        if use_changed_since:
            last_date = self.get_last_refresh_date()
            if last_date:
                params["filter.lastUpdatePostDate"] = last_date
                print(f"  📅 Using changed-since filter: {last_date}")

        # Check for checkpoint
        checkpoint = self.load_checkpoint()
        next_token = None
        all_studies = []

        if checkpoint:
            next_token = checkpoint.get("next_token")
            all_studies = checkpoint.get("studies_so_far", [])
            print(f"  🔄 Resuming from checkpoint: {len(all_studies)} studies already fetched")

        total_available = "?"

        while len(all_studies) < max_studies:
            if next_token:
                params["pageToken"] = next_token
            elif "pageToken" in params:
                del params["pageToken"]

            data = self._request_with_retry(params)
            if not data:
                break

            if total_available == "?":
                total_available = data.get("totalCount", "?")
                print(f"  📊 CT.gov reports {total_available} total studies")

            studies = data.get("studies", [])
            if not studies:
                break

            all_studies.extend(studies)
            self.stats["studies_fetched"] = len(all_studies)

            next_token = data.get("nextPageToken")

            # Checkpoint every 5 pages
            if len(all_studies) % 250 == 0:
                self.save_checkpoint({
                    "next_token": next_token,
                    "studies_so_far_count": len(all_studies),
                    "query": query_params,
                })

            if not next_token:
                break

        # Clear checkpoint on success
        self.clear_checkpoint()
        return all_studies[:max_studies]

    def fetch_single(self, nct_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single study by NCT ID."""
        self._rate_limit()
        params = {"format": "json"}
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(f"{API_BASE}/{nct_id}", params=params)
                self.stats["requests"] += 1
                if resp.status_code == 200:
                    return resp.json()
                else:
                    print(f"  ⚠️ {nct_id}: HTTP {resp.status_code}")
                    return None
        except Exception as e:
            print(f"  ❌ {nct_id}: {e}")
            return None

    def print_stats(self):
        print(f"\n  📈 API Stats: {self.stats['requests']} requests, "
              f"{self.stats['retries']} retries, "
              f"{self.stats['studies_fetched']} studies fetched")
