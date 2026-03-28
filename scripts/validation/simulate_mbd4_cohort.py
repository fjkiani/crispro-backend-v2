#!/usr/bin/env python3
"""
Synthetic MBD4 Cohort Simulation (RUO)
=====================================

Goal: produce a tiny, concrete proof artifact that CrisPRO can:
- Recognize MBD4 LOF
- Route to cytidine analog SL (primary) when no prior gem/cyt at MTD
- Layer IO priority (parallel) when IO-eligible
- Only bring PARPi into play for the RNF144A-low / PARP1-high minority (experimental RUO)

Outputs (written under ./results/):
- results/mbd4_synthetic_proof_v1.json  (patient-level + aggregates)
- results/mbd4_synthetic_proof_v1.csv   (patient-level compact rows)
- results/mbd4_synthetic_proof_v1.md    (one-screen table for slides)

Run:
  python3 scripts/validation/simulate_mbd4_cohort.py
"""

from __future__ import annotations

import csv
import json
import os
import random
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from api.services.mbd4_module import mbd4_recommendations  # noqa: E402


SEED = 42
N_PATIENTS = 100
MBD4_LOF_RATE = 0.10


@dataclass
class SyntheticPatient:
    patient_id: str
    tumor_type: str
    mbd4_status: str  # WT | GERMLINE_LOF | SOMATIC_BIALLELIC_LOF
    parp1_expression: str  # LOW | NORMAL | HIGH
    rnf144a_expression: str  # LOW | NORMAL | HIGH
    prior_gemcitabine_mtd: bool
    prior_cytarabine_mtd: bool
    io_eligible: bool


def _choice_weighted(rng: random.Random, items: List[Tuple[Any, float]]) -> Any:
    total = sum(w for _, w in items)
    x = rng.random() * total
    acc = 0.0
    for item, w in items:
        acc += w
        if x <= acc:
            return item
    return items[-1][0]


def build_synthetic_cohort(seed: int = SEED) -> List[SyntheticPatient]:
    rng = random.Random(seed)

    n_lof = int(round(N_PATIENTS * MBD4_LOF_RATE))
    n_wt = N_PATIENTS - n_lof

    # LOF tumor mix: UM/AML/CRC enrichment to “mirror reality” (coarse)
    lof_tumors = (["UM"] * 5) + (["AML"] * 3) + (["CRC"] * 2)
    lof_tumors = (lof_tumors + ["UM"] * max(0, n_lof - len(lof_tumors)))[:n_lof]
    rng.shuffle(lof_tumors)

    cohort: List[SyntheticPatient] = []

    # Helper: expression pair with anti-correlation (RNF144A ⟂ PARP1)
    def sample_expr_pair(enrich_parp_high_rnf_low: bool) -> Tuple[str, str]:
        if enrich_parp_high_rnf_low:
            # Force high-value minority for Axis C (approx. half of LOF patients)
            return "HIGH", "LOW"
        # Otherwise, sample with mild anti-correlation
        parp = _choice_weighted(rng, [("LOW", 0.25), ("NORMAL", 0.50), ("HIGH", 0.25)])
        if parp == "HIGH":
            rnf = _choice_weighted(rng, [("LOW", 0.55), ("NORMAL", 0.35), ("HIGH", 0.10)])
        elif parp == "LOW":
            rnf = _choice_weighted(rng, [("LOW", 0.10), ("NORMAL", 0.35), ("HIGH", 0.55)])
        else:
            rnf = _choice_weighted(rng, [("LOW", 0.25), ("NORMAL", 0.50), ("HIGH", 0.25)])
        return parp, rnf

    # MBD4-LOF patients
    for i in range(n_lof):
        tumor = lof_tumors[i] if i < len(lof_tumors) else "OTHER"
        mbd4_status = _choice_weighted(
            rng,
            [
                ("GERMLINE_LOF", 0.6),
                ("SOMATIC_BIALLELIC_LOF", 0.4),
            ],
        )
        enrich = rng.random() < 0.50  # ~50% high PARP1 / low RNF144A combos
        parp1, rnf = sample_expr_pair(enrich)

        # Prior cytidine analog exposure at MTD: keep low so most LOF fire Axis A
        prior_gem = rng.random() < 0.15
        prior_cyt = (not prior_gem) and (rng.random() < 0.10)

        # IO eligibility: high in MBD4 LOF; still allow some False
        io_eligible = rng.random() < 0.85

        cohort.append(
            SyntheticPatient(
                patient_id=f"PT-LOF-{i+1:03d}",
                tumor_type=tumor,
                mbd4_status=mbd4_status,
                parp1_expression=parp1,
                rnf144a_expression=rnf,
                prior_gemcitabine_mtd=prior_gem,
                prior_cytarabine_mtd=prior_cyt,
                io_eligible=io_eligible,
            )
        )

    # MBD4-WT patients
    tumor_weights = [("UM", 0.05), ("AML", 0.05), ("CRC", 0.10), ("OTHER", 0.80)]
    for j in range(n_wt):
        tumor = _choice_weighted(rng, tumor_weights)
        parp1, rnf = sample_expr_pair(enrich_parp_high_rnf_low=False)

        cohort.append(
            SyntheticPatient(
                patient_id=f"PT-WT-{j+1:03d}",
                tumor_type=tumor,
                mbd4_status="WT",
                parp1_expression=parp1,
                rnf144a_expression=rnf,
                prior_gemcitabine_mtd=rng.random() < 0.10,
                prior_cytarabine_mtd=rng.random() < 0.05,
                io_eligible=rng.random() < 0.30,
            )
        )

    return cohort


