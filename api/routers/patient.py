"""
Patient Router - Handles patient profile and data management

Author: Zo
Date: January 2025
Updated: January 2025 - Added auto tumor context generation for sporadic gates
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
import logging

logger = logging.getLogger(__name__)

# Import services for auto-generating tumor context
try:
    from ..services.tumor_quick_intake import generate_level0_tumor_context
    from ..services.input_completeness import compute_input_completeness
    TUMOR_SERVICES_AVAILABLE = True
except ImportError:
    logger.warning("Tumor quick intake services not available - auto-generation disabled")
    TUMOR_SERVICES_AVAILABLE = False

router = APIRouter(prefix="/api/patient", tags=["patient"])
emr_router = APIRouter(prefix="/api/patients", tags=["emr-patients"])


class PatientProfile(BaseModel):
    """Patient profile & clinician EHR chart schema (structured inputs only — zero precomputed mock drug scores)."""
    user_id: str
    mrn: Optional[str] = None
    full_name: Optional[str] = None
    cancer_type: Optional[str] = None
    disease: str = "ovarian_cancer_hgs"
    stage: Optional[str] = None
    treatment_line: int = 0
    germline_status: Optional[str] = None
    demographics: Optional[Dict[str, Any]] = None
    biomarkers: Optional[Dict[str, Any]] = None
    tumor_context: Optional[Dict[str, Any]] = None
    germline_variants: Optional[List[Dict[str, Any]]] = None
    ca125_value: Optional[float] = None
    ca125_history: Optional[List[Dict[str, Any]]] = None
    progress_notes: Optional[List[Dict[str, Any]]] = None
    tumor_board_decisions: Optional[List[Dict[str, Any]]] = None
    expression_data: Optional[Dict[str, Any]] = None
    triage_alert: Optional[str] = None
    priority: Optional[str] = None
    therapy_fit_v4_input: Optional[Dict[str, Any]] = None
    location_state: Optional[str] = None
    location_city: Optional[str] = None


class PatientProfileUpdate(BaseModel):
    """Patient profile / EMR chart update schema"""
    patient_id: Optional[str] = None
    mrn: Optional[str] = None
    cancer_type: Optional[str] = None
    disease: Optional[str] = None
    stage: Optional[str] = None
    treatment_line: Optional[int] = None
    germline_status: Optional[str] = None
    demographics: Optional[Dict[str, Any]] = None
    biomarkers: Optional[Dict[str, Any]] = None
    tumor_context: Optional[Dict[str, Any]] = None
    germline_variants: Optional[List[Dict[str, Any]]] = None
    ca125_value: Optional[float] = None
    ca125_history: Optional[List[Dict[str, Any]]] = None
    progress_notes: Optional[List[Dict[str, Any]]] = None
    tumor_board_decisions: Optional[List[Dict[str, Any]]] = None
    expression_data: Optional[Dict[str, Any]] = None
    ngs_provenance: Optional[Dict[str, Any]] = None
    triage_alert: Optional[str] = None
    priority: Optional[str] = None
    therapy_fit_v4_input: Optional[Dict[str, Any]] = None
    location_state: Optional[str] = None
    location_city: Optional[str] = None
    full_name: Optional[str] = None
    # Optional biomarkers for Quick Intake (L0/L1 support)
    tmb: Optional[float] = None  # Tumor mutational burden
    msi_status: Optional[str] = None  # MSI-H / MSS
    hrd_score: Optional[float] = None  # HRD score (0-100)
    platinum_response: Optional[str] = None  # sensitive/resistant/refractory (for ovarian/breast)
    somatic_mutations: Optional[List[Dict[str, Any]]] = None  # Partial mutation list


def _build_seeded_emr_profiles() -> Dict[str, PatientProfile]:
    """
    Seed structured de-identified Molecular Tumor Board charts matching `/api/population/triage_list`.
    Strictly stores structured clinical, genomic, transcriptomic, and kinetic inputs only.
    All drug rankings, door states, blacklists, and 8D×24 trial scores are computed live by backend engines.
    """
    ak_profile = PatientProfile(
        user_id="PT-0041",
        mrn="MRN-AK-0041",
        full_name="A.K. (Patient AK)",
        cancer_type="hgsoc",
        disease="ovarian_cancer_hgs",
        stage="IVB",
        treatment_line=1,
        germline_status="positive",
        location_state="NY",
        location_city="New York",
        triage_alert="CA-125 unfavorable KELIM (K=0.87); MBD4 homozygous LOF + TP53 R175H",
        priority="HIGH",
        demographics={"age": 40, "sex": "Female", "ecog": 1, "histology": "High-Grade Serous Ovarian Carcinoma"},
        germline_variants=[
            {
                "gene": "MBD4",
                "hgvs_p": "p.K431Nfs*54",
                "hgvs_c": "c.1293delA",
                "consequence": "frameshift_variant",
                "classification": "pathogenic",
                "zygosity": "homozygous",
            },
            {
                "gene": "PDGFRA",
                "hgvs_p": "p.S755P",
                "hgvs_c": "c.2263T>C",
                "consequence": "missense_variant",
                "classification": "VUS",
                "zygosity": "heterozygous",
            },
        ],
        biomarkers={
            "msi_status": "MSS",
            "pd_l1_cps": 10,
            "er_percent": 50,
            "hrd_score": None,
            "tmb": None,
            "kelim_k": 0.87,
            "kelim_category": "unfavorable",
        },
        tumor_context={
            "completeness_score": 0.55,
            "intake_level": "L1",
            "msi_status": "MSS",
            "pd_l1_cps": 10,
            "hrd_score": None,
            "tmb_score": None,
            "somatic_mutations": [
                {
                    "gene": "TP53",
                    "hgvs_p": "p.R175H",
                    "hgvs_c": "c.524G>A",
                    "chrom": "17",
                    "pos": 7675088,
                    "ref": "C",
                    "alt": "T",
                    "build": "GRCh38",
                    "consequence": "missense_variant",
                }
            ],
        },
        ca125_value=2842.0,
        ca125_history=[
            {"date": "2025-11-17", "value": 2842.0, "cycle": 0},
            {"date": "2025-12-08", "value": 1910.0, "cycle": 1},
            {"date": "2025-12-29", "value": 1340.0, "cycle": 2},
        ],
        progress_notes=[
            {
                "date": "2025-11-17",
                "author": "Gynecologic Oncology Tumor Board",
                "note": "Stage IVB HGSOC. Homozygous germline MBD4 p.K431Nfs*54; IHC p53 mutant-pattern; BRCA1/2 WT; MSS; PD-L1 CPS 10. Awaiting somatic HRD + RNA-seq.",
            }
        ],
        therapy_fit_v4_input={
            "patient_id": "PT-0041",
            "cancer_type": "hgsoc",
            "stage": "IVB",
            "tier1_dna": {
                "mutations": [
                    {
                        "gene": "MBD4",
                        "hgvs_p": "p.K431Nfs*54",
                        "hgvs_c": "c.1293delA",
                        "consequence": "frameshift_variant",
                    },
                    {
                        "gene": "TP53",
                        "hgvs_p": "p.R175H",
                        "hgvs_c": "c.524G>A",
                        "chrom": "17",
                        "pos": 7675088,
                        "ref": "C",
                        "alt": "T",
                    },
                ],
                "mbd4_lof": True,
                "mbd4_hgvs_c": "c.1293delA",
                "mbd4_hgvs_p": "p.K431Nfs*54",
                "mbd4_aa_pos": 431,
                "tp53_mut": True,
                "tp53_variant": "p.R175H",
                "brca_wt": True,
                "msi_status": "MSS",
            },
            "tier2_rna": {"timepoint": "pre_treatment"},
            "tier3_kinetics": {
                "ca125_baseline": 2842.0,
                "kelim_k": 0.87,
                "kelim_category": "unfavorable",
                "platinum_sensitivity": "unknown",
            },
        },
    )

    pt_0087 = PatientProfile(
        user_id="PT-0087",
        mrn="MRN-MR-0087",
        full_name="M.R.",
        cancer_type="hgsoc",
        disease="ovarian_cancer_hgs",
        stage="IIIC",
        treatment_line=2,
        germline_status="positive",
        location_state="NY",
        triage_alert="Secondary BRCA1 reading-frame reversion detected on liquid biopsy",
        priority="HIGH",
        demographics={"age": 56, "sex": "Female", "ecog": 1, "histology": "High-Grade Serous Ovarian Carcinoma"},
        germline_variants=[
            {
                "gene": "BRCA1",
                "hgvs_p": "p.E23Vfs*17",
                "hgvs_c": "c.68_69delAG",
                "consequence": "frameshift_variant",
                "classification": "pathogenic",
                "zygosity": "heterozygous",
            }
        ],
        biomarkers={"msi_status": "MSS", "hrd_score": 54.0, "tmb": 5.8, "kelim_k": 0.62, "kelim_category": "unfavorable"},
        tumor_context={
            "completeness_score": 0.82,
            "intake_level": "L2",
            "msi_status": "MSS",
            "hrd_score": 54.0,
            "tmb_score": 5.8,
            "somatic_mutations": [
                {
                    "gene": "BRCA1",
                    "hgvs_p": "p.E23Vfs*17",
                    "hgvs_c": "c.68_69delAG",
                    "chrom": "17",
                    "pos": 43124027,
                    "ref": "AG",
                    "alt": "A",
                    "haplotype_delta_ll_nats": -0.22,
                },
                {
                    "gene": "BRCA1",
                    "hgvs_p": "p.C24_L25delinsX_rev",
                    "hgvs_c": "c.71_72delCT",
                    "chrom": "17",
                    "pos": 43124030,
                    "ref": "CTG",
                    "alt": "C",
                    "haplotype_delta_ll_nats": -0.31,
                },
                {
                    "gene": "TP53",
                    "hgvs_p": "p.R248Q",
                    "chrom": "17",
                    "pos": 7674220,
                    "ref": "C",
                    "alt": "T",
                },
            ],
        },
        ca125_value=640.0,
        ca125_history=[
            {"date": "2026-01-10", "value": 180.0, "cycle": 4},
            {"date": "2026-02-14", "value": 640.0, "cycle": 6},
        ],
        progress_notes=[
            {
                "date": "2026-02-15",
                "author": "Liquid Biopsy Molecular Review",
                "note": "ctDNA NGS shows secondary cis 2bp deletion on BRCA1 restoring open reading frame ((-1) + (-2) = -3 mod 3 == 0) post-PARPi maintenance.",
            }
        ],
        therapy_fit_v4_input={
            "patient_id": "PT-0087",
            "cancer_type": "hgsoc",
            "stage": "IIIC",
            "tier1_dna": {
                "mutations": [
                    {
                        "gene": "BRCA1",
                        "hgvs_p": "p.E23Vfs*17",
                        "chrom": "17",
                        "pos": 43124027,
                        "ref": "AG",
                        "alt": "A",
                        "haplotype_delta_ll_nats": -0.22,
                    },
                    {
                        "gene": "BRCA1",
                        "hgvs_p": "p.C24_L25delinsX_rev",
                        "chrom": "17",
                        "pos": 43124030,
                        "ref": "CTG",
                        "alt": "C",
                        "haplotype_delta_ll_nats": -0.31,
                    },
                    {
                        "gene": "TP53",
                        "hgvs_p": "p.R248Q",
                        "chrom": "17",
                        "pos": 7674220,
                        "ref": "C",
                        "alt": "T",
                    },
                ],
                "brca_wt": False,
                "brca1_mut": True,
                "tp53_mut": True,
                "tp53_variant": "p.R248Q",
                "hrd_score": 54.0,
                "tmb_score": 5.8,
                "msi_status": "MSS",
            },
            "tier2_rna": {"timepoint": "relapse", "z_FOLR1": 1.45, "z_CHEK1": 1.25},
            "tier3_kinetics": {
                "ca125_baseline": 640.0,
                "kelim_k": 0.62,
                "kelim_category": "unfavorable",
                "platinum_sensitivity": "resistant",
            },
        },
    )

    pt_0112 = PatientProfile(
        user_id="PT-0112",
        mrn="MRN-SL-0112",
        full_name="S.L.",
        cancer_type="hgsoc",
        disease="ovarian_cancer_hgs",
        stage="IVA",
        treatment_line=2,
        germline_status="negative",
        location_state="NJ",
        triage_alert="Post-NACT Door-2 Mesenchymal Dormancy + CCNE1 Amplification (CN=9)",
        priority="MEDIUM",
        demographics={"age": 63, "sex": "Female", "ecog": 1, "histology": "High-Grade Serous Ovarian Carcinoma (Mesenchymal)"},
        germline_variants=[],
        biomarkers={"msi_status": "MSS", "hrd_score": 19.0, "tmb": 4.1, "ccne1_cn": 9.0, "kelim_k": 0.58},
        tumor_context={
            "completeness_score": 0.92,
            "intake_level": "L3",
            "msi_status": "MSS",
            "hrd_score": 19.0,
            "tmb_score": 4.1,
            "somatic_mutations": [
                {"gene": "TP53", "hgvs_p": "p.R273H", "chrom": "17", "pos": 7673802, "ref": "C", "alt": "T"},
                {"gene": "CCNE1", "hgvs_p": "AMP (CN=9)", "variant_type": "CNA_AMP"},
            ],
        },
        ca125_value=920.0,
        progress_notes=[
            {
                "date": "2026-02-18",
                "author": "Interval Debulking Pathology & RNA-seq",
                "note": "Surgical specimen post-NACT demonstrates mesenchymal dormancy state (post_H_clean=1.35, post_S_sen=0.92), CCNE1 CN=9, elevated SRC/VDR/FOLR1 expression.",
            }
        ],
        therapy_fit_v4_input={
            "patient_id": "PT-0112",
            "cancer_type": "hgsoc",
            "stage": "IVA",
            "tier1_dna": {
                "mutations": [{"gene": "TP53", "hgvs_p": "p.R273H", "chrom": "17", "pos": 7673802, "ref": "C", "alt": "T"}],
                "cna": {"CCNE1": 9.0},
                "tp53_mut": True,
                "tp53_variant": "p.R273H",
                "brca_wt": True,
                "hrd_score": 19.0,
                "ccne1_amp": True,
                "ccne1_cn": 9.0,
                "tmb_score": 4.1,
                "msi_status": "MSS",
            },
            "tier2_rna": {
                "timepoint": "post_nact",
                "post_H_clean": 1.35,
                "post_S_sen": 0.92,
                "post_DDR": 0.14,
                "z_SRC": 1.48,
                "z_YES1": 1.12,
                "z_VDR": 1.26,
                "z_FOLR1": 1.65,
                "angio_vegf_index": 1.15,
                "suboptimal_debulking_or_ascites": True,
                "tcga_subtype": "mesenchymal",
            },
            "tier3_kinetics": {
                "ca125_baseline": 920.0,
                "kelim_k": 0.58,
                "kelim_category": "unfavorable",
                "platinum_sensitivity": "resistant",
            },
        },
    )

    pt_0055 = PatientProfile(
        user_id="PT-0055",
        mrn="MRN-DW-0055",
        full_name="D.W.",
        cancer_type="crc",
        disease="colorectal_cancer",
        stage="IV",
        treatment_line=2,
        germline_status="positive",
        location_state="CT",
        triage_alert="KRAS G12D + CEACAM5-Hi CRC; Germline DPYD *2A (Fluoropyrimidine Contraindicated)",
        priority="MEDIUM",
        demographics={"age": 59, "sex": "Male", "ecog": 0, "histology": "Metastatic Colorectal Adenocarcinoma"},
        germline_variants=[
            {
                "gene": "DPYD",
                "variant": "*2A (c.1905+1G>A)",
                "hgvs_c": "c.1905+1G>A",
                "classification": "pathogenic_pgx",
                "zygosity": "heterozygous",
            }
        ],
        biomarkers={"msi_status": "MSS", "tmb": 6.4, "dpyd": "*2A", "ceacam5_z": 1.82},
        tumor_context={
            "completeness_score": 0.85,
            "intake_level": "L2",
            "msi_status": "MSS",
            "tmb_score": 6.4,
            "somatic_mutations": [
                {"gene": "KRAS", "hgvs_p": "p.G12D", "chrom": "12", "pos": 25245350, "ref": "C", "alt": "T"},
                {"gene": "APC", "hgvs_p": "p.R1450*", "chrom": "5", "pos": 112839942, "ref": "C", "alt": "T"},
            ],
        },
        progress_notes=[
            {
                "date": "2026-02-20",
                "author": "GI Molecular Tumor Board",
                "note": "Stage IV MSS KRAS p.G12D CRC with germline DPYD *2A splice donor loss (avoid 5-FU/capecitabine toxicity) and high CEACAM5 + TOP1/SLFN11 expression.",
            }
        ],
        therapy_fit_v4_input={
            "patient_id": "PT-0055",
            "cancer_type": "crc",
            "stage": "IV",
            "tier1_dna": {
                "mutations": [
                    {"gene": "KRAS", "hgvs_p": "p.G12D", "chrom": "12", "pos": 25245350, "ref": "C", "alt": "T"},
                    {"gene": "APC", "hgvs_p": "p.R1450*", "chrom": "5", "pos": 112839942, "ref": "C", "alt": "T"},
                ],
                "kras_mut": True,
                "kras_variant": "p.G12D",
                "brca_wt": True,
                "tmb_score": 6.4,
                "msi_status": "MSS",
                "pgx": {"dpyd": "*2A", "alerts": ["DPYD *2A deficiency: fluoropyrimidine contraindication / severe toxicity risk"]},
            },
            "tier2_rna": {
                "timepoint": "relapse",
                "ceacam5_expr": 1.82,
                "top1_slfn11_score": 1.24,
                "ceacam5_top1_high": True,
            },
            "tier3_kinetics": {},
        },
    )

    return {
        "PT-0041": ak_profile,
        "PT-0087": pt_0087,
        "PT-0112": pt_0112,
        "PT-0055": pt_0055,
    }


# Durable SQLite-backed storage seeded with structured de-identified Tumor Board charts
def _get_emr_sqlite_path() -> str:
    import os
    from pathlib import Path

    env_path = (os.environ.get("CRISPRO_EMR_SQLITE_PATH") or "").strip()
    if env_path:
        p = Path(env_path)
    else:
        backend_root = Path(__file__).resolve().parents[2]
        p = backend_root / "data" / "emr_tumor_board.sqlite3"
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def _persist_profile_sqlite(prof: PatientProfile) -> None:
    import json
    import sqlite3
    from datetime import datetime, timezone

    db_path = _get_emr_sqlite_path()
    payload_dict = prof.model_dump() if hasattr(prof, "model_dump") else dict(prof.__dict__)
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(db_path, timeout=10.0) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS emr_patient_profiles (
                user_id TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO emr_patient_profiles (user_id, profile_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                profile_json = excluded.profile_json,
                updated_at = excluded.updated_at
            """,
            (prof.user_id, json.dumps(payload_dict), now_iso),
        )
        conn.commit()


