"""Artifact loaders & numeric helpers for Pillar E v14 / v12 sub-gates (RUO).

All candidate menus, regression weights (`beta`, `intercept`, `platt_a`, `platt_b`),
clinical trial audit statistics, and admissibility metrics come strictly from
SHA-locked JSON model and catalog artifacts.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_MODELS_DIR = Path(__file__).resolve().parents[2] / "resources" / "models"
_CLINICAL_GATE_CATALOG_PATH = _MODELS_DIR / "therapy_fit_v4_clinical_gate_catalog_v1.json"
_EXPECTED_CLINICAL_GATE_CATALOG_SHA256 = (
    "80337b6d1f97f0d7d8e60a81e832b64032d3c46c9385607deddbfd64bc26061b"
)
_ADC_RAS_EMPIRICAL_PATH = _MODELS_DIR / "adc_and_ras_two_door_empirical_v1.json"
_EXPECTED_ADC_RAS_EMPIRICAL_SHA256 = (
    "1d1ccd8368fd03bbd8526df4d35d8e3bab8f6cb115767f4257be57e7b8ff1d6a"
)
_EVO2_DOSAGE_PATH = _MODELS_DIR / "evo2_sae_variant_dosage_v1.json"


@lru_cache(maxsize=1)
def _load_adc_ras_empirical_model() -> Dict[str, Any]:
    """Load and SHA-256 verify `adc_and_ras_two_door_empirical_v1.json`."""
    payload = json.loads(_ADC_RAS_EMPIRICAL_PATH.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    recorded = str(payload.get("canonical_payload_sha256") or "")
    if computed != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256 or recorded != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on adc_and_ras_two_door_empirical_v1.json: "
            f"computed={computed}, recorded={recorded}, expected={_EXPECTED_ADC_RAS_EMPIRICAL_SHA256}"
        )
    return payload


@lru_cache(maxsize=1)
def _load_clinical_gate_catalog() -> Dict[str, Any]:
    """Load and SHA-256 verify `therapy_fit_v4_clinical_gate_catalog_v1.json`."""
    payload = json.loads(_CLINICAL_GATE_CATALOG_PATH.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    recorded = str(payload.get("canonical_payload_sha256") or "")
    if computed != _EXPECTED_CLINICAL_GATE_CATALOG_SHA256 or recorded != _EXPECTED_CLINICAL_GATE_CATALOG_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on therapy_fit_v4_clinical_gate_catalog_v1.json: "
            f"computed={computed}, recorded={recorded}, expected={_EXPECTED_CLINICAL_GATE_CATALOG_SHA256}"
        )
    return payload


def load_clinical_gate_catalog() -> Dict[str, Any]:
    """Public accessor for SHA-verified clinical gate catalog."""
    return _load_clinical_gate_catalog()


def normalize_drug_catalog_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")


def normalize_door2_candidate_meta(canonical_key: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    """Runtime receipt corrections that must not edit SHA-locked catalog JSON."""
    out = dict(meta or {})
    key = normalize_drug_catalog_key(canonical_key)
    if key == "dt2216":
        out["fdr_pass_prespecified"] = None
        out["fdr_status"] = "UNASSESSED_IN_GDSC2_BRIDGED_VIA_ABT737_BCL2L1"
    return out


def _tier_folr1_ihc_status(t1: Any, t3: Any) -> Optional[str]:
    st = getattr(t1, "folr1_ihc_status", None)
    if st is None:
        st = getattr(t3, "folr1_ihc_status", None)
    return str(st).strip() if st is not None else None


def _tier_folr1_ihc_pct(t1: Any, t3: Any) -> Optional[float]:
    pct = getattr(t1, "folr1_ihc_pct", None)
    if pct is None:
        pct = getattr(t3, "folr1_ihc_pct", None)
    if pct is None:
        return None
    try:
        val = float(pct)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def patient_folr1_antigen_ineligible(t1: Any, t3: Any) -> bool:
    """True only when explicit FOLR1 IHC fields indicate ineligibility (None → not gated)."""
    return "FOLR1" in resolve_patient_negative_antigens(t1, t3)


def _read_attr_pair(t1: Any, t3: Any, field_name: str) -> Any:
    if not field_name:
        return None
    val = getattr(t1, field_name, None) if t1 is not None else None
    if val is None and t3 is not None:
        val = getattr(t3, field_name, None)
    return val


def resolve_patient_negative_antigens(t1: Any, t3: Any) -> Dict[str, str]:
    """Schema-driven join: return {ANTIGEN_SYMBOL: ineligible_flag} for every surface antigen
    whose measured IHC status or percentage fails its schema gate (None → unmeasured, not gated).
    """
    cat = _load_clinical_gate_catalog()
    schema = cat.get("surface_antigen_gate_schema") or {}
    out: Dict[str, str] = {}
    for ag_sym, cfg in schema.items():
        if not isinstance(cfg, dict):
            continue
        ag_u = str(ag_sym).strip().upper()
        st_field = str(cfg.get("ihc_status_attr") or cfg.get("ihc_status_field") or "")
        pct_field = str(cfg.get("ihc_pct_attr") or cfg.get("ihc_pct_field") or "")
        thr = float(cfg.get("ihc_pct_threshold", 1.0))
        bad_statuses = {str(s).strip().upper() for s in (cfg.get("ineligible_ihc_statuses") or [])}
        flag = str(cfg.get("ineligible_flag") or f"{ag_u}_NEGATIVE_INELIGIBLE")

        st_raw = _read_attr_pair(t1, t3, st_field)
        if st_raw is not None and str(st_raw).strip().upper() in bad_statuses:
            out[ag_u] = flag
            continue
        pct_raw = _read_attr_pair(t1, t3, pct_field)
        if pct_raw is not None:
            try:
                pct_val = float(pct_raw)
                if math.isfinite(pct_val) and pct_val < thr:
                    out[ag_u] = flag
            except (TypeError, ValueError):
                pass
    return out


def resolve_patient_organ_toxicity_holds(t1: Any, t3: Any) -> Dict[str, str]:
    """Schema-driven join: return {toxicity_class: hold_flag} for any documented clinical organ hold."""
    cat = _load_clinical_gate_catalog()
    schema = cat.get("organ_toxicity_hold_schema") or {}
    out: Dict[str, str] = {}
    for hold_cls, cfg in schema.items():
        if not isinstance(cfg, dict):
            continue
        fields = [str(f) for f in (cfg.get("patient_fields") or []) if f]
        reason_attr = str(cfg.get("reason_attr") or "").strip()
        if reason_attr and reason_attr not in fields:
            fields.append(reason_attr)
        tokens = [str(tok).strip().upper() for tok in (cfg.get("withhold_reason_tokens") or []) if str(tok).strip()]
        flag = str(cfg.get("hold_flag") or f"CLINICAL_HOLD_{str(hold_cls).upper()}")
        for fld in fields:
            val = _read_attr_pair(t1, t3, fld)
            if val is not None and str(val).strip():
                val_u = str(val).strip().upper()
                if not tokens or any(tok in val_u for tok in tokens):
                    out[str(hold_cls)] = flag
                    break
    return out


def _door1_candidate_meta_index() -> Dict[str, Dict[str, Any]]:
    cat = _load_clinical_gate_catalog()
    idx: Dict[str, Dict[str, Any]] = {}
    for cand in cat.get("door1_candidates") or []:
        if not isinstance(cand, dict):
            continue
        for raw in (cand.get("canonical_key"), cand.get("id"), cand.get("canonical_drug"), cand.get("drug_name")):
            nk = normalize_drug_catalog_key(str(raw or ""))
            if nk and nk not in idx:
                idx[nk] = cand
    return idx


def resolve_drug_target_antigens(
    canonical_key: str,
    drug_name: str = "",
    receipts: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Return structured uppercase target_antigens for a drug from catalog or receipts."""
    out: List[str] = []
    rec = receipts or {}
    for raw_list in (rec.get("target_antigens"), rec.get("adc_antigens")):
        if isinstance(raw_list, (list, tuple)):
            for item in raw_list:
                sym = str(item or "").strip().upper()
                if sym.startswith("Z_"):
                    sym = sym[2:]
                if sym and sym not in out:
                    out.append(sym)
    idx = _door1_candidate_meta_index()
    for k in (normalize_drug_catalog_key(canonical_key), normalize_drug_catalog_key(drug_name)):
        meta = idx.get(k)
        if meta:
            for item in (meta.get("target_antigens") or []):
                sym = str(item or "").strip().upper()
                if sym and sym not in out:
                    out.append(sym)
            for item in (meta.get("adc_antigens") or []):
                sym = str(item or "").strip().upper()
                if sym.startswith("Z_"):
                    sym = sym[2:]
                if sym and sym not in out:
                    out.append(sym)
    return out


