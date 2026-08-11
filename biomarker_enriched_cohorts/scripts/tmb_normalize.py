"""Deterministic TMB plausibility guard.

WHY THIS IS NOT A 100 mut/Mb CAP
--------------------------------
A hard ceiling at 100 mut/Mb was requested on the grounds that higher values
are "physically impossible". Measured against the two enriched cohort files
committed to this repository:

    coadread_tcga_pan_can_atlas_2018_enriched_v1.json   n=534 with TMB
        median 3.500   max 382.633 mut/Mb
        > 100 mut/Mb : n=14  (2.6217%)   of which MSS n=9, MSI-H n=5
        > 1000 mut/Mb: n=0

    ucec_tcga_pan_can_atlas_2018_enriched_v1.json       n=517 with TMB
        median 2.567   max 861.867 mut/Mb
        > 100 mut/Mb : n=49  (9.4778%)   of which MSS n=27, MSI-H n=22
        > 1000 mut/Mb: n=0

Capping at 100 would silently truncate 63 of 1051 samples, and 36 of those 63
are MSS. In colorectal cancer the MSS ultramutated phenotype is driven by POLE
exonuclease-domain (proofreading) mutations, which produce TMB commonly above
100 mut/Mb, are mismatch-repair proficient, and carry a high anti-PD-1 response
rate precisely because of that burden. Capping at 100 therefore does not remove
artefacts; it deletes the MSS hypermutator tail, which is the single subgroup
where TMB carries treatment-relevant information in an MSS-anchored programme.

Note also that the two thresholds proposed are not interchangeable: 100 mut/Mb
excludes 63 of these samples, while 0.1% of sequenced base pairs is 1000 mut/Mb
and excludes 0. They differ by an order of magnitude and by 63 samples.

WHAT THIS MODULE DOES INSTEAD
-----------------------------
Three bounds, kept distinct because they are three different claims:

  1. PHYSICAL          a sample cannot carry more mutations than it has
                       callable bases, so the physical ceiling is 1e6 mut/Mb.
                       Anything at or above it is arithmetically impossible.
  2. PLAUSIBILITY      1000 mut/Mb. No sample in either committed cohort
                       reaches it, and it is the same number the 0.1%-of-bases
                       rule implies. Values above it are flagged
                       MUTATIONAL_OVERFLOW_EXCLUDED.
  3. LABEL             10 and 100 mut/Mb are descriptive boundaries only
                       (HYPERMUTATED, ULTRAMUTATED_PLAUSIBLE). They never
                       exclude and never modify the value. 10 is the boundary
                       the existing threshold sweep in this repository already
                       uses, so the labels stay consistent with it.

The function is pure and deterministic: no I/O, no randomness, no clock, no
global state. Identical input gives identical output.

It flags. It does not silently cap. strict_cap defaults to False; when it is
turned on the original value is retained in the record and capped=True, so a
cap can never become invisible downstream.

KNOWN LIMIT OF THE UNIT-CONFUSION CHECK
---------------------------------------
A raw mutation count passed where a density was expected is only detectable
when the count happens to exceed the plausibility bound. A count of 400
mutations on a 40 Mb exome is a true TMB of 10 mut/Mb, but arrives as the
number 400, which is inside the plausible range and will be labelled
ULTRAMUTATED_PLAUSIBLE. No threshold rule can catch that; it requires the
caller to pass panel_size_mb and the units to be declared upstream. The check
here is a partial net, not a guarantee.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional

__all__ = [
    "cap_biological_tmb",
    "PHYSICAL_CEILING_MUT_PER_MB",
    "PLAUSIBLE_MAX_MUT_PER_MB",
    "ULTRAMUTATED_MIN_MUT_PER_MB",
    "HYPERMUTATED_MIN_MUT_PER_MB",
]

# ---------------------------------------------------------------- thresholds
# One mutation per callable base. Arithmetic, not biological.
PHYSICAL_CEILING_MUT_PER_MB: float = 1.0e6
# 0.1% of sequenced base pairs. Empirically unreached in both committed cohorts.
PLAUSIBLE_MAX_MUT_PER_MB: float = 1000.0
# Descriptive only. Never excludes.
ULTRAMUTATED_MIN_MUT_PER_MB: float = 100.0
HYPERMUTATED_MIN_MUT_PER_MB: float = 10.0

FLAG_OK_LOW = "TMB_LOW"
FLAG_OK_HYPER = "HYPERMUTATED"
FLAG_OK_ULTRA = "ULTRAMUTATED_PLAUSIBLE"
FLAG_OVERFLOW = "MUTATIONAL_OVERFLOW_EXCLUDED"
FLAG_ARITH = "ARITHMETIC_IMPOSSIBLE"
FLAG_NEGATIVE = "NEGATIVE_IMPOSSIBLE"
FLAG_NON_NUMERIC = "NON_NUMERIC"
FLAG_MISSING = "MISSING"
FLAG_UNIT_SUSPECT = "UNIT_SUSPECT_RAW_COUNT"
FLAG_BELOW_RES = "BELOW_ASSAY_RESOLUTION"

_NUMERIC_RE = re.compile(r"^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$")


def _coerce(value: Any) -> Optional[float]:
    """Return a float, or None if the input is not an unambiguous number.

    Strings are accepted only when they are entirely numeric. A string like
    ">100" or "high" is not silently turned into a number.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(value, str):
        if not _NUMERIC_RE.match(value):
            return None
        return float(value)
    return None


