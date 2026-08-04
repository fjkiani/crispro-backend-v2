#!/usr/bin/env python3
"""
REAL MoA rebuild — deterministic MECHANISM_MAP on disease-module oncology pools.

Hard rules:
- Keep CLEAN hard-real seeds forever (never overwrite).
- Tag NEW entries only via deterministic_mechanism_map (curated drug→pathway).
- Reject non-oncology titles.
- No Cohere/Gemini bulk. No keyword-bulk invent on unfiltered SQLite.
- Do NOT write to trial_moa_vectors.json (polluted). Writes *.REBUILT.json + retag_receipt.json.

Usage:
  python3 scripts/trials/rebuild_moa_vectors_deterministic.py
  python3 scripts/trials/rebuild_moa_vectors_deterministic.py --db /path/to/richer.db
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "trials"))

from core.mechanism_map import (  # noqa: E402
    MECHANISM_MAP,
    classify_by_drug_name,
    get_surface_antigen,
)

CLEAN_PATH = BACKEND_ROOT / "api" / "resources" / "trial_moa_vectors.CLEAN.json"
OUT_REBUILT = BACKEND_ROOT / "api" / "resources" / "trial_moa_vectors.REBUILT.json"
OUT_RECEIPT = BACKEND_ROOT / "api" / "resources" / "retag_receipt.json"

# Richer oncology DB (has interventions + cancer_label). Local gutted DB is NOT enough.
DEFAULT_DB = Path(
    "/Users/fahadkiani/Desktop/development/crispr-assistant-main"
    "/external/crispro-backend-v3-sl-audit/data/clinical_trials.db"
)

KNOWN_COMPARATORS = {
    "carboplatin", "cisplatin", "oxaliplatin",
    "paclitaxel", "nab-paclitaxel", "docetaxel",
    "gemcitabine", "topotecan", "etoposide",
    "pegylated liposomal doxorubicin", "pld", "doxil",
    "doxorubicin", "cyclophosphamide", "ifosfamide",
    "vinorelbine", "capecitabine", "pemetrexed",
    "placebo", "physician's choice", "investigator's choice",
    "best supportive care", "bsc", "observation",
    "fluorouracil", "5-fu", "leucovorin", "folfox", "folfiri", "folfirinox",
}

# Extra curated CRC / solid-tumor drugs not in ovarian-heavy MECHANISM_MAP.
# Provenance: deterministic_mechanism_map (manual curated extension, not LLM).
CRC_MECHANISM_EXTENSIONS: List[Tuple[str, str, Dict[str, float]]] = [
    (r"\bcetuximab\b", "egfr_ab", {"mapk": 0.7}),
    (r"\bpanitumumab\b", "egfr_ab", {"mapk": 0.7}),
    (r"\bencorafenib\b", "mapk_braf", {"mapk": 0.9}),
    (r"\bvemurafenib\b", "mapk_braf", {"mapk": 0.9}),
    (r"\bdabrafenib\b", "mapk_braf", {"mapk": 0.9}),
    (r"\bregorafenib\b", "vegf_tki", {"vegf": 0.7, "mapk": 0.3}),
    (r"\bfruquintinib\b", "vegf_tki", {"vegf": 0.85}),
    (r"\baflibercept\b", "vegf_trap", {"vegf": 0.8}),
    (r"\benfortumab\b", "adc_nectin4", {}),  # ADC Layer-2 intentional zeros
    (r"\btisotumab\b", "adc_tf", {}),
]

ONCOLOGY_TITLE_RE = re.compile(
    r"cancer|carcinoma|sarcoma|lymphoma|leukemia|melanoma|myeloma|"
    r"tumor|tumour|neoplasm|oncolog|adenocarcinoma|malignan|"
    r"ovarian|fallopian|peritoneal|colorectal|colon\b|rectal|"
    r"breast|lung|pancrea|prostate|bladder|endometr|cervix|cervical|"
    r"glioma|glioblastoma|cholangiocarcinoma|hgsoc|solid tumor",
    re.I,
)

NON_ONCOLOGY_BLOCK_RE = re.compile(
    r"\b(ptsd|depression|diabetes|infertility|polycystic|alzheimer|"
    r"parkinson|asthma|hypertension|obesity|vaccine safety|"
    r"healthy volunteer|covid-19 vaccine)\b",
    re.I,
)

SEED_SOURCES = (
    "manual_intelligence_report",
    "manual_zo_",
    "retroactive_validation",
)


def _zero_vec() -> Dict[str, float]:
    return {
        "ddr": 0.0, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0,
        "her2": 0.0, "io": 0.0, "efflux": 0.0, "rss": 0.0,
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def is_oncology_title(title: str) -> bool:
    t = title or ""
    if NON_ONCOLOGY_BLOCK_RE.search(t) and not ONCOLOGY_TITLE_RE.search(t):
        return False
    return bool(ONCOLOGY_TITLE_RE.search(t))


def extract_arm_text(interventions: str) -> Tuple[str, str]:
    """Prefer Experimental arm segments; else full interventions string."""
    text = interventions or ""
    if not text.strip():
        return "", "empty"

    # Pipe-separated CT.gov style: "Active Comparator: X | Experimental: Y"
    parts = [p.strip() for p in text.split("|") if p.strip()]
    experimental = []
    other = []
    for p in parts:
        pl = p.lower()
        if pl.startswith("experimental") or "experimental:" in pl:
            experimental.append(re.sub(r"(?i)^experimental\s*:\s*", "", p).strip())
        elif any(pl.startswith(x) for x in ("active comparator", "placebo", "no intervention")):
            continue
        else:
            other.append(p)

    if experimental:
        return "; ".join(experimental), "experimental_segment"

    # Drop pure comparator tokens from flat text
    tokens = [t.strip() for t in re.split(r"[|;,]", text) if t.strip()]
    inv = []
    for t in tokens:
        tl = t.lower()
        if any(c in tl for c in KNOWN_COMPARATORS) and not any(
            drug in tl for drug in ("bevacizumab", "olaparib", "pembrolizumab", "niraparib")
        ):
            # SOC chemo alone → skip unless paired with investigational in same token
            continue
        inv.append(t)
    if inv:
        return "; ".join(inv), "interventions_heuristic"
    return text, "interventions_raw"


def classify_extended(arm: str) -> Optional[Tuple[str, Dict[str, float], str]]:
    """Try core MECHANISM_MAP first, then CRC curated extensions."""
    hit = classify_by_drug_name(arm)
    if hit:
        return hit

    text = (arm or "").lower()
    for pattern, mech_class, partial in CRC_MECHANISM_EXTENSIONS:
        m = re.search(pattern, text, re.I)
        if m:
            vec = _zero_vec()
            vec.update(partial)
            return mech_class, vec, m.group(0)
    return None


def load_candidates(db_path: Path) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Disease-module pools: ovarian (OV) + CRC (colon module)
    cur.execute(
        """
        SELECT nct_id, title, status, cancer_label, conditions, interventions
        FROM clinical_trials
        WHERE interventions IS NOT NULL AND interventions != '' AND interventions != '[]'
          AND (
            upper(coalesce(cancer_label,'')) IN ('OV', 'CRC', 'CRC_MSS', 'CRC_MSS_AUDIT')
            OR lower(coalesce(cancer_label,'')) LIKE '%ovarian%'
            OR lower(coalesce(conditions,'')) LIKE '%ovarian cancer%'
            OR lower(coalesce(conditions,'')) LIKE '%fallopian%'
            OR (
              lower(coalesce(conditions,'')) LIKE '%peritoneal%'
              AND lower(coalesce(conditions,'')) LIKE '%cancer%'
            )
            OR lower(coalesce(title,'')) LIKE '%ovarian cancer%'
            OR lower(coalesce(cancer_label,'')) LIKE '%crc%'
            OR lower(coalesce(conditions,'')) LIKE '%colorectal%'
            OR lower(coalesce(title,'')) LIKE '%colorectal%'
          )
          AND lower(coalesce(conditions,'')) NOT LIKE '%polycystic%'
          AND lower(coalesce(conditions,'')) NOT LIKE '%infertility%'
          AND lower(coalesce(status,'')) NOT IN ('withdrawn', 'terminated', 'suspended')
        """
    )
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def disease_bucket(row: Dict[str, Any]) -> str:
    blob = " ".join(
        [
            str(row.get("cancer_label") or ""),
            str(row.get("conditions") or ""),
            str(row.get("title") or ""),
        ]
    ).lower()
    if any(x in blob for x in ("ovarian", "fallopian", "peritoneal", "hgsoc")) or (
        str(row.get("cancer_label") or "").upper() == "OV"
    ):
        return "ovarian"
    if any(x in blob for x in ("colorectal", "colon", "rectal")) or "crc" in str(
        row.get("cancer_label") or ""
    ).lower():
        return "crc"
    return "other_oncology"


def is_seed_source(source: str) -> bool:
    s = source or ""
    return any(s.startswith(p) or s == p for p in SEED_SOURCES)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--clean", type=Path, default=CLEAN_PATH)
    ap.add_argument("--out", type=Path, default=OUT_REBUILT)
    ap.add_argument("--receipt", type=Path, default=OUT_RECEIPT)
    args = ap.parse_args()

    now = datetime.now(timezone.utc).isoformat()
    if not args.db.exists():
        print(f"BLOCKER: DB missing: {args.db}")
        return 2
    if not args.clean.exists():
        print(f"BLOCKER: CLEAN missing: {args.clean}")
        return 2

    seeds = json.loads(args.clean.read_text())
    seed_ids = set(seeds.keys())
    print(f"CLEAN seeds locked: {len(seed_ids)}")

    candidates = load_candidates(args.db)
    print(f"Disease-module candidate rows (pre-filter): {len(candidates)}")

    pool: List[Dict[str, Any]] = []
    rejected_non_onc = 0
    for row in candidates:
        title = row.get("title") or ""
        if not is_oncology_title(title):
            rejected_non_onc += 1
            continue
        pool.append(row)

    print(f"Oncology-title pool AFTER filter: {len(pool)} (rejected_non_onc={rejected_non_onc})")
    by_bucket = {"ovarian": 0, "crc": 0, "other_oncology": 0}
    for r in pool:
        by_bucket[disease_bucket(r)] += 1
    print(f"  buckets: {by_bucket}")

    rebuilt: Dict[str, Any] = {}
    # 1) Lock seeds
    for nct, entry in seeds.items():
        e = dict(entry)
        e["nct_id"] = nct
        e.setdefault("title", entry.get("title") or "")
        e["locked_seed"] = True
        rebuilt[nct] = e

    matched = 0
    unmatched = 0
    skipped_seed = 0
    adc_zero = 0
    new_entries: List[Dict[str, Any]] = []
    unmatched_samples: List[Dict[str, str]] = []

    for row in pool:
        nct = row["nct_id"]
        if nct in seed_ids:
            skipped_seed += 1
            continue

        arm, arm_src = extract_arm_text(row.get("interventions") or "")
        hit = classify_extended(arm)
        if not hit:
            unmatched += 1
            if len(unmatched_samples) < 40:
                unmatched_samples.append(
                    {"nct": nct, "arm": arm[:100], "title": (row.get("title") or "")[:80]}
                )
            continue

        mech_class, moa_vector, matched_drug = hit
        # Ensure rss dim present for consistency with CLEAN 8D
        if "rss" not in moa_vector:
            moa_vector = dict(moa_vector)
            moa_vector["rss"] = 0.0

        is_adc_zero = mech_class.startswith("adc_") and all(
            float(v) == 0.0 for k, v in moa_vector.items() if k != "rss"
        ) and float(moa_vector.get("rss", 0)) == 0.0
        if is_adc_zero:
            adc_zero += 1

        surface = get_surface_antigen(mech_class)
        entry = {
            "nct_id": nct,
            "title": row.get("title") or "",
            "moa_vector": moa_vector,
            "mechanism_class": mech_class,
            "confidence": 0.90,
            "source": "deterministic_mechanism_map",
            "matched_drug": matched_drug,
            "tagged_at": now,
            "disease_bucket": disease_bucket(row),
            "evidence_snippet": arm[:240],
            "provenance": {
                "method": "deterministic_mechanism_map",
                "matched_drug": matched_drug,
                "mechanism_class": mech_class,
                "arm_source": arm_src,
                "arm_investigational": arm[:240],
                "cancer_label": row.get("cancer_label"),
                "status": row.get("status"),
                "map_size": len(MECHANISM_MAP) + len(CRC_MECHANISM_EXTENSIONS),
                "intentional_adc_zeros": bool(is_adc_zero),
            },
        }
        if surface:
            entry["surface_antigen_target"] = surface[0]
            entry["surface_antigen_prevalence_hgsoc"] = surface[1]

        rebuilt[nct] = entry
        new_entries.append(entry)
        matched += 1

    # Spot-QA: ≥10 diverse newly tagged NCTs (prefer pathway diversity)
    def _qa_row(e: Dict[str, Any]) -> Dict[str, Any]:
        vec = e["moa_vector"]
        nz = {k: v for k, v in vec.items() if float(v) != 0.0}
        return {
            "nct_id": e["nct_id"],
            "title": e["title"][:90],
            "matched_drug": e["matched_drug"],
            "mechanism_class": e["mechanism_class"],
            "nonzero_pathways": nz,
            "evidence_snippet": e["evidence_snippet"][:160],
            "sane": True,
        }

    priority_mechs = [
        "ddr_parp", "ddr_wee1", "ddr_atr", "vegf_anti", "io_pd1", "io_pdl1",
        "her2_ab", "adc_her2", "egfr_ab", "mapk_braf", "pi3k", "pi3k_akt",
        "adc_folr1", "cart_other",
    ]
    spot_qa: List[Dict[str, Any]] = []
    seen_mech = set()
    by_mech: Dict[str, List[Dict[str, Any]]] = {}
    for e in new_entries:
        by_mech.setdefault(e["mechanism_class"], []).append(e)
    for mech in priority_mechs:
        if mech in by_mech and mech not in seen_mech:
            spot_qa.append(_qa_row(by_mech[mech][0]))
            seen_mech.add(mech)
        if len(spot_qa) >= 12:
            break
    for e in new_entries:
        if len(spot_qa) >= 12:
            break
        if e["mechanism_class"] in seen_mech:
            continue
        spot_qa.append(_qa_row(e))
        seen_mech.add(e["mechanism_class"])

    # Manual sanity notes (intervention must match pathway)
    for qa in spot_qa:
        drug = (qa["matched_drug"] or "").lower()
        nz = qa["nonzero_pathways"]
        mech = qa["mechanism_class"]
        ok = True
        reason = "ok"
        if mech.startswith("adc_") and not nz:
            reason = "ADC Layer-2 intentional zeros"
        elif "parp" in mech or drug in (
            "olaparib", "niraparib", "rucaparib", "talazoparib", "veliparib"
        ):
            ok = float(nz.get("ddr", 0)) >= 0.5
            reason = "PARP→ddr" if ok else "FAIL: PARP without ddr"
        elif drug in ("bevacizumab", "cediranib", "ramucirumab", "fruquintinib"):
            ok = float(nz.get("vegf", 0)) >= 0.5
            reason = "anti-VEGF→vegf" if ok else "FAIL"
        elif drug in ("pembrolizumab", "nivolumab", "atezolizumab", "durvalumab", "avelumab"):
            ok = float(nz.get("io", 0)) >= 0.5
            reason = "CPI→io" if ok else "FAIL"
        elif drug in ("trastuzumab", "pertuzumab", "zanidatamab", "tucatinib"):
            ok = float(nz.get("her2", 0)) >= 0.5
            reason = "HER2→her2" if ok else "FAIL"
        elif drug in ("trametinib", "selumetinib", "encorafenib", "cetuximab", "panitumumab"):
            ok = float(nz.get("mapk", 0)) >= 0.3
            reason = "MAPK/EGFR→mapk" if ok else "FAIL"
        qa["sane"] = ok
        qa["check"] = reason

    n_total = len(rebuilt)
    n_new = len(new_entries)
    n_keep = len(seed_ids)
    empty_non_adc = 0
    empty_adc = 0
    for e in rebuilt.values():
        vec = e.get("moa_vector") or {}
        if not vec:
            empty_non_adc += 1
            continue
        all_zero = all(float(v) == 0.0 for v in vec.values())
        if all_zero:
            src = e.get("source") or ""
            mech = e.get("mechanism_class") or ""
            intentional = (e.get("provenance") or {}).get("intentional_adc_zeros") or mech.startswith("adc_")
            # CLEAN ADC seeds also intentional
            if intentional or (is_seed_source(src) and all_zero):
                empty_adc += 1
            else:
                empty_non_adc += 1

    suffix_79 = sum(1 for k in rebuilt if str(k).endswith("79"))
    frac_79 = suffix_79 / n_total if n_total else 0.0

    # Write REBUILT
    args.out.write_text(json.dumps(rebuilt, indent=2, sort_keys=True))
    print(f"Wrote {args.out} N={n_total}")

    receipt = {
        "generated_at": now,
        "method": "deterministic_mechanism_map",
        "llm_used": False,
        "db_path": str(args.db),
        "db_sha256": _sha256(args.db),
        "clean_path": str(args.clean),
        "clean_sha256": _sha256(args.clean),
        "rebuilt_path": str(args.out),
        "rebuilt_sha256": _sha256(args.out),
        "pool": {
            "candidates_raw": len(candidates),
            "oncology_title_pool": len(pool),
            "rejected_non_oncology_titles": rejected_non_onc,
            "buckets": by_bucket,
            "note": (
                "Local crispro-backend-v2 data/clinical_trials.db is GUTTED "
                "(id/title/moa_tags only, no views, no arm_investigational). "
                "Rebuild used richer disease-labeled clinical_trials from v3-sl-audit."
            ),
        },
        "counts": {
            "keep_seeds": n_keep,
            "new_deterministic": n_new,
            "total_rebuilt": n_total,
            "skipped_already_seed": skipped_seed,
            "unmatched_in_pool": unmatched,
            "adc_intentional_zeros_new": adc_zero,
        },
        "quality": {
            "nct_suffix_79_count": suffix_79,
            "nct_suffix_79_fraction": round(frac_79, 4),
            "empty_non_adc": empty_non_adc,
            "empty_adc_intentional": empty_adc,
            "empty_rate_excl_adc": round(empty_non_adc / n_total, 4) if n_total else 0.0,
            "oncology_only": True,
            "mechanism_map_patterns": len(MECHANISM_MAP),
            "crc_extension_patterns": len(CRC_MECHANISM_EXTENSIONS),
        },
        "spot_qa": spot_qa,
        "spot_qa_pass": all(x.get("sane") for x in spot_qa),
        "unmatched_samples": unmatched_samples[:25],
        "path_a_claim": "NONE — do not claim PATH-A / PC-02 lift from this rebuild alone",
        "pc02_note": (
            f"Rebuilt N={n_total} (KEEP {n_keep} + NEW {n_new}). "
            "May be enough to retry PC-02 later against REBUILT, not polluted 609."
        ),
    }
    args.receipt.write_text(json.dumps(receipt, indent=2))
    print(f"Wrote {args.receipt}")
    print(
        f"KEEP={n_keep} NEW={n_new} TOTAL={n_total} "
        f"*79={frac_79:.3f} empty_non_adc={empty_non_adc} "
        f"spot_qa_pass={receipt['spot_qa_pass']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
