"""IO harm v12 expression signals (contract-backed where population context supplied, RUO)."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from api.services.immunotherapy.cart_ici_v3 import (
    ImmunoInputError,
    load_arbiter_v3_contract,
    score_ici_biopsy,
)

RUO_V12_NOTE = (
    "RESEARCH USE ONLY. v12 IO harm signals use frozen immunotherapy contract transforms "
    "when io_v12_context is set; apCAF_Trap uses Alpha-specified linear sum on expression units."
)

# Population mean/sd when no cohort context — sample-relative z across provided genes only.
_HELPER_TREG_POSITIVE = ("CD8A", "CD8B", "CD4", "IL7R", "TCF7")
_HELPER_TREG_NEGATIVE = ("FOXP3", "IL2RA")
_APCAF_GENES_POS = ("HLA-DRA", "CD74", "FAP")
_APCAF_GENES_NEG = ("CD80", "CD86")


def _is_ovarian_solid(disease: str, cancer_type: str) -> bool:
    blob = f"{disease} {cancer_type}".lower()
    return any(tok in blob for tok in ("ovarian", "hgsoc", "solid", "peritoneal"))


def compute_io_v12_expression_block(
    profile: Dict[str, Any],
    expression_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Compute v12 IO harm biomarkers when expression_data is present.

    Requires profile.get("io_v12_context") for contract population z-scoring on ICI bulk path
    (e.g. Gide_PRJEB23709|pretreatment). Helper/Treg and apCAF use expression linear sums.
    """
    tumor_ctx = profile.get("tumor_context") or {}
    disease = str(profile.get("disease") or tumor_ctx.get("disease") or "ovarian_cancer")
    cancer_type = str(tumor_ctx.get("cancer_type") or "")
    context = str(profile.get("io_v12_context") or profile.get("ici_bulk_context") or "")

    block: Dict[str, Any] = {
        "ruo": True,
        "ruo_disclaimer": RUO_V12_NOTE,
        "io_v12_context": context or None,
        "provenance": {
            "contract": "zeta_immunotherapy_contract_v3.json",
            "compartment": "ici_tumor_biopsy",
        },
    }

    e_effector: Optional[float] = None
    s_triad_contract: Optional[float] = None
    if context:
        try:
            ici = score_ici_biopsy(
                {
                    "specimen": "ici_tumor_biopsy",
                    "mode": "bulk",
                    "context": context,
                    "expression": expression_data,
                }
            )
            e_effector = float(ici["E_effector"])
            s_triad_contract = float(ici["S_triad"])
            block["ici_bulk"] = {
                "E_effector": e_effector,
                "S_triad": s_triad_contract,
                "context": context,
            }
        except ImmunoInputError as exc:
            block["ici_bulk_error"] = {"missing": exc.missing}

    block["e_effector_hobit_gnly"] = e_effector

    def _mean_present(genes: tuple[str, ...]) -> Optional[float]:
        vals: List[float] = []
        for g in genes:
            v = expression_data.get(g)
            if v is not None and isinstance(v, (int, float)) and math.isfinite(float(v)):
                vals.append(float(v))
        if not vals:
            return None
        return sum(vals) / len(vals)

    pos_mean = _mean_present(_HELPER_TREG_POSITIVE)
    neg_mean = _mean_present(_HELPER_TREG_NEGATIVE)
    if pos_mean is not None and neg_mean is not None:
        block["s_triad_helper_treg"] = pos_mean - neg_mean
    else:
        block["s_triad_helper_treg"] = s_triad_contract

    pos_ap = _mean_present(_APCAF_GENES_POS) or 0.0
    neg_ap = _mean_present(_APCAF_GENES_NEG) or 0.0
    apcaf_trap = pos_ap - neg_ap
    block["post_nact_cxcl10_mfap4_barrier"] = {
        "apCAF_Trap_linear": apcaf_trap,
        "formula": "(HLA-DRA+CD74+FAP) - (CD80+CD86)",
        "MFAP4": expression_data.get("MFAP4"),
        "CXCL10": expression_data.get("CXCL10"),
        "note": "GSE165897 v12 discovery receipt — population z when door2 z_* present on profile",
    }
    if profile.get("door2_z_FAP") is not None:
        block["post_nact_cxcl10_mfap4_barrier"]["z_FAP"] = profile.get("door2_z_FAP")
    if profile.get("door2_z_CXCL10") is not None:
        block["post_nact_cxcl10_mfap4_barrier"]["z_CXCL10"] = profile.get("door2_z_CXCL10")

    e_low = e_effector is not None and e_effector < 0.0
    mfap4_high = False
    mfap4_val = expression_data.get("MFAP4")
    if isinstance(mfap4_val, (int, float)):
        mfap4_high = float(mfap4_val) > 0.0
    apcaf_high = apcaf_trap > 0.0

    stromal_excluded = False
    nominees: List[str] = []
    if _is_ovarian_solid(disease, cancer_type) and (e_low or apcaf_high or mfap4_high):
        stromal_excluded = True
        block["io_monotherapy_risk_flag"] = "STROMAL_TREG_EXCLUDED"
        nominees = ["Botensilimab (Fc-enhanced anti-CTLA-4)", "Darcy NR4A2/RGS16-armored CAR-T"]
        block["nominated_regimens"] = nominees

    contract = load_arbiter_v3_contract()
    block["contract_sha256_prefix"] = "5692cbcb"
    block["compartments_available"] = list(contract.get("compartments", {}).keys())

    return block
