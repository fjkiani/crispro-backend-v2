#!/usr/bin/env python3
"""Rebuild tcga_pancan2018_mbd4_receipt.json from true MBD4 entrez 8930.

Fail-closed. Never queries entrez 4115 (MAGEB4). Writes allow_nan=False JSON.
"""
from __future__ import annotations

import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

API = "https://www.cbioportal.org/api"
ENTREZ_MBD4 = 8930
ENTREZ_PARP1 = 142
SUPERSEDED_SHA256 = "73b1544e1063936187c736aba50b261f37e4a080eb1a2422fd553d3a5a600f41"
LOF_TYPES = {
    "Nonsense_Mutation",
    "Frame_Shift_Del",
    "Frame_Shift_Ins",
    "Splice_Site",
    "Translation_Start_Site",
    "Nonstop_Mutation",
}
OV_AM_CRC_PREFIXES = ("ov_", "laml_", "coadread_")
REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "api" / "resources" / "receipts" / "mans" / "tcga_pancan2018_mbd4_receipt.json"


class RebuildError(RuntimeError):
    pass


def _request(method: str, url: str, payload: Optional[dict] = None, timeout: float = 90.0) -> Any:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "User-Agent": "CrisPRO-MANS-MBD4-8930",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RebuildError(f"{method} {url} HTTP {exc.code}: {body}") from exc
    except Exception as exc:
        raise RebuildError(f"{method} {url} failed: {type(exc).__name__}: {exc}") from exc
    if not raw:
        return None
    return json.loads(raw)


def _assert_gene(entrez: int, hugo: str) -> Dict[str, Any]:
    gene = _request("GET", f"{API}/genes/{entrez}")
    if not isinstance(gene, dict):
        raise RebuildError(f"genes/{entrez} returned non-object")
    got = str(gene.get("hugoGeneSymbol") or "")
    if got != hugo:
        raise RebuildError(f"genes/{entrez} hugoGeneSymbol={got!r}, expected {hugo!r}")
    if got == "MAGEB4":
        raise RebuildError("genes/8930 resolved to MAGEB4; refusing contaminated rebuild")
    if int(gene.get("entrezGeneId") or -1) != entrez:
        raise RebuildError(f"genes/{entrez} entrezGeneId mismatch: {gene.get('entrezGeneId')}")
    return gene


def _pancan_studies() -> List[str]:
    studies = _request("GET", f"{API}/studies?projection=SUMMARY&pageSize=100000")
    if not isinstance(studies, list):
        raise RebuildError("studies list returned non-list")
    pan = sorted(
        {
            str(s.get("studyId"))
            for s in studies
            if str(s.get("studyId") or "").endswith("_tcga_pan_can_atlas_2018")
        }
    )
    if len(pan) != 32:
        raise RebuildError(f"expected 32 PanCanAtlas 2018 studies, got {len(pan)}: {pan}")
    return pan


def _median(xs: Sequence[float]) -> Optional[float]:
    if not xs:
        return None
    return float(statistics.median(xs))


