"""
Patient Vector Translator — deterministic raw-biomarker → 8D mechanism vector.

BYOD translation layer for the mechanism matcher (`POST /api/v1/trials/match_patient`).
Maps a raw patient genomics/biomarker profile onto the canonical 8D mechanism vector

    [ddr, mapk, pi3k, vegf, her2, io, efflux, rss]     (== PATHWAYS_8D)

using a **hand-curated, auditable rule table** grounded in canonical oncogenic pathway
biology. There is NO LLM and NO external call in this path — the mapping is fully
deterministic and reproducible, so a given profile always yields the same vector.

Design contract:
- A mutation/biomarker token contributes a weight to one or more axes.
- Per axis, the final value is the MAX contribution across all matched tokens, clipped [0,1].
- Unknown tokens contribute nothing (never raise).
- Gene symbols are parsed from tokens like "KRAS G12D" (gene=KRAS, variant=G12D kept for provenance).
- Returns the ordered vector PLUS a per-axis explanation for rationale + auditability.

References for the curated rules (standard oncogenic pathway assignments):
- RAS/RAF/MEK/ERK (MAPK): KRAS, NRAS, HRAS, BRAF, MAP2K1, NF1; RTKs upstream of MAPK
  (EGFR, ALK, ROS1, MET, RET) are treated as MAPK-pathway activators.
- DNA-damage response / HR (DDR): BRCA1/2, ATM, ATR, PALB2, RAD51*, CHEK1/2, FANC*, MRE11,
  NBN, BARD1, MBD4.
- PI3K/AKT/mTOR (PI3K): PIK3CA, PIK3R1, PTEN, AKT1/2/3, MTOR, TSC1/2.
- HER2 (her2): ERBB2 (HER2), ERBB3.
- Angiogenesis / VEGF (vegf): VEGFA, KDR/VEGFR2, FLT1/FLT4.
- Immuno-oncology (io): driven by biomarkers (MSI-H, TMB-high, POLE/POLD1, PD-L1+), not by
  a single driver mutation. MSI-S / PD-L1<1% contribute 0.0 (IO is a binary-ish signal, not a
  gradient off MSS — consistent with mechanism_map_service IO policy).
- Drug efflux (efflux): ABCB1 (MDR1), ABCG2, ABCC1.
- Replication stress (rss): TP53, MYC, MYCN, CCNE1, RB1 (loss) as replication-stress proxies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Canonical axis order — MUST match mechanism_fit_ranker.PATHWAYS_8D
AXES: List[str] = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]


# ── Curated gene → (axis, weight) rules ────────────────────────────────────────
# A gene may contribute to more than one axis. Weights reflect how strongly a
# functional alteration in that gene implicates the axis as a therapeutic mechanism.
GENE_AXIS_RULES: Dict[str, List[Tuple[str, float]]] = {
    # MAPK pathway (RAS/RAF/MEK + upstream RTKs)
    "KRAS": [("mapk", 1.0)], "NRAS": [("mapk", 1.0)], "HRAS": [("mapk", 1.0)],
    "BRAF": [("mapk", 1.0)], "MAP2K1": [("mapk", 0.9)], "MAPK1": [("mapk", 0.9)],
    "NF1": [("mapk", 0.8)],
    "EGFR": [("mapk", 0.9)], "ERBB1": [("mapk", 0.9)],
    "ALK": [("mapk", 0.9)], "ROS1": [("mapk", 0.9)], "MET": [("mapk", 0.85)],
    "RET": [("mapk", 0.85)], "KIT": [("mapk", 0.8)], "PDGFRA": [("mapk", 0.8)],
    "FGFR1": [("mapk", 0.8)], "FGFR2": [("mapk", 0.8)], "FGFR3": [("mapk", 0.8)],
    # DDR / homologous recombination
    "BRCA1": [("ddr", 1.0)], "BRCA2": [("ddr", 1.0)], "ATM": [("ddr", 0.9)],
    "ATR": [("ddr", 0.9)], "PALB2": [("ddr", 0.9)], "RAD51": [("ddr", 0.85)],
    "RAD51B": [("ddr", 0.8)], "RAD51C": [("ddr", 0.85)], "RAD51D": [("ddr", 0.85)],
    "CHEK1": [("ddr", 0.8)], "CHEK2": [("ddr", 0.8)], "BARD1": [("ddr", 0.8)],
    "BRIP1": [("ddr", 0.8)], "MRE11": [("ddr", 0.8)], "MRE11A": [("ddr", 0.8)],
    "NBN": [("ddr", 0.8)], "FANCA": [("ddr", 0.75)], "FANCC": [("ddr", 0.75)],
    "FANCD2": [("ddr", 0.75)], "MBD4": [("ddr", 0.7)],
    # PI3K / AKT / mTOR
    "PIK3CA": [("pi3k", 1.0)], "PIK3R1": [("pi3k", 0.85)], "PTEN": [("pi3k", 0.9)],
    "AKT1": [("pi3k", 0.9)], "AKT2": [("pi3k", 0.85)], "AKT3": [("pi3k", 0.85)],
    "MTOR": [("pi3k", 0.85)], "TSC1": [("pi3k", 0.8)], "TSC2": [("pi3k", 0.8)],
    # HER2
    "ERBB2": [("her2", 1.0)], "HER2": [("her2", 1.0)], "ERBB3": [("her2", 0.7)],
    # VEGF / angiogenesis
    "VEGFA": [("vegf", 0.9)], "VEGF": [("vegf", 0.9)], "KDR": [("vegf", 0.9)],
    "VEGFR2": [("vegf", 0.9)], "FLT1": [("vegf", 0.8)], "FLT4": [("vegf", 0.8)],
    # Efflux (multidrug resistance)
    "ABCB1": [("efflux", 0.9)], "MDR1": [("efflux", 0.9)], "ABCG2": [("efflux", 0.85)],
    "ABCC1": [("efflux", 0.85)],
    # Replication stress proxies
    "TP53": [("rss", 0.8)], "MYC": [("rss", 0.7)], "MYCN": [("rss", 0.7)],
    "CCNE1": [("rss", 0.8)], "RB1": [("rss", 0.7)],
    # POLE/POLD1 → hypermutation → IO signal (also handled if TMB reported)
    "POLE": [("io", 0.7)], "POLD1": [("io", 0.7)],
}


@dataclass
class AxisContribution:
    token: str        # raw input token, e.g. "KRAS G12D" or "MSI=MSI-H"
    rule: str         # which rule fired, e.g. "gene:KRAS" or "biomarker:MSI"
    weight: float


@dataclass
class TranslationResult:
    vector: Dict[str, float]                       # {axis: value} 8D
    ordered: List[float]                           # same, in AXES order
    explain: Dict[str, List[AxisContribution]]     # axis -> contributors
    parsed_genes: List[str]                        # gene symbols parsed from mutations
    unmapped_tokens: List[str]                     # tokens that matched no rule
    is_zero: bool                                  # True if all axes 0.0


_GENE_RE = re.compile(r"^([A-Za-z0-9]+)")


def _parse_gene(token: str) -> Optional[str]:
    """Extract the leading gene symbol from a mutation token (e.g. 'KRAS G12D' -> 'KRAS')."""
    t = token.strip()
    if not t:
        return None
    m = _GENE_RE.match(t)
    if not m:
        return None
    return m.group(1).upper()


def _norm(s: str) -> str:
    return (s or "").strip().upper().replace(" ", "")


def _io_from_biomarker(name: str, value: str) -> Optional[Tuple[float, str]]:
    """
    Map an IO-relevant biomarker to an io-axis weight.
    Returns (weight, human_reason) or None if not IO-relevant / negative.
    """
    n = _norm(name)
    v = _norm(value)
    # Microsatellite instability
    if n in ("MSI", "MSISTATUS", "MMR"):
        if v in ("MSI-H", "MSIH", "MSI-HIGH", "HIGH", "DMMR", "MMR-D", "MMRD"):
            return 0.9, "MSI-H / dMMR → strong IO signal"
        # MSS / MSI-L / pMMR → explicit 0.0 (not an IO signal)
        return None
    # PD-L1 expression
    if n in ("PD_L1", "PDL1", "PD-L1"):
        if v in ("HIGH", "POSITIVE", "POS"):
            return 0.8, "PD-L1 high → IO signal"
        if v in ("NEGATIVE", "NEG", "NONE"):
            return None
        pct = _pdl1_pct(v)  # (low_value, high_value) representative range, or None
        if pct is not None:
            lo_val, hi_val = pct
            # High expression: any part of the range reaches ≥50%
            if hi_val >= 50:
                return 0.8, "PD-L1 high (≥50%) → IO signal"
            # Low-positive: expression reaches ≥1% (but below 50%)
            if hi_val >= 1:
                return 0.4, "PD-L1 low-positive (1–49%) → partial IO signal"
            # <1% → not an IO signal
            return None
        return None
    # Tumor mutational burden
    if n in ("TMB", "TMBSTATUS"):
        if v in ("HIGH", "TMB-H", "TMBH") or _num_ge(v, 10):
            return 0.6, "TMB-high → IO signal"
        return None
    return None


def _pdl1_pct(v: str) -> Optional[Tuple[float, float]]:
    """
    Parse a PD-L1 percentage token into a representative (low, high) numeric range.

    Handles: '50%', '≥50%', '>50', '<1%', '1-49%', '1'.
    - '<1%'  -> (0.0, 0.0)      strictly below 1 → treated as <1% band (not an IO signal)
    - '≥50%' -> (50.0, 100.0)
    - '1-49%'-> (1.0, 49.0)
    - '50%'  -> (50.0, 50.0)
    Returns None if not parseable as a percentage.
    """
    s = v.strip()
    core = s.replace("%", "").replace("≥", "").replace(">=", "").replace(">", "").replace("<", "").strip()
    # explicit range like "1-49"
    if "-" in core:
        try:
            a, b = core.split("-", 1)
            return float(a), float(b)
        except ValueError:
            return None
    try:
        x = float(core)
    except ValueError:
        return None
    if s.startswith("<"):
        # strictly below x → represent as the band just under x
        return max(0.0, x - 1.0), max(0.0, x - 1e-9)
    if s.startswith("≥") or s.startswith(">="):
        return x, 100.0
    if s.startswith(">"):
        return x, 100.0
    return x, x


def _num_ge(v: str, thresh: float) -> bool:
    try:
        return float(re.sub(r"[^\d.]", "", v)) >= thresh
    except (ValueError, TypeError):
        return False


def _her2_from_biomarker(name: str, value: str) -> Optional[Tuple[float, str]]:
    n = _norm(name)
    v = _norm(value)
    if n in ("HER2", "ERBB2", "HER2STATUS", "HER2IHC"):
        if v in ("3+", "III", "POSITIVE", "POS", "AMPLIFIED", "AMP", "HIGH"):
            return 0.9, "HER2 3+/amplified → HER2 axis"
        if v in ("2+", "II", "EQUIVOCAL"):
            return 0.5, "HER2 2+ (equivocal) → partial HER2 axis"
        # 0 / 1+ / negative → nothing
        return None
    return None


def translate_profile(
    mutations: Optional[List[str]] = None,
    biomarkers: Optional[Dict[str, str]] = None,
) -> TranslationResult:
    """
    Translate a raw patient profile into the canonical 8D mechanism vector.

    Args:
        mutations:  list of variant tokens, e.g. ["KRAS G12D", "TP53"]
        biomarkers: dict of biomarker → value, e.g. {"MSI": "MSS", "PD_L1": "<1%"}

    Returns:
        TranslationResult with the vector, ordered list, per-axis explanation,
        parsed genes, unmapped tokens, and a zero-vector flag.
    """
    mutations = mutations or []
    biomarkers = biomarkers or {}

    contributions: Dict[str, List[AxisContribution]] = {a: [] for a in AXES}
    parsed_genes: List[str] = []
    unmapped: List[str] = []

    # ── Mutations → gene rules ──────────────────────────────────────────────
    for tok in mutations:
        gene = _parse_gene(tok)
        if gene is None:
            unmapped.append(tok)
            continue
        parsed_genes.append(gene)
        rules = GENE_AXIS_RULES.get(gene)
        if not rules:
            unmapped.append(tok)
            continue
        for axis, w in rules:
            contributions[axis].append(AxisContribution(token=tok, rule=f"gene:{gene}", weight=w))

    # ── Biomarkers → io / her2 rules ────────────────────────────────────────
    for name, value in biomarkers.items():
        matched = False
        io = _io_from_biomarker(name, value)
        if io is not None:
            w, reason = io
            contributions["io"].append(
                AxisContribution(token=f"{name}={value}", rule=f"biomarker:{name}", weight=w)
            )
            matched = True
        her2 = _her2_from_biomarker(name, value)
        if her2 is not None:
            w, reason = her2
            contributions["her2"].append(
                AxisContribution(token=f"{name}={value}", rule=f"biomarker:{name}", weight=w)
            )
            matched = True
        if not matched:
            unmapped.append(f"{name}={value}")

    # ── Aggregate: per-axis MAX contribution, clipped [0,1] ─────────────────
    vector: Dict[str, float] = {}
    for axis in AXES:
        contribs = contributions[axis]
        val = max((c.weight for c in contribs), default=0.0)
        vector[axis] = round(max(0.0, min(1.0, val)), 4)

    ordered = [vector[a] for a in AXES]
    is_zero = all(v == 0.0 for v in ordered)
    # prune empty explanation axes for cleanliness
    explain = {a: c for a, c in contributions.items() if c}

    return TranslationResult(
        vector=vector,
        ordered=ordered,
        explain=explain,
        parsed_genes=parsed_genes,
        unmapped_tokens=unmapped,
        is_zero=is_zero,
    )
