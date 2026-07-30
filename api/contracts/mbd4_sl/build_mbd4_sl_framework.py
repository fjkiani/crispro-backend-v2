#!/usr/bin/env python3
"""
MBD4-LOF Synthetic-Lethality Evidence Framework — generator.

Turns the receipted MBD4-PARP manuscript module (GDSC2/DepMap 24Q2;
github.com/fjkiani/Synthetic-Lethality 00-mbd4-manuscript/mbd4_parp_response)
into a versioned, provenance-hashed evidence pack that both crispro-backend-v2
and crispro-backend-v3 read as a single shared contract.

TIER FRAMEWORK — canonical, not invented here
=============================================
The platform's evidence doctrine is `ManagerEvidenceTier` (Tier 1-5) in
crispro-backend-v2 `api/services/resistance_evidence_tiers.py`:

    TIER_1  FDA / guideline on-label
    TIER_2  RCT-validated
    TIER_3  Cohort-validated (p<0.05) WITH pinned receipt  (clinical cohort)
    TIER_4  Literature-supported / trend / association
    TIER_5  Mechanistic inference / preclinical / low evidence

This generator applies THAT framework to MBD4. Because every MBD4 drug signal is
preclinical / cell-line (GDSC2, DepMap, isogenic KO), the honest canonical tier for
the drug axes is TIER_5 — a cell-line panel is NOT a clinical cohort, so p<0.05 in
GDSC2 does not earn TIER_3. Only the pan-cancer PARP1-expression association is a
patient-derived literature-grade association -> TIER_4.

The clinical 1-5 ladder cannot express two things MBD4 needs, so we carry them as
explicit companion fields (NOT as tiers):

  * preclinical_strength — refines WITHIN a tier so causal-isogenic (cytidine) is
    distinguishable from a non-significant trend (WEE1) without either masquerading
    as a higher clinical tier. Ladder (weak->strong):
        NONE < SCREEN_TREND_NS < SCREEN_SIGNIFICANT_MULTITEST < HUMAN_ASSOC_EXPRESSION
        < CAUSAL_ISOGENIC
  * evidence_status — VALID | FALSIFIED | NULL. A refuted claim is a STATUS, never a
    tier: a falsified mechanism is not a "weak but real TIER_5".

RUO — Research Use Only. Not for clinical decision-making.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FRAMEWORK_VERSION = "2.0.0"  # v2.0.0: re-mapped onto canonical ManagerEvidenceTier (Tier 1-5)

# --------------------------------------------------------------------------- #
# Canonical tier framework (quoted verbatim from crispro-backend-v2
# api/services/resistance_evidence_tiers.py :: ManagerEvidenceTier). This
# generator MAPS INTO this framework; it does not define a competing ladder.
# --------------------------------------------------------------------------- #
MANAGER_EVIDENCE_TIERS = ["TIER_1", "TIER_2", "TIER_3", "TIER_4", "TIER_5"]
TIER_DEFINITIONS = {
    "TIER_1": "FDA / guideline on-label",
    "TIER_2": "RCT-validated",
    "TIER_3": "Cohort-validated (p<0.05) with pinned receipt (clinical cohort)",
    "TIER_4": "Literature-supported / trend / association",
    "TIER_5": "Mechanistic inference / preclinical / low evidence",
}

# Companion refinement axis (NOT a tier). Ordered weakest -> strongest.
PRECLINICAL_STRENGTH_LADDER = [
    "NONE",                          # no preclinical drug-response signal (e.g. falsified)
    "SCREEN_TREND_NS",               # cell-line screen, directional, not significant
    "SCREEN_SIGNIFICANT_MULTITEST",  # cell-line screen, p<0.05, survives confound stress tests
    "HUMAN_ASSOC_EXPRESSION",        # patient-derived expression association
    "CAUSAL_ISOGENIC",               # isogenic KO + rescue (causal)
]
PRECLINICAL_RANK = {s: i for i, s in enumerate(PRECLINICAL_STRENGTH_LADDER)}

EVIDENCE_STATUSES = ["VALID", "FALSIFIED", "NULL"]


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class EvidenceItem:
    item: str
    claim_type: str               # DRUG_RESPONSE_INVITRO | FALSIFICATION | BIOMARKER | DEPENDENCY | GOLD_STANDARD
    manager_evidence_tier: str    # canonical TIER_1..TIER_5
    preclinical_strength: str     # companion refinement (NOT a tier)
    evidence_status: str          # VALID | FALSIFIED | NULL
    effect: str
    stat: dict[str, Any]
    cohort: str
    source_receipt: str           # relative path inside the mbd4 module
    note: str = ""
    citations: list[int] = field(default_factory=list)


@dataclass
class DrugAxis:
    axis: str
    therapy_class: str
    drugs: list[str]
    manager_evidence_tier: str    # canonical TIER_1..TIER_5
    preclinical_strength: str     # companion refinement (NOT a tier)
    evidence_status: str          # VALID | FALSIFIED | NULL
    sl_partner: str
    moa: str
    rationale: str
    evidence_ref: str             # which evidence item backs this axis
    citations: list[int] = field(default_factory=list)


@dataclass
class Archetype:
    name: str
    trigger: str
    up_weight_axes: list[str]
    down_weight_axes: list[str]
    biomarker_only_axes: list[str]
    definition: str


# --------------------------------------------------------------------------- #
# Provenance
# --------------------------------------------------------------------------- #
def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: Path) -> Any:
    with open(path) as fh:
        return json.load(fh)


def _isclose(a: float, b: float, tol: float = 1e-6) -> bool:
    return a is not None and b is not None and math.isclose(a, b, rel_tol=0, abs_tol=tol)


# --------------------------------------------------------------------------- #
# Framework builder
# --------------------------------------------------------------------------- #
class MBD4Framework:
    """Assemble + validate + emit the MBD4-LOF SL evidence pack on the canonical tiers."""

    def __init__(self, module_root: Path):
        self.root = Path(module_root)
        if not self.root.exists():
            raise FileNotFoundError(f"MBD4 module root not found: {self.root}")
        self.canonical_path = (
            self.root / "artifacts" / "canonical_atr_wee1_rerun_20260405"
            / "canonical_atr_wee1_rerun.json"
        )
        self.parp_expr_path = (
            self.root / "artifacts" / "axis_c_preclinical"
            / "parp_axis_expression_MANUSCRIPT_RECEIPT.json"
        )
        self.spearman_path = (
            self.root / "artifacts" / "axis_c_preclinical"
            / "parp1_parpi_spearman_MANUSCRIPT_RECEIPT.json"
        )
        self.sl_agent_path = self.root / "artifacts" / "sl_agent_mbd4_lof_standalone.json"

    # -- receipt readers ---------------------------------------------------- #
    def _ceralasertib_primary(self) -> dict:
        rows = _load_json(self.canonical_path)
        for r in rows:
            if (r["drug_name"] == "ceralasertib" and r["metric"] == "LN_IC50"
                    and r["n_wt"] == 914):
                return r
        raise ValueError("ceralasertib primary LN_IC50 (n_wt=914) row not found")

    def _ceralasertib_stress(self) -> dict[str, dict]:
        rows = _load_json(self.canonical_path)
        out = {}
        for r in rows:
            cd = r["cohort_definition"]
            if r["drug_name"] != "ceralasertib" or r["metric"] != "LN_IC50":
                continue
            if "MSI purge" in cd:
                out["msi_purge"] = r
            elif "TP53" in cd:
                out["tp53"] = r
            elif "non-Bowel" in cd:
                out["lineage_non_bowel"] = r
            elif "Bowel" in cd:
                out["lineage_bowel"] = r
        for r in rows:
            if r["metric"] == "LN_IC50_LOO_max_p":
                out["loo_max"] = r
        return out

    def _adavosertib_primary(self) -> dict:
        rows = _load_json(self.canonical_path)
        for r in rows:
            if (r["drug_name"] == "adavosertib" and r["metric"] == "LN_IC50"
                    and r["n_wt"] == 920):
                return r
        raise ValueError("adavosertib primary row (n_wt=920) not found")

    # -- assembly ----------------------------------------------------------- #
    def build_evidence_items(self) -> list[EvidenceItem]:
        cera = self._ceralasertib_primary()
        stress = self._ceralasertib_stress()
        parp = _load_json(self.parp_expr_path)
        spearman = _load_json(self.spearman_path)
        ada = self._adavosertib_primary()
        sl_agent = _load_json(self.sl_agent_path)

        items: list[EvidenceItem] = []

        # 1. ATR / ceralasertib — preclinical cell-line drug-response, p<0.05 + stress tests.
        #    Canonical tier = TIER_5 (preclinical; GDSC2 is a cell-line panel, not a clinical
        #    cohort -> does NOT earn TIER_3). Preclinical strength = SCREEN_SIGNIFICANT_MULTITEST.
        items.append(EvidenceItem(
            item="MBD4_LOF_ceralasertib_ATR_sensitivity",
            claim_type="DRUG_RESPONSE_INVITRO",
            manager_evidence_tier="TIER_5",
            preclinical_strength="SCREEN_SIGNIFICANT_MULTITEST",
            evidence_status="VALID",
            effect=(f"LN_IC50 delta={cera['delta']:.4f} (more sensitive), "
                    f"p={cera['p_value_full_precision']:.4f}, "
                    f"Cohen's d={cera['cohens_d_full_precision']:.3f}"),
            stat={
                "metric": "LN_IC50",
                "delta": cera["delta"],
                "p_value": cera["p_value_full_precision"],
                "cohens_d": cera["cohens_d_full_precision"],
                "n_lof": cera["n_lof"],
                "n_wt": cera["n_wt"],
                "stress_tests": {
                    "msi_purge": {
                        "p": stress["msi_purge"]["p_value_full_precision"],
                        "delta": stress["msi_purge"]["delta"],
                        "n_lof": stress["msi_purge"]["n_lof"],
                        "n_wt": stress["msi_purge"]["n_wt"],
                    },
                    "tp53_stratified": {
                        "p": stress["tp53"]["p_value_full_precision"],
                        "delta": stress["tp53"]["delta"],
                        "n_lof": stress["tp53"]["n_lof"],
                        "n_wt": stress["tp53"]["n_wt"],
                    },
                    "lineage_non_bowel": {
                        "p": stress["lineage_non_bowel"]["p_value_full_precision"],
                        "delta": stress["lineage_non_bowel"]["delta"],
                        "n_lof": stress["lineage_non_bowel"]["n_lof"],
                        "n_wt": stress["lineage_non_bowel"]["n_wt"],
                    },
                    "leave_one_out_max_p": stress["loo_max"]["p_value_full_precision"],
                },
            },
            cohort=f"GDSC2/DepMap 24Q2: n={cera['n_lof']} MBD4 True-LOF vs n={cera['n_wt']} WT",
            source_receipt="artifacts/canonical_atr_wee1_rerun_20260405/canonical_atr_wee1_rerun.json",
            note=("Preclinical in-vitro drug-response (cell-line panel). Survives 4 orthogonal "
                  "confound stress tests (MSI-H purge, TP53 stratification, leave-one-out 14/14, "
                  "lineage non-Bowel). NOT a clinical cohort -> canonical TIER_5; the strength of "
                  "the preclinical signal is carried in preclinical_strength."),
        ))

        # 2. PARP1 transcriptional upregulation — FALSIFIED as MBD4-specific mechanism.
        #    A refuted claim: evidence_status=FALSIFIED, no preclinical strength, TIER_5.
        items.append(EvidenceItem(
            item="MBD4_LOF_PARP1_transcriptional_upregulation",
            claim_type="FALSIFICATION",
            manager_evidence_tier="TIER_5",
            preclinical_strength="NONE",
            evidence_status="FALSIFIED",
            effect=(f"PARP1 not elevated in MBD4-LOF: median {parp['PARP1']['median_lof']:.2f} "
                    f"vs {parp['PARP1']['median_comparator']:.2f}, "
                    f"two-sided MWU p={parp['PARP1']['mann_whitney_two_sided_p_value']:.3f}"),
            stat={
                "gene": "PARP1",
                "p_value": parp["PARP1"]["mann_whitney_two_sided_p_value"],
                "median_lof": parp["PARP1"]["median_lof"],
                "median_comparator": parp["PARP1"]["median_comparator"],
                "n_lof": parp["PARP1"]["n_lof"],
                "n_comparator": parp["PARP1"]["n_comparator"],
                "rnf144a_p_value": parp["RNF144A"]["mann_whitney_two_sided_p_value"],
            },
            cohort=(f"DepMap 24Q2 expression: n={parp['PARP1']['n_lof']} LOF vs "
                    f"n={parp['PARP1']['n_comparator']} comparator"),
            source_receipt="artifacts/axis_c_preclinical/parp_axis_expression_MANUSCRIPT_RECEIPT.json",
            note=("Falsifies the hypothesis that MBD4-LOF drives PARPi sensitivity via selective "
                  "PARP1 transcriptional upregulation. RNF144A degradation bridge also null "
                  "(p=%.3f). FALSIFIED is a status, never a tier." % parp["RNF144A"]["mann_whitney_two_sided_p_value"]),
        ))

        # 3. PARP1 expression as an INDEPENDENT pan-cancer PARPi selection biomarker.
        #    Patient-derived expression association -> canonical TIER_4 (literature/association).
        sp_rho = spearman.get("spearman_rho", spearman.get("rho"))
        sp_p = (spearman.get("spearman_p_value_two_sided")
                or spearman.get("p_value") or spearman.get("spearman_p"))
        sp_n = spearman.get("n", spearman.get("n_lines"))
        if sp_rho is None or sp_p is None or sp_n is None:
            raise ValueError(f"spearman receipt missing rho/p/n: rho={sp_rho} p={sp_p} n={sp_n}")
        items.append(EvidenceItem(
            item="PARP1_expression_pan_cancer_PARPi_biomarker",
            claim_type="BIOMARKER",
            manager_evidence_tier="TIER_4",
            preclinical_strength="HUMAN_ASSOC_EXPRESSION",
            evidence_status="VALID",
            effect=(f"PARP1 expression vs PARPi sensitivity: Spearman rho={sp_rho}, "
                    f"p={sp_p}, n={sp_n}"),
            stat={"spearman_rho": sp_rho, "p_value": sp_p, "n": sp_n},
            cohort=f"DepMap 24Q2 expr vs GDSC2 PARPi Z-score, n={sp_n}",
            source_receipt="artifacts/axis_c_preclinical/parp1_parpi_spearman_MANUSCRIPT_RECEIPT.json",
            note=("PARP1 expression predicts PARPi response pan-cancer (association), but is "
                  "GENETICALLY INDEPENDENT of MBD4 status. TIER_4 association (not trial-"
                  "predictive -> not TIER_3). Repositioned as a patient-SELECTION biomarker, "
                  "not an MBD4-specific SL target."),
        ))

        # 4. WEE1 / adavosertib — directional, not significant.
        #    Canonical TIER_5; preclinical strength = SCREEN_TREND_NS.
        items.append(EvidenceItem(
            item="MBD4_LOF_adavosertib_WEE1_sensitivity",
            claim_type="DRUG_RESPONSE_INVITRO",
            manager_evidence_tier="TIER_5",
            preclinical_strength="SCREEN_TREND_NS",
            evidence_status="VALID",
            effect=(f"LN_IC50 delta={ada['delta']:.4f} (directional), "
                    f"p={ada['p_value_full_precision']:.4f} (n.s.), "
                    f"Cohen's d={ada['cohens_d_full_precision']:.3f}"),
            stat={
                "metric": "LN_IC50",
                "delta": ada["delta"],
                "p_value": ada["p_value_full_precision"],
                "cohens_d": ada["cohens_d_full_precision"],
                "n_lof": ada["n_lof"],
                "n_wt": ada["n_wt"],
            },
            cohort=f"GDSC2/DepMap 24Q2: n={ada['n_lof']} LOF vs n={ada['n_wt']} WT",
            source_receipt="artifacts/canonical_atr_wee1_rerun_20260405/canonical_atr_wee1_rerun.json",
            note="WEE1 axis directionally consistent with ATR but not significant (preclinical trend only).",
        ))

        # 5. CRISPR dependency — null after FDR (SL is drug-response, not dependency).
        #    evidence_status=NULL (tested, no signal), TIER_5.
        parp1_dep = next((g for g in sl_agent["all_parp_ber_ddr"] if g["gene"] == "PARP1"), None)
        items.append(EvidenceItem(
            item="MBD4_LOF_CRISPR_dependency_scan",
            claim_type="DEPENDENCY",
            manager_evidence_tier="TIER_5",
            preclinical_strength="NONE",
            evidence_status="NULL",
            effect=(f"0/{sl_agent['n_genes_tested']} genes pass FDR<0.25; "
                    f"PARP1 dependency delta={parp1_dep['delta_dependency']}, "
                    f"p={parp1_dep['p_value']:.3f}, FDR={parp1_dep['fdr']:.3f}"),
            stat={
                "n_genes_tested": sl_agent["n_genes_tested"],
                "n_passing_fdr025": sl_agent["n_passing_fdr025"],
                "n_mut": sl_agent["n_mut"],
                "n_wt": sl_agent["n_wt"],
                "parp1_dependency_p": parp1_dep["p_value"],
            },
            cohort=f"DepMap CRISPR: n={sl_agent['n_mut']} MBD4-LOF vs n={sl_agent['n_wt']} WT",
            source_receipt="artifacts/sl_agent_mbd4_lof_standalone.json",
            note=("Genome-wide CRISPR dependency scan is null after FDR — the MBD4-LOF "
                  "vulnerability is a DRUG-RESPONSE phenotype (ATRi), not a genetic dependency. "
                  "evidence_status=NULL prevents over-claiming a dependency-based SL."),
        ))

        # 6. Cytidine analogs — causal isogenic SL (published isogenic KO + rescue).
        #    Canonical tier is STILL TIER_5 (preclinical, not a clinical cohort); the causal
        #    strength is carried in preclinical_strength=CAUSAL_ISOGENIC. This is the honest
        #    correction: "gold standard" describes the PRECLINICAL rigor, not clinical tier.
        items.append(EvidenceItem(
            item="MBD4_LOF_cytidine_analog_synthetic_lethality",
            claim_type="GOLD_STANDARD",
            manager_evidence_tier="TIER_5",
            preclinical_strength="CAUSAL_ISOGENIC",
            evidence_status="VALID",
            effect="Gemcitabine ~10x sensitisation in isogenic MBD4-KO (IC50 2.3 nM vs 20.1 nM; P=2.82e-3), rescue on re-expression",
            stat={"fold_change_approx": 10, "ic50_ko_nM": 2.3, "ic50_wt_nM": 20.1, "p_value": 2.82e-3},
            cohort="Published isogenic HAP1 MBD4-KO models (Chabot et al. 2022)",
            source_receipt="rxiv/manuscript.md (Axis A calibration; external published data)",
            note=("Causal isogenic SL (KO + rescue) — the strongest PRECLINICAL evidence class, "
                  "but still preclinical: canonical tier TIER_5, preclinical_strength "
                  "CAUSAL_ISOGENIC. Calibration benchmark for the preclinical_strength ladder."),
            citations=[],
        ))

        return items

    def build_axes(self) -> list[DrugAxis]:
        return [
            DrugAxis(
                axis="atr_replication_stress",
                therapy_class="ATR_INHIBITOR",
                drugs=["ceralasertib", "berzosertib", "elimusertib"],
                manager_evidence_tier="TIER_5",
                preclinical_strength="SCREEN_SIGNIFICANT_MULTITEST",
                evidence_status="VALID",
                sl_partner="MBD4_LOF",
                moa=("MBD4 loss leaves unrepaired BER substrates that stall replication forks; "
                     "the resulting constitutive replication stress makes cells dependent on the "
                     "ATR checkpoint. ATR inhibition collapses stressed forks into lethal DSBs."),
                rationale=("MBD4 True-LOF lines are significantly more sensitive to ceralasertib "
                           "(LN_IC50 delta=-0.73, p=0.021, d=-0.50) and the signal survives MSI-H "
                           "purge, TP53 stratification, leave-one-out and lineage matching. "
                           "Preclinical (cell-line) -> canonical TIER_5."),
                evidence_ref="MBD4_LOF_ceralasertib_ATR_sensitivity",
            ),
            DrugAxis(
                axis="wee1_g2m_checkpoint",
                therapy_class="WEE1_INHIBITOR",
                drugs=["adavosertib", "azenosertib"],
                manager_evidence_tier="TIER_5",
                preclinical_strength="SCREEN_TREND_NS",
                evidence_status="VALID",
                sl_partner="MBD4_LOF",
                moa=("WEE1 inhibition abrogates the G2/M checkpoint, forcing replication-stressed "
                     "MBD4-LOF cells into premature mitosis."),
                rationale=("Adavosertib shows a directionally consistent but non-significant shift "
                           "in MBD4-LOF (delta=-0.51, p=0.074); preclinical trend only."),
                evidence_ref="MBD4_LOF_adavosertib_WEE1_sensitivity",
            ),
            DrugAxis(
                axis="cytidine_analog_sl",
                therapy_class="CYTIDINE_ANALOG",
                drugs=["gemcitabine", "cytarabine"],
                manager_evidence_tier="TIER_5",
                preclinical_strength="CAUSAL_ISOGENIC",
                evidence_status="VALID",
                sl_partner="MBD4_LOF",
                moa=("MBD4-deficient cells accumulate BER substrates; cytidine analogs incorporate "
                     "into DNA and, without functional BER, cause lethal replication fork collapse."),
                rationale=("Isogenic MBD4-KO + rescue establishes a causal SL (gemcitabine ~10x). "
                           "Strongest preclinical class (CAUSAL_ISOGENIC), still preclinical -> "
                           "canonical TIER_5."),
                evidence_ref="MBD4_LOF_cytidine_analog_synthetic_lethality",
            ),
            # PARP axis is intentionally BIOMARKER-ONLY, never an MBD4-specific SL target.
            DrugAxis(
                axis="parp_biomarker_selection",
                therapy_class="PARP_INHIBITOR",
                drugs=["olaparib", "niraparib", "rucaparib", "talazoparib"],
                manager_evidence_tier="TIER_4",
                preclinical_strength="HUMAN_ASSOC_EXPRESSION",
                evidence_status="VALID",
                sl_partner="PARP1_EXPRESSION_HIGH",
                moa=("PARP1 expression level (not MBD4 status) predicts PARP-trapping sensitivity "
                     "pan-cancer. Used for patient SELECTION, not as an MBD4-driven SL target."),
                rationale=("MBD4-LOF does NOT upregulate PARP1 (p=0.605) — the MBD4-specific PARPi "
                           "mechanism is falsified. PARP1 expression is retained as an independent "
                           "selection biomarker (rho=-0.416, p=1.4e-21); patient-derived "
                           "association -> canonical TIER_4."),
                evidence_ref="PARP1_expression_pan_cancer_PARPi_biomarker",
            ),
        ]

    def build_archetype(self) -> Archetype:
        return Archetype(
            name="MBD4_LOF_BER_DEFECTIVE",
            trigger="MBD4 loss-of-function (LikelyLoF=True); CpG>TpG hypermutator phenotype",
            up_weight_axes=["atr_replication_stress", "cytidine_analog_sl"],
            down_weight_axes=[],
            biomarker_only_axes=["parp_biomarker_selection"],
            definition=("Base-excision-repair-defective tumor state defined by MBD4 loss-of-function. "
                        "Actionable via replication-stress checkpoint inhibition (ATR) and cytidine "
                        "analogs; all drug evidence is preclinical (canonical TIER_5) refined by "
                        "preclinical_strength. PARP inhibition is NOT an MBD4-specific SL target — "
                        "PARP1 expression is an independent TIER_4 selection biomarker only."),
        )

    # -- validation --------------------------------------------------------- #
    def validate(self, items: list[EvidenceItem], axes: list[DrugAxis]) -> list[str]:
        """Self-check the pack against receipts + framework invariants. Returns problems."""
        problems: list[str] = []

        # (a) every number re-read from receipt matches
        cera = self._ceralasertib_primary()
        atr_item = next(i for i in items if i.item == "MBD4_LOF_ceralasertib_ATR_sensitivity")
        if not _isclose(atr_item.stat["delta"], cera["delta"]):
            problems.append("ATR delta drift vs receipt")
        if not _isclose(atr_item.stat["p_value"], cera["p_value_full_precision"]):
            problems.append("ATR p-value drift vs receipt")

        parp = _load_json(self.parp_expr_path)
        parp_item = next(i for i in items if i.item == "MBD4_LOF_PARP1_transcriptional_upregulation")
        if not _isclose(parp_item.stat["p_value"], parp["PARP1"]["mann_whitney_two_sided_p_value"]):
            problems.append("PARP1 falsification p drift vs receipt")

        spearman = _load_json(self.spearman_path)
        bio_item = next(i for i in items if i.item == "PARP1_expression_pan_cancer_PARPi_biomarker")
        if not _isclose(bio_item.stat["spearman_rho"], spearman["spearman_rho"]):
            problems.append("PARP1 biomarker rho drift vs receipt")
        if bio_item.stat["p_value"] is None or bio_item.stat["n"] != spearman["n"]:
            problems.append("PARP1 biomarker p/n missing or drift vs receipt")

        # (b) canonical-tier invariants
        for i in items:
            if i.manager_evidence_tier not in MANAGER_EVIDENCE_TIERS:
                problems.append(f"evidence item {i.item} has off-framework tier {i.manager_evidence_tier}")
            if i.preclinical_strength not in PRECLINICAL_RANK:
                problems.append(f"evidence item {i.item} has off-ladder preclinical_strength {i.preclinical_strength}")
            if i.evidence_status not in EVIDENCE_STATUSES:
                problems.append(f"evidence item {i.item} has invalid evidence_status {i.evidence_status}")
        for ax in axes:
            if ax.manager_evidence_tier not in MANAGER_EVIDENCE_TIERS:
                problems.append(f"axis {ax.axis} has off-framework tier {ax.manager_evidence_tier}")
            if ax.preclinical_strength not in PRECLINICAL_RANK:
                problems.append(f"axis {ax.axis} has off-ladder preclinical_strength {ax.preclinical_strength}")
            if ax.evidence_status not in EVIDENCE_STATUSES:
                problems.append(f"axis {ax.axis} has invalid evidence_status {ax.evidence_status}")

        # (c) no MBD4 drug axis may reach a CLINICAL tier (TIER_1..TIER_3): all are preclinical.
        clinical = {"TIER_1", "TIER_2", "TIER_3"}
        for ax in axes:
            if ax.therapy_class in {"ATR_INHIBITOR", "WEE1_INHIBITOR", "CYTIDINE_ANALOG",
                                    "PARP_INHIBITOR", "CDK2_INHIBITOR", "CHK1_INHIBITOR"}:
                if ax.manager_evidence_tier in clinical:
                    problems.append(f"axis {ax.axis} claims clinical tier {ax.manager_evidence_tier} "
                                    f"but MBD4 evidence is preclinical/association only")

        # (d) FALSIFIED is a status, never surfaced as a positive drug axis
        for i in items:
            if i.evidence_status == "FALSIFIED" and i.claim_type not in {"FALSIFICATION"}:
                problems.append(f"evidence item {i.item} is FALSIFIED but not a FALSIFICATION claim")
        # the transcriptional PARP-trapping-via-MBD4 model must be FALSIFIED
        if parp_item.evidence_status != "FALSIFIED":
            problems.append("PARP1 transcriptional upregulation model must be evidence_status=FALSIFIED")

        # (e) PARP must never be an MBD4-specific SL target
        for ax in axes:
            if ax.therapy_class == "PARP_INHIBITOR" and ax.sl_partner == "MBD4_LOF":
                problems.append("PARP axis illegally bound to MBD4_LOF as an SL target (falsified)")
        # parp_biomarker_selection must be keyed on expression + TIER_4
        parp_ax = next((a for a in axes if a.axis == "parp_biomarker_selection"), None)
        if parp_ax is not None:
            if parp_ax.sl_partner != "PARP1_EXPRESSION_HIGH":
                problems.append("parp_biomarker_selection must be keyed on PARP1_EXPRESSION_HIGH")
            if parp_ax.manager_evidence_tier != "TIER_4":
                problems.append("parp_biomarker_selection must be canonical TIER_4")

        # (f) every axis references a real evidence item
        item_names = {i.item for i in items}
        for ax in axes:
            if ax.evidence_ref not in item_names:
                problems.append(f"axis {ax.axis} references missing evidence item {ax.evidence_ref}")

        return problems

    # -- provenance --------------------------------------------------------- #
    def provenance(self) -> dict:
        recs = {}
        for label, p in {
            "canonical_atr_wee1_rerun_json_md5": self.canonical_path,
            "parp_axis_expression_receipt_json_md5": self.parp_expr_path,
            "parp1_parpi_spearman_receipt_json_md5": self.spearman_path,
            "sl_agent_mbd4_lof_standalone_json_md5": self.sl_agent_path,
        }.items():
            recs[label] = _md5(p) if p.exists() else "MISSING"
        return recs

    # -- emit --------------------------------------------------------------- #
    def build(self) -> dict:
        items = self.build_evidence_items()
        axes = self.build_axes()
        archetype = self.build_archetype()

        problems = self.validate(items, axes)
        if problems:
            raise AssertionError("MBD4 framework self-validation FAILED:\n  - " +
                                 "\n  - ".join(problems))

        pack = {
            "framework_version": FRAMEWORK_VERSION,
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "title": "MBD4-LOF Synthetic-Lethality Evidence Framework (BER-defective state -> ATR checkpoint dependency + cytidine SL; PARP falsified) — on canonical ManagerEvidenceTier",
            "ruo": True,
            "ruo_disclaimer": "Research Use Only. Not cleared for clinical decision-making.",
            "tier_framework": {
                "name": "ManagerEvidenceTier",
                "source": "crispro-backend-v2 :: api/services/resistance_evidence_tiers.py",
                "tiers": TIER_DEFINITIONS,
                "companion_preclinical_strength_ladder": PRECLINICAL_STRENGTH_LADDER,
                "companion_evidence_statuses": EVIDENCE_STATUSES,
                "note": ("MBD4 drug evidence is preclinical/cell-line -> honest canonical tier is "
                         "TIER_5 (or TIER_4 for the patient-derived PARP1-expression association). "
                         "Preclinical rigor is carried in preclinical_strength; refuted claims in "
                         "evidence_status. Tiers are NOT inflated by preclinical strength."),
            },
            "anchor": {
                "module": "github.com/fjkiani/Synthetic-Lethality :: 00-mbd4-manuscript/mbd4_parp_response",
                "data_sources": ["DepMap 24Q2", "GDSC2 (release 8.5)", "published isogenic (Chabot et al. 2022)"],
                "manuscript_title": "MBD4 deficiency defines a BER-defective state characterized by cytidine-analog synthetic lethality, replication stress-driven ATR checkpoint dependency, and falsification of a transcriptional PARP1-upregulation model",
            },
            "archetype": asdict(archetype),
            "drug_axes": [asdict(a) for a in axes],
            "evidence_items": [asdict(i) for i in items],
            "provenance_receipts": self.provenance(),
            "governance_notes": [
                "Tiers are the canonical ManagerEvidenceTier (Tier 1-5); this pack MAPS INTO that framework and defines no competing ladder.",
                "All MBD4 drug axes are preclinical -> TIER_5; only the patient-derived PARP1-expression association is TIER_4. Preclinical strength (causal-isogenic > screen-sig > trend) is a companion field, not a tier.",
                "PARP inhibition is a BIOMARKER-selection axis (PARP1 expression, TIER_4), never an MBD4-specific SL target — the transcriptional mechanism is FALSIFIED (p=0.605).",
                "FALSIFIED / NULL are statuses, never tiers; falsified axes are never surfaced as treatments.",
                "The MBD4-LOF vulnerability is a drug-response phenotype (ATRi in vitro), not a genetic dependency (CRISPR scan null after FDR).",
                "RUO invariant is emitted on the pack and enforced on every consumer response; no efficacy / resistant-sensitive claim is derived.",
                "This framework AUGMENTS the HGSOC CN-armor pack (different biology); neither replaces the other.",
            ],
        }
        return pack

    def write(self, out_dir: Path) -> dict[str, Path]:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        pack = self.build()

        json_path = out_dir / "mbd4_sl_evidence.json"
        with open(json_path, "w") as fh:
            json.dump(pack, fh, indent=2)

        # flat CSVs for spreadsheet/registry consumers
        axes_csv = out_dir / "MBD4_AXIS_DRUG_SL_MAP.csv"
        with open(axes_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["axis", "therapy_class", "drugs", "manager_evidence_tier",
                        "preclinical_strength", "evidence_status", "sl_partner",
                        "evidence_ref", "moa", "rationale"])
            for a in pack["drug_axes"]:
                w.writerow([a["axis"], a["therapy_class"], ";".join(a["drugs"]),
                            a["manager_evidence_tier"], a["preclinical_strength"],
                            a["evidence_status"], a["sl_partner"], a["evidence_ref"],
                            a["moa"], a["rationale"]])

        ev_csv = out_dir / "mbd4_sl_evidence.csv"
        with open(ev_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["item", "claim_type", "manager_evidence_tier", "preclinical_strength",
                        "evidence_status", "effect", "cohort", "source_receipt", "note"])
            for i in pack["evidence_items"]:
                w.writerow([i["item"], i["claim_type"], i["manager_evidence_tier"],
                            i["preclinical_strength"], i["evidence_status"], i["effect"],
                            i["cohort"], i["source_receipt"], i["note"]])

        arch_csv = out_dir / "MBD4_ARCHETYPE_AXIS_MAP.csv"
        a = pack["archetype"]
        with open(arch_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["archetype", "trigger", "up_weight_axes", "biomarker_only_axes", "definition"])
            w.writerow([a["name"], a["trigger"], ";".join(a["up_weight_axes"]),
                        ";".join(a["biomarker_only_axes"]), a["definition"]])

        return {"json": json_path, "axes_csv": axes_csv, "evidence_csv": ev_csv, "archetype_csv": arch_csv}


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Build the MBD4-LOF SL evidence framework pack (canonical Tier 1-5).")
    ap.add_argument("--module-root", required=True, help="Path to mbd4_parp_response module")
    ap.add_argument("--out", required=True, help="Output directory for the evidence pack")
    args = ap.parse_args()

    fw = MBD4Framework(Path(args.module_root))
    paths = fw.write(Path(args.out))
    print("MBD4-LOF SL framework built and self-validated OK (canonical ManagerEvidenceTier).")
    for k, v in paths.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