def _delete_profile_sqlite(user_id: str) -> None:
    import sqlite3

    db_path = _get_emr_sqlite_path()
    with sqlite3.connect(db_path, timeout=10.0) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS emr_patient_profiles (
                user_id TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute("DELETE FROM emr_patient_profiles WHERE user_id = ?", (user_id,))
        conn.commit()


def _load_or_seed_emr_profiles() -> Dict[str, PatientProfile]:
    import json
    import sqlite3

    seeded = _build_seeded_emr_profiles()
    loaded: Dict[str, PatientProfile] = {}
    try:
        db_path = _get_emr_sqlite_path()
        with sqlite3.connect(db_path, timeout=10.0) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS emr_patient_profiles (
                    user_id TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            rows = conn.execute(
                "SELECT user_id, profile_json FROM emr_patient_profiles ORDER BY rowid ASC"
            ).fetchall()
            for uid, raw_json in rows:
                try:
                    data = json.loads(raw_json)
                    loaded[str(uid)] = PatientProfile(**data)
                except Exception as parse_err:
                    logger.warning(f"Skipping malformed SQLite EMR row {uid}: {parse_err}")
        for canonical_uid, canonical_prof in seeded.items():
            if canonical_uid not in loaded:
                loaded[canonical_uid] = canonical_prof
                _persist_profile_sqlite(canonical_prof)
        return loaded
    except Exception as db_err:
        logger.warning(f"SQLite EMR init fallback to in-memory seed: {db_err}")
        return seeded


_patient_profiles: Dict[str, PatientProfile] = _load_or_seed_emr_profiles()
_PATIENT_ALIASES: Dict[str, str] = {
    "AK": "PT-0041",
    "AYESHA": "PT-0041",
}


def reload_emr_profiles_from_sqlite() -> Dict[str, PatientProfile]:
    """Reload `_patient_profiles` from SQLite (used on restart / persistence verification)."""
    global _patient_profiles
    _patient_profiles = _load_or_seed_emr_profiles()
    return _patient_profiles


def get_all_emr_profiles() -> List[PatientProfile]:
    """Return all active EMR profiles for cohort / population analytics."""
    return list(_patient_profiles.values())


def _resolve_profile_by_id(raw_id: str) -> Optional[PatientProfile]:
    uid = (raw_id or "").strip()
    if not uid:
        return None
    canonical = _PATIENT_ALIASES.get(uid.upper(), uid)
    return (
        _patient_profiles.get(canonical)
        or _patient_profiles.get(canonical.upper())
        or _patient_profiles.get(uid)
        or _patient_profiles.get(uid.upper())
    )


def _normalize_v4_cancer_type(raw_cancer_type: Optional[str], raw_disease: Optional[str]) -> str:
    s = f"{raw_cancer_type or ''} {raw_disease or ''}".strip().lower()
    if any(k in s for k in ("crc", "colorectal", "colon", "rectal")):
        return "crc"
    if any(k in s for k in ("gbm", "glioblastoma", "glioma")):
        return "gbm"
    if any(k in s for k in ("nsclc", "lung")):
        return "nsclc"
    if "breast" in s:
        return "breast"
    if "melanoma" in s:
        return "melanoma"
    if "hgsoc" in s or "high_grade_serous" in s or "ovarian_cancer_hgs" in s or "ovarian_hgs" in s:
        return "hgsoc"
    if "ovarian" in s:
        return "ovarian"
    return raw_cancer_type.strip().lower() if raw_cancer_type else "hgsoc"


def _normalize_v4_msi(raw_msi: Any) -> str:
    s = str(raw_msi or "").strip().upper()
    if s in ("MSI-H", "MSI-HIGH", "HIGH"):
        return "MSI-H"
    if s in ("MSI-L", "MSI-LOW", "LOW"):
        return "MSI-L"
    if s == "MSS":
        return "MSS"
    return "Unknown"


def _synthesize_or_overlay_v4_input(
    pid: str,
    pd: Dict[str, Any],
    tc: Dict[str, Any],
    mutations: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Ensure every EMR chart carries a valid `TherapyFitV4Request`-compatible `therapy_fit_v4_input`."""
    import copy

    base = copy.deepcopy(pd.get("therapy_fit_v4_input") or {})
    cancer_type = base.get("cancer_type") or _normalize_v4_cancer_type(pd.get("cancer_type"), pd.get("disease"))
    stage = base.get("stage") or pd.get("stage") or "IVB"
    bm = pd.get("biomarkers") or {}
    germline_list = pd.get("germline_variants") or []

    t1 = dict(base.get("tier1_dna") or {})
    t2 = dict(base.get("tier2_rna") or {})
    t3 = dict(base.get("tier3_kinetics") or {})

    # Overlay mutations if chart has somatic/germline variants not yet in tier1_dna
    existing_muts = list(t1.get("mutations") or [])
    if not existing_muts and (mutations or germline_list):
        merged_muts: List[Dict[str, Any]] = []
        for m in mutations:
            merged_muts.append(dict(m))
        for g in germline_list:
            if isinstance(g, dict) and g.get("gene"):
                merged_muts.append(dict(g))
        t1["mutations"] = merged_muts
    elif mutations and pd.get("therapy_fit_v4_input") is None:
        t1["mutations"] = [dict(m) for m in mutations]

    # Derive canonical Tier1 flags from combined mutation list without clobbering explicit seeded flags
    all_muts = list(t1.get("mutations") or []) + list(mutations or []) + [
        g for g in germline_list if isinstance(g, dict)
    ]
    genes_upper = {str(m.get("gene") or m.get("hugo_gene_symbol") or "").upper(): m for m in all_muts if isinstance(m, dict)}
    if "TP53" in genes_upper and "tp53_mut" not in t1:
        t1["tp53_mut"] = True
        t1.setdefault("tp53_variant", genes_upper["TP53"].get("hgvs_p") or genes_upper["TP53"].get("protein_change"))
    if "KRAS" in genes_upper and "kras_mut" not in t1:
        t1["kras_mut"] = True
        t1.setdefault("kras_variant", genes_upper["KRAS"].get("hgvs_p") or genes_upper["KRAS"].get("protein_change"))
    if "BRAF" in genes_upper and "braf_mut" not in t1:
        t1["braf_mut"] = True
        t1.setdefault("braf_variant", genes_upper["BRAF"].get("hgvs_p") or genes_upper["BRAF"].get("protein_change"))
    if "PIK3CA" in genes_upper and "pik3ca_mut" not in t1:
        t1["pik3ca_mut"] = True
    if "BRCA1" in genes_upper and "brca1_mut" not in t1:
        t1["brca1_mut"] = True
        t1["brca_wt"] = False
    if "BRCA2" in genes_upper and "brca2_mut" not in t1:
        t1["brca2_mut"] = True
        t1["brca_wt"] = False
    t1.setdefault("brca_wt", not (t1.get("brca1_mut") or t1.get("brca2_mut")))

    # Overlay measured HRD / TMB / MSI from tumor_context or biomarkers (unmeasured stays None, never 0)
    t1.setdefault("hrd_score", None)
    t1.setdefault("tmb_score", None)
    hrd_val = tc.get("hrd_score") if tc.get("hrd_score") is not None else bm.get("hrd_score")
    if hrd_val is not None:
        t1["hrd_score"] = float(hrd_val)
    tmb_val = tc.get("tmb_score") if tc.get("tmb_score") is not None else (tc.get("tmb") if tc.get("tmb") is not None else bm.get("tmb"))
    if tmb_val is not None:
        t1["tmb_score"] = float(tmb_val)
    raw_msi = tc.get("msi_status") or bm.get("msi_status") or t1.get("msi_status")
    t1["msi_status"] = _normalize_v4_msi(raw_msi)

    # Overlay Level-2 CNAs (e.g., CCNE1 amp, ERBB2 amp) from tumor_context
    for cna in tc.get("copy_number_alterations") or []:
        if not isinstance(cna, dict):
            continue
        cgene = str(cna.get("gene") or "").upper()
        ctype = str(cna.get("alteration") or cna.get("type") or "").lower()
        cn_val = cna.get("copy_number") if cna.get("copy_number") is not None else cna.get("copy_number_estimate")
        if cgene == "CCNE1" and ("amp" in ctype or (isinstance(cn_val, (int, float)) and cn_val >= 6)):
            t1["ccne1_amp"] = True
            if cn_val is not None:
                t1["ccne1_cn"] = float(cn_val)
        elif cgene == "ERBB2" and ("amp" in ctype or (isinstance(cn_val, (int, float)) and cn_val >= 6)):
            t1["erbb2_amp"] = True

    # Overlay germline pharmacogenes onto tier1_dna.pgx when present
    pgx_dict = dict(t1.get("pgx") or {})
    for g in germline_list:
        if not isinstance(g, dict):
            continue
        ggene = str(g.get("gene") or "").upper()
        gvar = g.get("variant") or g.get("hgvs_p") or g.get("star_allele") or g.get("hgvs_c")
        if ggene in {"DPYD", "UGT1A1", "TPMT", "NUDT15", "CYP2D6", "CYP2C19"} and gvar:
            pgx_dict.setdefault(ggene.lower(), str(gvar))
    if pgx_dict:
        t1["pgx"] = pgx_dict

    # Overlay RNA expression features if supplied via chart.expression_data
    expr_data = pd.get("expression_data") or tc.get("expression_data")
    if isinstance(expr_data, dict) and expr_data:
        try:
            from api.services.therapy_fit_v4.schemas import Tier2TranscriptomicInput
            valid_t2 = set(Tier2TranscriptomicInput.model_fields.keys())
        except Exception:
            valid_t2 = set()
        for ek, ev in expr_data.items():
            if ev is not None and (not valid_t2 or ek in valid_t2):
                t2[ek] = ev
        if expr_data.get("door2_dormancy_score") is not None and "post_S_sen" not in t2:
            d2_score = float(expr_data["door2_dormancy_score"])
            t2["post_S_sen"] = d2_score
            if str(expr_data.get("program") or "").lower() == "mesenchymal" and "post_H_clean" not in t2:
                t2["post_H_clean"] = max(d2_score, 0.72)

    if pd.get("ca125_history"):
        t3["ca125_series"] = list(pd.get("ca125_history") or [])

    return {
        "patient_id": pid,
        "cancer_type": cancer_type,
        "stage": stage,
        "tier1_dna": t1,
        "tier2_rna": t2,
        "tier3_kinetics": t3,
    }


def build_emr_patient_chart_payload(prof: PatientProfile, requested_id: Optional[str] = None) -> Dict[str, Any]:
    """Serialize a `PatientProfile` into a unified EHR + Mutation Explorer + Tumor Board payload."""
    pd = prof.model_dump() if hasattr(prof, "model_dump") else dict(prof.__dict__)
    tc = pd.get("tumor_context") or {}
    if hasattr(tc, "model_dump"):
        tc = tc.model_dump()
    if not isinstance(tc, dict):
        tc = {}
    mutations: List[Dict[str, Any]] = []
    for m in tc.get("somatic_mutations") or []:
        if not isinstance(m, dict):
            continue
        gene = m.get("gene") or m.get("hugo_gene_symbol")
        if not gene:
            continue
        pc = m.get("hgvs_p") or m.get("protein_change") or m.get("variant") or ""
        row: Dict[str, Any] = {
            "gene": gene,
            "hugo_gene_symbol": gene,
            "protein_change": pc,
            "variant_type": m.get("variant_type") or "Somatic",
            "genomic_coordinate_hg38": m.get("genomic_coordinate_hg38"),
            "chrom": m.get("chrom"),
            "pos": m.get("pos"),
            "ref": m.get("ref"),
            "alt": m.get("alt"),
            "hgvs_p": m.get("hgvs_p") or pc,
            "hgvs_c": m.get("hgvs_c"),
            "consequence": m.get("consequence"),
        }
        mutations.append({k: v for k, v in row.items() if v is not None})

    pid = pd.get("user_id")
    cancer_type = _normalize_v4_cancer_type(pd.get("cancer_type"), pd.get("disease"))
    v4_input = _synthesize_or_overlay_v4_input(pid, pd, tc, mutations)
    return {
        "patient_id": pid,
        "requested_id": requested_id or pid,
        "mrn": pd.get("mrn") or f"MRN-{pid}",
        "full_name": pd.get("full_name") or pid,
        "cancer_type": cancer_type,
        "disease": pd.get("disease") or cancer_type,
        "stage": pd.get("stage"),
        "treatment_line": pd.get("treatment_line", 0),
        "germline_status": pd.get("germline_status"),
        "location_state": pd.get("location_state"),
        "location_city": pd.get("location_city"),
        "triage_alert": pd.get("triage_alert"),
        "priority": pd.get("priority") or "ROUTINE",
        "demographics": pd.get("demographics") or {},
        "biomarkers": pd.get("biomarkers") or {},
        "tumor_context": tc,
        "mutations": mutations,
        "germline_variants": pd.get("germline_variants") or [],
        "ca125_value": pd.get("ca125_value"),
        "ca125_history": pd.get("ca125_history") or [],
        "expression_data": pd.get("expression_data"),
        "progress_notes": pd.get("progress_notes") or [],
        "notes": pd.get("progress_notes") or [],
        "tumor_board_decisions": pd.get("tumor_board_decisions") or [],
        "therapy_fit_v4_input": v4_input,
    }


def legacy_patient_mutations_payload(raw_id: str) -> Optional[Dict[str, Any]]:
    """
    Clinician EHR Chart + Mutation Explorer payload for `GET /api/patients/{id}`.
    Returns None if no profile exists for this id (unknown IDs cleanly 404).
    """
    prof = _resolve_profile_by_id(raw_id)
    if prof is None:
        return None
    return build_emr_patient_chart_payload(prof, requested_id=(raw_id or "").strip())


@router.get("/profile/{user_id}")
async def get_patient_profile(user_id: str):
    """Get patient profile by user ID"""
    if user_id not in _patient_profiles:
        # Return default profile for new users
        return PatientProfile(user_id=user_id)
    return _patient_profiles[user_id]


async def _auto_generate_tumor_context_if_needed(update_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Auto-generate tumor context if missing using Quick Intake (L0/L1 support).
    
    This implements the sporadic gates strategy: use disease priors when NGS not available.
    """
    # Only auto-generate if tumor_context is not provided
    if update_data.get("tumor_context") is not None:
        return update_data
    
    # Need at least disease type to generate context
    disease = update_data.get("disease") or "ovarian_cancer_hgs"
    
    if not TUMOR_SERVICES_AVAILABLE:
        logger.warning("Tumor services not available - skipping auto-generation")
        return update_data
    
    try:
        # Map disease format (onboarding uses "ovarian_cancer_hgs", quick intake expects "ovarian_hgs")
        cancer_type_map = {
            "ovarian_cancer_hgs": "ovarian_hgs",
            "ovarian_cancer_lgs": "ovarian_hgs",  # Fallback
            "breast_cancer": "breast_tnbc",
        }
        cancer_type = cancer_type_map.get(disease, "ovarian_hgs")
        
        # Extract optional biomarkers from update_data
        tmb = update_data.pop("tmb", None)
        msi_status = update_data.pop("msi_status", None)
        hrd_score = update_data.pop("hrd_score", None)
        platinum_response = update_data.pop("platinum_response", None)
        somatic_mutations = update_data.pop("somatic_mutations", None)
        
        # Convert somatic_mutations to SomaticMutation objects if needed
        from ..schemas.tumor_context import SomaticMutation
        mutations = None
        if somatic_mutations:
            mutations = [
                SomaticMutation(**m) if isinstance(m, dict) else m
                for m in somatic_mutations
            ]
        
        # Generate tumor context using Quick Intake
        tumor_context, provenance, confidence_cap, recommendations = await generate_level0_tumor_context(
            cancer_type=cancer_type,
            stage=update_data.get("stage"),
            line=update_data.get("treatment_line", 0),
            platinum_response=platinum_response,
            manual_tmb=tmb,
            manual_msi=msi_status,
            manual_hrd=hrd_score,
            manual_mutations=mutations
        )
        
        # Compute completeness (L0/L1/L2)
        completeness = compute_input_completeness(
            tumor_context=tumor_context.model_dump() if hasattr(tumor_context, 'model_dump') else tumor_context,
            ca125_history=[]  # No history yet during onboarding
        )
        
        # Convert tumor_context to dict
        if hasattr(tumor_context, 'model_dump'):
            tumor_context_dict = tumor_context.model_dump()
        else:
            tumor_context_dict = tumor_context
        
        # Add completeness info to tumor_context
        tumor_context_dict["intake_level"] = completeness.level
        tumor_context_dict["confidence_cap"] = completeness.confidence_cap
        tumor_context_dict["completeness_score"] = getattr(tumor_context, 'completeness_score', None)
        
        # Store generated tumor context
        update_data["tumor_context"] = tumor_context_dict
        update_data["intake_level"] = completeness.level
        update_data["confidence_cap"] = completeness.confidence_cap
        
        logger.info(f"✅ Auto-generated tumor context: {completeness.level} intake (completeness: {completeness.confidence_cap})")
        
        # Store recommendations for response (not in profile, but return to frontend)
        update_data["_onboarding_recommendations"] = recommendations
        update_data["_tumor_context_provenance"] = provenance
        
    except Exception as e:
        logger.error(f"Failed to auto-generate tumor context: {e}", exc_info=True)
        # Don't fail profile creation if tumor context generation fails
        # User will get L0 classification by default
    
    return update_data


@router.put("/profile")
async def update_patient_profile_put(profile: PatientProfileUpdate):
    """
    PUT endpoint for profile updates (used by frontend onboarding).
    Creates or updates profile with auto tumor context generation.
    """
    # For demo: extract user_id from profile if available, or use default
    # In production, this would come from auth token via Depends(require_patient_role)
    user_id = "demo_user"  # TODO: Get from auth token in production
    
    return await create_patient_profile(user_id, profile)


@router.post("/profile/{user_id}")
async def create_patient_profile(user_id: str, profile: PatientProfileUpdate):
    """Create or update patient profile with auto tumor context generation"""
    existing = _patient_profiles.get(user_id, PatientProfile(user_id=user_id))
    
    # Update fields
    update_data = profile.model_dump(exclude_unset=True)
    
    # Auto-generate tumor context if missing (sporadic gates L0/L1 support)
    update_data = await _auto_generate_tumor_context_if_needed(update_data)
    
    # Extract metadata (not stored in profile model, but returned in response)
    recommendations = update_data.pop("_onboarding_recommendations", [])
    provenance = update_data.pop("_tumor_context_provenance", None)
    ngs_prov = update_data.pop("ngs_provenance", None)
    if isinstance(ngs_prov, dict):
        if ngs_prov.get("expression_data") and not update_data.get("expression_data"):
            update_data["expression_data"] = ngs_prov["expression_data"]
        if ngs_prov.get("ca125_history") and not update_data.get("ca125_history"):
            update_data["ca125_history"] = ngs_prov["ca125_history"]
        if ngs_prov.get("germline_variants") and not update_data.get("germline_variants"):
            update_data["germline_variants"] = ngs_prov["germline_variants"]
        allele_coords = ngs_prov.get("allele_coords")
        if isinstance(allele_coords, list) and allele_coords and isinstance(update_data.get("tumor_context"), dict):
            coord_by_key = {
                (str(c.get("gene") or "").upper(), str(c.get("hgvs_p") or "").lstrip("p.")): c
                for c in allele_coords
                if isinstance(c, dict)
            }
            enriched_muts = []
            for m in update_data["tumor_context"].get("somatic_mutations") or []:
                if isinstance(m, dict):
                    mk = (str(m.get("gene") or "").upper(), str(m.get("hgvs_p") or "").lstrip("p."))
                    extra = coord_by_key.get(mk) or {}
                    enriched_muts.append({**extra, **m})
                else:
                    enriched_muts.append(m)
            update_data["tumor_context"]["somatic_mutations"] = enriched_muts
        # Refresh tier1_dna.mutations when new tumor_context arrives via PUT /api/patients/:id
        if isinstance(update_data.get("tumor_context"), dict) and existing.therapy_fit_v4_input:
            import copy
            refreshed_v4 = copy.deepcopy(existing.therapy_fit_v4_input)
            t1_ref = dict(refreshed_v4.get("tier1_dna") or {})
            t1_ref["mutations"] = list(update_data["tumor_context"].get("somatic_mutations") or [])
            refreshed_v4["tier1_dna"] = t1_ref
            update_data.setdefault("therapy_fit_v4_input", refreshed_v4)
    elif isinstance(update_data.get("tumor_context"), dict) and existing.therapy_fit_v4_input and "therapy_fit_v4_input" not in update_data:
        import copy
        refreshed_v4 = copy.deepcopy(existing.therapy_fit_v4_input)
        t1_ref = dict(refreshed_v4.get("tier1_dna") or {})
        incoming_muts = update_data["tumor_context"].get("somatic_mutations")
        if isinstance(incoming_muts, list) and incoming_muts:
            t1_ref["mutations"] = list(incoming_muts)
        if update_data["tumor_context"].get("hrd_score") is not None:
            t1_ref["hrd_score"] = float(update_data["tumor_context"]["hrd_score"])
        if update_data["tumor_context"].get("tmb") is not None:
            t1_ref["tmb_score"] = float(update_data["tumor_context"]["tmb"])
        if update_data["tumor_context"].get("msi_status"):
            t1_ref["msi_status"] = _normalize_v4_msi(update_data["tumor_context"]["msi_status"])
        refreshed_v4["tier1_dna"] = t1_ref
        update_data["therapy_fit_v4_input"] = refreshed_v4

    intake_level = update_data.pop("intake_level", None)
    confidence_cap = update_data.pop("confidence_cap", None)
    
    # Update profile fields (only fields that exist in PatientProfile model)
    valid_profile_fields = set(PatientProfile.model_fields.keys())
    for key, value in update_data.items():
        if key in valid_profile_fields and key not in ["_onboarding_recommendations", "_tumor_context_provenance"]:
            setattr(existing, key, value)
    
    _patient_profiles[user_id] = existing
    _persist_profile_sqlite(existing)
    logger.info(f"✅ Updated patient profile for {user_id} (persisted to SQLite)")
    
    # Return response with intake level and recommendations
    response = {
        "success": True,
        "profile": existing.model_dump() if hasattr(existing, 'model_dump') else existing.__dict__,
        "intake_level": intake_level,
        "confidence_cap": confidence_cap,
        "recommendations": recommendations
    }
    
    return response


@router.delete("/profile/{user_id}")
async def delete_patient_profile(user_id: str):
    """Delete patient profile (GDPR compliance)"""
    if user_id in _patient_profiles:
        del _patient_profiles[user_id]
        _delete_profile_sqlite(user_id)
        logger.info(f"🗑️ Deleted patient profile for {user_id}")
        return {"success": True, "message": "Profile deleted"}
    return {"success": True, "message": "No profile found"}


@router.get("/ca125/history/{user_id}")
async def get_ca125_history(user_id: str):
    """Get CA-125 history and KELIM kinetics metadata for a patient."""
    prof = _resolve_profile_by_id(user_id)
    if prof is None:
        return {
            "user_id": user_id,
            "history": [],
            "message": "No CA-125 history available",
        }
    v4_in = prof.therapy_fit_v4_input or {}
    t3 = v4_in.get("tier3_kinetics") or {}
    bms = prof.biomarkers or {}
    hist = list(prof.ca125_history or [])
    return {
        "user_id": prof.user_id,
        "patient_id": prof.user_id,
        "ca125_current": prof.ca125_value,
        "ca125_baseline": t3.get("ca125_baseline") or (hist[0].get("value") if hist else prof.ca125_value),
        "kelim_k": t3.get("kelim_k") if t3.get("kelim_k") is not None else bms.get("kelim_k"),
        "kelim_category": t3.get("kelim_category") or bms.get("kelim_category"),
        "history": hist,
        "count": len(hist),
    }


@router.post("/ca125/record/{user_id}")
async def record_ca125(user_id: str, value: float, date: Optional[str] = None):
    """Record a new CA-125 measurement"""
    prof = _resolve_profile_by_id(user_id)
    entry = {"date": date or "now", "value": value}
    if prof is not None:
        history = list(prof.ca125_history or [])
        history.append(entry)
        prof.ca125_history = history
        prof.ca125_value = value
        _persist_profile_sqlite(prof)
    logger.info(f"📊 Recorded CA-125 {value} for {user_id}")
    return {
        "success": True,
        "value": value,
        "date": entry["date"],
    }


@emr_router.get("")
@emr_router.get("/")
async def list_emr_patients():
    """Clinician EMR Roster: list all structured patient charts."""
    charts = [build_emr_patient_chart_payload(p) for p in _patient_profiles.values()]
    return {
        "success": True,
        "count": len(charts),
        "patients": charts,
    }


@emr_router.post("")
@emr_router.post("/")
async def create_emr_patient(profile: PatientProfileUpdate):
    """Clinician EMR Intake: create or update a structured patient chart."""
    raw_pid = (profile.patient_id or "").strip()
    existing_prof = _resolve_profile_by_id(raw_pid) if raw_pid else None
    pid = existing_prof.user_id if existing_prof else (raw_pid or f"PT-{len(_patient_profiles) + 1001:04d}")
    result = await create_patient_profile(pid, profile)
    prof = _resolve_profile_by_id(pid)
    chart = build_emr_patient_chart_payload(prof, requested_id=raw_pid or pid) if prof else result.get("profile")
    return {
        "success": True,
        "patient_id": pid,
        "data": chart,
        "intake_level": result.get("intake_level"),
        "confidence_cap": result.get("confidence_cap"),
        "recommendations": result.get("recommendations", []),
    }


@emr_router.put("/{patient_id}")
async def update_emr_patient(patient_id: str, profile: PatientProfileUpdate):
    """Update an existing Clinician EMR patient chart."""
    canonical_prof = _resolve_profile_by_id(patient_id)
    target_id = canonical_prof.user_id if canonical_prof else patient_id.strip()
    result = await create_patient_profile(target_id, profile)
    prof = _resolve_profile_by_id(target_id)
    return {
        "success": True,
        "patient_id": target_id,
        "data": build_emr_patient_chart_payload(prof, requested_id=patient_id) if prof else result.get("profile"),
    }


class TumorBoardDecisionRequest(BaseModel):
    """Official Molecular Tumor Board consensus sign-off schema (RUO)."""
    attending_physician: str
    specialty: Optional[str] = "Medical Oncology / Molecular Tumor Board"
    selected_therapy: str
    selected_trials: List[str] = []
    selected_trial_nct: Optional[str] = None
    acknowledged_contraindications: List[str] = []
    ordered_assays: List[str] = []
    ordered_tests: List[str] = []
    active_door_snapshot: Optional[str] = None
    door_state: Optional[str] = None
    clinical_rationale: Optional[str] = None
    rationale: Optional[str] = None
    pgx_clearance: Optional[str] = None
    consensus_status: str = "APPROVED_RUO"


@emr_router.get("/{patient_id}/tumor-board-decisions")
async def list_tumor_board_decisions(patient_id: str):
    """List recorded Molecular Tumor Board consensus decisions for a patient chart."""
    prof = _resolve_profile_by_id(patient_id)
    if prof is None:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")
    decisions = list(prof.tumor_board_decisions or [])
    return {
        "success": True,
        "patient_id": prof.user_id,
        "count": len(decisions),
        "decisions": decisions,
        "ruo": True,
    }


@emr_router.post("/{patient_id}/tumor-board-decision")
async def record_tumor_board_decision(patient_id: str, payload: TumorBoardDecisionRequest):
    """Record an official Molecular Tumor Board consensus sign-off onto the patient's EMR chart."""
    from datetime import datetime, timezone
    import uuid

    prof = _resolve_profile_by_id(patient_id)
    if prof is None:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")

    attending = (payload.attending_physician or "").strip()
    therapy = (payload.selected_therapy or "").strip()
    if not attending or not therapy:
        raise HTTPException(
            status_code=422,
            detail="Both attending_physician and selected_therapy are required to sign off an MTB consensus decision.",
        )

    trials_merged: List[str] = []
    for t in list(payload.selected_trials or []) + ([payload.selected_trial_nct] if payload.selected_trial_nct else []):
        ts = str(t).strip()
        if ts and ts not in trials_merged:
            trials_merged.append(ts)

    assays_merged: List[str] = []
    for a in list(payload.ordered_assays or []) + list(payload.ordered_tests or []):
        as_str = str(a).strip()
        if as_str and as_str not in assays_merged:
            assays_merged.append(as_str)

    door_val = (payload.active_door_snapshot or payload.door_state or "").strip() or None
    rationale_val = (payload.clinical_rationale or payload.rationale or "").strip() or None
    pgx_val = (payload.pgx_clearance or "").strip() or None
    status_val = (payload.consensus_status or "APPROVED_RUO").strip() or "APPROVED_RUO"

    recorded_at = datetime.now(timezone.utc).isoformat()
    decision_id = f"MTB-{prof.user_id}-{uuid.uuid4().hex[:8].upper()}"
    decision_record: Dict[str, Any] = {
        "decision_id": decision_id,
        "patient_id": prof.user_id,
        "recorded_at": recorded_at,
        "timestamp": recorded_at,
        "attending_physician": attending,
        "specialty": payload.specialty or "Medical Oncology / Molecular Tumor Board",
        "selected_therapy": therapy,
        "selected_trials": trials_merged,
        "selected_trial_nct": trials_merged[0] if trials_merged else None,
        "acknowledged_contraindications": [
            c.strip() for c in (payload.acknowledged_contraindications or []) if str(c).strip()
        ],
        "ordered_assays": assays_merged,
        "ordered_tests": assays_merged,
        "active_door_snapshot": door_val,
        "door_state": door_val,
        "clinical_rationale": rationale_val,
        "rationale": rationale_val,
        "pgx_clearance": pgx_val,
        "consensus_status": status_val,
        "ruo": True,
    }

    decisions = list(prof.tumor_board_decisions or [])
    decisions.insert(0, decision_record)
    prof.tumor_board_decisions = decisions

    notes = list(prof.progress_notes or [])
    summary_lines = [
        f"[MOLECULAR TUMOR BOARD CONSENSUS — {decision_id}]",
        f"Selected Regimen/Strategy: {therapy}",
    ]
    if decision_record["active_door_snapshot"]:
        summary_lines.append(f"Active Door Snapshot: {decision_record['active_door_snapshot']}")
    if decision_record["selected_trials"]:
        summary_lines.append(f"Matched Trials Queued: {', '.join(decision_record['selected_trials'])}")
    if decision_record["acknowledged_contraindications"]:
        summary_lines.append(
            f"Acknowledged Contraindications/PGx Gates: {', '.join(decision_record['acknowledged_contraindications'])}"
        )
    if decision_record["ordered_assays"]:
        summary_lines.append(f"Ordered Unlocking Assays: {', '.join(decision_record['ordered_assays'])}")
    if decision_record["clinical_rationale"]:
        summary_lines.append(f"Clinical Rationale: {decision_record['clinical_rationale']}")

    notes.insert(
        0,
        {
            "noteId": decision_id,
            "date": recorded_at[:10],
            "author": f"{attending} ({decision_record['specialty']})",
            "type": "Molecular Tumor Board Sign-Off (RUO)",
            "content": "\n".join(summary_lines),
        },
    )
    prof.progress_notes = notes
    _patient_profiles[prof.user_id] = prof
    _persist_profile_sqlite(prof)

    return {
        "success": True,
        "decision": decision_record,
        "decisions": decisions,
        "data": build_emr_patient_chart_payload(prof, requested_id=patient_id),
        "ruo": True,
    }


class RegimenHazardRequest(BaseModel):
    """Evaluate bilateral Noisy-OR Multi-Gene / Multi-Drug Kill Probability + Empirical Matrix (RUO)."""
    drug_names: List[str]
    regimen_mode: str = "monotherapy"
    mutations: Optional[List[Dict[str, Any]]] = None
    use_sequence_signal: bool = True


@emr_router.post("/{patient_id}/regimen-hazard")
async def compute_patient_regimen_hazard(patient_id: str, payload: RegimenHazardRequest):
    """Compute bilateral Noisy-OR Multi-Gene / Multi-Drug Kill Hazard (`h+`, `h-`, `g_contra`, `p_kill`, 2 Mb genomic-bin contributions) and Tier A/B/C empirical matrix breakdown for a patient chart."""
    from api.services.pathway.empirical_gene_drug_matrix import (
        get_empirical_gene_drug_matrix,
        resolve_gene_drug_empirical_signal,
    )

    prof = _resolve_profile_by_id(patient_id)
    if prof is None:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")

    import re as _re

    drugs_clean: List[str] = []
    seen_drugs_lower: set[str] = set()
    for raw_d in (payload.drug_names or []):
        stripped = _re.sub(r"\s*\([^)]*\)", "", str(raw_d or "")).strip()
        for tok in _re.split(r"\s*[+/]\s*", stripped):
            t = tok.strip()
            if t and t.lower() not in seen_drugs_lower:
                seen_drugs_lower.add(t.lower())
                drugs_clean.append(t)
    if not drugs_clean:
        raise HTTPException(status_code=422, detail="At least one drug_name is required")

    mode_clean = (payload.regimen_mode or "monotherapy").strip().lower()
    if mode_clean not in ("monotherapy", "combination"):
        mode_clean = "monotherapy"

    tc = dict(prof.tumor_context or {})
    if payload.mutations is not None:
        merged_variants = [dict(m) for m in payload.mutations if isinstance(m, dict)]
    else:
        merged_variants = []
        seen_keys: set[tuple[str, str]] = set()
        for src_list, is_germline in (
            (tc.get("somatic_mutations") or [], False),
            ((prof.therapy_fit_v4_input or {}).get("tier1_dna", {}).get("mutations") or [], False),
            (prof.germline_variants or [], True),
        ):
            for m in src_list:
                if not isinstance(m, dict):
                    continue
                gene = str(m.get("gene") or "").strip().upper()
                hgvs = str(m.get("hgvs_p") or m.get("variant") or m.get("hgvs_c") or "").strip()
                if not gene:
                    continue
                key = (gene, hgvs)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                rec = dict(m)
                if is_germline and "origin" not in rec:
                    rec["origin"] = "germline"
                merged_variants.append(rec)

    emp_store = get_empirical_gene_drug_matrix()
    regimen_hazard = emp_store.compute_noisy_or_regimen_hazard(
        variants=merged_variants,
        seq_scores=(),
        drug_names=drugs_clean,
        regimen_mode=mode_clean,
        tumor_context=tc,
        use_sequence_signal=payload.use_sequence_signal,
    )

    per_drug_empirical: Dict[str, Any] = {}
    for d in drugs_clean:
        sig = resolve_gene_drug_empirical_signal(
            variants=merged_variants,
            seq_scores=(),
            drug={"name": d},
            tumor_context=tc,
            use_sequence_signal=payload.use_sequence_signal,
        )
        per_drug_empirical[d] = {
            "tier_used": sig.get("tier_used"),
            "support_score": round(float(sig.get("support_score") or 0.0), 4),
            "contradiction_score": round(float(sig.get("contradiction_score") or 0.0), 4),
            "net_signal": round(float(sig.get("net_signal") or 0.0), 4),
            "confidence_cap": sig.get("confidence_cap"),
            "badges": sig.get("badges") or [],
            "pairs_evaluated": sig.get("pairs_evaluated") or [],
            "rationale_notes": sig.get("rationale_notes") or [],
        }

    return {
        "success": True,
        "patient_id": prof.user_id,
        "regimen_mode": mode_clean,
        "drug_names": drugs_clean,
        "variants_evaluated": merged_variants,
        "classified_alterations": regimen_hazard.get("classified_alterations", []),
        "regimen_hazard": regimen_hazard,
        "per_drug_empirical_matrix": per_drug_empirical,
        "provenance": {
            "matrix_engine": "EmpiricalGeneDrugMatrixStore.v2_noisy_or_bilateral",
            "bin_pooling": "2Mb_genomic_bin_max_pooling",
            "zygosity_model": "two_domain_dosage_attenuation",
            "ruo": True,
        },
        "ruo": True,
    }



