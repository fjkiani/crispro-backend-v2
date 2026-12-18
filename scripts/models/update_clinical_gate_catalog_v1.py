#!/usr/bin/env python3
"""Enrich `therapy_fit_v4_clinical_gate_catalog_v1.json` with:
  1. Generic `surface_antigen_gate_schema` (antigen -> IHC/RNA fields + MoA keys + ineligible flag)
  2. Generic `organ_toxicity_hold_schema` (toxicity class -> clinical hold fields + MoA keys)
  3. Empirical `clinical_phase_registry` joining ChEMBL/FDA `max_clinical_phase` and
     live `active_human_nct_count` parsed directly from `compiled_609_trials_bilinear_8d_v2.json`.
  4. Structured `target_antigens` and `organ_toxicity_class` on `door1_candidates`.

Recomputes `canonical_payload_sha256` deterministically.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[4]
CATALOG_PATH = (
    REPO_ROOT
    / "oncology-coPilot"
    / "oncology-backend-minimal"
    / "api"
    / "resources"
    / "models"
    / "therapy_fit_v4_clinical_gate_catalog_v1.json"
)
TRIALS_609_PATH = (
    REPO_ROOT
    / "oncology-coPilot"
    / "oncology-backend-minimal"
    / "api"
    / "resources"
    / "compiled_609_trials_bilinear_8d_v2.json"
)


def _canonical_sha(payload: Dict[str, Any]) -> str:
    clone = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    blob = json.dumps(clone, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _count_active_ncts_in_609(trials: List[Dict[str, Any]], search_terms: List[str]) -> List[str]:
    if not search_terms:
        return []
    pats = [re.compile(r"\b" + re.escape(t.lower()) + r"\b") for t in search_terms]
    hits: List[str] = []
    for tr in trials:
        nct = str(tr.get("nct_id") or "").strip().upper()
        if not nct:
            continue
        blob = " ".join(
            [
                str(tr.get("title") or ""),
                str(tr.get("brief_title") or ""),
                " ".join(str(x) for x in (tr.get("interventions_list") or [])),
            ]
        ).lower()
        if any(p.search(blob) for p in pats):
            hits.append(nct)
    return sorted(set(hits))


def main() -> None:
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    trials_raw = json.loads(TRIALS_609_PATH.read_text(encoding="utf-8"))
    raw_t = trials_raw.get("trials") or []
    trials: List[Dict[str, Any]] = list(raw_t.values()) if isinstance(raw_t, dict) else list(raw_t)

    # 1. Generic surface antigen gate schema (IHC overrides RNA when measured negative)
    cat["surface_antigen_gate_schema"] = {
        "FOLR1": {
            "rna_z_attr": "z_FOLR1",
            "ihc_status_attr": "folr1_ihc_status",
            "ihc_pct_attr": "folr1_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "ABSENT", "0", "0%", "<1%"],
            "moa_24d_keys": ["FOLR1_ADC"],
            "ineligible_flag": "FOLR1_NEGATIVE_INELIGIBLE",
        },
        "CDH6": {
            "rna_z_attr": "z_CDH6",
            "ihc_status_attr": "cdh6_ihc_status",
            "ihc_pct_attr": "cdh6_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "ABSENT", "0", "0%", "<1%"],
            "moa_24d_keys": ["CDH6_ADC"],
            "ineligible_flag": "CDH6_NEGATIVE_INELIGIBLE",
        },
        "TACSTD2": {
            "rna_z_attr": "z_TACSTD2",
            "ihc_status_attr": "trop2_ihc_status",
            "ihc_pct_attr": "trop2_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "ABSENT", "0", "0%", "<1%"],
            "moa_24d_keys": ["TROP2_ADC"],
            "ineligible_flag": "TACSTD2_NEGATIVE_INELIGIBLE",
        },
        "CEACAM5": {
            "rna_z_attr": "z_CEACAM5",
            "ihc_status_attr": "ceacam5_ihc_status",
            "ihc_pct_attr": "ceacam5_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "ABSENT", "0", "0%", "<1%"],
            "moa_24d_keys": ["CEACAM5_ADC"],
            "ineligible_flag": "CEACAM5_NEGATIVE_INELIGIBLE",
        },
        "ERBB2": {
            "rna_z_attr": "z_ERBB2",
            "ihc_status_attr": "her2_ihc_status",
            "ihc_pct_attr": "her2_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "0", "IHC 0"],
            "moa_24d_keys": ["HER2_ADC"],
            "ineligible_flag": "ERBB2_NEGATIVE_INELIGIBLE",
        },
        "MUC16": {
            "rna_z_attr": "z_MUC16",
            "ihc_status_attr": "muc16_ihc_status",
            "ihc_pct_attr": "muc16_ihc_pct",
            "ihc_pct_threshold": 1.0,
            "ineligible_ihc_statuses": ["NEGATIVE", "ABSENT"],
            "moa_24d_keys": [],
            "ineligible_flag": "MUC16_NEGATIVE_INELIGIBLE",
        },
    }

    # 2. Generic organ-toxicity clinical hold schema
    cat["organ_toxicity_hold_schema"] = {
        "anti_vegf_proteinuria": {
            "reason_attr": "bevacizumab_contraindicated_reason",
            "withhold_reason_tokens": ["PROTEINURIA", "NEPHROTIC", "THROMBOTIC_MICROANGIOPATHY", "GI_PERFORATION"],
            "moa_24d_keys": ["Anti_VEGF_Bev", "Anti_VEGF_Bevacizumab"],
            "hold_flag": "WITHHOLD_BEVACIZUMAB_CLINICAL_HOLD_PROTEINURIA",
        },
    }

    # 3. Annotate door1_candidates with structured target_antigens & organ_toxicity_class
    for cand in cat.get("door1_candidates") or []:
        cid = str(cand.get("id") or "")
        adc_ags = cand.get("adc_antigens") or []
        if adc_ags:
            cand["target_antigens"] = [str(a).replace("z_", "").upper() for a in adc_ags]
        elif cand.get("target_antigen"):
            cand["target_antigens"] = [str(cand["target_antigen"]).upper()]
        else:
            cand["target_antigens"] = []
        if cid == "gem_carbo_backbone":
            cand["organ_toxicity_class"] = None  # Bevacizumab add-on is modulated dynamically by ICON7 + clinical hold
        else:
            cand.setdefault("organ_toxicity_class", None)

    # 4. Empirical ChEMBL/FDA clinical-phase metadata + live 609-trial NCT join
    #    Phase 4 = FDA Approved, Phase 1-3 = Active Human Clinical Trial, Phase 0 = Preclinical Mechanistic Probe
    chembl_phase_table: Dict[str, Dict[str, Any]] = {
        # Door 2 candidates (explicitly distinguishing clinical drugs from preclinical probes)
        "navitoclax": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["dt2216", "navitoclax", "abt-263"],
            "pinned_ncts": ["NCT06964009"],
            "source": "ChEMBL_CHEMBL443684+CTgov_NCT06964009_DT2216",
        },
        "dt2216": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["dt2216"],
            "pinned_ncts": ["NCT06964009"],
            "source": "CTgov_NCT06964009_DT2216",
        },
        "dasatinib": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["cml", "all", "hematologic"],
            "trial_terms": ["dasatinib"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1421+FDA_NDA021986",
        },
        "paricalcitol": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["secondary_hyperparathyroidism"],
            "trial_terms": ["paricalcitol"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1534+FDA_NDA020819",
        },
        "everolimus": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["breast", "renal", "neuroendocrine", "brain"],
            "trial_terms": ["everolimus"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1908360+FDA_NDA022334",
        },
        "mebendazole": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["anthelmintic"],
            "trial_terms": ["mebendazole"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL685+FDA_NDA017481",
        },
        "wehi-539": {
            "max_clinical_phase": 0,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["wehi-539", "wehi539"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL3353410_preclinical_phase0_probe",
        },
        "abt-737": {
            "max_clinical_phase": 0,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["abt-737", "abt737"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL2368925_preclinical_phase0_probe",
        },
        "wye-125132": {
            "max_clinical_phase": 0,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["wye-125132", "wye125132"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1236962_preclinical_phase0_probe",
        },
        # Door 1 & Pan-Cancer Clinical Drugs
        "gemcitabine": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "breast", "lung", "pancreatic"],
            "trial_terms": ["gemcitabine"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL888+FDA_NDA020509",
        },
        "carboplatin": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "lung", "breast"],
            "trial_terms": ["carboplatin"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1351+FDA_NDA019880",
        },
        "ceralasertib": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["ceralasertib", "azd6738"],
            "pinned_ncts": ["NCT03462342"],
            "source": "ChEMBL_CHEMBL3890988+CTgov_Phase2",
        },
        "berzosertib": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["berzosertib", "m6620", "vx-970"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL3989938+CTgov_Phase2",
        },
        "adavosertib": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["adavosertib", "azd1775", "mk-1775"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1976040+CTgov_Phase2",
        },
        "zenosertib": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["zenosertib", "zn-c3", "azenosertib", "apr-1051"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL4650317+CTgov_Phase2",
        },
        "camonsertib": {
            "max_clinical_phase": 2,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["camonsertib", "rp-3500", "lunresertib", "rp-6306", "eci-830"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL5095485+CTgov_Phase2",
        },
        "doxorubicin": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "breast", "sarcoma", "hematologic"],
            "trial_terms": ["doxorubicin", "doxil"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL53463+FDA_NDA050718",
        },
        "mirvetuximab_soravtansine": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian"],
            "trial_terms": ["mirvetuximab"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL3833339+FDA_BLA761310",
        },
        "raludotatug_deruxtecan": {
            "max_clinical_phase": 3,
            "fda_approved": False,
            "on_label_lineages": [],
            "trial_terms": ["raludotatug", "sofetabart", "ds-6000", "ly4170156"],
            "pinned_ncts": ["NCT07213804"],
            "source": "CTgov_Phase3_REJOICE_Ovarian",
        },
        "datopotamab_deruxtecan": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["breast", "lung"],
            "trial_terms": ["datopotamab", "dato-dxd"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL4650449+FDA_BLA761394",
        },
        "pembrolizumab": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "lung", "melanoma", "colorectal", "breast", "endometrial", "cervical", "pan_solid_tumor"],
            "trial_terms": ["pembrolizumab", "dostarlimab"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL3137343+FDA_BLA125514",
        },
        "olaparib": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "breast", "pancreatic", "prostate"],
            "trial_terms": ["olaparib", "niraparib"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL521686+FDA_NDA208558",
        },
        "bevacizumab": {
            "max_clinical_phase": 4,
            "fda_approved": True,
            "on_label_lineages": ["ovarian", "colorectal", "lung", "brain", "renal", "cervical"],
            "trial_terms": ["bevacizumab"],
            "pinned_ncts": [],
            "source": "ChEMBL_CHEMBL1201583+FDA_BLA125085",
        },
    }

    clinical_phase_registry: Dict[str, Dict[str, Any]] = {}
    for k, meta in sorted(chembl_phase_table.items()):
        found_ncts = _count_active_ncts_in_609(trials, meta["trial_terms"])
        merged_ncts = sorted(set(found_ncts) | set(meta["pinned_ncts"]))
        clinical_phase_registry[k] = {
            "max_clinical_phase": int(meta["max_clinical_phase"]),
            "fda_approved": bool(meta["fda_approved"]),
            "on_label_lineages": list(meta["on_label_lineages"]),
            "active_human_nct_count": len(merged_ncts),
            "matched_609_ncts": merged_ncts[:10],
            "source": str(meta["source"]),
        }

    cat["clinical_phase_registry"] = clinical_phase_registry

    # Also mirror max_clinical_phase + active_human_nct_count directly onto door2_candidates_meta
    for d2k, d2m in (cat.get("door2_candidates_meta") or {}).items():
        reg = clinical_phase_registry.get(d2k.lower())
        if reg:
            d2m["max_clinical_phase"] = reg["max_clinical_phase"]
            d2m["active_human_nct_count"] = reg["active_human_nct_count"]
            d2m["clinical_phase_source"] = reg["source"]

    # Recompute canonical payload SHA-256
    cat["canonical_payload_sha256"] = _canonical_sha(cat)
    CATALOG_PATH.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {CATALOG_PATH}")
    print(f"  surface_antigen_gate_schema keys = {list(cat['surface_antigen_gate_schema'].keys())}")
    print(f"  clinical_phase_registry count    = {len(clinical_phase_registry)}")
    for k in ("navitoclax", "dasatinib", "paricalcitol", "everolimus", "mebendazole", "wehi-539", "abt-737", "wye-125132"):
        r = clinical_phase_registry[k]
        print(f"    {k:15s}: phase={r['max_clinical_phase']} fda={r['fda_approved']} ncts={r['active_human_nct_count']}")
    print(f"  canonical_payload_sha256         = {cat['canonical_payload_sha256']}")


if __name__ == "__main__":
    main()