def run_rule(patient: SyntheticPatient) -> Dict[str, Any]:
    flags, recs, prov = mbd4_recommendations(
        mbd4_status=patient.mbd4_status,
        parp1_expression=patient.parp1_expression,
        rnf144a_expression=patient.rnf144a_expression,
        prior_gemcitabine_mtd=patient.prior_gemcitabine_mtd,
        prior_cytarabine_mtd=patient.prior_cytarabine_mtd,
        io_eligible=patient.io_eligible,
        tumor_type=patient.tumor_type,
    )
    return {
        "patient": asdict(patient),
        "flags": flags,
        "recommendations": recs,
        "provenance": prov,
    }


def _count_flags(rows: List[Dict[str, Any]], flag: str) -> int:
    return sum(1 for r in rows if flag in (r.get("flags") or []))


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    lof = [r for r in rows if r["patient"]["mbd4_status"] != "WT"]
    wt = [r for r in rows if r["patient"]["mbd4_status"] == "WT"]

    def bundle(group: List[Dict[str, Any]]) -> Dict[str, Any]:
        n = len(group)
        return {
            "n": n,
            "cytidine_sl_flagged": _count_flags(group, "MBD4_CYTIDINE_SL"),
            "io_flagged": _count_flags(group, "MBD4_HYPERMUTATOR_IO"),
            "parp_experimental_flagged": _count_flags(group, "MBD4_PARP_EXPERIMENTAL"),
        }

    out = {
        "metadata": {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "seed": SEED,
            "n_patients": N_PATIENTS,
            "mbd4_lof_rate": MBD4_LOF_RATE,
            "ruo": True,
            "receipts_pmids": {
                "cytidine_sl": "36323843",
                "io_benefit_um": "35863105",
                "rnf144a_parp1": "29212245",
            },
        },
        "by_genotype": {
            "MBD4_DEFICIENT": bundle(lof),
            "MBD4_WT": bundle(wt),
        },
        "patient_rows": rows,
    }

    # Convenience: mis-flag rate among WT (should be ~0)
    out["by_genotype"]["MBD4_WT"]["misflag_any_axis"] = sum(
        1
        for r in wt
        if any(
            f in (r.get("flags") or [])
            for f in ("MBD4_CYTIDINE_SL", "MBD4_HYPERMUTATOR_IO", "MBD4_PARP_EXPERIMENTAL")
        )
    )
    return out


