#!/usr/bin/env python3
"""Smoke: classify_by_drug_name max-merge + get_max_merged_vector."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "trials"))

from core.mechanism_map import classify_by_drug_name, get_max_merged_vector  # noqa: E402


def main() -> int:
    hit = classify_by_drug_name("Nivolumab + Ipilimumab")
    assert hit is not None, "expected match for Nivolumab + Ipilimumab"
    mech, vec, drugs = hit
    assert "io_pd1" in mech and "io_ctla4" in mech, mech
    assert float(vec.get("io", 0.0)) >= 0.7, vec
    assert "nivolumab" in drugs.lower() and "ipilimumab" in drugs.lower(), drugs

    merged = get_max_merged_vector(["Olaparib", "Bevacizumab"])
    assert float(merged.get("ddr", 0.0)) >= 0.8, merged
    assert float(merged.get("vegf", 0.0)) >= 0.8, merged

    # Still first-regex-wins would fail this (bevacizumab alone if ordered wrong on combo string)
    combo = classify_by_drug_name("Olaparib + Bevacizumab")
    assert combo is not None
    _, cvec, _ = combo
    assert float(cvec.get("ddr", 0.0)) >= 0.8 and float(cvec.get("vegf", 0.0)) >= 0.8, cvec

    print(
        json.dumps(
            {
                "nivo_ipi_classes": mech,
                "nivo_ipi_drugs": drugs,
                "nivo_ipi_vector": vec,
                "olaparib_bev": merged,
                "olaparib_bev_string": cvec,
                "ok": True,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