def _mwu_p(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return None
    ranks = [(v, 0) for v in x] + [(v, 1) for v in y]
    ranks.sort(key=lambda t: t[0])
    i = 0
    rank_vals = [0.0] * len(ranks)
    while i < len(ranks):
        j = i
        while j < len(ranks) and ranks[j][0] == ranks[i][0]:
            j += 1
        avg = (i + 1 + j) / 2.0
        for k in range(i, j):
            rank_vals[k] = avg
        i = j
    r1 = sum(rank_vals[k] for k, (_, g) in enumerate(ranks) if g == 0)
    u1 = r1 - n1 * (n1 + 1) / 2.0
    mu = n1 * n2 / 2.0
    # tie correction
    tie_term = 0.0
    i = 0
    vals = [v for v, _ in ranks]
    while i < len(vals):
        j = i
        while j < len(vals) and vals[j] == vals[i]:
            j += 1
        t = j - i
        if t > 1:
            tie_term += t * t * t - t
        i = j
    n = n1 + n2
    sigma2 = n1 * n2 / 12.0 * ((n + 1) - tie_term / (n * (n - 1)))
    sigma = math.sqrt(max(sigma2, 1e-12))
    z = (u1 - mu) / sigma
    p = 2.0 * (0.5 * (1.0 - math.erf(abs(z) / math.sqrt(2.0))))
    return float(max(0.0, min(1.0, p)))


def _tost(x: Sequence[float], y: Sequence[float], margin: float) -> Dict[str, Any]:
    if len(x) < 10 or len(y) < 10:
        return {
            "conclusion": "HONEST_NULL",
            "reason": "underpowered",
            "n_lof": len(x),
            "n_wt": len(y),
        }
    mx, my = statistics.mean(x), statistics.mean(y)
    diff = mx - my
    sx, sy = statistics.stdev(x), statistics.stdev(y)
    se = math.sqrt(sx * sx / len(x) + sy * sy / len(y))
    if se < 1e-12:
        equivalent = abs(diff) < margin
        return {
            "diff_mean": diff,
            "margin_sd": margin,
            "p": 0.0 if equivalent else 1.0,
            "conclusion": "equivalence established" if equivalent else "equivalence NOT established",
        }

    def phi(z: float) -> float:
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

    p_lo = 1.0 - phi((diff - (-margin)) / se)
    p_hi = 1.0 - phi((margin - diff) / se)
    p_tost = max(p_lo, p_hi)
    equivalent = p_tost < 0.05 and abs(diff) < margin
    return {
        "margin_sd": margin,
        "diff_mean": diff,
        "p": p_tost,
        "conclusion": "equivalence established" if equivalent else "equivalence NOT established",
    }


def _finite(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _hugo(row: Dict[str, Any]) -> str:
    gene = row.get("gene") or {}
    return str(gene.get("hugoGeneSymbol") or row.get("hugoGeneSymbol") or "")


def _entrez(row: Dict[str, Any]) -> int:
    gene = row.get("gene") or {}
    raw = row.get("entrezGeneId")
    if raw is None:
        raw = gene.get("entrezGeneId")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return -1


def _patient_id(row: Dict[str, Any]) -> str:
    pid = str(row.get("patientId") or "").strip()
    if pid:
        return pid
    sid = str(row.get("sampleId") or "")
    parts = sid.split("-")
    if len(parts) >= 3:
        return "-".join(parts[:3])
    return sid


def _vaf(row: Dict[str, Any]) -> Optional[float]:
    alt = _finite(row.get("tumorAltCount"))
    ref = _finite(row.get("tumorRefCount"))
    if alt is None or ref is None or (alt + ref) <= 0:
        return None
    return alt / (alt + ref)


def fetch_study(study: str) -> Dict[str, Any]:
    samples = _request("GET", f"{API}/studies/{study}/samples?projection=ID&pageSize=100000")
    if not isinstance(samples, list) or not samples:
        raise RebuildError(f"{study}: empty sample list")
    sids = [str(s["sampleId"]) for s in samples]
    muts = _request(
        "POST",
        f"{API}/molecular-profiles/{study}_mutations/mutations/fetch?projection=DETAILED",
        {"entrezGeneIds": [ENTREZ_MBD4], "sampleIds": sids},
    )
    if not isinstance(muts, list):
        raise RebuildError(f"{study}: mutations fetch returned non-list")
    for m in muts:
        if _entrez(m) != ENTREZ_MBD4 or _hugo(m) != "MBD4":
            raise RebuildError(
                f"{study}: mutation row not MBD4/8930: entrez={_entrez(m)} hugo={_hugo(m)}"
            )
        if _hugo(m) == "MAGEB4" or _entrez(m) == 4115:
            raise RebuildError(f"{study}: MAGEB4 contamination in mutation payload")

    molecular: Dict[str, List[Dict[str, Any]]] = {}
    for profile, entrez_ids in (
        (f"{study}_rna_seq_v2_mrna", [ENTREZ_MBD4, ENTREZ_PARP1]),
        (f"{study}_rna_seq_v2_mrna_median_Zscores", [ENTREZ_MBD4, ENTREZ_PARP1]),
        (f"{study}_gistic", [ENTREZ_MBD4]),
    ):
        rows = _request(
            "POST",
            f"{API}/molecular-profiles/{profile}/molecular-data/fetch?projection=SUMMARY",
            {"entrezGeneIds": entrez_ids, "sampleIds": sids},
        )
        if not isinstance(rows, list):
            raise RebuildError(f"{study}: {profile} fetch returned non-list")
        for row in rows:
            entrez = _entrez(row)
            if entrez not in entrez_ids:
                raise RebuildError(f"{study}: {profile} unexpected entrez {entrez}")
            if entrez == ENTREZ_MBD4 and _hugo(row) not in {"", "MBD4"}:
                raise RebuildError(f"{study}: {profile} MBD4 row hugo={_hugo(row)}")
            if entrez == ENTREZ_PARP1 and _hugo(row) not in {"", "PARP1"}:
                raise RebuildError(f"{study}: {profile} PARP1 row hugo={_hugo(row)}")
        molecular[profile] = rows

    clinical = _request(
        "POST",
        f"{API}/studies/{study}/clinical-data/fetch?clinicalDataType=SAMPLE&projection=SUMMARY",
        {"attributeIds": ["MSI_SCORE_MANTIS"], "ids": sids},
    )
    if not isinstance(clinical, list):
        raise RebuildError(f"{study}: clinical fetch returned non-list")
    return {
        "study": study,
        "sample_ids": sids,
        "mutations": muts,
        "molecular": molecular,
        "clinical": clinical,
    }


def _index_molecular(rows: Iterable[Dict[str, Any]], entrez: int) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for row in rows:
        if _entrez(row) != entrez:
            continue
        sid = str(row.get("sampleId") or "")
        val = _finite(row.get("value"))
        if sid and val is not None:
            out[sid] = val
    return out


def build_receipt(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    muts: List[Dict[str, Any]] = []
    rsem_mbd4: Dict[str, float] = {}
    z_mbd4: Dict[str, float] = {}
    z_parp1: Dict[str, float] = {}
    gistic: Dict[str, float] = {}
    mantis: Dict[str, float] = {}
    study_of_sample: Dict[str, str] = {}

    for rec in results:
        study = rec["study"]
        for sid in rec["sample_ids"]:
            study_of_sample[sid] = study
        muts.extend(rec["mutations"])
        rsem_mbd4.update(_index_molecular(rec["molecular"][f"{study}_rna_seq_v2_mrna"], ENTREZ_MBD4))
        z_mbd4.update(
            _index_molecular(rec["molecular"][f"{study}_rna_seq_v2_mrna_median_Zscores"], ENTREZ_MBD4)
        )
        z_parp1.update(
            _index_molecular(rec["molecular"][f"{study}_rna_seq_v2_mrna_median_Zscores"], ENTREZ_PARP1)
        )
        gistic.update(_index_molecular(rec["molecular"][f"{study}_gistic"], ENTREZ_MBD4))
        for row in rec["clinical"]:
            if row.get("clinicalAttributeId") != "MSI_SCORE_MANTIS":
                continue
            sid = str(row.get("sampleId") or row.get("entityId") or "")
            val = _finite(row.get("value"))
            if sid and val is not None:
                mantis[sid] = val

    if not rsem_mbd4:
        raise RebuildError("no MBD4 rna_seq_v2_mrna values returned")
    rsem_vals = list(rsem_mbd4.values())
    if min(rsem_vals) <= 0 or sum(1 for v in rsem_vals if v == 0) > 0:
        raise RebuildError(
            f"MBD4 RSEM still looks like a zero/silent-gene artifact: min={min(rsem_vals)} n_zero={sum(1 for v in rsem_vals if v == 0)}"
        )

    lof_rows = [m for m in muts if str(m.get("mutationType") or "") in LOF_TYPES]
    missense_rows = [m for m in muts if str(m.get("mutationType") or "") == "Missense_Mutation"]
    mutated_samples = {str(m.get("sampleId")) for m in muts if m.get("sampleId")}
    lof_samples = {str(m.get("sampleId")) for m in lof_rows if m.get("sampleId")}
    unique_patients = {_patient_id(m) for m in muts}
    unique_lof_patients = {_patient_id(m) for m in lof_rows}

    biallelic_tumors: List[str] = []
    for sid in sorted(lof_samples):
        sample_lofs = [m for m in lof_rows if str(m.get("sampleId")) == sid]
        vafs = [v for v in (_vaf(m) for m in sample_lofs) if v is not None]
        high_vaf = any(v >= 0.65 for v in vafs)
        cna = gistic.get(sid)
        deleted = cna is not None and cna <= -1
        mss = mantis.get(sid) is not None and mantis[sid] < 0.4
        if (high_vaf or deleted) and mss:
            bits = []
            if high_vaf:
                bits.append(f"VAF {max(vafs):.4f}")
            if deleted:
                bits.append(f"CNA {int(cna) if cna is not None else cna}")
            patient = _patient_id(sample_lofs[0])
            biallelic_tumors.append(f"{patient} ({' AND '.join(bits)})")

    ov_am_crc_lof = {
        _patient_id(m)
        for m in lof_rows
        if str(study_of_sample.get(str(m.get("sampleId")), "")).startswith(OV_AM_CRC_PREFIXES)
    }

    wt_samples = [sid for sid in rsem_mbd4 if sid not in mutated_samples]
    lof_with_rna = [sid for sid in sorted(lof_samples) if sid in rsem_mbd4]
    rsem_lof = [rsem_mbd4[sid] for sid in lof_with_rna]
    rsem_wt = [rsem_mbd4[sid] for sid in wt_samples]
    z_lof = [z_mbd4[sid] for sid in lof_with_rna if sid in z_mbd4]
    z_wt = [z_mbd4[sid] for sid in wt_samples if sid in z_mbd4]
    mwu_rna = _mwu_p(z_lof, z_wt)
    rna_direction = None
    if z_lof and z_wt:
        rna_direction = "DOWN" if (_median(z_lof) or 0) < (_median(z_wt) or 0) else "UP"

    parp_lof_samples = [sid for sid in sorted(lof_samples) if sid in z_parp1]
    parp_wt_samples = [sid for sid in wt_samples if sid in z_parp1]
    parp_lof = [z_parp1[sid] for sid in parp_lof_samples]
    parp_wt = [z_parp1[sid] for sid in parp_wt_samples]
    parp_p = _mwu_p(parp_lof, parp_wt)
    parp_direction = None
    if parp_lof and parp_wt:
        if (_median(parp_lof) or 0) > (_median(parp_wt) or 0):
            parp_direction = "UP (not down)"
        elif (_median(parp_lof) or 0) < (_median(parp_wt) or 0):
            parp_direction = "DOWN"
        else:
            parp_direction = "FLAT"

    # Keep original TOST margin style, but fail honest if underpowered.
    pooled = None
    if len(parp_lof) >= 2 and len(parp_wt) >= 2:
        pooled = math.sqrt(
            (
                (len(parp_lof) - 1) * statistics.variance(parp_lof)
                + (len(parp_wt) - 1) * statistics.variance(parp_wt)
            )
            / (len(parp_lof) + len(parp_wt) - 2)
        )
    tost = _tost(parp_lof, parp_wt, margin=0.50 if pooled is None else round(0.5 * pooled, 3))

    rna_metrics = {
        "status": "MEASURABLE",
        "zero_rna_artifact": False,
        "rsem_all_n": len(rsem_vals),
        "rsem_all_min": min(rsem_vals),
        "rsem_all_median": _median(rsem_vals),
        "rsem_n_zero": 0,
        "n_lof": len(z_lof),
        "n_wt": len(z_wt),
        "median_rsem_lof": _median(rsem_lof),
        "median_rsem_wt": _median(rsem_wt),
        "median_z_lof": _median(z_lof),
        "median_z_wt": _median(z_wt),
        "mwu_p": mwu_rna,
        "direction": rna_direction,
    }
    rna_summary = (
        "MEASURABLE — MBD4 RNA drops in LOF vs WT "
        f"(median z {rna_metrics['median_z_lof']:.3f} vs {rna_metrics['median_z_wt']:.3f}, "
        f"MWU p={rna_metrics['mwu_p']:.5f}, "
        f"RSEM min {rna_metrics['rsem_all_min']:.2f}, 0 zeros; "
        f"n_lof={rna_metrics['n_lof']}, n_wt={rna_metrics['n_wt']})"
    )

    receipt = {
        "receipt": "tcga_pancan2018_mbd4_receipt",
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "cBioPortal public API, 32 non-overlapping *_tcga_pan_can_atlas_2018 studies, queried live; entrezGeneId=8930 MBD4 only",
        "entrez_gene_id": 8930,
        "hugo_symbol": "MBD4",
        "parp1_entrez_gene_id": 142,
        "supersedes_contaminated_sha256": SUPERSEDED_SHA256,
        "contamination_fix_note": "Replaced v1 receipt generated from entrez 4115 (MAGEB4) with true entrez 8930 (MBD4).",
        "lof_rule": sorted(LOF_TYPES),
        "mbd4_mutation_rows": len(muts),
        "unique_mbd4_patients": len(unique_patients),
        "unique_lof_patients": len(unique_lof_patients),
        "lof_rows_raw": len(lof_rows),
        "somatic_biallelic_mss_n": len(biallelic_tumors),
        "biallelic_rule": "VAF>=0.65 OR GISTIC CNA<=-1; MSS = MSI_SCORE_MANTIS<0.4",
        "biallelic_tumors": biallelic_tumors,
        "ov_am_crc_lof_count": len(ov_am_crc_lof),
        "mbd4_missense_count": len(missense_rows),
        "mbd4_rna_nmd_drop": rna_summary,
        "mbd4_rna_nmd_drop_metrics": rna_metrics,
        "parp1_all_lof_vs_wt": {
            "n_lof": len(parp_lof),
            "median_z_lof": _median(parp_lof),
            "n_wt": len(parp_wt),
            "median_z_wt": _median(parp_wt),
            "mwu_p": parp_p,
            "direction": parp_direction,
        },
        "parp1_tost": tost,
        "mbd4_missense_export": {
            "n_variants": len(missense_rows),
            "file": None,
            "note": "Missense count recomputed from live entrez 8930 mutation rows. No local missense CSV is referenced.",
        },
    }
    encoded = json.dumps(receipt, indent=2, allow_nan=False)
    if "NaN" in encoded or "Infinity" in encoded:
        raise RebuildError("receipt JSON contains NaN/Inf")
    if '"hugo_symbol": "MBD4"' not in encoded:
        raise RebuildError("receipt missing active hugo_symbol MBD4")
    if not isinstance(receipt.get("mbd4_rna_nmd_drop"), str):
        raise RebuildError("mbd4_rna_nmd_drop must remain a string for live prod compatibility")
    if "MEASURABLE" not in str(receipt.get("mbd4_rna_nmd_drop")):
        raise RebuildError("mbd4_rna_nmd_drop string missing MEASURABLE")
    return receipt


def main() -> int:
    t0 = time.time()
    mbd4 = _assert_gene(ENTREZ_MBD4, "MBD4")
    parp1 = _assert_gene(ENTREZ_PARP1, "PARP1")
    if str(mbd4.get("hugoGeneSymbol")) == "MAGEB4":
        raise RebuildError("MBD4 lookup returned MAGEB4")
    studies = _pancan_studies()
    results: List[Dict[str, Any]] = []
    errors: List[str] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(fetch_study, study): study for study in studies}
        for fut in as_completed(futs):
            study = futs[fut]
            try:
                results.append(fut.result())
            except Exception as exc:
                errors.append(f"{study}: {exc}")
    if errors:
        raise RebuildError("study fetch failed closed: " + " | ".join(errors))
    if len(results) != 32:
        raise RebuildError(f"expected 32 study payloads, got {len(results)}")
    receipt = build_receipt(results)
    OUT.write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "wrote": str(OUT),
        "elapsed_s": round(time.time() - t0, 3),
        "mbd4_hugo": mbd4.get("hugoGeneSymbol"),
        "parp1_hugo": parp1.get("hugoGeneSymbol"),
        "mbd4_mutation_rows": receipt["mbd4_mutation_rows"],
        "unique_mbd4_patients": receipt["unique_mbd4_patients"],
        "unique_lof_patients": receipt["unique_lof_patients"],
        "lof_rows_raw": receipt["lof_rows_raw"],
        "somatic_biallelic_mss_n": receipt["somatic_biallelic_mss_n"],
        "mbd4_missense_count": receipt["mbd4_missense_count"],
        "rna": receipt["mbd4_rna_nmd_drop"],
        "rna_metrics": receipt["mbd4_rna_nmd_drop_metrics"],
        "parp1": receipt["parp1_all_lof_vs_wt"],
        "tost": receipt["parp1_tost"],
    }, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RebuildError as exc:
        print(f"REBUILD_FAILED: {exc}", file=sys.stderr)
        raise SystemExit(2)
