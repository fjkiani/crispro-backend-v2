"""IO refusal probe.

Proves, through the real TumorContext -> apply_io_boost path, that:
  * an overflow TMB cannot buy a boost,
  * a provenance contradiction cannot buy a boost,
  * unresolved provenance cannot buy a boost,
  * an independently valid MSI-H still can, in every one of those cases.

Standalone artifact; the same matrix is asserted in the pytest suite.
"""
from __future__ import annotations

import sys

sys.path.insert(0, "/workspace/crispro-backend-v2")

from api.schemas.tumor_context import TumorContext  # noqa: E402
from api.services.efficacy_orchestrator.io_pathway_gates import (  # noqa: E402
    apply_io_boost,
)

FAILURES = []


def ctx(**kw):
    base = dict(level="L1", completeness_score=0.5)
    base.update(kw)
    return TumorContext(**base).model_dump()


def row(label, c, want_boost, want_source, want_status, want_reason):
    boost, r = apply_io_boost(c)
    got = (round(boost, 4), r["io_boost_source"], r["tmb_signal_status"],
           r["tmb_withheld_reason"])
    want = (round(want_boost, 4), want_source, want_status, want_reason)
    ok = got == want
    if not ok:
        FAILURES.append("%s got=%r want=%r" % (label, got, want))
    print("  [%s] %-52s boost=%-5s source=%-10s status=%-9s reason=%s"
          % ("PASS" if ok else "FAIL", label, got[0], got[1], got[2], got[3]))
    return r


print("=" * 100)
print("A. OVERFLOW TMB CANNOT BOOST  (defect 6 end to end)")
print("=" * 100)
for v in (1500.0, 5000.0):
    c = ctx(tmb=v)
    assert c["tmb"] == v, "value must survive the schema unchanged"
    row("tmb=%s, no other biomarker" % v, c, 1.0, "NONE", "WITHHELD",
        "TMB_GUARD_EXCLUDED")

print("\n" + "=" * 100)
print("B. MATCHED POSITIVE CONTROL: the refusal is targeted, not a blanket kill")
print("=" * 100)
for v in (1500.0, 5000.0):
    c = ctx(tmb=v, msi_status="MSI-H")
    r = row("tmb=%s + MSI-H" % v, c, 1.30, "MSI_H", "WITHHELD",
            "TMB_GUARD_EXCLUDED")
    if r["independent_msi_status"] != "MSI_H":
        FAILURES.append("independent_msi_status not MSI_H for tmb=%s" % v)

print("\n" + "=" * 100)
print("C. PROVENANCE CONTRADICTION CANNOT BOOST, MSI-H STILL CAN")
print("=" * 100)
c = ctx(tmb=45.0, assay_name="FoundationOne CDx", metadata_is_guardant=True)
row("TMB 45 + FoundationOne CDx + metadata_is_guardant=True", c,
    1.0, "NONE", "WITHHELD", "PROVENANCE_REQUIRES_ADJUDICATION")
c = ctx(tmb=45.0, assay_name="FoundationOne CDx", metadata_is_guardant=True,
        msi_status="MSI-H")
row("  same + MSI-H", c, 1.30, "MSI_H", "WITHHELD",
    "PROVENANCE_REQUIRES_ADJUDICATION")

print("\n" + "=" * 100)
print("D. UNRESOLVED PROVENANCE CANNOT BOOST, MSI-H STILL CAN")
print("=" * 100)
c = ctx(tmb=45.0, assay_name="Guardant360")
row("TMB 45 + bare Guardant360", c, 1.0, "NONE", "WITHHELD",
    "PROVENANCE_REQUIRES_ADJUDICATION")
c = ctx(tmb=45.0, assay_name="Guardant360", msi_status="MSI-H")
row("  same + MSI-H", c, 1.30, "MSI_H", "WITHHELD",
    "PROVENANCE_REQUIRES_ADJUDICATION")
c = ctx(tmb=45.0, assay_name="Guardant Reveal")
row("TMB 45 + Guardant Reveal (no TMB output)", c, 1.0, "NONE", "WITHHELD",
    "NOT_ELIGIBLE_FOR_POOLED_TMB")

print("\n" + "=" * 100)
print("E. LOCKED PRECEDENCE AMONG VALID CANDIDATES IS UNCHANGED")
print("=" * 100)
row("valid TMB 45 + MSI-H -> TMB wins at 1.35", ctx(tmb=45.0, msi_status="MSI-H"),
    1.35, "TMB", "VALID", None)
row("valid TMB 45 alone", ctx(tmb=45.0), 1.35, "TMB", "VALID", None)
row("valid TMB 12 alone", ctx(tmb=12.0), 1.25, "TMB", "VALID", None)
row("valid TMB 5 + MSI-H -> MSI wins at 1.30", ctx(tmb=5.0, msi_status="MSI-H"),
    1.30, "MSI_H", "VALID", None)
row("valid TMB 382.633 (COADREAD max) alone", ctx(tmb=382.633),
    1.35, "TMB", "VALID", None)
row("MSS + valid TMB 5 -> no boost", ctx(tmb=5.0, msi_status="MSS"),
    1.0, "NONE", "VALID", None)
row("absent TMB, MSI-H", ctx(msi_status="MSI-H"), 1.30, "MSI_H", "ABSENT", None)
row("absent everything", ctx(), 1.0, "NONE", "ABSENT", None)

print("\n" + "=" * 100)
print("F. RAW DICT (never went through TumorContext) IS GUARDED INLINE")
print("=" * 100)
row("raw dict tmb=5000", {"tmb": 5000.0, "msi_status": None},
    1.0, "NONE", "WITHHELD", "TMB_GUARD_EXCLUDED")
row("raw dict tmb=5000 + MSI-H", {"tmb": 5000.0, "msi_status": "MSI-H"},
    1.30, "MSI_H", "WITHHELD", "TMB_GUARD_EXCLUDED")
row("raw dict tmb=25 still boosts", {"tmb": 25.0, "msi_status": None},
    1.35, "TMB", "VALID", None)
row("raw dict tmb='high' does not raise", {"tmb": "high", "msi_status": None},
    1.0, "NONE", "WITHHELD", "TMB_NON_NUMERIC")

print("\n" + "=" * 100)
print("G. HYPERMUTATOR FLAG EXTENDED TO WITHHELD, STILL GRANTS NO BOOST")
print("=" * 100)
b, r = apply_io_boost({"tmb": 5000.0, "msi_status": None,
                       "mutations": [{"gene": "POLE"}]})
ok = (b == 1.0 and r["gate"] == "IO_HYPERMUTATOR_FLAG"
      and r["action"] == "MEASURE_TMB_MSI" and r["io_boost_source"] == "NONE")
if not ok:
    FAILURES.append("hypermutator-on-withheld: %r %r" % (b, r.get("gate")))
print("  [%s] withheld TMB + POLE -> boost=%s gate=%s action=%s"
      % ("PASS" if ok else "FAIL", b, r.get("gate"), r.get("action")))

print("\n" + "=" * 100)
if FAILURES:
    print("FAILURES: %d" % len(FAILURES))
    for f in FAILURES:
        print("  " + f)
    sys.exit(1)
print("ALL IO REFUSAL PROBES PASS")
sys.exit(0)
