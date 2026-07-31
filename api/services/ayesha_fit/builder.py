"""
Profile Builder for Ayesha Therapy Fit.
Constructs analysis profiles for L1, L2, and L3 by merging scenarios.
"""
from typing import Dict, Any, List, Optional
import copy

from .constants import AYESHA_BASE_PROFILE
from .scenarios import L2_SCENARIOS, L3_SCENARIOS, BASELINE_EXPR
from .utils import normalize_scenario_payload

def _add_profile_aliases(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    TF2-SLOP-002: Add canonical shape aliases expected by SPE/IO consumers.

    Adds:
      - profile['germline'] = {'mutations': germline_mutations}
        (alias of top-level germline_mutations list; SPE reads germline.mutations)
      - profile['expression_data'] = tumor_context['expression'] or None
        (canonical key for expression dict; SPE/IO read profile['expression_data'])

    These are additive aliases — they do not remove or rename existing keys.
    """
    # Germline alias
    if "germline" not in profile:
        profile["germline"] = {
            "mutations": list(profile.get("germline_mutations") or [])
        }

    # Expression data alias (canonical key for SPE/IO consumers)
    if "expression_data" not in profile:
        tc = profile.get("tumor_context") or {}
        profile["expression_data"] = tc.get("expression")  # None if absent

    return profile


def build_profile_for_level(
    level: str,
    scenario_id: Optional[str] = None,
    l3_scenario_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Construct an Ayesha profile for L1/L2/L3 using the same scenario rules as /analyze.
    """
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3"):
        raise ValueError(f"Invalid level: {level}")

    if lvl == "l1":
        return _add_profile_aliases(copy.deepcopy(AYESHA_BASE_PROFILE))

    from .validation import validate_scenario # circular import avoidance if inside func? 
    # Actually, builder depends on validation, validation depends on builder.
    # Let's move validate_scenario to validation.py, but validation.py needs build helpers?
    # validate_scenario doesn't need build_mutations generally, it checks the raw dict.
    # But validate_demo_scenarios checks build output.
    # To fix circularity:
    # 1. basic validation logic in utils (schema check)? No.
    # 2. validate_scenario is strictly schema/payload check. Put in utils or validation.
    # Let's import inside function for now or restructure.
    # Moving validate_scenario to validation is best.
    
    # We will assume validate_scenario is available in validation module.

    if lvl == "l2":
        scenario_key = scenario_id or "L2A_HRDhi_TMBhi"
        if scenario_key not in L2_SCENARIOS:
            raise ValueError(f"Invalid L2 scenario_id: {scenario_key}")
        scenario = normalize_scenario_payload("L2", scenario_key, L2_SCENARIOS[scenario_key])
        
        # Simple local validation call or ensure caller did it
        # For builder, we assume data integrity or check basic keys.
        # We can skip strict validation here if we trust the source (constant).
        # But if user input, validation matters.
        # Let's assume input is validated by service layer before calling builder if crucial, 
        # but builder should enforce consistency.
        
        profile = copy.deepcopy(AYESHA_BASE_PROFILE)
        
        # Tag mutations from scenario as inferred
        muts = scenario.get("somatic_mutations", [])
        for m in muts:
            m["data_origin"] = "scenario_inferred"
            
        profile["somatic_mutations"] = muts
        profile["tumor_context"].update(scenario["tumor_context_additions"])
        if "completeness_score" in scenario:
            profile["tumor_context"]["completeness_score"] = scenario["completeness_score"]

        # REAL TWIN: Merge SAE features override from scenario into profile
        # This activates Resistance Prophet with non-zero features (Diamond SAE IDs)
        sae_override = scenario.get("sae_features_override")
        if sae_override:
            base_sae = profile.get("sae_features") or {}
            merged = {**base_sae}
            for key in ("features", "expression"):
                if key in sae_override:
                    merged.setdefault(key, {})
                    merged[key].update(sae_override[key])
            # Merge top-level scalar keys (e.g. dna_repair_deficiency, source)
            for key in sae_override:
                if key not in ("features", "expression"):
                    merged[key] = sae_override[key]
            profile["sae_features"] = merged

        # Tripwire check done in service usually
        pass 

        return _add_profile_aliases(profile)

    # lvl == "l3"
    l3_l2_key = scenario_id or "L2A_HRDhi_TMBhi"
    if l3_l2_key not in L2_SCENARIOS:
        raise ValueError(f"Invalid L2 scenario_id for L3: {l3_l2_key}")
    l3_key = l3_scenario_id or "L3A_VEGFhigh_CA125high"
    if l3_key not in L3_SCENARIOS:
        raise ValueError(f"Invalid L3 scenario_id: {l3_key}")

    l2 = normalize_scenario_payload("L2", l3_l2_key, L2_SCENARIOS[l3_l2_key])
    l3 = normalize_scenario_payload("L3", l3_key, L3_SCENARIOS[l3_key])

    profile = copy.deepcopy(AYESHA_BASE_PROFILE)
    
    # Merge and tag mutations
    l2_muts = l2.get("somatic_mutations", [])
    for m in l2_muts:
        m["data_origin"] = "scenario_inferred"
        
    profile["somatic_mutations"] = l2_muts
    profile["tumor_context"].update(l2["tumor_context_additions"])
    profile["tumor_context"].update(l3["tumor_context_additions"])
    if "completeness_score" in l3:
        profile["tumor_context"]["completeness_score"] = l3["completeness_score"]
    elif "completeness_score" in l2:
        profile["tumor_context"]["completeness_score"] = l2["completeness_score"]
    # Removed hardcoded completeness logic (0.92) - relying on downstream calc

    return _add_profile_aliases(profile)


def calculate_completeness_level(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate completeness level from full profile.
    """
    tumor_context = profile.get("tumor_context", {})
    completeness = tumor_context.get("completeness_score", 0.0)
    
    # Read mutations from profile top-level
    has_germline = bool(profile.get("germline_mutations") or [])
    has_somatic_ngs = any(
        m.get("hgvs_p") is not None and m.get("hgvs_p") != ""
        for m in profile.get("somatic_mutations", [])
    )
    
    # Other fields read from tumor_context
    has_ihc = bool(tumor_context.get("pd_l1_status") or tumor_context.get("er_status"))
    has_hrd = tumor_context.get("hrd_score") is not None
    has_tmb = tumor_context.get("tmb") is not None
    has_expression = bool(tumor_context.get("expression"))
    has_ca125 = tumor_context.get("ca125_value") is not None
    
    if completeness >= 0.9:
        level = "L3"
        level_name = "Complete"
    elif completeness >= 0.7:
        level = "L2"
        level_name = "Good"
    elif completeness >= 0.3:
        level = "L1"
        level_name = "Partial"
    else:
        level = "L0"
        level_name = "Minimal"
    
    missing = []
    if not has_somatic_ngs:
        missing.append("NGS somatic mutations (genomic coordinates)")
    if not has_hrd:
        missing.append("HRD score")
    if not has_tmb:
        missing.append("TMB score")
    if not has_expression:
        missing.append("RNA expression data")
    if not has_ca125:
        missing.append("CA-125 lab values")
    
    return {
        "level": level,
        "level_name": level_name,
        "completeness_score": completeness,
        "has_germline": has_germline,
        "has_somatic_ngs": has_somatic_ngs,
        "has_ihc": has_ihc,
        "has_hrd": has_hrd,
        "has_tmb": has_tmb,
        "has_expression": has_expression,
        "has_ca125": has_ca125,
        "missing": missing,
        "confidence_cap": {
            "L0": 0.4,
            "L1": 0.6,
            "L2": None,
            "L3": None
        }.get(level, 0.4)
    }


def build_mutations_for_api(
    profile: Dict[str, Any],
    *,
    return_dropped: bool = False,
) -> Any:
    """Build mutations list for Therapy Fit API.

    When *return_dropped* is True the return type changes to a tuple:
        (mutations_used: List[Dict], mutations_dropped: List[Dict])
    where each dropped entry carries ``gene``, ``reason``, and ``raw`` keys.

    Default (return_dropped=False) preserves backward compatibility — returns
    only the mutations_used list.
    """
    mutations: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []

    # --- germline ---
    for mut in profile.get("germline_mutations", []):
        hgvs_p = mut.get("hgvs_p") or mut.get("hgvsp")
        hgvs_c = mut.get("hgvs_c") or mut.get("hgvsc")
        if hgvs_p:
            mutations.append({
                "gene": mut["gene"],
                "hgvs_p": hgvs_p,
                "hgvs_c": hgvs_c,
                "consequence": mut.get("consequence"),
                "classification": mut.get("classification"),
                "origin": "germline",
            })
        else:
            dropped.append({
                "gene": mut.get("gene", "unknown"),
                "origin": "germline",
                "reason": "no hgvs_p — cannot build sequence-scoring request",
                "raw": {k: v for k, v in mut.items() if k != "data_origin"},
            })

    # --- somatic ---
    for mut in profile.get("somatic_mutations", []):
        hgvs_p = mut.get("hgvs_p") or mut.get("hgvsp")
        hgvs_c = mut.get("hgvs_c") or mut.get("hgvsc")
        if hgvs_p:
            mut_dict: Dict[str, Any] = {
                "gene": mut["gene"],
                "hgvs_p": hgvs_p,
                "hgvs_c": hgvs_c,
                "consequence": mut.get("consequence"),
                "origin": "somatic",
            }
            if mut.get("data_origin"):
                mut_dict["data_origin"] = mut["data_origin"]
            for coord in ("chrom", "pos", "ref", "alt"):
                if mut.get(coord) is not None:
                    mut_dict[coord] = mut[coord]
            mutations.append(mut_dict)
        else:
            dropped.append({
                "gene": mut.get("gene", "unknown"),
                "origin": "somatic",
                "reason": "no hgvs_p — variant (e.g. amplification/CNA) cannot be sequence-scored",
                "variant_type": mut.get("variant_type"),
                "raw": {k: v for k, v in mut.items() if k != "data_origin"},
            })

    if return_dropped:
        return mutations, dropped
    return mutations


def build_prophet_mutations_for_api(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build the mutation list for the Resistance Prophet.

    RES-E2E-G2: build_mutations_for_api drops any somatic variant without an
    hgvs_p (amplification/CNA "cannot be sequence-scored"). That is correct for
    the sequence-scoring efficacy engine but wrong for the Prophet, which detects
    copy-number resistance drivers (e.g. CCNE1 amplification) via
    detect_genomic_resistance._is_cna_event. This builder preserves CNA-bearing
    dicts (alteration_type / copy_state / copy_number_gain) alongside SNVs so CNA
    reaches the Prophet instead of being silently dropped.
    """
    prophet_muts: List[Dict[str, Any]] = []

    # Germline (sequence variants only — CNA germline not modeled here)
    for mut in profile.get("germline_mutations", []):
        hgvs_p = mut.get("hgvs_p") or mut.get("hgvsp")
        if hgvs_p:
            prophet_muts.append({
                "gene": mut["gene"],
                "hgvs_p": hgvs_p,
                "hgvs_c": mut.get("hgvs_c") or mut.get("hgvsc"),
                "consequence": mut.get("consequence"),
                "classification": mut.get("classification"),
                "origin": "germline",
            })

    # Somatic: keep SNVs AND CNA events
    for mut in profile.get("somatic_mutations", []):
        hgvs_p = mut.get("hgvs_p") or mut.get("hgvsp")
        hgvs_c = mut.get("hgvs_c") or mut.get("hgvsc")
        variant_type = (mut.get("variant_type") or "").lower()
        is_cna = (
            mut.get("alteration_type") is not None
            or mut.get("copy_number_gain") is not None
            or mut.get("copy_state") is not None
            or variant_type in {"amplification", "cna", "cnv", "copy_number", "deletion"}
        )
        if hgvs_p:
            mut_dict: Dict[str, Any] = {
                "gene": mut["gene"],
                "hgvs_p": hgvs_p,
                "hgvs_c": hgvs_c,
                "consequence": mut.get("consequence"),
                "origin": "somatic",
            }
            for coord in ("chrom", "pos", "ref", "alt"):
                if mut.get(coord) is not None:
                    mut_dict[coord] = mut[coord]
            prophet_muts.append(mut_dict)
        elif is_cna:
            # CNA event: emit the exact keys detect_genomic_resistance._is_cna_event reads
            copy_state = mut.get("copy_state")
            if copy_state is None:
                copy_state = "deletion" if variant_type == "deletion" else "amplification"
            prophet_muts.append({
                "gene": mut["gene"],
                "alteration_type": mut.get("alteration_type") or "CNA",
                "copy_state": copy_state,
                "copy_number_gain": mut.get("copy_number_gain") if mut.get("copy_number_gain") is not None else (copy_state == "amplification"),
                "consequence": mut.get("consequence"),
                "origin": "somatic",
            })

    return prophet_muts


def build_tumor_context_for_api(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Build tumor context for Therapy Fit API."""
    tc = profile.get("tumor_context", {})
    
    tumor_context = {
        "completeness_score": tc.get("completeness_score", 0.55),
        "somatic_mutations": [
            {
                "gene": m["gene"],
                "hgvs_p": (m.get("hgvs_p") or m.get("hgvsp")),
                "consequence": m.get("consequence")
            }
            for m in profile.get("somatic_mutations", [])
            if (m.get("hgvs_p") or m.get("hgvsp"))
        ]
    }
    
    # Add biomarkers if available
    hrd_score = tc.get("hrd_score") if tc.get("hrd_score") is not None else tc.get("hrdscore")
    if hrd_score is not None:
        tumor_context["hrd_score"] = hrd_score
    hrd_status = tc.get("hrd_status") or tc.get("hrdstatus")
    if hrd_status:
        tumor_context["hrd_status"] = hrd_status

    tmb = tc.get("tmb") if tc.get("tmb") is not None else (tc.get("tmb_score") if tc.get("tmb_score") is not None else tc.get("tmbscore"))
    if tmb is not None:
        tumor_context["tmb"] = tmb
    tmb_status = tc.get("tmb_status") or tc.get("tmbstatus")
    if tmb_status:
        tumor_context["tmb_status"] = tmb_status

    msi_status = tc.get("msi_status") or tc.get("msistatus")
    if msi_status:
        tumor_context["msi_status"] = msi_status
    if tc.get("pd_l1_status"):
        tumor_context["pd_l1_status"] = tc["pd_l1_status"]
        tumor_context["pd_l1_cps"] = tc.get("pd_l1_cps")
    if tc.get("er_status"):
        tumor_context["er_status"] = tc["er_status"]
        tumor_context["er_percent"] = tc.get("er_percent")
    
    # Add expression if available
    if tc.get("expression"):
        tumor_context["expression"] = tc["expression"]
        if tc.get("expression_source"):
            tumor_context["expression_source"] = tc["expression_source"]
    
    # Add CA-125 if available
    ca125_value = tc.get("ca125_value") if tc.get("ca125_value") is not None else tc.get("ca125value")
    if ca125_value is not None:
        tumor_context["ca125_value"] = ca125_value
        tumor_context["ca125_units"] = tc.get("ca125_units") or tc.get("ca125units") or "U/mL"
    # Add Sig7 if available
    sig7_exposure = tc.get("sig7_exposure")
    if sig7_exposure is not None:
        tumor_context["sig7_exposure"] = sig7_exposure
        
    # Add Genome Build if available (for transparency)
    genome_build = tc.get("genome_build") or tc.get("assembly")
    if genome_build:
        tumor_context["genome_build"] = genome_build
        
    # Patch for Phase 4 Resistance Wiring
    if tc.get("ctdna_status"):
        tumor_context["ctdna_status"] = tc["ctdna_status"]
    
    return tumor_context


def determine_required_tests(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Determine required tests to unlock next levels based on profile state.
    Returns array of structured test recommendations for UI.
    """
    tests = []
    
    # Check L2 (HRD/TMB)
    tc = profile.get("tumor_context", {})
    has_hrd = tc.get("hrd_score") is not None
    has_tmb = tc.get("tmb") is not None
    
    if not has_hrd:
        tests.append({
            "test": "HRD Assay (Myriad MyChoice or similar)",
            "unlocks": ["L2: PARP Sensitivity Prediction", "L2: Platinum Response"],
            "why": "Required to determine if the tumor has Homologous Recombination Deficiency (HRD), a key biomarker for PARP inhibitors.",
            "status": "missing",
            "source": "recommended"
        })
        
    if not has_tmb:
        tests.append({
            "test": "Comprehensive Genomic Profiling (CGP) for TMB",
            "unlocks": ["L2: Immunotherapy Eligibility"],
            "why": "Tumor Mutational Burden (TMB) predicts response to checkpoint inhibitors (Keytruda, etc).",
            "status": "missing",
            "source": "recommended"
        })
        
    # Check L3 (Expression / CA-125)
    has_expr = bool(tc.get("expression"))
    has_ca125 = tc.get("ca125_value") is not None
    
    if not has_expr:
        tests.append({
            "test": "RNA Sequencing (Transcriptome)",
            "unlocks": ["L3: Pathway Activation Scores", "L3: Mechanism of Action"],
            "why": "needed to measure actual pathway activity (e.g. VEGF, MAPK) beyond just DNA mutations.",
            "status": "missing",
            "source": "recommended"
        })
        
    if not has_ca125:
        tests.append({
            "test": "Serum CA-125 Level",
            "unlocks": ["L3: Tumor Burden Baseline"],
            "why": "Baseline CA-125 is critical for tracking response dynamics.",
            "status": "missing",
            "source": "recommended"
        })
    else:
        # Check for kinetics (history) - mock check for now since profile only has snapshot
        # In a real patient record we would check history length. 
        # For now, always suggest Serial if we have one point.
        tests.append({
            "test": "Serial CA-125 (>=2 timepoints)", 
            "unlocks": ["Resistance Signal: CA125KINETICS"], 
            "why": "Single point is not enough. We need accumulation to detect 'Doubling Time' signals.", 
            "status": "missing", # Assumption: single point provided in snapshot
            "source": "recommended"
        })

    return tests

