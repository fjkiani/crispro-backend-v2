#!/usr/bin/env python3
"""Executable acceptance evidence for the research shadow integration.

Runs the live ``ResistanceProphetService.predict_resistance`` path twice - flag off
and flag on - and proves four things:

1. Every protected clinical field is byte-identical between the two runs.
2. The whole payload is identical apart from the additive ``research_shadow`` block
   and the wall-clock provenance timestamp.
3. Track B fails closed (no invented coefficients) while S3 evaluates.
4. The S3 axis direction is protective: the resistance-oriented ranking falls as s3
   rises, and absolute risk is never emitted.

RESEARCH USE ONLY. Nothing here authorises clinical decision use.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import sys

REPO = os.path.dirname(os.path.abspath(__file__)).split("/api/services")[0]
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from api.services.resistance_prophet.research import gates as gates_mod  # noqa: E402
from api.services.resistance_prophet.research import shadow as shadow_mod  # noqa: E402
from api.services.resistance_prophet_service import (  # noqa: E402
    ResistanceProphetService,
)

EXPRESSION = {"MFAP4": 1.2, "KRAS": 0.4, "CCNE1": 2.1, "NF1": -0.3, "PTEN": -1.1}

# Median s3 of the resistant group in the BriTROC labelled subset (n=67).
S3_RESISTANT_MEDIAN = {
    "input_schema_version": "s3_precomputed_input.v1",
    "checksum_version": "sha256.v1",
    "sample_id": "BRITROC_DEMO_R",
    "value": 0.0243531972097147,
    "units": "exposure_fraction",
    "specimen_timing": "diagnosis",
    "calculation_method": "macintyre_2018_cn_signature_exposure.v1",
    "source_artifact_sha256": "c4cfba4a8796af51" + "0" * 48,
}

# Median s3 of the sensitive group, same provenance.
S3_SENSITIVE_MEDIAN = dict(
    S3_RESISTANT_MEDIAN, sample_id="BRITROC_DEMO_S", value=0.1765128612447275
)

PROTECTED = [
    "resistance_probability",
    "probability",
    "confidence",
    "risk_level",
    "signals",
    "signals_detected",
    "recommended_actions",
    "actions",
    "treatment_ranking",
    "eligibility",
    "kill_chain",
    "resistance_detected",
    "primary_mechanism",
    "escape_routes",
    "timing",
    "predicted_progression_months",
    "evidence",
    "provenance",
    "mrd",
]

CASE = dict(
    patient_id="DEMO_OV_001",
    disease_type="ovarian_cancer",
    treatment_history=[{"drug_class": "platinum", "response": "partial_response"}],
    current_sae_features={},
    baseline_sae_features={},
    current_drug_class="platinum",
)


def _run(expression=None, precomputed_s3=None):
    svc = ResistanceProphetService()
    return asyncio.run(
        svc.predict_resistance(
            **CASE, expression_features=expression, precomputed_s3=precomputed_s3
        )
    )


def _strip(payload):
    d = copy.deepcopy(payload)
    d.pop("research_shadow", None)
    if isinstance(d.get("provenance"), dict):
        d["provenance"].pop("timestamp", None)
    return d


def _diff_protected(a, b):
    return [
        k
        for k in PROTECTED
        if json.dumps(a.get(k), sort_keys=True, default=str)
        != json.dumps(b.get(k), sort_keys=True, default=str)
    ]


def main() -> int:
    failures = []

    os.environ.pop(shadow_mod.FLAG_NAME, None)
    off = _run(expression=EXPRESSION, precomputed_s3=S3_RESISTANT_MEDIAN)

    os.environ[shadow_mod.FLAG_NAME] = "true"
    on = _run(expression=EXPRESSION, precomputed_s3=S3_RESISTANT_MEDIAN)
    on_sens = _run(expression=EXPRESSION, precomputed_s3=S3_SENSITIVE_MEDIAN)
    os.environ.pop(shadow_mod.FLAG_NAME, None)

    print("=" * 78)
    print("1. FLAG DEFAULT-OFF BEHAVIOUR")
    print("=" * 78)
    print("flag present in env:", shadow_mod.FLAG_NAME in os.environ)
    print("off.research_shadow.status :", off["research_shadow"]["status"])
    print("off.research_shadow.models :", off["research_shadow"]["models"])
    if off["research_shadow"]["status"] != "DISABLED_BY_DEFAULT":
        failures.append("flag not default-off")
    if off["research_shadow"]["models"] != {}:
        failures.append("models computed while disabled")

    print()
    print("=" * 78)
    print("2. ROUTING INVARIANCE (the load-bearing claim)")
    print("=" * 78)
    prot = _diff_protected(_strip(off), _strip(on))
    print("protected clinical fields compared :", len(PROTECTED))
    print("protected fields that differ       :", prot or "NONE")
    if prot:
        failures.append("protected field drift: %r" % (prot,))

    full = _strip(off) == _strip(on)
    print("full payload identical excluding research_shadow + timestamp :", full)
    if not full:
        a, b = _strip(off), _strip(on)
        for k in sorted(set(a) | set(b)):
            if json.dumps(a.get(k), sort_keys=True, default=str) != json.dumps(
                b.get(k), sort_keys=True, default=str
            ):
                print("   DIFFERS:", k)
        failures.append("full payload drift")

    # The structural assertion itself must fire on a forged block.
    try:
        shadow_mod.assert_no_routing_influence(off, dict(on, risk_level="FORGED"))
        failures.append("assert_no_routing_influence did not fire")
        print("routing assertion fires on forged field : NO  <-- FAILURE")
    except AssertionError as exc:
        print("routing assertion fires on forged field : YES ->", str(exc)[:70])

    print()
    print("=" * 78)
    print("3. TRACK B FAILS CLOSED (no invented coefficients)")
    print("=" * 78)
    tb = on["research_shadow"]["models"]["track_b_v3"]
    for k in (
        "status",
        "missing_parameters",
        "discrimination_score",
        "research_probability",
        "threshold_result",
        "evidence_grade",
        "calibration_status",
        "feature_selection_audit",
        "frozen_research_threshold",
        "influences_routing",
    ):
        print("   %-26s %r" % (k, tb.get(k)))
    if tb["status"] != "NOT_EVALUABLE_ARTIFACT_INCOMPLETE":
        failures.append("track_b did not fail closed")
    if tb["influences_routing"] is not False:
        failures.append("track_b claims routing influence")

    print()
    print("=" * 78)
    print("4. S3 RESEARCH STRATIFICATION + PROTECTIVE DIRECTION")
    print("=" * 78)
    s3r = on["research_shadow"]["models"]["s3_resistance_oriented"]
    s3s = on_sens["research_shadow"]["models"]["s3_resistance_oriented"]
    for k in (
        "status",
        "raw_s3",
        "raw_s3_z",
        "raw_axis_direction",
        "resistance_oriented_score",
        "resistance_oriented_score_kind",
        "research_stratum",
        "absolute_risk",
        "out_of_distribution",
        "intended_use",
        "influences_routing",
    ):
        print("   %-32s %r" % (k, s3r.get(k)))
    print()
    print("   low s3  %.10f -> %s  score %.6f" % (
        s3r["raw_s3"], s3r["research_stratum"], s3r["resistance_oriented_score"]))
    print("   high s3 %.10f -> %s  score %.6f" % (
        s3s["raw_s3"], s3s["research_stratum"], s3s["resistance_oriented_score"]))
    if not s3r["resistance_oriented_score"] > s3s["resistance_oriented_score"]:
        failures.append("axis direction inverted")
    if s3r["absolute_risk"] is not None or s3s["absolute_risk"] is not None:
        failures.append("absolute risk emitted")

    print()
    print("=" * 78)
    print("5. PRESERVED INVARIANTS")
    print("=" * 78)
    mrd = on["provenance"]["mrd_contribution_to_probability"]
    print("   mrd_contribution_to_probability :", repr(mrd))
    print("   ctdna_status                    :", on["provenance"].get("ctdna_status"))
    print("   legacy_compatibility.label      :", on["legacy_compatibility"]["label"])
    print("   legacy probability preserved    :",
          on["legacy_compatibility"]["probability"] == off.get("probability"))
    if mrd != 0.0:
        failures.append("mrd contribution not exactly 0.0")

    print()
    print("=" * 78)
    print("6. EVIDENCE GATES (must not disable shadow)")
    print("=" * 78)
    rep = gates_mod.gate_report()
    for g in rep["gates"]:
        print("   %-58s %-16s shadow_off=%s"
              % (g["gate_id"], g["state"], g["disables_shadow"]))
    print("   n_gates=%d any_disables_shadow=%s"
          % (rep["n_gates"], rep["any_disables_shadow"]))
    if rep["any_disables_shadow"]:
        failures.append("a gate disables the shadow path")

    print()
    print("=" * 78)
    if failures:
        print("VERIFICATION FAILED:")
        for f in failures:
            print("  -", f)
        return 1
    print("ALL SHADOW INTEGRATION ACCEPTANCE CHECKS PASSED")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
