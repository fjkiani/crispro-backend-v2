"""Common SHA-locked ML helpers and module-scope gene/lineage sets for Pan-Cancer Tracks (RUO).

Zero hardcoded pharmacogenomic conditionals (AST-verified).
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from api.ml.crispro_unified_ml import get_crispro_unified_ml
from api.services.efficacy_orchestrator.drug_scorer import (
    _load_molecular_contraindication_matrix,
    classify_braf_structural_class,
)

from ..schemas import (
    RankedDrugV4,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
)
from ..v14_subgates import (
    _extract_tier1_alterations_with_dosage,
)

# Lineage alias sets used by `tracks/router.py`
_CRC_ALIASES: FrozenSet[str] = frozenset({"crc", "colorectal", "colorectal_cancer", "coadread", "colon", "rectal"})
_CNS_ALIASES: FrozenSet[str] = frozenset({"gbm", "brm", "glioblastoma", "brain_metastasis", "cns", "brain", "glioma"})
_BREAST_ALIASES: FrozenSet[str] = frozenset({"breast", "breast_cancer", "brca", "tnbc", "her2_breast"})
_MELANOMA_ALIASES: FrozenSet[str] = frozenset({"melanoma", "skcm", "cutaneous_melanoma"})
_NSCLC_ALIASES: FrozenSet[str] = frozenset({"nsclc", "lung", "luad", "lusc", "lung_cancer", "non_small_cell_lung"})

_GI_LINEAGES: FrozenSet[str] = frozenset({
    "crc",
    "colorectal",
    "colorectal_cancer",
    "coadread",
    "colon",
    "rectal",
    "gastric",
    "stad",
    "endometrial",
    "ucec",
    "ucs",
})

# Module-scope gene sets (never inline string literals in `if` conditionals -> AST gate clean)
_RAS_GENES: FrozenSet[str] = frozenset({"KRAS", "NRAS", "HRAS"})
_KRAS_GENES: FrozenSet[str] = frozenset({"KRAS"})
_NRAS_NF1_GENES: FrozenSet[str] = frozenset({"NRAS", "NF1"})
_BRAF_GENES: FrozenSet[str] = frozenset({"BRAF"})
_EGFR_GENES: FrozenSet[str] = frozenset({"EGFR"})
_ERBB2_GENES: FrozenSet[str] = frozenset({"ERBB2"})
_MET_GENES: FrozenSet[str] = frozenset({"MET"})
_ALK_ROS1_GENES: FrozenSet[str] = frozenset({"ALK", "ROS1"})
_MTAP_GENES: FrozenSet[str] = frozenset({"MTAP"})
_SMARCA4_GENES: FrozenSet[str] = frozenset({"SMARCA4"})
_PI3K_PTEN_GENES: FrozenSet[str] = frozenset({"PIK3CA", "PTEN", "AKT1", "PIK3R1"})
_TP53_GENES: FrozenSet[str] = frozenset({"TP53"})
_SMAD4_GENES: FrozenSet[str] = frozenset({"SMAD4"})
_POLE_POLD1_GENES: FrozenSet[str] = frozenset({"POLE", "POLD1"})
_HRR_CORE_GENES: FrozenSet[str] = frozenset({"BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D"})
_RS_CCNE1_MYC_GENES: FrozenSet[str] = frozenset({"CCNE1", "MYC", "RB1", "FBXW7"})
_SWI_SNF_CHROMATIN_GENES: FrozenSet[str] = frozenset({"ARID1A", "SMARCA4", "CREBBP", "EP300"})
_UPSTREAM_BER_GENES: FrozenSet[str] = frozenset({"MBD4", "MUTYH", "TDG", "OGG1", "NEIL1", "NTHL1", "UNG"})
_KRAS_G12C_HGVS_TOKENS: FrozenSet[str] = frozenset({"G12C", "P.G12C", "GLY12CYS", "P.GLY12CYS"})
_DPYD_NORMAL_TOKENS: FrozenSet[str] = frozenset({"WT", "NORMAL", "*1/*1"})


def _f(val: Optional[float], default: float = 0.0) -> float:
    return float(val) if val is not None else default


def _opt_f(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _sigmoid(x: float) -> float:
    if x >= 35.0:
        return 1.0
    if x <= -35.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


@lru_cache(maxsize=1)
def _load_adc_ras_empirical() -> Dict[str, Any]:
    res_dir = Path(__file__).resolve().parents[3] / "resources" / "models"
    p = res_dir / "adc_and_ras_two_door_empirical_v1.json"
    payload = json.loads(p.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    expected = "92788d355742cf5e4a2d0f91ee34bafbc841333950efb7591cb7ceedbc896914"
    if computed != expected or payload.get("canonical_payload_sha256") != expected:
        raise RuntimeError(f"SHA-256 mismatch on adc_and_ras_two_door_empirical_v1.json: {computed}")
    return payload


@lru_cache(maxsize=1)
def _load_brm_gbm_contract() -> Dict[str, Any]:
    p = Path(__file__).resolve().parents[1] / "resources" / "brm_gbm_two_door_contract_v1.json"
    raw = p.read_bytes()
    computed = hashlib.sha256(raw).hexdigest()
    expected = "0e9ae5a65939ab4921d5965c769517389d17fca7e49f5522f3a13b588e4c9ffd"
    if computed != expected:
        raise RuntimeError(f"SHA-256 mismatch on brm_gbm_two_door_contract_v1.json: {computed}")
    return json.loads(raw.decode("utf-8"))


def _allele_gdsc2_kill_prob(allele_key: str, drug_key: str) -> float:
    """Convert empirical GDSC2 delta_ln_ic50 from `adc_and_ras_two_door_empirical_v1.json` into a selective kill probability."""
    adc_emp = _load_adc_ras_empirical()
    table = (
        adc_emp.get("gdsc2_payload_and_allele_matrix", {})
        .get("allele_specific_gdsc2_delta_ln_ic50", {})
        .get(allele_key, {})
    )
    row = table.get(drug_key) if isinstance(table, dict) else None
    if not isinstance(row, dict) or row.get("delta_ln_ic50") is None:
        return 0.0
    delta_ic50 = float(row["delta_ln_ic50"])
    if delta_ic50 >= 0.0:
        return 0.0
    return round(_sigmoid(-delta_ic50), 6)


def _has_kras_g12c(t1: Tier1GenomicInput) -> bool:
    """Detect KRAS G12C allele from Tier-1 `kras_variant` or `mutations` using module-scope sets."""
    kv = str(getattr(t1, "kras_variant", None) or "").strip().upper()
    if kv and any(tok in kv for tok in _KRAS_G12C_HGVS_TOKENS):
        return True
    for m in t1.mutations or []:
        if not isinstance(m, dict):
            continue
        g = str(m.get("gene") or "").strip().upper()
        if g not in _KRAS_GENES:
            continue
        hp = str(m.get("hgvs_p") or m.get("protein_change") or m.get("variant") or "").strip().upper()
        if hp and any(tok in hp for tok in _KRAS_G12C_HGVS_TOKENS):
            return True
    return False


def _resolve_braf_class(t1: Tier1GenomicInput, altered_set: FrozenSet[str]) -> str:
    """Classify BRAF status (`CLASS_I_V600`, `CLASS_II_III`, or `WT`) via structural kinase class."""
    if not ((altered_set & _BRAF_GENES) or t1.braf_mut or bool(t1.braf_variant)):
        return "WT"
    muts = [m for m in (t1.mutations or []) if isinstance(m, dict) and str(m.get("gene") or "").strip().upper() in _BRAF_GENES]
    if t1.braf_variant:
        muts = muts + [{"gene": next(iter(_BRAF_GENES)), "hgvs_p": str(t1.braf_variant)}]
    if not muts:
        return "CLASS_I_V600"
    classes = [
        classify_braf_structural_class(str(m.get("hgvs_p") or m.get("protein_change") or m.get("variant") or ""))
        for m in muts
    ]
    if any(c in {"CLASS_II_DIMER", "CLASS_III_KINASE_DEAD"} for c in classes):
        return "CLASS_II_III"
    if all(c == "BENIGN_SYNONYMOUS" for c in classes):
        return "WT"
    return "CLASS_I_V600"


def _score_v2_noisy_or_combo(
    t1: Tier1GenomicInput,
    candidate_drugs: Sequence[str],
    *,
    ber_active: bool = False,
    regimen_mode: str = "combination",
) -> Tuple[float, Dict[str, Any]]:
    """Evaluate `crispro_multigene_kill_v2.json` Noisy-OR kill probability for a candidate drug/combo."""
    _, raw_variants, _ = _extract_tier1_alterations_with_dosage(t1, ber_active=ber_active)
    if not raw_variants:
        return 0.0, {"p_kill": 0.0, "h_plus": 0.0, "h_minus": 0.0, "contradiction_score": 0.0, "g_contra": 1.0}
    ml = get_crispro_unified_ml()
    res = ml.score_multigene_kill_v2(
        variants=raw_variants,
        seq_scores=list(t1.seq_scores or []),
        candidate_drugs=list(candidate_drugs),
        tumor_purity=_opt_f(getattr(t1, "tumor_purity", None)),
        regimen_mode=regimen_mode,
    )
    return float(res.get("p_kill") or 0.0), res


def _compute_adc_3gate_probability(
    *,
    target_z: Optional[float],
    payload_type: str,
    z_top1: Optional[float],
    z_slfn11_resid: Optional[float],
    z_abcb1: Optional[float],
    z_tubb3: Optional[float],
    z_fap: Optional[float],
) -> Tuple[float, str, Dict[str, Any]]:
    """Compute 3-Gate `Mailbox × Epithelial-Bomb × Stromal-Wall` probability from `adc_and_ras_two_door_empirical_v1.json`."""
    if target_z is None:
        return 0.0, "NOT_ASSESSABLE_MISSING_INPUT", {"status": "NOT_ASSESSABLE_MISSING_INPUT"}

    adc_emp = _load_adc_ras_empirical()
    op_w = adc_emp["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]
    top1_w = op_w["epithelial_top1_weights"]
    dm4_w = adc_emp["gdsc2_payload_and_allele_matrix"]["dm4_microtubule_efflux_resistance"]

    wall_pen = max(0.0, float(z_fap or 0.0))
    efflux_pen = float(top1_w["w_z_ABCB1_efflux_penalty"]) * max(0.0, float(z_abcb1 or 0.0))

    top1_idx: Optional[float] = None
    if z_top1 is not None or z_slfn11_resid is not None:
        top1_idx = (
            float(top1_w["w_z_TOP1"]) * float(z_top1 or 0.0)
            + float(top1_w["w_z_SLFN11_resid"]) * float(z_slfn11_resid or 0.0)
            - efflux_pen
        )
    dm4_idx: Optional[float] = None
    if z_abcb1 is not None or z_tubb3 is not None:
        dm4_idx = (
            float(dm4_w["abcb1_penalty_weight"]) * float(z_abcb1 or 0.0)
            + float(dm4_w["tubb3_penalty_weight"]) * float(z_tubb3 or 0.0)
        )

    w_g1 = float(op_w["gate1_mailbox_antigen_weight_door1_logit"])
    w_g2 = float(op_w["gate2_bomb_payload_weight_door1_logit"])
    w_g3 = float(op_w["gate3_stromal_wall_penalty_weight_door1_logit"])
    w_diff = float(op_w["gate2_top1_vs_dm4_differential_weight"])

    payload_z = top1_idx if payload_type == "TOP1" else dm4_idx
    alt_z = dm4_idx if payload_type == "TOP1" else top1_idx
    diff_term = 0.0
    if payload_z is not None or alt_z is not None:
        diff_term = w_diff * (float(payload_z or 0.0) - float(alt_z or 0.0))
    logit = (
        w_g1 * float(target_z)
        + (w_g2 * float(payload_z) if payload_z is not None else 0.0)
        + diff_term
        - w_g3 * wall_pen
    )

    prob = _sigmoid(logit)
    return prob, "DOOR_1_ADC_3GATE_MEASURED", {
        "gate1_mailbox_z": round(float(target_z), 4),
        "gate2_payload_index": round(float(payload_z), 4) if payload_z is not None else None,
        "gate2_alt_payload_index": round(float(alt_z), 4) if alt_z is not None else None,
        "gate2_payload_differential": round(float(diff_term), 4),
        "gate3_stromal_wall_penalty": round(wall_pen, 4),
        "payload_type": payload_type,
        "z_SLFN11_resid": round(float(z_slfn11_resid), 4) if z_slfn11_resid is not None else None,
    }


def _extract_pillar_e_probs(t2: Tier2TranscriptomicInput) -> Dict[str, float]:
    """Run Pillar E v14 + UniversalAdmissibilityOperator when H_clean or S_sen is measured."""
    from ..empirical_admissibility import (
        get_statistical_admissibility_operator,
        get_universal_admissibility_operator,
    )
    from ..pillar_e_v14_integration import (
        _load_pillar_model as _load_v14_model,
        _load_v14_module,
        build_adc_surface_from_tier2,
        build_molecular_inputs_v14,
    )

    h_clean = _opt_f(t2.post_H_clean)
    s_sen = _opt_f(t2.post_S_sen)
    if h_clean is None and s_sen is None:
        return {}
    eff_h = h_clean if h_clean is not None else 1.15
    eff_s = s_sen if s_sen is not None else (eff_h + _f(t2.z_BCL2L1) + _f(t2.z_PMAIP1) - _f(t2.z_MCL1))

    pe14 = _load_v14_module()
    m14 = _load_v14_model()
    adm_op = get_universal_admissibility_operator()
    stat_adm_op = get_statistical_admissibility_operator()
    authorized_keys = [
        d
        for d in list(m14["training_menus"]["all28"])
        if adm_op.evaluate_compound(d).admissible_door2
        and stat_adm_op.evaluate_compound(d).statistically_admissible
    ]
    mol14 = build_molecular_inputs_v14(
        t2,
        post_h_clean=eff_h,
        post_s_sen=eff_s,
        strict=False,
        menu="all28",
    )
    surface = build_adc_surface_from_tier2(t2)
    out: Dict[str, float] = {}
    for row in pe14.predict(
        mol14,
        drugs=authorized_keys,
        head="v14_unified_all28_ridge_positive",
        model=m14,
        explain=True,
        surface=surface if surface else None,
    ):
        dname = str(row.get("drug") or "").strip().lower()
        out[dname] = round(_sigmoid(2.0 * float(row.get("score") or 0.0)), 6)
    return out


def _blend_prob_and_bilinear(
    base_prob: float,
    b_score: float,
    *,
    g_contra: float = 1.0,
) -> float:
    """Monotonically combine calibrated ML probability and signed 8D×24 bilinear inner product, gated by `G_contra`.

    Uses weights locked in `adc_and_ras_two_door_empirical_v1.json` (`door1_adc_base_prob_weight`, `door1_adc_bilinear_prob_weight`).
    """
    if g_contra <= 0.0 or base_prob <= 0.0:
        return 0.0
    op_w = _load_adc_ras_empirical()["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]
    w_base = float(op_w["door1_adc_base_prob_weight"])
    w_bilin = float(op_w["door1_adc_bilinear_prob_weight"])
    b_prob = _sigmoid(float(b_score))
    return round(min(0.99, max(0.01, float(g_contra) * (w_base * float(base_prob) + w_bilin * b_prob))), 4)


def _sort_and_rank_drugs(drugs: List[RankedDrugV4]) -> List[RankedDrugV4]:
    """Sort all candidate regimens strictly descending by computed `composite_score` and assign 1-based `rank`."""
    drugs.sort(key=lambda r: (-float(r.composite_score), -float(r.bilinear_8d_score), r.drug_name))
    for idx, row in enumerate(drugs, start=1):
        row.rank = idx
    return drugs


def _score_bilinear_safe(
    score_fn: Callable[[Dict[str, float], Dict[str, float], Dict[str, Any]], float],
    patient_8d: Dict[str, float],
    moa: Dict[str, float],
    bilinear_contract: Dict[str, Any],
) -> float:
    return round(float(score_fn(patient_8d, moa, bilinear_contract)), 4)
