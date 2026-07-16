"""
Evo2+Gates Sensitivity Service — Phase 19

Extracts validated model_candidate_evo2_gates() kernel from run_survival_analysis.py
into a production-callable service.

Validation: TCGA-OV cohort (N=30 subset), HR 0.69, +20.1 months median OS
HRD cutoff = 42 (optimal cutpoint from TCGA-OV analysis).

DO NOT MODIFY THE SCORING LOGIC. It is validated.

Dependency contract (Squad 1 action item Feb 22 2026):
  PATHWAYS_7D is imported from mechanism_fit_ranker — do NOT define a local copy.
  Any axis reorder/extension in mechanism_fit_ranker propagates here automatically.
"""
from typing import Dict, Any, List, Optional
import logging

# ── Canonical pathway contract (Squad 1+2 drift prevention) ───────────────────
# Import from mechanism_fit_ranker — NEVER define a local copy.
# If this import breaks, the axis ordering contract has changed — do not suppress.
from api.services.mechanism_fit_ranker import PATHWAYS_7D, VECTOR_VERSION_7D  # noqa: F401
assert len(PATHWAYS_7D) == 7, (
    f"Canonical PATHWAYS_7D contract broken — expected 7 axes, got {len(PATHWAYS_7D)}. "
    "Update evo2_gates_service if the contract changed intentionally."
)

logger = logging.getLogger(__name__)

# Constants — must match run_survival_analysis.py
HRD_CUTOFF = 42  # Validated TCGA-OV cutpoint

# 4 Clinical Scenarios
SCENARIO_A = {
    "code": "A_HIGH",
    "name": "Classical Synthetic Lethality",
    "sensitivity_score": 0.95,
    "confidence": "HIGH",
    "reasoning": (
        "BRCA1/2 pathogenic variant disrupts Homologous Recombination. "
        "High HRD score confirms HR deficiency phenotype. "
        "Tumor survival depends entirely on PARP1/2 for replication fork repair. "
        "PARP inhibition causes lethal replication stress."
    ),
    "clinical_action": "Proceed with PARP inhibitor. Strong clinical evidence.",
    # Wire 2: machine-readable downstream signal for Kill Chain + trial service
    "recommended_pivot": {
        "deprioritize_moa": [],
        "promote_moa": ["PARP_inhibitor"],
        "resistance_phenotype_hint": None,
        "confidence": "high",
        "rationale": "BRCA+ HRD-high — classical synthetic lethality confirmed",
    },
}
SCENARIO_B = {
    "code": "B_LOW",
    "name": "Reversion Risk",
    "sensitivity_score": 0.35,
    "confidence": "LOW",
    "reasoning": (
        "BRCA mutation detected but HRD score below threshold. "
        "Low HRD score may indicate somatic reversion, BRCA promoter methylation, "
        "or secondary resistance mechanisms. "
        "HR pathway may be partially functional."
    ),
    "clinical_action": "Caution: Low HRD may indicate reversion risk. Consider platinum re-challenge or clinical trial.",
    # Wire 2: machine-readable downstream signal for Kill Chain + trial service
    "recommended_pivot": {
        "deprioritize_moa": ["PARP_inhibitor"],
        "promote_moa": ["platinum_rechallenge", "antiangiogenic"],
        "resistance_phenotype_hint": "reversion_risk",
        "confidence": "medium",
        "rationale": "BRCA+ HRD-low — reversion mutation possible, HR pathway may be restored",
    },
}
SCENARIO_C = {
    "code": "C_PHENOCOPY",
    "name": "BRCAness Phenocopy",
    "sensitivity_score": 0.75,
    "confidence": "MODERATE",
    "reasoning": (
        "No BRCA1/2 mutation but HRD score is high. "
        "Suggests BRCAness via epigenetic silencing, RAD51 deficiency, or other DDR pathway disruption. "
        "HR deficiency phenotype present without germline/somatic BRCA mutation."
    ),
    "clinical_action": "PARP inhibitor eligible. Monitor for de novo resistance. HRD-driven strategy.",
    # Wire 2: machine-readable downstream signal for Kill Chain + trial service
    "recommended_pivot": {
        "deprioritize_moa": [],
        "promote_moa": ["PARP_inhibitor"],
        "resistance_phenotype_hint": "phenocopy",
        "confidence": "medium",
        "rationale": "BRCA-WT HRD-high — BRCAness phenotype. Trial gate may require HRD confirmation not germline BRCA.",
    },
}
SCENARIO_D = {
    "code": "D_RESISTANT",
    "name": "HR-Proficient — Likely Resistant",
    "sensitivity_score": 0.05,
    "confidence": "HIGH",
    "reasoning": (
        "No BRCA mutation. Low HRD score. "
        "HR pathway likely intact. "
        "PARP inhibitor is unlikely to produce meaningful response in this tumor phenotype."
    ),
    "clinical_action": "Do not prioritize PARP inhibitor. Consider platinum, IO, or ADC-based strategy.",
    # Wire 2: machine-readable downstream signal for Kill Chain + trial service
    "recommended_pivot": {
        "deprioritize_moa": ["PARP_inhibitor"],
        "promote_moa": ["platinum_rechallenge", "IO", "ADC_trop2"],
        "resistance_phenotype_hint": "hr_proficient",
        "confidence": "high",
        "rationale": "BRCA-WT HRD-low — HR pathway intact, no synthetic lethality target for PARP",
    },
}

