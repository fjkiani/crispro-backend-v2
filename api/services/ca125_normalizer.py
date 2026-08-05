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

import logging
from datetime import date, timedelta
from typing import Any, Dict, List

_log = logging.getLogger(__name__)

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

    # RES-OV-P0-011: when the caller supplies no explicit baseline but the
    # series already contains ISO-dated points, anchor day-offsets to the
    # EARLIEST ISO date rather than the module default. Anchoring mixed input
    # to a fixed 2024-01-01 reordered the series and stretched a 63-day
    # treatment window to 756 days, inverting the sign of the fitted K.
    if baseline_date == _DEFAULT_BASELINE:
        _iso = []
        for _item in raw_series:
            if isinstance(_item, dict) and _item.get("date"):
                try:
                    _iso.append(date.fromisoformat(str(_item["date"])[:10]))
                except ValueError:
                    continue
        if _iso and any(isinstance(i, dict) and "day" in i and not i.get("date")
                        for i in raw_series):
            baseline = min(_iso)
            _log.warning(
                "normalize_ca125_series: mixed day-offset and ISO-dated input with no "
                "explicit baseline_date; anchoring day=0 to earliest ISO date %s. "
                "Pass baseline_date explicitly to remove this ambiguity.", baseline
            )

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

    # RES-OV-P0-011: surface silent data loss. Dropped points previously
    # presented downstream as "insufficient data" rather than as lost data.
    _dropped = len(raw_series) - len(normalised)
    if _dropped:
        _log.warning(
            "normalize_ca125_series: dropped %d of %d CA-125 records "
            "(unparseable value, or missing both 'date' and 'day')",
            _dropped, len(raw_series)
        )
    return normalised