def resolve_drug_organ_toxicity_classes(
    canonical_key: str,
    drug_name: str = "",
    receipts: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Return structured organ_toxicity_classes for a drug from catalog/schema."""
    cat = _load_clinical_gate_catalog()
    schema = cat.get("organ_toxicity_hold_schema") or {}
    keys = {
        k
        for k in (normalize_drug_catalog_key(canonical_key), normalize_drug_catalog_key(drug_name))
        if k
    }
    out: List[str] = []
    idx = _door1_candidate_meta_index()
    for k in keys:
        meta = idx.get(k)
        if meta and meta.get("organ_toxicity_class"):
            cls = str(meta["organ_toxicity_class"])
            if cls not in out:
                out.append(cls)
    for hold_cls, cfg in schema.items():
        if not isinstance(cfg, dict):
            continue
        cls_keys = {normalize_drug_catalog_key(x) for x in (cfg.get("canonical_keys") or [])}
        if keys & cls_keys and str(hold_cls) not in out:
            out.append(str(hold_cls))
    return out


def resolve_clinical_phase_metadata(
    canonical_key: str,
    *,
    drug_name: str = "",
    fda_approved: bool = False,
    cancer_type: str = "",
) -> Dict[str, Any]:
    """Empirical ChEMBL/FDA clinical phase + 609-trial corpus active NCT join (zero hardcoded drug ifs)."""
    cat = _load_clinical_gate_catalog()
    reg_raw = cat.get("clinical_phase_registry") or {}
    reg = {normalize_drug_catalog_key(k): v for k, v in reg_raw.items() if isinstance(v, dict)}
    c_norm = str(cancer_type or "").strip().lower()
    entry: Optional[Dict[str, Any]] = None
    for raw_k in (canonical_key, drug_name):
        nk = normalize_drug_catalog_key(raw_k)
        if nk and nk in reg:
            entry = reg[nk]
            break
    if entry is None:
        queries = [q for q in (normalize_drug_catalog_key(canonical_key), normalize_drug_catalog_key(drug_name)) if q]
        bounded = [f"_{q}_" for q in queries]
        best_k = ""
        for reg_k in reg:
            if not reg_k:
                continue
            rb = f"_{reg_k}_"
            if any(rb in qb or qb in rb for qb in bounded) and len(reg_k) > len(best_k):
                best_k = reg_k
        if best_k:
            entry = reg[best_k]

    if entry is not None:
        max_phase = int(entry.get("max_clinical_phase", 0))
        is_fda = bool(entry.get("fda_approved", False)) or bool(fda_approved)
        ncts = [str(x) for x in (entry.get("active_human_ncts") or [])]
        nct_count = int(entry.get("active_human_nct_count", len(ncts)))
        on_label_cancers = {
            str(x).strip().lower()
            for x in list(entry.get("fda_on_label_cancers") or []) + list(entry.get("on_label_lineages") or [])
        }
        source = str(entry.get("phase_source") or entry.get("source") or "clinical_phase_registry")
    else:
        prof = drug_access_profile_for_key(canonical_key or drug_name)
        ncts = [str(x) for x in (prof.get("matched_trial_ncts") or [])]
        nct_count = len(ncts)
        is_fda = bool(fda_approved)
        max_phase = 4 if is_fda else (1 if nct_count > 0 else 0)
        on_label_cancers = set()
        source = "fallback_fda_flag_and_access_profile"

    aliases = cat.get("clinical_phase_registry_lineage_aliases") or {}
    patient_lineages = {c_norm} | {str(x).strip().lower() for x in (aliases.get(c_norm) or [])} if c_norm else set()
    if is_fda:
        tier = "ON_LABEL_FDA" if (patient_lineages & on_label_cancers) else "OFF_LABEL_FDA"
    elif max_phase >= 1 or nct_count > 0:
        tier = "ACTIVE_CLINICAL_TRIAL"
    else:
        tier = "PRECLINICAL_MECHANISTIC_PROBE"

    is_bedside = bool(is_fda or max_phase >= 1 or nct_count > 0)
    return {
        "max_clinical_phase": max_phase,
        "fda_approved": is_fda,
        "active_human_nct_count": nct_count,
        "active_human_ncts": ncts,
        "clinical_translation_tier": tier,
        "is_bedside_clinical_drug": is_bedside,
        "clinical_phase_source": source,
    }


def _clinical_utility_score(composite: float, rec: Dict[str, Any]) -> float:
    """FDR-failed q scales the bedside utility. Platelet-toxic BH3 mimetics take an extra cut."""
    q = rec.get("family1_35drug_bh_q")
    if q is None:
        q = rec.get("family2_full_library_bh_q")
    scale = 1.0
    if rec.get("fdr_pass_prespecified") is False and q is not None:
        scale = max(0.35, 1.0 - float(q))
    if "PLATELET_TOXIC" in str(rec.get("platelet_profile") or ""):
        scale *= 0.75
    return round(float(composite) * scale, 4)


def partition_drugs_by_clinical_phase(
    ranked_drugs: List[Any],
    cancer_type: str = "",
) -> Tuple[List[Any], List[Any], List[Any]]:
    """Partition drugs into (bedside_clinical_drugs, preclinical_mechanistic_probes) strictly via
    empirical max_clinical_phase and active_human_nct_count (zero hardcoded drug names).
    Each partition is strictly sorted descending by composite_score and re-indexed rank=1..K.
    """
    from .schemas import RankedDrugV4

    bedside: List[Any] = []
    preclinical: List[Any] = []
    exploratory: List[Any] = []
    for d in ranked_drugs:
        rec = dict(getattr(d, "statistical_receipts", None) or {})
        ck = str(
            rec.get("canonical_key") or rec.get("canonical_drug") or getattr(d, "drug_name", "") or ""
        )
        meta = resolve_clinical_phase_metadata(
            ck,
            drug_name=str(getattr(d, "drug_name", "") or ""),
            fda_approved=bool(getattr(d, "fda_approved", False)),
            cancer_type=cancer_type,
        )
        rec["max_clinical_phase"] = meta["max_clinical_phase"]
        rec["active_human_nct_count"] = meta["active_human_nct_count"]
        rec["clinical_translation_tier"] = meta["clinical_translation_tier"]
        rec["clinical_phase_source"] = meta["clinical_phase_source"]
        rec["clinical_utility_score"] = _clinical_utility_score(float(getattr(d, "composite_score", 0.0) or 0.0), rec)
        live_rec = getattr(d, "statistical_receipts", None)
        if isinstance(live_rec, dict):
            live_rec["max_clinical_phase"] = rec["max_clinical_phase"]
            live_rec["active_human_nct_count"] = rec["active_human_nct_count"]
            live_rec["clinical_translation_tier"] = rec["clinical_translation_tier"]
            live_rec["clinical_phase_source"] = rec["clinical_phase_source"]
            live_rec["clinical_utility_score"] = rec["clinical_utility_score"]
        existing_ncts = list(getattr(d, "matched_trial_ncts", None) or [])
        merged_ncts = list(dict.fromkeys(existing_ncts + meta["active_human_ncts"]))
        stamped = RankedDrugV4(
            **{
                **d.model_dump(),
                "statistical_receipts": rec,
                "matched_trial_ncts": merged_ncts,
            }
        )
        phase = int(meta["max_clinical_phase"] or 0)
        fdr_failed = rec.get("fdr_pass_prespecified") is False
        if phase == 0 or not meta["is_bedside_clinical_drug"]:
            preclinical.append(stamped)
        elif fdr_failed:
            exploratory.append(stamped)
        else:
            bedside.append(stamped)

    def _by_utility(item: Any) -> tuple:
        rec_i = item.statistical_receipts or {}
        return (-float(rec_i.get("clinical_utility_score") or item.composite_score), -float(item.composite_score), str(item.drug_name))

    bedside.sort(key=_by_utility)
    preclinical.sort(key=_by_utility)
    exploratory.sort(key=_by_utility)
    bedside_out = [
        RankedDrugV4(**{**item.model_dump(), "rank": idx})
        for idx, item in enumerate(bedside, start=1)
    ]
    preclinical_out = [
        RankedDrugV4(**{**item.model_dump(), "rank": idx})
        for idx, item in enumerate(preclinical, start=1)
    ]
    exploratory_out = [
        RankedDrugV4(**{**item.model_dump(), "rank": idx})
        for idx, item in enumerate(exploratory, start=1)
    ]
    return bedside_out, preclinical_out, exploratory_out


def trial_moa_blocked_by_organ_hold(moa_weights: Dict[str, Any], organ_holds: Dict[str, str]) -> Optional[str]:
    """Drop a trial when a documented organ hold's catalog MoA keys are positive on that trial."""
    if not organ_holds or not moa_weights:
        return None
    schema = (_load_clinical_gate_catalog().get("organ_toxicity_hold_schema") or {})
    for cls, flag in organ_holds.items():
        cfg = schema.get(cls) or {}
        for key in cfg.get("moa_24d_keys") or []:
            try:
                if float(moa_weights.get(key) or 0.0) > 0.0:
                    return str(flag)
            except (TypeError, ValueError):
                continue
    return None


def drug_access_profile_for_key(canonical_key: str) -> Dict[str, Any]:
    profiles = _load_clinical_gate_catalog().get("drug_access_profiles") or {}
    key = normalize_drug_catalog_key(canonical_key)
    return dict(profiles.get(key) or {})


def attach_access_fields_to_mapping(
    row: Dict[str, Any],
    *,
    canonical_key: Optional[str] = None,
    drug_label: Optional[str] = None,
) -> Dict[str, Any]:
    """Merge prescription_access_tier / evidence_hop_tier / matched_trial_ncts onto a dict row."""
    key = normalize_drug_catalog_key(canonical_key or drug_label or row.get("canonical_drug") or row.get("drug_name") or "")
    prof = drug_access_profile_for_key(key)
    if prof:
        row.setdefault("prescription_access_tier", prof.get("prescription_access_tier"))
        row.setdefault("evidence_hop_tier", prof.get("evidence_hop_tier"))
        ncts = prof.get("matched_trial_ncts")
        if ncts is not None:
            row.setdefault("matched_trial_ncts", list(ncts))
    return row


def trial_access_metadata_for_nct(nct_id: str) -> Dict[str, Any]:
    """Map trial NCT id to catalog access metadata (no drug-name literals in ranker code)."""
    nct = str(nct_id or "").strip().upper()
    if not nct:
        return {}
    profiles = _load_clinical_gate_catalog().get("drug_access_profiles") or {}
    for prof in profiles.values():
        ncts = [str(x).strip().upper() for x in (prof.get("matched_trial_ncts") or [])]
        if nct in ncts:
            return {
                "prescription_access_tier": prof.get("prescription_access_tier"),
                "evidence_hop_tier": prof.get("evidence_hop_tier"),
                "matched_trial_ncts": list(ncts),
            }
    return {"matched_trial_ncts": [nct]}


def folr1_antigen_ineligible_gate_flag() -> str:
    """Gate status token for antigen-negative FOLR1 ADC trials (from SHA-locked catalog)."""
    cat = _load_clinical_gate_catalog()
    gate = cat.get("folr1_antigen_gate") or {}
    return str(gate.get("ineligible_flag") or "FOLR1_NEGATIVE_INELIGIBLE")


def enrich_trial_rank_row_from_catalog(row: Dict[str, Any], nct_id: str) -> Dict[str, Any]:
    """Attach prescription_access_tier / evidence_hop_tier / matched_trial_ncts to a trial rank row."""
    meta = trial_access_metadata_for_nct(nct_id)
    if meta.get("prescription_access_tier"):
        row["prescription_access_tier"] = meta["prescription_access_tier"]
    if meta.get("evidence_hop_tier"):
        row["evidence_hop_tier"] = meta["evidence_hop_tier"]
    if meta.get("matched_trial_ncts"):
        row["matched_trial_ncts"] = meta["matched_trial_ncts"]
    return row


def apply_patient_clinical_gates_to_ranked_drug(
    drug: Any,
    *,
    canonical_key: str,
    t1: Any,
    t3: Any,
    subgates: Optional[Dict[str, Any]] = None,
    adc_targeted: bool = False,
    cancer_type: str = "",
) -> Any:
    """Return RankedDrugV4 with catalog access fields, generic surface-antigen/organ-hold gates,
    and empirical clinical-phase metadata applied.
    """
    from .schemas import RankedDrugV4  # local import avoids circular load at module init

    cat = _load_clinical_gate_catalog()
    sg = subgates or {}
    prof = drug_access_profile_for_key(canonical_key or drug.drug_name)
    receipts = dict(drug.statistical_receipts or {})
    comp = float(drug.composite_score)
    gate_status = drug.gate_status

    neg_antigens = dict(sg.get("negative_surface_antigens") or {})
    if not neg_antigens:
        neg_antigens = resolve_patient_negative_antigens(t1, t3)
    target_antigens = resolve_drug_target_antigens(
        canonical_key, str(getattr(drug, "drug_name", "") or ""), receipts
    )
    if target_antigens:
        receipts["target_antigens"] = target_antigens

    # Generic schema-driven mailbox gate: drop any ADC whose required surface antigen is measured IHC-negative.
    matched_neg = [ag for ag in target_antigens if ag in neg_antigens]
    unblocked_antigens = [ag for ag in target_antigens if ag not in neg_antigens]
    # Check whether any unblocked secondary antigen actually has a measured positive expression signal.
    measured_adc = set()
    for ag_k in (receipts.get("measured_adc_antigens") or []):
        sym = str(ag_k).strip().upper()
        if sym.startswith("Z_"):
            sym = sym[2:]
        if sym:
            measured_adc.add(sym)
    has_unblocked_measured = any(ag in measured_adc for ag in unblocked_antigens)
    antigen_blocked = bool(matched_neg and not has_unblocked_measured)
    folr1_legacy_block = bool(sg.get("folr1_antigen_ineligible") and adc_targeted and "FOLR1" in target_antigens)
    if folr1_legacy_block or antigen_blocked:
        block_flag = (
            neg_antigens.get(matched_neg[0])
            if matched_neg
            else str((cat.get("folr1_antigen_gate") or {}).get("ineligible_flag") or "FOLR1_NEGATIVE_INELIGIBLE")
        )
        comp = 0.0
        gate_status = str(block_flag or gate_status)
        receipts["g_contra"] = 0.0
        receipts["g_contra_v2"] = 0.0
        receipts["p_kill_v2"] = 0.0
        receipts["contradiction_score_v2"] = 1.0
        receipts["surface_antigen_gate_blocked"] = {
            "blocked_antigens": matched_neg or ["FOLR1"],
            "flag": gate_status,
        }

    # Generic schema-driven organ-toxicity clinical hold gate (e.g. Cycle-4 Bevacizumab proteinuria hold).
    organ_holds = dict(sg.get("organ_toxicity_holds") or {})
    if not organ_holds:
        organ_holds = resolve_patient_organ_toxicity_holds(t1, t3)
    drug_tox_classes = resolve_drug_organ_toxicity_classes(
        canonical_key, str(getattr(drug, "drug_name", "") or ""), receipts
    )
    matched_holds = [cls for cls in drug_tox_classes if cls in organ_holds]
    if matched_holds:
        hold_flag = str(organ_holds[matched_holds[0]])
        comp = 0.0
        gate_status = hold_flag
        receipts["g_contra"] = 0.0
        receipts["g_contra_v2"] = 0.0
        receipts["organ_toxicity_hold_blocked"] = {
            "hold_classes": matched_holds,
            "flag": hold_flag,
        }

    mans_gate = cat.get("mans_homozygous_myelosuppression_gate") or {}
    mans_keys = {normalize_drug_catalog_key(k) for k in (mans_gate.get("canonical_keys") or [])}
    mans_active = bool(getattr(t1, "germline_homozygous_mans", False)) or bool(
        getattr(t3, "germline_homozygous_mans", False)
    )
    if mans_active and normalize_drug_catalog_key(canonical_key) in mans_keys:
        receipts["mans_homozygous_myelosuppression_caution"] = {
            "flag": mans_gate.get("caution_flag"),
            "message": mans_gate.get("caution_message"),
        }

    phase_meta = resolve_clinical_phase_metadata(
        canonical_key,
        drug_name=str(getattr(drug, "drug_name", "") or ""),
        fda_approved=bool(getattr(drug, "fda_approved", False)),
        cancer_type=cancer_type,
    )
    receipts["max_clinical_phase"] = phase_meta["max_clinical_phase"]
    receipts["active_human_nct_count"] = phase_meta["active_human_nct_count"]
    receipts["clinical_translation_tier"] = phase_meta["clinical_translation_tier"]
    receipts["clinical_phase_source"] = phase_meta["clinical_phase_source"]
    merged_ncts = list(
        dict.fromkeys(
            list(prof.get("matched_trial_ncts") or drug.matched_trial_ncts or [])
            + list(phase_meta["active_human_ncts"])
        )
    )

    return RankedDrugV4(
        **{
            **drug.model_dump(),
            "composite_score": round(comp, 4),
            "gate_status": gate_status,
            "statistical_receipts": receipts,
            "prescription_access_tier": prof.get("prescription_access_tier") or drug.prescription_access_tier,
            "evidence_hop_tier": prof.get("evidence_hop_tier") or drug.evidence_hop_tier,
            "matched_trial_ncts": merged_ncts,
        }
    )


@lru_cache(maxsize=1)
def _load_evo2_sae_dosage_catalog() -> Dict[str, Any]:
    """Load `evo2_sae_variant_dosage_v1.json`."""
    return json.loads(_EVO2_DOSAGE_PATH.read_text(encoding="utf-8"))


# External GSE165897 post-NACT cutpoint read from SHA-locked catalog artifact.
EXTERNAL_GSE165897_H_CUT: float = float(
    _load_clinical_gate_catalog()["external_cutpoints"]["gse165897_post_nact_h_cut"]
)

# Assay-discordance quarantine flag (PRISM Door 2 vs CTRPv2 DDR).
ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR: str = (
    "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR"
)

_BCL2A1_SENSITIVE_GATES = frozenset({"BH3"})
_CIN_TRANSCRIPTOMIC_ATTRS: Tuple[str, ...] = ("z_CCNE1", "z_MYC", "z_FOXM1", "z_KIF18A")
_CIN_MITOTIC_MOA_KEY: str = "CDK2_PKMYT1"
_CIN_ANCHOR_KEYS = frozenset({"CCNE1", "CCNE1_amp"})
_HRR_CORE_ANCHOR_KEYS = frozenset({"BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2"})
_TIER1_AMP_BOOL_ATTRS = frozenset({"ccne1_amp", "myc_amp", "erbb2_amp_or_mut", "met_amp_or_ex14"})
_TIER1_DEL_BOOL_ATTRS = frozenset({"pten_loss", "mtap_9p21_codel"})
_TIER1_CODEL_MAP: Dict[str, Tuple[str, ...]] = {
    "mtap_9p21_codel": ("MTAP", "CDKN2A"),
}
_TIER1_VARIANT_ATTR_MAP: Dict[str, str] = {
    "BRAF": "braf_variant",
    "KRAS": "kras_variant",
    "EGFR": "egfr_variant",
    "TP53": "tp53_variant",
}

# Tier-2 transcriptomic field names checked for measured RNA presence.
_TIER2_RNA_FIELDS: Tuple[str, ...] = (
    "post_H_clean",
    "post_S_sen",
    "post_DDR",
    "post_BCL2A1_z",
    "delta_MCL1_z",
    "post_EMT_z",
    "z_stress_34_clean",
    "z_proliferation_106",
    "parp1_rna_z",
    "parp1_expr_log2tpm",
    "rnf144a_expr_log2tpm",
    "trapping_index",
    "hobit_gnly_score",
    "ceacam5_expr",
    "top1_slfn11_score",
    "vdr_expr",
    "mfap4_expr",
    "epha2_expr",
    "z_SRC",
    "z_YES1",
    "z_BCL2L1",
    "z_MCL1",
    "z_PMAIP1",
    "z_VDR",
    "z_RXRA",
    "z_EPHA2",
    "z_FERMT2",
    "z_PTK2",
    "z_YAP1",
    "z_WWTR1",
    "z_RICTOR",
    "z_ABCB1",
    "z_SLC31A1",
    "z_TUBB3",
    "z_FAP",
    "z_CXCL10",
    "z_SLFN11",
    "z_TOP1",
    "z_CCNE1",
    "z_RAD51C",
    "z_RAD51",
    "z_FANCI",
    "z_PCNA",
    "z_MYC",
    "z_CHEK1",
    "z_KIF18A",
    "z_FOLR1",
    "z_CDH6",
    "z_TACSTD2",
    "z_ERBB2",
    "z_MUC16",
    "angio_vegf_index",
)

# Data-driven mapping from Tier1GenomicInput boolean flags to HGNC symbols.
_TIER1_BOOL_GENE_MAP: Dict[str, str] = {
    "mbd4_lof": "MBD4",
    "tp53_mut": "TP53",
    "brca1_mut": "BRCA1",
    "brca2_mut": "BRCA2",
    "ccne1_amp": "CCNE1",
    "myc_amp": "MYC",
    "kras_mut": "KRAS",
    "nras_mut": "NRAS",
    "braf_mut": "BRAF",
    "egfr_activating_mut": "EGFR",
    "alk_fusion": "ALK",
    "ros1_fusion": "ROS1",
    "met_amp_or_ex14": "MET",
    "erbb2_amp_or_mut": "ERBB2",
    "pik3ca_mut": "PIK3CA",
    "pten_loss": "PTEN",
    "nf1_loss": "NF1",
    "arid1a_lof": "ARID1A",
    "crebbp_lof": "CREBBP",
    "mtap_9p21_codel": "MTAP",
    "b2m_mut": "B2M",
    "cgas_mut": "CGAS",
    "jak1_mut": "JAK1",
    "jak2_mut": "JAK2",
}

# Mapping from Pillar E v14 internal gate identifiers to standardized schema keys.
_V14_GATE_ALIAS_MAP: Dict[str, str] = {
    "BH3": "Door2A_BCLXL_BH3_Specific",
    "Src_FAK": "Door2B_SRC_FAK_EPHA2_Specific",
    "VDR": "Door2C_VDR_Differentiation_Specific",
    "mTORC2": "Door2D_PI3K_AKT_mTOR_Specific",
    "Door1A_PARP_Specific": "Door1A_PARP_Specific",
    "Door1B_ATR_WEE1_RS_Specific": "Door1B_ATR_WEE1_RS_Specific",
    "Door1C_Platinum_Taxane_Specific": "Door1C_Platinum_Taxane_Specific",
}


def _f(val: Optional[float], default: float = 0.0) -> float:
    """Numeric helper retained for engine.py positive-threshold checks."""
    if val is None:
        return float(default)
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return float(default)
    return fval if math.isfinite(fval) else float(default)


def _opt_f(val: Optional[float]) -> Optional[float]:
    """Strict optional float helper: returns None (never fabricated defaults) when missing."""
    if val is None:
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return fval if math.isfinite(fval) else None


def _sigmoid(x: float) -> float:
    x_clamped = max(-30.0, min(30.0, float(x)))
    return 1.0 / (1.0 + math.exp(-x_clamped))


def _extract_head_regression_params(model_payload: Dict[str, Any], head_name: str) -> Dict[str, Any]:
    """Extract (beta, intercept, platt_a, platt_b) strictly from SHA-locked Pillar E JSON model head."""
    head_spec = (model_payload.get("models") or {}).get(head_name) or {}
    beta_vec = [float(v) for v in (head_spec.get("beta") or [])]
    platt_vec = [float(v) for v in (head_spec.get("platt") or [])]
    return {
        "head": head_name,
        "intercept": round(beta_vec[0], 6) if beta_vec else None,
        "beta": [round(v, 6) for v in beta_vec[1:]] if len(beta_vec) > 1 else [],
        "platt_a": round(platt_vec[0], 6) if len(platt_vec) >= 1 else None,
        "platt_b": round(platt_vec[1], 6) if len(platt_vec) >= 2 else None,
    }