def write_outputs(summary_obj: Dict[str, Any], out_dir: str) -> Dict[str, str]:
    os.makedirs(out_dir, exist_ok=True)

    json_path = os.path.join(out_dir, "mbd4_synthetic_proof_v1.json")
    csv_path = os.path.join(out_dir, "mbd4_synthetic_proof_v1.csv")
    md_path = os.path.join(out_dir, "mbd4_synthetic_proof_v1.md")

    with open(json_path, "w") as f:
        json.dump(summary_obj, f, indent=2)

    # Patient-level CSV (compact)
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "patient_id",
                "tumor_type",
                "mbd4_status",
                "parp1_expression",
                "rnf144a_expression",
                "prior_gemcitabine_mtd",
                "prior_cytarabine_mtd",
                "io_eligible",
                "flag_cytidine_sl",
                "flag_io",
                "flag_parp_experimental",
            ]
        )
        for r in summary_obj["patient_rows"]:
            p = r["patient"]
            flags = set(r.get("flags") or [])
            w.writerow(
                [
                    p["patient_id"],
                    p["tumor_type"],
                    p["mbd4_status"],
                    p["parp1_expression"],
                    p["rnf144a_expression"],
                    p["prior_gemcitabine_mtd"],
                    p["prior_cytarabine_mtd"],
                    p["io_eligible"],
                    "MBD4_CYTIDINE_SL" in flags,
                    "MBD4_HYPERMUTATOR_IO" in flags,
                    "MBD4_PARP_EXPERIMENTAL" in flags,
                ]
            )

    # One-screen markdown artifact
    lof = summary_obj["by_genotype"]["MBD4_DEFICIENT"]
    wt = summary_obj["by_genotype"]["MBD4_WT"]
    md = []
    md.append("## CrisPRO RUO — MBD4 Minimal Rule Proof (Synthetic Cohort)\\n")
    md.append(
        "In CrisPRO, MBD4 loss routes to a proven cytidine-analog synthetic-lethal window, "
        "prioritizes PD-1/PD-L1 access when IO-eligible, and only pulls PARP into play when "
        "PARP1 is high and RNF144A is low (experimental N-of-1; RUO).\\n"
    )
    md.append("### One-screen summary table\\n")
    md.append("| Genotype / Signature | n | Cytidine SL flagged | IO flagged | PARP exp flagged | WT mis-flag any axis |\\n")
    md.append("|:---|---:|---:|---:|---:|---:|\\n")
    md.append(
        f"| MBD4-deficient (LOF) | {lof['n']} | {lof['cytidine_sl_flagged']} | {lof['io_flagged']} | {lof['parp_experimental_flagged']} | — |\\n"
    )
    md.append(
        f"| MBD4-WT | {wt['n']} | {wt['cytidine_sl_flagged']} | {wt['io_flagged']} | {wt['parp_experimental_flagged']} | {wt['misflag_any_axis']} |\\n"
    )
    md.append("\\n### Receipts (PMIDs)\\n")
    md.append("- Cytidine analog synthetic lethality with MBD4 deficiency: PMID 36323843\\n")
    md.append("- MBD4-deficient metastatic uveal melanoma: exceptional PD-1 responses: PMID 35863105\\n")
    md.append("- RNF144A→PARP1 axis modulates olaparib sensitivity (BRCA-WT context shown): PMID 29212245\\n")
    md.append("\\n**RUO disclaimer**: synthetic cohort is a proof-of-behavior artifact, not a clinical validation.\\n")

    with open(md_path, "w") as f:
        f.write("".join(md))

    return {"json": json_path, "csv": csv_path, "md": md_path}


def main() -> None:
    cohort = build_synthetic_cohort()
    rows = [run_rule(p) for p in cohort]
    summary_obj = summarize(rows)
    out_paths = write_outputs(summary_obj, out_dir=os.path.join(os.path.dirname(__file__), "../../results"))

    print("Wrote outputs:")
    for k, v in out_paths.items():
        print(f"  - {k}: {v}")
    print()
    print("One-screen counts:")
    print(json.dumps(summary_obj["by_genotype"], indent=2))


if __name__ == "__main__":
    main()

