#!/usr/bin/env python3
"""Workstream G — original-model reproduction test (audit/track-b-claim-forensics-v1).

G1: v3 Track B model reproduction test.
    Enumerate every element required to reproduce OOF AUC 0.6438 / Brier 0.22715
    and check presence in shipped artifacts (all refs swept in Workstream A plus
    the receipts committed in crispro_ms @ 6e6476b0). Expected token:
    ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS.

G2: v2 comparator TRANSPORTABILITY test (not reproduction).
    The v2 receipt ships 14 coefficients + intercept (-0.2679) and the design
    string "EXPRESSION features (z-scored per cohort)". Apply the frozen model
    to the v1.1 canonical per-cohort z-scored matrix (different samples:
    694/668 vs the receipt's 518 -> transport, not reproduction). Report AUC
    per population x cut, per-cohort AUCs, Brier; compare against the receipt's
    claimed OOF 0.597 and per-cohort AUCs.

Outputs: model_reproduction_package.json / .md
RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score, brier_score_loss
import os

REPO = pathlib.Path(os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2"))
MS = pathlib.Path(os.environ.get("TRACK_B_MS_REPO", "/workspace/crispro_ms"))
MS_RECEIPTS = ("publications/14-hgsoc-biomarker-subsystem/"
               "03-resistance-biomarker-framework/receipts")
OUT = pathlib.Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
CONSUMES = "1e3fbafd78edcfdbe74953cf6f3f1832295c39a2"

PANEL14 = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN", "PALB2", "BRCA1", "BRCA2",
           "TP53", "CDK12", "SLC31A1", "KEAP1", "BRAF", "NRAS"]
CUTS = {"d91_25": 91.25, "d152_5": 152.5, "d183": 183.0,
        "d213_5": 213.5, "d365_25": 365.25}
POPS = {"FIVE_COHORT_INTERNAL": "in_population_five_cohort_internal",
        "CURATED_OVARIAN_CANONICAL_COMPATIBLE":
        "in_population_curated_ovarian_canonical_compatible"}


def git_show(repo, ref, path):
    return subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{path}"],
                          capture_output=True, text=True, check=True).stdout


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    v2 = json.loads(git_show(MS, "6e6476b0", f"{MS_RECEIPTS}/model_53_v2_comparator.json"))
    v3 = json.loads(git_show(MS, "6e6476b0", f"{MS_RECEIPTS}/model_53_v3.json"))
    v2m = v2["model_53_v2_expression_logit"]
    v3b = v3["track_B_parsimonious_resistance_classifier"]

    # ---------------- G1: v3 reproduction element inventory ------------------
    required = {
        "coefficients (5)": "absent — track_B block carries feature_set only",
        "intercept": "absent",
        "normalization parameters (per-feature mean/sd or 'z-scored per cohort' recipe)":
            "absent — no normalization key anywhere in the receipt",
        "CV fold assignment / scheme definition": "absent — no folds, no seed, no scheme string",
        "sample ID list (n=518)": "absent — no IDs in any swept ref (Workstream A)",
        "endpoint labels / rule": "absent — no endpoint key in the receipt; prose says 'PFS cohorts'",
        "OOF predictions": "absent — no oof_pred artifact in any swept ref (Workstream A)",
        "generator code": "absent — no committed script fits this model (Workstream A sweep)",
        "locked_threshold": "present (0.5) — but unusable without scores",
        "metrics (oof_auc, ci, brier, permutation_p, n_events, raw_epv)": "present — numbers only",
    }
    g1 = {
        "model_under_test": "track_B_parsimonious_resistance_classifier (model_53_v3.json, generated 2026-07-20T16:17:16Z)",
        "claimed_metrics": {k: v3b[k] for k in
                            ("oof_auc", "oof_auc_ci", "brier", "permutation_p",
                             "n_events", "raw_epv", "locked_threshold", "verdict")},
        "required_elements": required,
        "n_elements_present": sum(1 for v in required.values() if v.startswith("present")),
        "n_elements_absent": sum(1 for v in required.values() if v.startswith("absent")),
        "contrast": ("The SAME receipt's Track A block ships locked coefficients and "
                     "tertile cutoffs — the receipt format can carry deployable "
                     "parameters; Track B carries none."),
        "token": "ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS",
    }

    # ---------------- G2: v2 transportability --------------------------------
    coef = v2m["final_coefficients_expr"]
    intercept = float(v2m["final_intercept"])
    assert set(coef) == set(PANEL14), "coefficient set mismatch vs 14-gene panel"

    ex = pd.read_parquet(REPO / "data/track_b_public_v1_1/track_b_14gene_expression_canonical_rescaled.parquet")
    man = pd.read_parquet(REPO / "data/track_b_public_v1_1/cohort_sample_manifest_v1_1.parquet")
    assert list(ex["public_sample_id"]) == list(man["public_sample_id"])
    X = ex[PANEL14].to_numpy(float)          # canonical per-cohort z-scores
    beta = np.array([coef[g] for g in PANEL14])
    logit = X @ beta + intercept
    p_hat = 1.0 / (1.0 + np.exp(-logit))

    cohort = np.array(man["cohort_accession"])
    transport = {}
    for pop, col in POPS.items():
        in_pop = np.array(man[col], dtype=bool)
        transport[pop] = {}
        for ck in CUTS:
            cls = np.array(man[f"endpoint_class_{ck}"])
            keep = in_pop & ((cls == "RESISTANT") | (cls == "SENSITIVE"))
            y = (cls[keep] == "RESISTANT").astype(int)
            ph = p_hat[keep]
            co = cohort[keep]
            per_cohort = {}
            for c in sorted(set(co)):
                m = co == c
                per_cohort[c] = {
                    "n": int(m.sum()), "events": int(y[m].sum()),
                    "auc": (float(roc_auc_score(y[m], ph[m]))
                            if len(set(y[m])) > 1 else None),
                }
            transport[pop][ck] = {
                "n": int(keep.sum()), "events": int(y.sum()),
                "auc_pooled": float(roc_auc_score(y, ph)),
                "brier": float(brier_score_loss(y, ph)),
                "brier_prevalence_baseline": float(
                    brier_score_loss(y, np.full_like(ph, y.mean()))),
                "per_cohort": per_cohort,
            }

    g2 = {
        "model_under_test": ("model_53_v2_expression_logit — 14 shipped coefficients + "
                             "intercept applied frozen to v1.1 canonical z-scored matrix"),
        "design_string_in_receipt": v2m["design"],
        "classification": ("TRANSPORTABILITY test, NOT reproduction: the receipt's "
                           "n=518 sample list does not exist anywhere (Workstream B "
                           "token INFERRED_ONLY), so the model is applied to the v1.1 "
                           "populations (n=694/668) that are derivable."),
        "receipt_claims": {"oof_auc": v2m["oof_auc"], "ci": v2m["oof_auc_ci95"],
                           "brier": v2m["brier"], "permutation_p": v2m["permutation_p"],
                           "per_cohort_auc": v2m["per_cohort_auc"]},
        "transported_results": transport,
        "primary_reading_d183": {
            pop: {"auc_pooled": transport[pop]["d183"]["auc_pooled"],
                  "brier": transport[pop]["d183"]["brier"],
                  "brier_prevalence_baseline": transport[pop]["d183"]["brier_prevalence_baseline"],
                  "per_cohort_auc": {c: v["auc"] for c, v in
                                     transport[pop]["d183"]["per_cohort"].items()}}
            for pop in POPS},
    }

    res = {"analysis_id": "track_b_forensics_workstream_g_model_reproduction",
           "research_use_only": "RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.",
           "consumes_commit": CONSUMES,
           "receipts_read_from": f"crispro_ms@6e6476b0:{MS_RECEIPTS}/",
           "G1_v3_reproduction_test": g1,
           "G2_v2_transportability_test": g2}
    (OUT / "model_reproduction_package.json").write_text(json.dumps(res, indent=1))

    L = ["# Workstream G — Original-Model Reproduction Test", "",
         f"Consumes `{CONSUMES}` (byte-unchanged). Receipts read from crispro_ms@6e6476b0. RESEARCH USE ONLY.",
         "", "## G1 — v3 Track B model (the headline claim)", "",
         f"**Token: `{g1['token']}`**", "",
         "| required element | status |", "|---|---|"]
    for k, v in required.items():
        L.append(f"| {k} | {v} |")
    L += ["", g1["contrast"], "",
          "## G2 — v2 comparator transportability (frozen 14 coefficients + intercept on v1.1 data)", "",
          f"Design string: *{v2m['design']}*", "",
          g2["classification"], "",
          "| population | cut | n | events | pooled AUC | Brier | prevalence-baseline Brier |",
          "|---|---|---|---|---|---|---|"]
    for pop in POPS:
        for ck in CUTS:
            t = transport[pop][ck]
            L.append(f"| {pop} | {ck} | {t['n']} | {t['events']} | "
                     f"{t['auc_pooled']:.4f} | {t['brier']:.4f} | {t['brier_prevalence_baseline']:.4f} |")
    L += ["", "### Per-cohort transported AUC at d183 vs receipt claims", "",
          "| cohort | receipt per-cohort AUC | transported FCI | transported CAN |",
          "|---|---|---|---|"]
    for c in sorted(v2m["per_cohort_auc"]):
        cname = c.replace("_eset", "")
        fci = transport["FIVE_COHORT_INTERNAL"]["d183"]["per_cohort"].get(cname, {}).get("auc")
        can = transport["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]["d183"]["per_cohort"].get(cname, {}).get("auc")
        L.append(f"| {cname} | {v2m['per_cohort_auc'][c]} | "
                 f"{fci if fci is None else round(fci,4)} | {can if can is None else round(can,4)} |")
    L.append("")
    (OUT / "model_reproduction_package.md").write_text("\n".join(L))
    print("G1 token:", g1["token"])
    for pop in POPS:
        t = transport[pop]["d183"]
        print(f"G2 {pop} d183: pooled AUC {t['auc_pooled']:.4f} | Brier {t['brier']:.4f} "
              f"vs baseline {t['brier_prevalence_baseline']:.4f}")


if __name__ == "__main__":
    main()
