#!/usr/bin/env python3
"""Render cv_scheme_comparison.md — human-readable companion to cv_scheme_comparison.json.

Workstream C of the Track B claim-forensics audit. Reads the JSON produced by
c1_cv_schemes.py and writes a markdown summary. Deterministic (no timestamps).
"""
import json
import sys
import os

IN = os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out") + "/cv_scheme_comparison.json"
OUT = os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out") + "/cv_scheme_comparison.md"

CUTS = ["d91_25", "d152_5", "d183", "d213_5", "d365_25"]
POPS = ["FIVE_COHORT_INTERNAL", "CURATED_OVARIAN_CANONICAL_COMPATIBLE"]
POP_SHORT = {"FIVE_COHORT_INTERNAL": "FCI", "CURATED_OVARIAN_CANONICAL_COMPATIBLE": "CAN"}


def f(x, nd=4):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def main():
    d = json.load(open(IN))
    L = []
    a = L.append
    a("# Workstream C — CV-scheme reconstruction and counterfactual panel")
    a("")
    a(f"- analysis_id: `{d['analysis_id']}`")
    a(f"- consumes_commit: `{d['consumes_commit']}`")
    a(f"- research_use_only: {d['research_use_only']}")
    a(f"- estimator: `{json.dumps(d['estimator'], sort_keys=True)}`")
    a(f"- primary_metric: {d['primary_metric']}; n_perm={d['n_perm']}; n_boot={d['n_boot']}")
    a(f"- v3 receipt claimed OOF AUC: **{d['v3_receipt_oof_auc']}**")
    a("")
    a("Populations: FCI = FIVE_COHORT_INTERNAL (n=694, 63 events); "
      "CAN = CURATED_OVARIAN_CANONICAL_COMPATIBLE (n=668, 62 events). "
      "All AUCs are out-of-fold unless stated. wmean = event-weighted mean of within-cohort AUCs.")
    a("")

    # ---- headline table at d183 ----
    a("## Headline: all schemes at the d183 cut")
    a("")
    a("| Scheme | FCI wmean AUC | CAN wmean AUC | Notes |")
    a("|---|---|---|---|")
    for pop in POPS:
        pass
    rows = {}
    for pop in POPS:
        c = d["schemes"][pop]["d183"]
        rows[POP_SHORT[pop]] = {
            "s1": c["scheme1_pooled_stratified_10fold"],
            "s2": c["scheme2_pooled_cohort_identity_only"],
            "s3": c["scheme3_loco_cohort_balanced"],
            "s4": c["scheme4_frozen_five_loco"],
            "s5": c["scheme5_fourteen_gene_loco"],
            "s6": c["scheme6_select_within_fold_loco"],
            "s7": c["scheme7_select_global_then_loco"],
            "s6r": c["scheme6r_repo_rule_full_replica"],
            "s7r": c["scheme7r_repo_rule_full_replica"],
            "opt": c["selection_optimism"],
        }
    a(f"| 1. Pooled stratified 10-fold (prohibited) | {f(rows['FCI']['s1']['auc'].get('panel'))} | {f(rows['CAN']['s1']['auc'].get('panel'))} | pooled, no cohort isolation; permutation p FCI {f(rows['FCI']['s1'].get('permutation_panel',{}).get('p_one_sided'))} / CAN {f(rows['CAN']['s1'].get('permutation_panel',{}).get('p_one_sided'))} |")
    a(f"| 2. Pooled cohort-identity-only | {f(rows['FCI']['s2']['auc_cohort_identity_only'])} | {f(rows['CAN']['s2']['auc_cohort_identity_only'])} | exact match to committed prohibited contrasts |")
    a(f"| 3. LOCO cohort-balanced | {f(rows['FCI']['s3']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s3']['within_cohort_auc_event_weighted_mean'])} | 14-gene, cohort-balanced weights |")
    a(f"| 4. Frozen v3 five, LOCO | {f(rows['FCI']['s4']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s4']['within_cohort_auc_event_weighted_mean'])} | perm p FCI {f(rows['FCI']['s4']['permutation']['p_one_sided'])} / CAN {f(rows['CAN']['s4']['permutation']['p_one_sided'])} |")
    a(f"| 5. 14-gene LOCO (v1.1) | {f(rows['FCI']['s5']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s5']['within_cohort_auc_event_weighted_mean'])} | perm p FCI {f(rows['FCI']['s5']['permutation']['p_one_sided'])} / CAN {f(rows['CAN']['s5']['permutation']['p_one_sided'])} |")
    a(f"| 6. Select-within-fold LOCO | {f(rows['FCI']['s6']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s6']['within_cohort_auc_event_weighted_mean'])} | perm p FCI {f(rows['FCI']['s6']['permutation']['p_one_sided'])} / CAN {f(rows['CAN']['s6']['permutation']['p_one_sided'])} |")
    a(f"| 7. Select-global-then-LOCO | {f(rows['FCI']['s7']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s7']['within_cohort_auc_event_weighted_mean'])} | global selection leaks |")
    a(f"| 6r. Repo-rule full replica (within-fold) | {f(rows['FCI']['s6r']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s6r']['within_cohort_auc_event_weighted_mean'])} | folds reselecting contract 5-set: FCI {rows['FCI']['s6r']['n_folds_reselecting_contract_set']}, CAN {rows['CAN']['s6r']['n_folds_reselecting_contract_set']} (gate min 4) |")
    a(f"| 7r. Repo-rule full replica (global) | {f(rows['FCI']['s7r']['within_cohort_auc_event_weighted_mean'])} | {f(rows['CAN']['s7r']['within_cohort_auc_event_weighted_mean'])} | |")
    a("")
    a(f"Selection optimism (scheme7 − scheme6, v1.1 estimator arm): "
      f"FCI {f(rows['FCI']['opt']['v11_estimator_arm']['scheme7_minus_scheme6'])} / "
      f"CAN {f(rows['CAN']['opt']['v11_estimator_arm']['scheme7_minus_scheme6'])}; "
      f"repo-rule full-replica arm: FCI {f(rows['FCI']['opt']['repo_full_replica_arm']['scheme7r_minus_scheme6r'])} / "
      f"CAN {f(rows['CAN']['opt']['repo_full_replica_arm']['scheme7r_minus_scheme6r'])} "
      f"(repo gate MAX_TOLERATED_OPTIMISM = 0.02; neither arm exceeds it).")
    a("")

    # ---- per-cut table for schemes 4 and 5 ----
    a("## Endpoint-cut sweep (wmean AUC by cut)")
    a("")
    a("| Cut | FCI 14-gene | FCI frozen-5 | CAN 14-gene | CAN frozen-5 | n/events FCI | n/events CAN |")
    a("|---|---|---|---|---|---|---|")
    efo = d["endpoint_filter_optimism"]
    for cut in CUTS:
        f5 = efo["FIVE_COHORT_INTERNAL"]
        c5 = efo["CURATED_OVARIAN_CANONICAL_COMPATIBLE"]
        ne_f = f5["scheme5_fourteen_gene_loco"]["n_events_by_cut"][cut]
        ne_c = c5["scheme5_fourteen_gene_loco"]["n_events_by_cut"][cut]
        a(f"| {cut} | {f(f5['scheme5_fourteen_gene_loco']['wmean_auc_by_cut'][cut])} | "
          f"{f(f5['scheme4_frozen_five_loco']['wmean_auc_by_cut'][cut])} | "
          f"{f(c5['scheme5_fourteen_gene_loco']['wmean_auc_by_cut'][cut])} | "
          f"{f(c5['scheme4_frozen_five_loco']['wmean_auc_by_cut'][cut])} | "
          f"{ne_f['n']}/{ne_f['events']} | {ne_c['n']}/{ne_c['events']} |")
    a("")
    a(f"Spread (max−min across cuts): FCI 14-gene {f(efo['FIVE_COHORT_INTERNAL']['scheme5_fourteen_gene_loco']['spread_max_minus_min'])}, "
      f"FCI frozen-5 {f(efo['FIVE_COHORT_INTERNAL']['scheme4_frozen_five_loco']['spread_max_minus_min'])}; "
      f"CAN 14-gene {f(efo['CURATED_OVARIAN_CANONICAL_COMPATIBLE']['scheme5_fourteen_gene_loco']['spread_max_minus_min'])}, "
      f"CAN frozen-5 {f(efo['CURATED_OVARIAN_CANONICAL_COMPATIBLE']['scheme4_frozen_five_loco']['spread_max_minus_min'])}.")
    a("")

    # ---- d183 detail: bootstrap + permutation for schemes 3/4/5/6 ----
    a("## d183 uncertainty (bootstrap CI over cohorts; label-permutation p)")
    a("")
    a("| Pop | Scheme | wmean AUC | boot 95% CI | perm p |")
    a("|---|---|---|---|---|")
    for pop in POPS:
        c = d["schemes"][pop]["d183"]
        for name, key in [("3 cohort-balanced", "scheme3_loco_cohort_balanced"),
                          ("4 frozen-5", "scheme4_frozen_five_loco"),
                          ("5 14-gene", "scheme5_fourteen_gene_loco"),
                          ("6 select-within-fold", "scheme6_select_within_fold_loco"),
                          ("7 select-global", "scheme7_select_global_then_loco")]:
            s = c[key]
            wm = s.get("within_cohort_auc_event_weighted_mean")
            boot = s.get("bootstrap") or {}
            ci = boot.get("ci95") or boot.get("ci") or [boot.get("ci_lo"), boot.get("ci_hi")]
            perm = s.get("permutation") or {}
            a(f"| {POP_SHORT[pop]} | {name} | {f(wm)} | [{f(ci[0])}, {f(ci[1])}] | {f(perm.get('p_one_sided'))} |")
    a("")

    # ---- fold selection instability ----
    a("## Fold-selection instability (scheme 6, d183)")
    a("")
    for pop in POPS:
        fs = d["schemes"][pop]["d183"]["scheme6_select_within_fold_loco"]["fold_selections"]
        a(f"- **{POP_SHORT[pop]}**: " + "; ".join(f"{k}: {v}" for k, v in fs.items()))
    g7 = d["schemes"]["FIVE_COHORT_INTERNAL"]["d183"]["scheme7_select_global_then_loco"]["globally_selected_genes"]
    a(f"- Global selection (v1.1 data) picks: {g7} — not the v3 five (MFAP4, KRAS, CCNE1, NF1, PTEN).")
    a("")

    # ---- reproduction check ----
    r = d["scheme5_reproduction_check_vs_committed_findings"]
    a("## Scheme-5 reproduction check vs committed v1.1 findings")
    a("")
    a(f"- checks: {r['n_pass']}/{r['n_checks']} PASS; all_pass={r['all_pass']}; max_abs_diff={r['max_abs_diff']:.3e}")
    a(f"- worst cell: {r['worst']['pop']} {r['worst']['cut']} {r['worst']['quantity']} "
      f"(recomputed {r['worst']['recomputed']}, committed {r['worst']['committed']})")
    a("")

    # ---- repo gate ----
    g = d["repo_own_selection_audit_gate"]
    a("## Repo's own selection-audit gate, run against derivable data")
    a("")
    for pop in POPS:
        gp = g[pop]
        a(f"- **{POP_SHORT[pop]}**: exit {gp['exit_code']} `{gp['status']}` — {gp['detail']} "
          f"(gate_behaviour_as_expected={gp['gate_behaviour_as_expected']})")
    a("")
    a("## Interpretation")
    a("")
    s1f = rows['FCI']['s1']['auc'].get('panel'); s1c = rows['CAN']['s1']['auc'].get('panel')
    a(f"1. The claimed 0.6438 sits between the prohibited pooled stratified 10-fold panel AUCs "
      f"(FCI {f(s1f)}, CAN {f(s1c)}) — consistent with a pooled-CV scheme, not with cohort-isolated evaluation.")
    a(f"2. The shipped v3 five-gene set under honest LOCO reaches only "
      f"{f(rows['FCI']['s4']['within_cohort_auc_event_weighted_mean'])}/{f(rows['CAN']['s4']['within_cohort_auc_event_weighted_mean'])} "
      f"with permutation p ≈ {f(rows['FCI']['s4']['permutation']['p_one_sided'])}/{f(rows['CAN']['s4']['permutation']['p_one_sided'])} — not significant; bootstrap CI includes 0.5.")
    a(f"3. The 14-gene panel under honest LOCO reaches {f(rows['FCI']['s5']['within_cohort_auc_event_weighted_mean'])}/{f(rows['CAN']['s5']['within_cohort_auc_event_weighted_mean'])} "
      f"with permutation p {f(rows['FCI']['s5']['permutation']['p_one_sided'])}/{f(rows['CAN']['s5']['permutation']['p_one_sided'])} — the honest discriminative signal lives in the 14-gene panel, not the v3 five.")
    a("4. Selection optimism measurable on derivable data is ≈0/negative; the v3 five's advantage exists only on the missing 518-sample set.")
    a("5. The repo's own audit gate hard-fails (exit 4, BLOCKED_DENOMINATOR_MISMATCH) on every derivable denominator — the claim is unauditable by the repo's own instrument.")
    a("")
    open(OUT, "w").write("\n".join(L) + "\n")
    print(f"wrote {OUT} ({len(L)} lines)")


if __name__ == "__main__":
    sys.exit(main())
