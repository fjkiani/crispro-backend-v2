#!/usr/bin/env python3
"""Render specificity_evidence_grade.md — Workstream H human-readable companion.
Deterministic (no timestamps)."""
import json
import os

IN = os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out") + "/specificity_evidence_grade.json"
OUT = os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out") + "/specificity_evidence_grade.md"
POPS = ["FIVE_COHORT_INTERNAL", "CURATED_OVARIAN_CANONICAL_COMPATIBLE"]
SHORT = {"FIVE_COHORT_INTERNAL": "FCI", "CURATED_OVARIAN_CANONICAL_COMPATIBLE": "CAN"}


def f(x, nd=4):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


d = json.load(open(IN))
L = []
a = L.append
a("# Workstream H — biological specificity and evidence grade")
a("")
a(f"- consumes_commit: `{d['consumes_commit']}`")
a(f"- {d['research_use_only']}")
a(f"- estimator: {d['estimator']}")
a("")

a("## H1 — clinical baselines vs panel (d183, honest LOCO, event-weighted wmean AUC)")
a("")
a("| Arm | FCI | CAN |")
a("|---|---|---|")
h1 = d["H1_clinical_baseline_comparison_d183"]
arm_labels = {
    "clinical_core_stage_grade": "Clinical core (stage + grade)",
    "clinical_extended": "Clinical extended (+ debulking + age, missingness indicators)",
    "clinical_extended_no_indicators": "Clinical extended, no missingness indicators",
    "panel_only": "14-gene panel only",
    "panel_plus_clinical_core": "Panel + clinical core",
}
for arm, label in arm_labels.items():
    a(f"| {label} | {f(h1['FIVE_COHORT_INTERNAL']['arms'][arm]['within_cohort_auc_event_weighted_mean'])} "
      f"| {f(h1['CURATED_OVARIAN_CANONICAL_COMPATIBLE']['arms'][arm]['within_cohort_auc_event_weighted_mean'])} |")
a("")
pe = h1['FIVE_COHORT_INTERNAL']['arms']['clinical_extended']['within_cohort_auc_event_weighted_mean']
pn = h1['FIVE_COHORT_INTERNAL']['arms']['clinical_extended_no_indicators']['within_cohort_auc_event_weighted_mean']
po = h1['FIVE_COHORT_INTERNAL']['arms']['panel_only']['within_cohort_auc_event_weighted_mean']
a(f"**Finding.** A purely clinical model containing debulking and age ({f(pe)} FCI) "
  f"exceeds the 14-gene expression panel ({f(po)} FCI) under identical honest LOCO. "
  f"The no-indicators sensitivity arm ({f(pn)} FCI) shows the advantage is not an artifact "
  "of missingness indicators acting as cohort proxies. Stage + grade alone are near chance "
  "(stage is constant in 2/5 cohorts). Adding stage + grade to the panel does not improve it.")
a("")

a("## H2 — endpoint specificity (FCI, same 14-gene panel, same LOCO)")
a("")
a("| Label | n | events | wmean AUC | pooled AUC |")
a("|---|---|---|---|---|")
h2 = d["H2_endpoint_specificity_fci"]
for k, label in [("resistance_d183_reference", "Resistance window d183 (reference)"),
                 ("os_deceased", "OS (vital_status = deceased)"),
                 ("late_stage", "Late stage (summarystage)"),
                 ("high_grade", "High grade (summarygrade)")]:
    v = h2[k]
    a(f"| {label} | {v['n']} | {v['events']} | {f(v['within_cohort_auc_event_weighted_mean'])} | {f(v['pooled_across_folds'])} |")
a("")
ls = h2["late_stage"]["within_cohort_auc_event_weighted_mean"]
rr = h2["resistance_d183_reference"]["within_cohort_auc_event_weighted_mean"]
a(f"**Finding.** The panel predicts late stage ({f(ls)}) at least as strongly as the resistance "
  f"endpoint ({f(rr)}), and carries signal for OS and grade as well. The expression signal is "
  "substantially generic tumor-burden/prognosis signal, not resistance-specific biology. "
  "(Prevalences differ across labels, so AUCs are not on a common scale; the ordering is the "
  "informative part.)")
a("")

a("## H3 — per-gene direction consistency (FCI, d183, univariate within-cohort)")
a("")
a("| Gene | cohorts positive | concordant |")
a("|---|---|---|")
h3 = d["H3_per_gene_direction_consistency_fci_d183"]
for g, v in h3.items():
    a(f"| {g} | {v['n_cohorts_positive']}/{v['n_cohorts_evaluable']} | {v['sign_concordant']} |")
a("")
nc = sum(1 for v in h3.values() if v["sign_concordant"])
a(f"Only {nc}/14 genes are sign-concordant across all five cohorts "
  "(NF1 positive everywhere; KEAP1 negative everywhere). Workstream C showed fold-selection "
  "is unstable (each LOCO fold selects a different 5-set). Per-gene biology is heterogeneous "
  "across cohorts; expression proxies (e.g. KRAS expression for KRAS mutation, CCNE1 expression "
  "for CCNE1 amplification) are not validated against genotype in these data.")
a("")

a("## H4 — six-level evidence grade")
a("")
h4 = d["H4_evidence_grade"]
a("| Level | Gate |")
a("|---|---|")
for k, v in h4["rubric"].items():
    a(f"| {k} | {v} |")
a("")
oc = h4["original_claim_518_52"]
a(f"### Original claim (518 samples / 52 events / AUC 0.6438 / Brier 0.22715 / p 0.004975): **{oc['grade']}**")
a("")
a(oc["justification"])
a("")
sc = h4["strongest_supportable_claim"]
a(f"### Strongest supportable claim ({sc['candidate']}): **{sc['grade']}**")
a("")
a(sc["justification"])
a("")
open(OUT, "w").write("\n".join(L) + "\n")
print(f"wrote {OUT} ({len(L)} lines)")
