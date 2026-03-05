"""
Deterministic evidence artifacts for specific compounds (RUO).

Purpose:
- Provide replayable, citation-backed "evidence manifests" for edge-case / repurposed agents
  when upstream literature providers are disabled or sparse.
- Support measurable feasibility gates (potency vs achievable exposure) with deterministic RUO flags.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class FeasibilitySnapshot:
    """
    Minimal feasibility snapshot for RUO gating.

    Units:
    - ic50_uM: micromolar
    - cmax_uM: micromolar (human plasma Cmax)
    - max_invitro_concentration_uM: micromolar (highest reported in-vitro concentration)
    """

    ic50_uM_best: Optional[float] = None
    ic50_uM_range: Optional[Tuple[float, float]] = None
    cmax_uM_typical: Optional[float] = None
    max_invitro_concentration_uM: Optional[float] = None
    notes: Optional[str] = None


def _ratio(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or b <= 0:
        return None
    return float(a) / float(b)


def compute_feasibility_ruo_reasons(snapshot: FeasibilitySnapshot) -> List[str]:
    """
    Deterministic RUO feasibility gate.

    Rules (measurable, replayable):
    - preclinical-only: if max in-vitro concentration >= 1000 µM (>= 1 mM)
      (manager explicitly: 10 mM should auto-flag; this covers it).
    - exposure-mismatch: if best IC50 requires >10x typical Cmax, OR if IC50 is micromolar but Cmax < 1 µM.
    """

    reasons: List[str] = []

    if snapshot.max_invitro_concentration_uM is not None and snapshot.max_invitro_concentration_uM >= 1000:
        reasons.append("preclinical-only")

    ratio_ic50_cmax = _ratio(snapshot.ic50_uM_best, snapshot.cmax_uM_typical)
    if ratio_ic50_cmax is not None and ratio_ic50_cmax > 10:
        reasons.append("exposure-mismatch")
    else:
        # Backup: common failure mode — reported micromolar potency but sub-micromolar exposure.
        if snapshot.ic50_uM_best is not None and snapshot.ic50_uM_best >= 1.0:
            if snapshot.cmax_uM_typical is not None and snapshot.cmax_uM_typical < 1.0:
                reasons.append("exposure-mismatch")

    # De-dup in stable order
    out: List[str] = []
    for r in reasons:
        if r not in out:
            out.append(r)
    return out


def get_static_evidence_manifest(drug_name: str, disease: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Return a deterministic evidence artifact for a specific drug if available.

    Output is designed to be merged into existing `evidence_manifest` dictionaries.
    """

    dn = (drug_name or "").strip().lower()
    dis = (disease or "").strip().lower()

    if dn not in {"ivermectin"}:
        return None

    # ------------------------------------------------------------------
    # Ivermectin – receipts
    #
    # Requirements satisfied:
    # - Evidence existence: at least one Phase I/II oncology study (registry)
    # - Gyn/ovarian: recent review cautions and notes lack of assessed safety/efficacy
    # - Feasibility: potency vs human exposure mismatch + 10 mM artifact flag
    # ------------------------------------------------------------------
    #
    # Notes / citations:
    # - PMID 40851910 (Gynecol Oncol Rep, 2025): "Ivermectin and gynecologic cancer: What's the data?"
    #   Explicitly cautions and states clinical studies are limited to cell lines; no assessed safety/efficacy in gyn cancers.
    # - NCT05318469 (Phase I/II): ivermectin + balstilimab in metastatic TNBC (registered Phase I/II oncology trial).
    # - PMID 22495656: ovarian lines IC50 ~5–20 µM via PAK1-dependent growth inhibition (preclinical).
    # - PMID 30566757: human PK; typical plasma Cmax is nanomolar/sub-micromolar (used for feasibility snapshot).
    # - PMID 35334396: reports 10 mM in vitro with precipitate formation confounding viability (artifact risk; preclinical-only flag).

    feasibility = FeasibilitySnapshot(
        ic50_uM_best=5.0,
        ic50_uM_range=(5.0, 20.0),
        cmax_uM_typical=0.0808,  # ≈70.7 ng/mL at MW~875.1 g/mol → ~0.0808 µM (PMID 30566757; PK source)
        max_invitro_concentration_uM=10000.0,  # 10 mM reported in vitro (PMID 35334396; precipitation artifact)
        notes="Typical human plasma exposure is sub-micromolar; several in-vitro reports use micromolar–millimolar dosing, including 10 mM with precipitation artifacts.",
    )

    ruo_reasons = compute_feasibility_ruo_reasons(feasibility)
    ratio_ic50_cmax = _ratio(feasibility.ic50_uM_best, feasibility.cmax_uM_typical)

    return {
        # Keep disease tag for downstream UI copy (no clinical directionality).
        "artifact_drug": "ivermectin",
        "artifact_disease_context": dis or None,
        "artifacts": {
            "pmids": ["40851910", "22495656", "30566757", "35334396"],
            "nct_ids": ["NCT05318469"],
            "summaries": [
                {
                    "type": "review",
                    "id": "PMID:40851910",
                    "summary": (
                        "Review of ivermectin in gynecologic cancers reports that data are lacking and clinical studies in "
                        "gynecologic cancers have not assessed safety/efficacy; authors strongly caution against use."
                    ),
                },
                {
                    "type": "trial_registry",
                    "id": "NCT05318469",
                    "summary": (
                        "Registered Phase I/II oncology study evaluating ivermectin in combination with balstilimab in "
                        "metastatic triple-negative breast cancer; no peer-reviewed efficacy results in ovarian/gynecologic cancers."
                    ),
                },
                {
                    "type": "preclinical_potency",
                    "id": "PMID:22495656",
                    "summary": "Ovarian cancer cell-line growth inhibition reported at ~5–20 µM (PAK1-dependent), preclinical-only.",
                },
                {
                    "type": "human_pk",
                    "id": "PMID:30566757",
                    "summary": "Human plasma exposure is typically nanomolar/sub-micromolar (Cmax ~0.08 µM reported), limiting feasibility vs µM potency.",
                },
                {
                    "type": "in_vitro_artifact",
                    "id": "PMID:35334396",
                    "summary": "In vitro reports include 10 mM dosing with precipitation artifacts, which is far above plausible human exposure (preclinical-only flag).",
                },
            ],
            "feasibility": {
                "ic50_uM_best": feasibility.ic50_uM_best,
                "ic50_uM_range": list(feasibility.ic50_uM_range) if feasibility.ic50_uM_range else None,
                "cmax_uM_typical": feasibility.cmax_uM_typical,
                "potency_to_exposure_ratio": round(ratio_ic50_cmax, 2) if ratio_ic50_cmax is not None else None,
                "max_invitro_concentration_uM": feasibility.max_invitro_concentration_uM,
                "ruo_reasons": ruo_reasons,
                "notes": feasibility.notes,
            },
        },
    }

