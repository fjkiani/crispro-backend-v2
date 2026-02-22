"""
CA-125 Series Normalizer
========================
Converts heterogeneous CA-125 history records into a uniform list of
  {"date": "YYYY-MM-DD", "value": float}
safe for KillChainPolicy.add_ca125().

Accepted input item shapes:
  {"date": "2025-01-15", "value": 450.0}          # ISO-date format
  {"day": 159, "value": 11.0}                      # day-offset format (OV-045 style)
  {"date": "...", "value": ..., "unit": "U/mL"}   # extra fields ignored

Research Use Only — Not for Clinical Decision Making
"""

from datetime import date, timedelta
from typing import Any, Dict, List

# Used when "day" is present but baseline is not supplied by caller
_DEFAULT_BASELINE = "2024-01-01"


def normalize_ca125_series(
    raw_series: List[Dict[str, Any]],
    baseline_date: str = _DEFAULT_BASELINE,
) -> List[Dict[str, Any]]:
    """
    Return list of {"date": "YYYY-MM-DD", "value": float}.

    Rules (applied per item):
      1. If "date" key present → use it (expected ISO YYYY-MM-DD).
      2. Else if "day" key present → baseline_date + timedelta(days=day).
      3. "value" must be present and castable to float.
      4. Items failing any rule are silently dropped.
      5. Output is sorted ascending by date.

    Args:
        raw_series:     Incoming list (either format or mixed).
        baseline_date:  ISO date string used as day=0 anchor for day-format items.
                        Defaults to "2024-01-01".

    Returns:
        Normalised list, sorted ascending by date.
    """
    if not raw_series:
        return []

    try:
        baseline = date.fromisoformat(baseline_date)
    except ValueError:
        baseline = date.fromisoformat(_DEFAULT_BASELINE)

    normalised: List[Dict[str, Any]] = []

    for item in raw_series:
        if not isinstance(item, dict):
            continue

        # ── value ──────────────────────────────────────────────────────────
        raw_value = item.get("value")
        if raw_value is None:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue

        # ── date ───────────────────────────────────────────────────────────
        if "date" in item and item["date"]:
            try:
                # Validate it is parseable
                date.fromisoformat(str(item["date"])[:10])
                iso_date = str(item["date"])[:10]
            except ValueError:
                continue
        elif "day" in item:
            raw_day = item["day"]
            try:
                day_int = int(raw_day)
            except (TypeError, ValueError):
                continue
            iso_date = (baseline + timedelta(days=day_int)).isoformat()
        else:
            continue  # neither date nor day — drop

        normalised.append({"date": iso_date, "value": value})

    # Sort ascending by date string (ISO sort is lexicographic)
    normalised.sort(key=lambda x: x["date"])
    return normalised