def cap_biological_tmb(
    tmb_value: Any,
    panel_size_mb: Optional[float] = None,
    sample_id: Optional[str] = None,
    strict_cap: bool = False,
) -> Dict[str, Any]:
    """Classify a TMB value against physical and plausibility bounds.

    Parameters
    ----------
    tmb_value
        TMB in mutations per megabase. Non-numeric and missing inputs are
        reported, never coerced to zero.
    panel_size_mb
        Sequenced footprint in Mb, when known. Enables two extra checks that
        are impossible without it: the assay resolution floor, and raw-count
        unit confusion.
    sample_id
        Carried through for traceability. Does not affect the verdict.
    strict_cap
        False (default): the value is never modified. True: values above
        PLAUSIBLE_MAX_MUT_PER_MB are capped to it, with tmb_original retained
        and capped=True.

    Returns
    -------
    dict with keys:
        sample_id, tmb_in, tmb_out, flag, excluded, capped, tmb_original,
        classification, reason, thresholds, panel_size_mb, warnings
    """
    rec: Dict[str, Any] = {
        "sample_id": sample_id,
        "tmb_in": tmb_value,
        "tmb_out": None,
        "flag": None,
        "excluded": False,
        "capped": False,
        "tmb_original": None,
        "classification": None,
        "reason": None,
        "below_assay_resolution": False,
        "panel_size_mb": panel_size_mb,
        "thresholds": {
            "physical_ceiling_mut_per_mb": PHYSICAL_CEILING_MUT_PER_MB,
            "plausible_max_mut_per_mb": PLAUSIBLE_MAX_MUT_PER_MB,
            "ultramutated_min_mut_per_mb": ULTRAMUTATED_MIN_MUT_PER_MB,
            "hypermutated_min_mut_per_mb": HYPERMUTATED_MIN_MUT_PER_MB,
        },
        "warnings": [],
    }

    x = _coerce(tmb_value)

    if tmb_value is None:
        rec.update(flag=FLAG_MISSING, excluded=True,
                   reason="no TMB value supplied; not imputed")
        return rec
    if x is None:
        rec.update(flag=FLAG_NON_NUMERIC, excluded=True,
                   reason="value is not an unambiguous number; not coerced")
        return rec
    if x < 0:
        rec.update(tmb_out=None, flag=FLAG_NEGATIVE, excluded=True,
                   reason="TMB cannot be negative")
        return rec

    # Resolution floor: a panel of P Mb cannot express a density finer than 1/P.
    if panel_size_mb and panel_size_mb > 0:
        floor = 1.0 / float(panel_size_mb)
        if 0.0 < x < floor:
            # This is a QC note on a separate axis from the burden class, so
            # it gets its own field. Writing it into `flag` made one field
            # carry two orthogonal facts and the burden class then clobbered
            # it; the test caught that.
            rec["warnings"].append(
                "value %.6g is below the 1/panel resolution floor %.6g for a "
                "%.4g Mb footprint" % (x, floor, panel_size_mb))
            rec["below_assay_resolution"] = True

    # Unit confusion: a raw mutation count passed where a density was expected.
    if (panel_size_mb and panel_size_mb > 0
            and x > PLAUSIBLE_MAX_MUT_PER_MB):
        as_density = x / float(panel_size_mb)
        if as_density <= PLAUSIBLE_MAX_MUT_PER_MB:
            rec["warnings"].append(
                "value %.6g exceeds the plausibility bound, but %.6g / %.4g Mb "
                "= %.6g mut/Mb is plausible; input may be a raw mutation count"
                % (x, x, panel_size_mb, as_density))
            rec.update(tmb_out=x, flag=FLAG_UNIT_SUSPECT, excluded=True,
                       classification="UNRESOLVED_UNITS",
                       reason="ambiguous units; excluded pending adjudication "
                              "rather than divided by the panel size")
            return rec

    if x >= PHYSICAL_CEILING_MUT_PER_MB:
        rec.update(tmb_out=x, flag=FLAG_ARITH, excluded=True,
                   classification="IMPOSSIBLE",
                   reason="at or above one mutation per callable base "
                          "(%.6g mut/Mb)" % PHYSICAL_CEILING_MUT_PER_MB)
        return rec

    if x > PLAUSIBLE_MAX_MUT_PER_MB:
        rec.update(flag=FLAG_OVERFLOW, excluded=True,
                   classification="OVERFLOW",
                   reason="above the plausibility bound of %.6g mut/Mb "
                          "(0.1%% of sequenced bases); unreached in both "
                          "committed reference cohorts"
                          % PLAUSIBLE_MAX_MUT_PER_MB)
        if strict_cap:
            rec.update(tmb_original=x, tmb_out=PLAUSIBLE_MAX_MUT_PER_MB,
                       capped=True)
        else:
            rec.update(tmb_out=x)
        return rec

    # Plausible range. Value passes through unchanged; only the label differs.
    if x >= ULTRAMUTATED_MIN_MUT_PER_MB:
        rec.update(flag=FLAG_OK_ULTRA, classification="ULTRAMUTATED",
                   reason="plausible ultramutated burden; POLE/POLD1 "
                          "proofreading deficiency and MSI-H both reach this "
                          "range, including in MSS/pMMR tumours")
    elif x >= HYPERMUTATED_MIN_MUT_PER_MB:
        rec.update(flag=FLAG_OK_HYPER, classification="HYPERMUTATED",
                   reason="plausible hypermutated burden")
    else:
        rec.update(flag=FLAG_OK_LOW, classification="LOW",
                   reason="plausible low burden")
    rec["tmb_out"] = x
    return rec
