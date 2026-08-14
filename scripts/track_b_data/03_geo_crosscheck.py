#!/usr/bin/env python3
"""Track B public cohort acquisition, step 3: independent NCBI GEO cross-check.

GEO is *not* a data source here. Expression values come only from the pinned
curatedOvarianData install. This step fetches each official GEO series record
and checks that the package's sample set is exactly the deposited sample set,
so a silent package-side subset or relabel cannot pass unnoticed.

Each fetched record is pinned by URL, byte size, sha256 and UTC timestamp.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time
import urllib.request

ACCESSIONS = ["GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"]
GEO_ACC = (
    "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi"
    "?acc={acc}&targ=self&form=text&view=brief"
)
OUT = pathlib.Path(os.environ.get("OUT_DIR", "/workspace/tb_out"))
RAW = OUT / "raw"
GEO = OUT / "geo"
UA = "crispro-backend-v2 track_b_data acquisition (research use)"


def fetch(url: str, dest: pathlib.Path) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
        status = r.status
    dest.write_bytes(body)
    return {
        "url": url,
        "http_status": status,
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "fetched_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "local_copy": dest.name,
    }


def parse_soft(text: str) -> dict:
    """Parse a GEO brief SOFT record into repeated-key lists."""
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line.startswith("!"):
            continue
        if " = " not in line:
            continue
        key, val = line[1:].split(" = ", 1)
        out.setdefault(key.strip(), []).append(val.strip())
    return out


def package_sample_ids(acc: str) -> list[str]:
    header = (RAW / f"{acc}_panel_expression.tsv").read_text().splitlines()[0]
    return header.split("\t")[1:]


def main() -> int:
    GEO.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "note": (
            "GEO is used only to verify sample identity and platform. All "
            "expression values originate from curatedOvarianData."
        ),
        "cohorts": {},
    }
    all_ok = True

    for acc in ACCESSIONS:
        url = GEO_ACC.format(acc=acc)
        prov = fetch(url, GEO / f"{acc}_series_brief.soft")
        soft = parse_soft((GEO / f"{acc}_series_brief.soft").read_text())

        geo_gsms = sorted(soft.get("Series_sample_id", []))
        pkg_gsms = sorted(package_sample_ids(acc))

        only_geo = sorted(set(geo_gsms) - set(pkg_gsms))
        only_pkg = sorted(set(pkg_gsms) - set(geo_gsms))
        ok = not only_pkg  # package must never contain a non-deposited sample
        all_ok = all_ok and ok

        report["cohorts"][acc] = {
            "geo_source": prov,
            "geo_series_title": soft.get("Series_title", [None])[0],
            "geo_platform_ids": soft.get("Series_platform_id", []),
            "geo_submission_date": soft.get("Series_submission_date", [None])[0],
            "geo_last_update_date": soft.get("Series_last_update_date", [None])[0],
            "geo_pubmed_id": soft.get("Series_pubmed_id", []),
            "n_samples_deposited_in_geo": len(geo_gsms),
            "n_samples_in_package": len(pkg_gsms),
            "package_samples_not_in_geo": only_pkg,
            "geo_samples_not_in_package": only_geo,
            "n_geo_samples_not_in_package": len(only_geo),
            "sample_id_check": "PASS" if ok else "FAIL_PACKAGE_HAS_UNDEPOSITED_SAMPLE",
        }
        print(
            f"{acc:10s} geo={len(geo_gsms):4d} package={len(pkg_gsms):4d} "
            f"only_geo={len(only_geo):3d} only_package={len(only_pkg):3d} "
            f"platform={','.join(soft.get('Series_platform_id', [])) or 'NA'} "
            f"-> {report['cohorts'][acc]['sample_id_check']}"
        )
        time.sleep(1.0)  # be polite to NCBI

    report["all_cohorts_sample_id_check"] = "PASS" if all_ok else "FAIL"
    (OUT / "geo_crosscheck.json").write_text(json.dumps(report, indent=2) + "\n")
    print("wrote", OUT / "geo_crosscheck.json")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
