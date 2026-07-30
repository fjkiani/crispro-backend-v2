"""
Resistance Playbook Service - Disease-Agnostic "What's Next" Logic

Maps detected resistance mechanisms → actionable clinical recommendations.

Supports:
- Multiple Myeloma (MM): DIS3, TP53, cytogenetics, treatment line
- Ovarian Cancer (OV): MAPK, PI3K, DDR/HRD, ABCB1

Architecture: DRY design - shared service with disease-specific mappings.

Created: January 28, 2025
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
import logging

logger = logging.getLogger(__name__)


from api.services.resistance_prophet.schemas import ResistanceSignal
from api.services.resistance_prophet.constants import EvidenceLevel


# ============================================================================
# PLAYBOOK DATA MODELS (lightweight, local to this service)
# ============================================================================

@dataclass
class DrugAlternative:
    drug: str
    drug_class: str
    rationale: str
    evidence_level: EvidenceLevel = EvidenceLevel.EXPERT_OPINION
    priority: int = 5
    source_gene: str = ""
    requires: Optional[List[str]] = None
    pubmed_ref: Optional[str] = None
    adjusted_relative_risk: Optional[float] = None
    cross_resistance: bool = False


@dataclass
class RegimenChange:
    from_regimen: str
    to_regimen: str
    rationale: str
    evidence_level: EvidenceLevel = EvidenceLevel.EXPERT_OPINION


@dataclass
class MonitoringChange:
    mrd_frequency: Optional[str] = None
    ctdna_targets: Optional[List[str]] = None
    imaging_frequency: Optional[str] = None
    biomarker_frequency: Optional[str] = None
    bone_marrow_frequency: Optional[str] = None


@dataclass
class DownstreamHandoff:
    agent: str
    action: str
    payload: Dict[str, Any]
    patient_id: Optional[str] = None


@dataclass
class PlaybookResult:
    alternatives: List[DrugAlternative] = field(default_factory=list)
    regimen_changes: List[RegimenChange] = field(default_factory=list)
    monitoring_changes: MonitoringChange = field(default_factory=MonitoringChange)
    escalation_triggers: List[str] = field(default_factory=list)
    downstream_handoffs: Dict[str, DownstreamHandoff] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)

# ============================================================================
# OVARIAN CANCER PLAYBOOK (Signal-Keyed)
# ============================================================================

OV_RESISTANCE_PLAYBOOK = {
    # Signal 1: DNA Repair Restoration (Mechanism: Reversion)
    # Action: Switch OFF PARP/Platinum (Synthetically Lethal drugs)
    ResistanceSignal.DNA_REPAIR_RESTORATION.value: {
        "mechanism": "HRD Restoration / Reversion",
        "resistance_to": ["parp_inhibitor", "platinum"],
        "alternatives": [
            {
                "drug": "mirvetuximab_soravtansine",
                "drug_class": "adc",
                "rationale": "Switch to FRα-ADC (non-synthetic lethal mechanism)",
                "evidence_level": EvidenceLevel.CLINICAL_TRIAL,
                "priority": 1,
                "requires": ["FR_alpha_POSITIVE"]
            },
            {
                "drug": "bevacizumab",
                "drug_class": "vegf_inhibitor",
                "rationale": "Angiogenesis inhibition remains effective despite HRD restoration",
                "evidence_level": EvidenceLevel.STANDARD_OF_CARE,
                "priority": 1
            },
            {
                "drug": "gemcitabine",
                "drug_class": "antimetabolite",
                "rationale": "Non-platinum chemotherapy",
                "evidence_level": EvidenceLevel.STANDARD_OF_CARE,
                "priority": 2
            }
        ],
        "regimen_changes": [
            {
                "from": "olaparib",
                "to": "mirvetuximab soravtansine",
                "rationale": "Discontinue PARP maintenance. Switch to ADC if FRα+ (Order IHC if status unknown)."
            }
        ],
        "monitoring_changes": {
            "imaging_frequency": "CT every 2 months",
            "biomarker_frequency": "CA-125 monthly"
        }
    },

    # Signal 2: Pathway Escape (Mechanism: Target Loss / Bypass)
    # Action: Switch Drug Class (Target is dead)
    ResistanceSignal.PATHWAY_ESCAPE.value: {
        "mechanism": "Target Pathway Downregulation",
        "resistance_to": ["targeted_therapy"], # Dynamic based on current drug
        "alternatives": [
            {
                "drug": "pembryolizumab",
                "drug_class": "checkpoint_inhibitor",
                "rationale": "Immune checkpoint inhibition (mechanism independent of kinase targets)",
                "evidence_level": EvidenceLevel.CLINICAL_TRIAL,
                "priority": 1,
                "requires": ["tmb_high"] 
            },
            {
                "drug": "letrozole",
                "drug_class": "hormonal_therapy",
                "rationale": "Hormonal maintenance (low toxicity alternative)",
                "evidence_level": EvidenceLevel.STANDARD_OF_CARE,
                "priority": 2
            }
        ],
        "regimen_changes": [],
        "monitoring_changes": {
            "ctdna_targets": ["New_Driver_Mutations"]
        }
    },

    # Legacy Gene Keys (Still supported for hybrid mode)
    "NF1": {
        "relative_risk": 2.10,
        "evidence_level": EvidenceLevel.VALIDATED,
        "validation_source": "TCGA_OV_469",
        "resistance_to": ["platinum"],
        "mechanism": "MAPK pathway activation",
        "alternatives": [
            {
                "drug": "trametinib", 
                "drug_class": "mek_inhibitor",
                "rationale": "Direct MAPK inhibition",
                "evidence_level": EvidenceLevel.CLINICAL_TRIAL,
                "priority": 1
            }
        ]
    }
}


# ============================================================================
# TREATMENT LINE ADJUSTMENTS (Expert Opinion)
# ============================================================================

TREATMENT_LINE_MULTIPLIERS = {
    1: 1.0,   # 1st line: use base RR
    2: 1.2,   # 2nd line: 20% increase (clone evolution)
    3: 1.4,   # 3rd+ line: 40% increase (heavily pre-treated)
}

CROSS_RESISTANCE_MULTIPLIER = 1.3  # Same-class prior exposure


# ============================================================================
# RESISTANCE PLAYBOOK SERVICE
# ============================================================================

class ResistancePlaybookService:
    """
    Disease-Agnostic Resistance Playbook Service
    
    Maps detected resistance mechanisms → actionable next steps:
    - Alternative drugs (ranked by priority)
    - Regimen changes
    - Monitoring updates
    - Escalation triggers
    - Downstream agent handoffs (Drug Efficacy, Care Plan, Monitoring)
    
    Supports: Multiple Myeloma (MM), Ovarian Cancer (OV)
    """
    
    def __init__(self):
        logger.info("ResistancePlaybookService initialized (DRY - OV+MM)")
    
    async def get_next_line_options(
        self,
        disease: str,
        detected_resistance: List[str],  # ["DIS3", "TP53"] or ["NF1", "PIK3CA"]
        current_regimen: Optional[str] = None,
        current_drug_class: Optional[str] = None,
        treatment_line: int = 1,
        prior_therapies: Optional[List[str]] = None,
        cytogenetics: Optional[Dict[str, bool]] = None,  # {"del_17p": True, "t_4_14": False}
        patient_id: Optional[str] = None
    ) -> PlaybookResult:
        """
        Get next-line treatment options based on detected resistance.
        
        Args:
            disease: "myeloma" or "ovarian"
            detected_resistance: List of detected resistance genes
            current_regimen: Current treatment regimen (e.g., "VRd")
            current_drug_class: Current drug class (e.g., "proteasome_inhibitor")
            treatment_line: Treatment line (1, 2, 3+)
            prior_therapies: List of prior drug classes
            cytogenetics: Dict of cytogenetic abnormalities (MM only)
            patient_id: Optional patient ID for handoffs
            
        Returns:
            PlaybookResult with alternatives, regimen changes, monitoring, handoffs
        """
        logger.info(f"ResistancePlaybook: disease={disease}, genes={detected_resistance}, line={treatment_line}")
        
        # Select playbook based on disease
        disease_lower = disease.lower()
        if disease_lower in ["myeloma", "mm", "multiple_myeloma"]:
            playbook = MM_RESISTANCE_PLAYBOOK
            cytogenetics_map = MM_CYTOGENETICS
        elif disease_lower in ["ovarian", "ov", "ovarian_cancer"]:
            playbook = OV_RESISTANCE_PLAYBOOK
            cytogenetics_map = {}  # OV doesn't use cytogenetics
        else:
            logger.warning(f"Unknown disease: {disease}, defaulting to empty playbook")
            return self._empty_result(disease, detected_resistance)
        
        # Collect alternatives from all detected genes
        all_alternatives: List[DrugAlternative] = []
        all_regimen_changes: List[RegimenChange] = []
        all_escalation_triggers: List[str] = []
        combined_monitoring = MonitoringChange()
        
        # Process gene-level resistance
        for gene in detected_resistance:
            gene_upper = gene.upper()
            if gene_upper in playbook:
                gene_info = playbook[gene_upper]
                
                # Get RR adjustment for treatment line
                line_multiplier = TREATMENT_LINE_MULTIPLIERS.get(
                    min(treatment_line, 3), 
                    TREATMENT_LINE_MULTIPLIERS[3]
                )
                
                # Cross-resistance adjustment
                cross_resistance = False
                if prior_therapies and current_drug_class:
                    if current_drug_class.lower() in [p.lower() for p in prior_therapies]:
                        line_multiplier *= CROSS_RESISTANCE_MULTIPLIER
                        cross_resistance = True
                
                # Get base relative risk
                base_rr = gene_info.get("relative_risk", 1.0)
                adjusted_rr = base_rr * line_multiplier if base_rr else None
                
                # Add alternatives
                for alt in gene_info.get("alternatives", []):
                    all_alternatives.append(DrugAlternative(
                        drug=alt["drug"],
                        drug_class=alt["drug_class"],
                        rationale=alt["rationale"],
                        evidence_level=EvidenceLevel(alt.get("evidence_level", EvidenceLevel.EXPERT_OPINION)),
                        priority=alt.get("priority", 5),
                        source_gene=gene_upper,
                        requires=alt.get("requires"),
                        pubmed_ref=alt.get("pubmed_ref")
                    ))
                
                # Add regimen changes
                for change in gene_info.get("regimen_changes", []):
                    if current_regimen and change.get("from", "").lower() == current_regimen.lower():
                        all_regimen_changes.append(RegimenChange(
                            from_regimen=change["from"],
                            to_regimen=change["to"],
                            rationale=change["rationale"],
                            evidence_level=gene_info.get("evidence_level", EvidenceLevel.EXPERT_OPINION)
                        ))
                    elif not current_regimen:
                        # Include if no current regimen specified
                        all_regimen_changes.append(RegimenChange(
                            from_regimen=change["from"],
                            to_regimen=change["to"],
                            rationale=change["rationale"],
                            evidence_level=gene_info.get("evidence_level", EvidenceLevel.EXPERT_OPINION)
                        ))
                
                # Merge monitoring changes
                mon = gene_info.get("monitoring_changes", {})
                if mon.get("mrd_frequency"):
                    combined_monitoring.mrd_frequency = mon["mrd_frequency"]
                if mon.get("ctdna_targets"):
                    if combined_monitoring.ctdna_targets is None:
                        combined_monitoring.ctdna_targets = []
                    combined_monitoring.ctdna_targets.extend(mon["ctdna_targets"])
                if mon.get("imaging_frequency"):
                    combined_monitoring.imaging_frequency = mon["imaging_frequency"]
                if mon.get("biomarker_frequency"):
                    combined_monitoring.biomarker_frequency = mon["biomarker_frequency"]
                if mon.get("bone_marrow_frequency"):
                    combined_monitoring.bone_marrow_frequency = mon["bone_marrow_frequency"]
                
                # Add escalation triggers
                all_escalation_triggers.extend(gene_info.get("escalation_triggers", []))
        
        # Process cytogenetics (MM only)
        if cytogenetics and cytogenetics_map:
            for cyto, present in cytogenetics.items():
                if present and cyto in cytogenetics_map:
                    cyto_info = cytogenetics_map[cyto]
                    
                    # Add cytogenetics-specific alternatives
                    for alt_drug in cyto_info.get("alternatives", []):
                        # Check if already present
                        if not any(a.drug == alt_drug for a in all_alternatives):
                            all_alternatives.append(DrugAlternative(
                                drug=alt_drug,
                                drug_class=f"cytogenetics_{cyto}",
                                rationale=f"Recommended for {cyto}: {cyto_info['mechanism']}",
                                evidence_level=EvidenceLevel(cyto_info.get("evidence_level", EvidenceLevel.LITERATURE_BASED)),
                                priority=1,  # Cytogenetics get high priority
                                source_gene=cyto
                            ))
                    
                    # Intensify monitoring for high-risk cytogenetics
                    if cyto_info.get("interpretation") in ["ULTRA_HIGH_RISK", "HIGH_RISK"]:
                        if not combined_monitoring.mrd_frequency:
                            combined_monitoring.mrd_frequency = "every 2 months"
        
        # Deduplicate and sort alternatives by priority, then by source gene RR
        unique_alternatives = self._deduplicate_alternatives(all_alternatives, playbook)
        
        # Deduplicate other lists
        unique_regimen_changes = list({(r.from_regimen, r.to_regimen): r for r in all_regimen_changes}.values())
        unique_triggers = list(set(all_escalation_triggers))
        
        # Deduplicate ctDNA targets
        if combined_monitoring.ctdna_targets:
            combined_monitoring.ctdna_targets = list(set(combined_monitoring.ctdna_targets))
        
        # Build downstream handoffs
        handoffs = self._build_handoffs(
            disease=disease,
            detected_resistance=detected_resistance,
            alternatives=unique_alternatives,
            regimen_changes=unique_regimen_changes,
            monitoring=combined_monitoring,
            escalation_triggers=unique_triggers,
            current_regimen=current_regimen,
            current_drug_class=current_drug_class,
            patient_id=patient_id
        )
        
        # Build provenance
        provenance = {
            "service_version": "resistance_playbook_v1.0_dry",
            "disease": disease,
            "detected_resistance": detected_resistance,
            "cytogenetics": cytogenetics,
            "treatment_line": treatment_line,
            "prior_therapies": prior_therapies,
            "line_multiplier_applied": TREATMENT_LINE_MULTIPLIERS.get(min(treatment_line, 3), 1.0),
            "cross_resistance_detected": prior_therapies and current_drug_class and 
                                          current_drug_class.lower() in [p.lower() for p in (prior_therapies or [])],
            "playbook_source": "MM_RESISTANCE_PLAYBOOK" if "myeloma" in disease_lower else "OV_RESISTANCE_PLAYBOOK",
            "alternatives_count": len(unique_alternatives),
            "regimen_changes_count": len(unique_regimen_changes)
        }
        
        logger.info(f"ResistancePlaybook: returning {len(unique_alternatives)} alternatives, {len(unique_regimen_changes)} regimen changes")
        
        return PlaybookResult(
            alternatives=unique_alternatives,
            regimen_changes=unique_regimen_changes,
            monitoring_changes=combined_monitoring,
            escalation_triggers=unique_triggers,
            downstream_handoffs=handoffs,
            provenance=provenance
        )
    
    def _deduplicate_alternatives(
        self, 
        alternatives: List[DrugAlternative],
        playbook: Dict
    ) -> List[DrugAlternative]:
        """Deduplicate alternatives, keeping highest priority for each drug"""
        seen = {}
        for alt in alternatives:
            key = alt.drug.lower()
            if key not in seen or alt.priority < seen[key].priority:
                seen[key] = alt
        
        # Sort by priority, then by source gene RR
        result = list(seen.values())
        result.sort(key=lambda a: (
            a.priority,
            -(playbook.get(a.source_gene, {}).get("relative_risk", 0) or 0)
        ))
        
        return result
    
    def _build_handoffs(
        self,
        disease: str,
        detected_resistance: List[str],
        alternatives: List[DrugAlternative],
        regimen_changes: List[RegimenChange],
        monitoring: MonitoringChange,
        escalation_triggers: List[str],
        current_regimen: Optional[str],
        current_drug_class: Optional[str],
        patient_id: Optional[str]
    ) -> Dict[str, DownstreamHandoff]:
        """Build structured handoffs for downstream agents"""
        
        # Get resistance_to classes from alternatives
        resistance_to = list(set(
            alt.drug_class for alt in alternatives 
            if "inhibitor" in alt.drug_class or alt.drug_class in ["imid", "proteasome_inhibitor", "anti_cd38"]
        ))
        
        # Drug Efficacy Agent handoff (Agent 04)
        drug_efficacy_handoff = DownstreamHandoff(
            agent="drug_efficacy",
            action="rerank_drugs",
            payload={
                "avoid_classes": [current_drug_class] if current_drug_class else [],
                "prefer_alternatives": [{"drug": a.drug, "class": a.drug_class, "priority": a.priority} 
                                        for a in alternatives[:5]],
                "resistance_context": {
                    "detected_genes": detected_resistance,
                    "disease": disease
                }
            },
            patient_id=patient_id
        )
        
        # Care Plan Agent handoff (Agent 07)
        care_plan_handoff = DownstreamHandoff(
            agent="care_plan",
            action="update_regimen",
            payload={
                "current_regimen": current_regimen,
                "recommended_regimens": [
                    {"from": r.from_regimen, "to": r.to_regimen, "rationale": r.rationale}
                    for r in regimen_changes
                ],
                "resistance_rationale": f"Resistance detected: {', '.join(detected_resistance)}"
            },
            patient_id=patient_id
        )
        
        # Monitoring Agent handoff (Agent 08)
        monitoring_handoff = DownstreamHandoff(
            agent="monitoring",
            action="intensify_monitoring",
            payload={
                "mrd_frequency": monitoring.mrd_frequency,
                "ctdna_targets": monitoring.ctdna_targets,
                "imaging_frequency": monitoring.imaging_frequency,
                "biomarker_frequency": monitoring.biomarker_frequency,
                "bone_marrow_frequency": monitoring.bone_marrow_frequency,
                "escalation_triggers": escalation_triggers
            },
            patient_id=patient_id
        )
        
        return {
            "drug_efficacy": drug_efficacy_handoff,
            "care_plan": care_plan_handoff,
            "monitoring": monitoring_handoff
        }
    
    def _empty_result(self, disease: str, detected_resistance: List[str]) -> PlaybookResult:
        """Return empty result for unknown disease"""
        return PlaybookResult(
            alternatives=[],
            regimen_changes=[],
            monitoring_changes=MonitoringChange(),
            escalation_triggers=[],
            downstream_handoffs={},
            provenance={
                "service_version": "resistance_playbook_v1.0_dry",
                "disease": disease,
                "detected_resistance": detected_resistance,
                "status": "unknown_disease"
            }
        )


# Singleton instance
_playbook_service: Optional[ResistancePlaybookService] = None


def get_resistance_playbook_service() -> ResistancePlaybookService:
    """Get or create singleton ResistancePlaybookService instance"""
    global _playbook_service
    if _playbook_service is None:
        _playbook_service = ResistancePlaybookService()
    return _playbook_service

