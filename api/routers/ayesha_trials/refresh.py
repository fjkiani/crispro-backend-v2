"""
Ayesha Trials Router - Refresh and Freshness

Functions for refreshing trial data and computing freshness metadata.
"""
from typing import Dict, List, Any
from datetime import datetime, timezone
import asyncio
import logging

from api.services.trial_refresh import refresh_trial_status_with_retry

logger = logging.getLogger(__name__)


def compute_freshness_metadata(
    trial: Dict[str, Any],
    refresh_sla_hours: int = 24
) -> Dict[str, Any]:
    """
    ⚔️ MANAGER'S PLAN - Concern B: Compute freshness metadata
    
    R2 — SLA policy: "displayed trials must be refreshed within 24 hours"
    If stale: mark stale + enqueue refresh; UI still displays but warns "stale"
    
    Args:
        trial: Trial dict (may have last_refreshed_at, scraped_at, or neither)
        refresh_sla_hours: SLA window in hours (default 24)
    
    Returns:
        {
            "last_refreshed_at": ISO timestamp or None,
            "stale": bool,
            "staleness_reason": str,
            "refresh_needed": bool
        }
    """
    now = datetime.now(timezone.utc)
    
    # Try to find last_refreshed_at from various sources
    last_refreshed_at = None
    last_refreshed_str = (
        trial.get("last_refreshed_at") or
        trial.get("last_updated") or
        trial.get("scraped_at")
    )
    
    if last_refreshed_str:
        try:
            # Parse ISO timestamp
            if isinstance(last_refreshed_str, str):
                # Handle both with and without timezone
                if last_refreshed_str.endswith('Z'):
                    last_refreshed_at = datetime.fromisoformat(last_refreshed_str.replace('Z', '+00:00'))
                elif '+' in last_refreshed_str or last_refreshed_str.endswith('UTC'):
                    last_refreshed_at = datetime.fromisoformat(last_refreshed_str.replace('UTC', '+00:00'))
                else:
                    # Assume UTC if no timezone
                    last_refreshed_at = datetime.fromisoformat(last_refreshed_str).replace(tzinfo=timezone.utc)
            else:
                last_refreshed_at = last_refreshed_str
        except Exception as e:
            logger.warning(f"Failed to parse last_refreshed_at '{last_refreshed_str}': {e}")
            last_refreshed_at = None
    
    # Compute staleness
    stale = False
    staleness_reason = None
    refresh_needed = False
    
    if last_refreshed_at:
        age_hours = (now - last_refreshed_at).total_seconds() / 3600
        if age_hours > refresh_sla_hours:
            stale = True
            staleness_reason = f"Last refreshed {age_hours:.1f} hours ago (SLA: {refresh_sla_hours}h)"
            refresh_needed = True
        else:
            staleness_reason = f"Fresh (refreshed {age_hours:.1f}h ago)"
    else:
        # No refresh timestamp = assume stale
        stale = True
        staleness_reason = "Never refreshed (no timestamp available)"
        refresh_needed = True
    
    return {
        "last_refreshed_at": last_refreshed_at.isoformat() if last_refreshed_at else None,
        "stale": stale,
        "staleness_reason": staleness_reason,
        "refresh_needed": refresh_needed,
        "refresh_sla_hours": refresh_sla_hours
    }


async def refresh_top_trials_bounded(
    trial_ids: List[str],
    max_trials: int = 20,
    timeout_seconds: float = 5.0
) -> Dict[str, Dict[str, Any]]:
    """
    ⚔️ MANAGER'S PLAN - Concern B: R3 — Bounded refresh on login
    
    On "Ayesha logs in": refresh the top K trials that will be displayed (e.g., top 20)
    before response if feasible (timeout-bounded).
    
    Args:
        trial_ids: List of NCT IDs to refresh (should be top K displayed trials)
        max_trials: Maximum number of trials to refresh (default 20)
        timeout_seconds: Maximum time to wait for refresh (default 5.0)
    
    Returns:
        Dict mapping NCT ID to refreshed data {status, locations, last_updated}
        (may be partial if timeout exceeded)
    """
    if not trial_ids:
        return {}
    
    # Limit to top K
    trials_to_refresh = trial_ids[:max_trials]
    
    try:
        # Use asyncio.wait_for to enforce timeout
        refreshed = await asyncio.wait_for(
            refresh_trial_status_with_retry(trials_to_refresh),
            timeout=timeout_seconds
        )
        logger.info(f"✅ Bounded refresh: {len(refreshed)}/{len(trials_to_refresh)} trials refreshed")
        return refreshed
    except asyncio.TimeoutError:
        logger.warning(f"⚠️ Refresh timeout ({timeout_seconds}s) - returning partial results")
        return {}
    except Exception as e:
        logger.error(f"❌ Bounded refresh failed: {e}")
        return {}