# Survival validation reference (from run_survival_analysis.py TCGA-OV analysis)
SURVIVAL_REFERENCE = {
    "cohort": "TCGA-OV",
    "n_patients": 30,
    "hr": 0.69,
    "os_benefit_months": 20.1,
    "hrd_cutoff_used": HRD_CUTOFF,
    "analysis_method": "Cox Proportional Hazards + Kaplan-Meier",
    "ruo_disclaimer": "Research Use Only. Validated on retrospective TCGA-OV cohort."
}


class Evo2GatesService:
    """
    Evo2+Gates PARP Sensitivity Scoring Service.

    Translates patient BRCA mutation status + HRD score into a
    0-1 sensitivity probability with a named clinical scenario.

    Validated: TCGA-OV cohort, HR 0.69, +20.1 months OS.
    DO NOT MODIFY SCORING LOGIC — it is validated.
    """

    def score_patient(
        self,
        ddr_mutations_found: List[str],
        hrd_sum: Optional[float] = 0,
    ) -> Dict[str, Any]:
        """
        Score PARP inhibitor sensitivity for a patient.

        Args:
            ddr_mutations_found: List of DDR gene mutations (e.g., ["BRCA1"])
            hrd_sum: HRD composite score (LOH + TAI + LST). Cutoff = 42.

        Returns:
            Dict with sensitivity_score, scenario, drivers, reasoning,
            survival_reference, clinical_action.
        """
        hrd_sum = hrd_sum or 0
        mutations = [m.upper() for m in (ddr_mutations_found or [])]
        is_brca = "BRCA1" in mutations or "BRCA2" in mutations
        is_hrd_high = hrd_sum >= HRD_CUTOFF

        # THE VALIDATED KERNEL — do not modify
        if is_brca and is_hrd_high:
            scenario = SCENARIO_A
            drivers = ["BRCA1_MUTANT" if "BRCA1" in mutations else "BRCA2_MUTANT", "HRD_HIGH"]
        elif is_brca and not is_hrd_high:
            scenario = SCENARIO_B
            drivers = ["BRCA1_MUTANT" if "BRCA1" in mutations else "BRCA2_MUTANT", "HRD_LOW"]
        elif not is_brca and is_hrd_high:
            scenario = SCENARIO_C
            drivers = ["BRCA_WT", "HRD_HIGH"]
        else:
            scenario = SCENARIO_D
            drivers = ["BRCA_WT", "HRD_LOW"]

        logger.info(
            f"[Evo2Gates] Score: {scenario['sensitivity_score']} | "
            f"Scenario: {scenario['code']} | HRD: {hrd_sum} | BRCA: {is_brca}"
        )

        return {
            "sensitivity_score": scenario["sensitivity_score"],
            "scenario": scenario["name"],
            "scenario_code": scenario["code"],
            "confidence": scenario["confidence"],
            "drivers": drivers,
            "reasoning": scenario["reasoning"],
            "clinical_action": scenario["clinical_action"],
            # Wire 2: downstream pivot signal for Kill Chain + trial service
            # deprioritize_moa: MoA tags to de-rank in trial ranking
            # promote_moa:      MoA tags to surface / boost in trial ranking
            # resistance_phenotype_hint: consumed by ddr_phenotype.py signal_conflict detection
            "recommended_pivot": scenario["recommended_pivot"],
            "inputs": {
                "ddr_mutations": mutations,
                "hrd_sum": hrd_sum,
                "hrd_cutoff": HRD_CUTOFF,
                "is_brca": is_brca,
                "is_hrd_high": is_hrd_high,
            },
            "survival_reference": SURVIVAL_REFERENCE,
        }


# Singleton
_evo2_gates_service: Optional[Evo2GatesService] = None


def get_evo2_gates_service() -> Evo2GatesService:
    """Get singleton Evo2GatesService instance."""
    global _evo2_gates_service
    if _evo2_gates_service is None:
        _evo2_gates_service = Evo2GatesService()
    return _evo2_gates_service
