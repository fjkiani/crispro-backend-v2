"""
Unit tests for api.services.ca125_normalizer.normalize_ca125_series

Receipt: pytest -q output required.
"""
import pytest
from api.services.ca125_normalizer import normalize_ca125_series


class TestNormalizeISO:
    """Test A: ISO-date series passes through unchanged."""

    def test_iso_series_passthrough(self):
        raw = [
            {"date": "2025-01-01", "value": 200.0, "unit": "U/mL"},
            {"date": "2025-01-15", "value": 250.0},
            {"date": "2025-02-01", "value": 320.0, "unit": "U/mL"},
        ]
        result = normalize_ca125_series(raw)

        assert len(result) == 3, f"Expected 3 items, got {len(result)}"
        # Dates and values preserved
        assert result[0] == {"date": "2025-01-01", "value": 200.0}
        assert result[1] == {"date": "2025-01-15", "value": 250.0}
        assert result[2] == {"date": "2025-02-01", "value": 320.0}
        # Output contains only date and value — no extra keys
        for item in result:
            assert set(item.keys()) == {"date", "value"}

    def test_iso_series_sorted_ascending(self):
        raw = [
            {"date": "2025-03-01", "value": 500.0},
            {"date": "2025-01-01", "value": 200.0},
            {"date": "2025-02-01", "value": 350.0},
        ]
        result = normalize_ca125_series(raw)
        dates = [r["date"] for r in result]
        assert dates == sorted(dates), "Output should be sorted ascending by date"


class TestNormalizeDayFormat:
    """Test B: OV-045-style {day, value} items convert correctly."""

    def test_ov045_day_series(self):
        # OV-045 actual history, day-based
        raw = [
            {"day": 159, "value": 11.0},
            {"day": 173, "value": 11.0},
            {"day": 265, "value": 9.0},
            {"day": 362, "value": 14.0},
            {"day": 469, "value": 65.0},
        ]
        result = normalize_ca125_series(raw, baseline_date="2024-01-01")

        assert len(result) == 5, f"Expected 5 items, got {len(result)}"

        from datetime import date, timedelta
        baseline = date.fromisoformat("2024-01-01")
        for item, original in zip(result, raw):
            expected_date = (baseline + timedelta(days=original["day"])).isoformat()
            assert item["date"] == expected_date, f"Date mismatch for day={original['day']}"
            assert item["value"] == float(original["value"])

    def test_day_format_uses_custom_baseline(self):
        raw = [{"day": 0, "value": 100.0}, {"day": 30, "value": 120.0}]
        result = normalize_ca125_series(raw, baseline_date="2025-06-01")
        assert result[0]["date"] == "2025-06-01"
        assert result[1]["date"] == "2025-07-01"


class TestNormalizeMixed:
    """Test C: Mixed (some day, some date) normalizes all valid items, drops invalid."""

    def test_mixed_day_and_date(self):
        raw = [
            {"date": "2025-01-01", "value": 200.0},   # ISO
            {"day": 30, "value": 250.0},               # day-format
            {"date": "2025-03-01", "value": 320.0},   # ISO
        ]
        result = normalize_ca125_series(raw, baseline_date="2025-01-01")

        assert len(result) == 3
        # day=30 from baseline 2025-01-01 → 2025-01-31
        dates = [r["date"] for r in result]
        assert "2025-01-01" in dates
        assert "2025-01-31" in dates
        assert "2025-03-01" in dates

    def test_drops_items_missing_date_and_day(self):
        raw = [
            {"value": 200.0},                         # no date/day → dropped
            {"date": "2025-01-15", "value": 250.0},   # kept
            {"day": 14, "value": 300.0},               # kept
            {"date": "2025-02-01"},                    # no value → dropped
        ]
        result = normalize_ca125_series(raw, baseline_date="2025-01-01")
        assert len(result) == 2

    def test_empty_input(self):
        assert normalize_ca125_series([]) == []
        assert normalize_ca125_series(None) == []
