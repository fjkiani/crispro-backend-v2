"""Red-team defect probe.

Runs the exact eight inputs that were reproduced against the pre-correction
modules and prints observed-vs-required for each. Exit code 0 only if every
required condition holds. Not a pytest file: this is the standalone artifact
used to demonstrate the fix outside the test harness.
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List, Tuple

sys.path.insert(0, "/workspace/crispro-backend-v2")

from api.services.tmb_guard import (  # noqa: E402
    cap_biological_tmb as C,
    resolve_assay_provenance as R,
)

FAILURES: List[str] = []


def check(defect: str, label: str, got: Any, want: Any) -> None:
    ok = got == want
    if not ok:
        FAILURES.append("%s :: %s  got=%r want=%r" % (defect, label, got, want))
    print("  [%s] %-42s got=%-28r want=%r"
          % ("PASS" if ok else "FAIL", label, got, want))


def show(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


# ---------------------------------------------------------------- defect 1a
show("DEFECT 1a  R('FoundationOne CDx', metadata_is_guardant=True)\n"
     "  was: vendor=GUARDANT, specimen=PLASMA, IS_GUARDANT_PTMB=True "
     "(bare CDX token)")
r = R("FoundationOne CDx", metadata_is_guardant=True)
check("1a", "verdict", r["verdict"], "PROVENANCE_CONTRADICTION")
check("1a", "vendor", r["vendor"], None)
check("1a", "specimen", r["specimen"], "UNRESOLVED")
check("1a", "IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], None)
check("1a", "requires_adjudication", r["requires_adjudication"], True)
check("1a", "eligible_for_pooled_tmb", r["eligible_for_pooled_tmb"], False)
check("1a", "name_derived_vendor", r["name_derived_vendor"],
      "FOUNDATION_MEDICINE")
check("1a", "name_derived_specimen", r["name_derived_specimen"], "TISSUE")
check("1a", "metadata_derived_vendor", r["metadata_derived_vendor"],
      "GUARDANT")

# ---------------------------------------------------------------- defect 1b
show("DEFECT 1b  R('Guardant360')\n"
     "  was: specimen=PLASMA, IS_GUARDANT_PTMB=True, adjudication=False, "
     "eligible=True (bare 360 token)")
r = R("Guardant360")
check("1b", "vendor", r["vendor"], "GUARDANT")
check("1b", "product", r["product"], "UNRESOLVED")
check("1b", "specimen", r["specimen"], "UNRESOLVED")
check("1b", "reports_tmb", r["reports_tmb"], "UNRESOLVED")
check("1b", "IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], None)
check("1b", "requires_adjudication", r["requires_adjudication"], True)
check("1b", "eligible_for_pooled_tmb", r["eligible_for_pooled_tmb"], False)

show("DEFECT 1b control  R('GuardantOMNI') must still resolve PLASMA")
r = R("GuardantOMNI")
check("1b-ctl", "vendor", r["vendor"], "GUARDANT")
check("1b-ctl", "product", r["product"], "GuardantOMNI")
check("1b-ctl", "specimen", r["specimen"], "PLASMA")
check("1b-ctl", "IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], True)
check("1b-ctl", "eligible_for_pooled_tmb", r["eligible_for_pooled_tmb"], True)
check("1b-ctl", "tmb_measurand", r["tmb_measurand"], "bTMB_PLASMA")

# ----------------------------------------------------------------- defect 2
show("DEFECT 2  non-bool metadata_is_guardant\n"
     "  was: verdict=AGREE, pTMB=True, eligible=True (identity check `is "
     "False`)")
for bad in ("false", "true", "False", 0, 1, 0.0, 1.0):
    r = R("GuardantOMNI", metadata_is_guardant=bad)
    check("2", "verdict for %r" % (bad,), r["verdict"],
          "METADATA_TYPE_INVALID")
    check("2", "eligible for %r" % (bad,), r["eligible_for_pooled_tmb"], False)
for good in (True, False, None):
    r = R("GuardantOMNI", metadata_is_guardant=good)
    ok = r["verdict"] != "METADATA_TYPE_INVALID"
    check("2", "accepted for %r" % (good,), ok, True)

# ----------------------------------------------------------------- defect 3
show("DEFECT 3  tolerant specimen parsing\n"
     "  was: 'plasma EDTA' -> UNRESOLVED (exact-match-only)")
for text, want in (("plasma EDTA", "PLASMA"),
                   ("Plasma (Streck)", "PLASMA"),
                   ("whole blood", "PLASMA"),
                   ("FFPE block", "TISSUE"),
                   ("fresh frozen tissue", "TISSUE")):
    r = R("Guardant360", specimen_type=text)
    check("3", "specimen for %r" % text, r["specimen"], want)
r = R("Guardant360", specimen_type="xyzzy")
check("3", "specimen for 'xyzzy'", r["specimen"], "UNRESOLVED")
check("3", "adjudication for 'xyzzy'", r["requires_adjudication"], True)

# ----------------------------------------------------------------- defect 4
show("DEFECT 4  plasma vendor != TMB capability\n"
     "  was: Guardant Reveal -> PLASMA, pTMB=True, eligible=True")
r = R("Guardant Reveal")
check("4", "specimen", r["specimen"], "PLASMA")
check("4", "reports_tmb", r["reports_tmb"], "NO")
check("4", "IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], False)
check("4", "eligible_for_pooled_tmb", r["eligible_for_pooled_tmb"], False)
for name in ("Guardant360 CDx", "Guardant360 Response"):
    r = R(name)
    check("4", "%s reports_tmb" % name, r["reports_tmb"], "UNRESOLVED")
    check("4", "%s IS_GUARDANT_PTMB" % name, r["IS_GUARDANT_PTMB"], None)
    check("4", "%s eligible" % name, r["eligible_for_pooled_tmb"], False)

# ----------------------------------------------------------------- defect 5
show("DEFECT 5  panel_size_mb validation\n"
     "  was: '1.1' -> TypeError (500); -2/0/nan/inf silently ignored")
for bad in ("1.1", -2, 0, float("nan"), float("inf"), float("-inf"), True):
    try:
        g = C(10.0, panel_size_mb=bad)
    except Exception as exc:  # noqa: BLE001
        FAILURES.append("5 :: raised %s for panel_size_mb=%r" % (exc, bad))
        print("  [FAIL] panel_size_mb=%-8r raised %s" % (bad, exc))
        continue
    check("5", "flag for panel=%r" % (bad,), g["flag"], "PANEL_SIZE_INVALID")
    check("5", "excluded for panel=%r" % (bad,), g["excluded"], True)
    check("5", "reason present for panel=%r" % (bad,),
          g["panel_size_invalid_reason"] is not None, True)
g = C(0.3, panel_size_mb=1.1)
check("5", "valid panel still works", g["below_assay_resolution"], True)
check("5", "valid panel burden class", g["flag"], "TMB_LOW")

# ----------------------------------------------------------------- defect 6
show("DEFECT 6  overflow must not survive as a boostable number\n"
     "  was: strict_cap=True gave tmb_out=1000.0 which still clears tmb>=20")
g = C(1500.0)
check("6", "default flag", g["flag"],
      "MUTATIONAL_OVERFLOW_REQUIRES_ADJUDICATION")
check("6", "default tmb_out", g["tmb_out"], 1500.0)
check("6", "default capped", g["capped"], False)
check("6", "default excluded", g["excluded"], True)
g = C(1500.0, strict_cap=True)
check("6", "research flag", g["flag"], "MUTATIONAL_OVERFLOW_EXCLUDED")
check("6", "research tmb_out", g["tmb_out"], 1000.0)
check("6", "research tmb_original", g["tmb_original"], 1500.0)
check("6", "research capped", g["capped"], True)

# ----------------------------------------------------------------- defect 7
show("DEFECT 7  contradiction must not assert a canonical flag\n"
     "  was: contradiction recorded yet IS_GUARDANT_PTMB=True")
r = R("Guardant360 Liquid CDx", metadata_is_guardant=False)
check("7", "verdict", r["verdict"], "PROVENANCE_CONTRADICTION")
check("7", "IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], None)
check("7", "vendor", r["vendor"], None)
check("7", "name_derived_vendor", r["name_derived_vendor"], "GUARDANT")
check("7", "metadata_derived_vendor", r["metadata_derived_vendor"],
      "NOT_GUARDANT")
check("7", "requires_adjudication", r["requires_adjudication"], True)
check("7", "eligible_for_pooled_tmb", r["eligible_for_pooled_tmb"], False)

# ------------------------------------------------------- must-not-regress
show("MUST-NOT-REGRESS")
g = C(382.633)
check("MNR", "observed COADREAD max unchanged", g["tmb_out"], 382.633)
check("MNR", "not excluded", g["excluded"], False)
check("MNR", "flag", g["flag"], "ULTRAMUTATED_PLAUSIBLE")
for v in (99.999, 100.0, 100.001):
    check("MNR", "100 is descriptive, %r not excluded" % v,
          C(v)["excluded"], False)
check("MNR", "missing TMB is not zero", C(None)["tmb_out"], None)
check("MNR", "non-numeric TMB is not zero", C("high")["tmb_out"], None)
r = R("Guardant360 TissueNext")
check("MNR", "TissueNext specimen", r["specimen"], "TISSUE")
check("MNR", "TissueNext measurand", r["tmb_measurand"], "tTMB_TISSUE")
check("MNR", "TissueNext IS_GUARDANT_PTMB", r["IS_GUARDANT_PTMB"], False)
check("MNR", "TissueNext version collapse", r["product_version"], "AMBIGUOUS")

print("\n" + "=" * 78)
if FAILURES:
    print("FAILURES: %d" % len(FAILURES))
    for f in FAILURES:
        print("  " + f)
    sys.exit(1)
print("ALL DEFECT PROBES PASS")
sys.exit(0)
