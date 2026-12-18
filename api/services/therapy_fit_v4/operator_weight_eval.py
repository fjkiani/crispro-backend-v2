"""Catalog-locked operator loops for the signed 8D vector and Door-1 head.

Weights live in the SHA-locked clinical-gate catalog. This module only applies
masks and named operators. It does not branch on gene or drug names.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from .genomic_resolvers import _clamp


def _as_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    return out


def mask_holds(mask: Optional[Dict[str, Any]], obs: Dict[str, Any], acc: float) -> bool:
    if not mask or mask.get("always"):
        return True
    if "all" in mask:
        return all(mask_holds(part, obs, acc) for part in mask["all"])
    if "any" in mask:
        return any(mask_holds(part, obs, acc) for part in mask["any"])
    if "not" in mask:
        return not mask_holds(mask["not"], obs, acc)
    if "present" in mask:
        return obs.get(mask["present"]) is not None
    if "absent" in mask:
        return obs.get(mask["absent"]) is None
    if "flag" in mask:
        return bool(obs.get(mask["flag"]))
    if "gt" in mask:
        feat, thr = mask["gt"]
        val = _as_float(obs.get(feat))
        return val is not None and val > float(thr)
    if "gt_key" in mask:
        feat, key = mask["gt_key"]
        val = _as_float(obs.get(feat))
        thr = _as_float(obs.get(key))
        return val is not None and thr is not None and val > thr
    if "lt" in mask:
        feat, thr = mask["lt"]
        val = _as_float(obs.get(feat))
        return val is not None and val < float(thr)
    if "acc_gt" in mask:
        return acc > float(mask["acc_gt"])
    raise ValueError(f"unknown operator mask: {mask}")


def _op_value(row: Dict[str, Any], obs: Dict[str, Any]) -> float:
    op = str(row.get("op") or "const")
    weight = float(row.get("weight") or 0.0)
    feat = row.get("feature")
    raw = obs.get(feat) if feat else None
    val = _as_float(raw)
    if op == "const":
        return weight
    if op == "copy":
        return float(val or 0.0)
    if op == "scale_clip":
        return weight * min(1.0, float(val or 0.0))
    if op == "tanh":
        return weight * math.tanh(float(val or 0.0))
    if op == "tanh_div":
        return weight * math.tanh(float(val or 0.0) / float(row.get("div") or 1.0))
    if op == "tanh_abs":
        return weight * math.tanh(abs(float(val or 0.0)))
    if op == "tanh_sum":
        total = 0.0
        for key in row.get("features") or []:
            part = _as_float(obs.get(key))
            total += float(part or 0.0)
        return weight * math.tanh(total / float(row.get("div") or 1.0))
    if op == "lin_offset":
        cut = obs.get(row.get("cut_key")) if row.get("cut_key") else row.get("cut")
        cut_v = float(_as_float(cut) or 0.0)
        return float(row.get("a") or 0.0) + float(row.get("b") or 0.0) * (float(val or 0.0) - cut_v)
    if op == "max_const":
        return weight
    raise ValueError(f"unknown operator: {op}")


def evaluate_axis(spec: Dict[str, Any], obs: Dict[str, Any]) -> float:
    acc = float(spec.get("init") or 0.0)
    fired: set[str] = set()
    for row in spec.get("rows") or []:
        skip = row.get("skip_if_fired") or []
        if any(name in fired for name in skip):
            continue
        if not mask_holds(row.get("mask"), obs, acc):
            continue
        val = _op_value(row, obs)
        reduce = str(row.get("reduce") or "add")
        if reduce == "add":
            acc = acc + val
        elif reduce == "set":
            acc = val
        elif reduce == "set_clamp":
            acc = _clamp(val)
        elif reduce == "add_clamp":
            acc = _clamp(acc + val)
        elif reduce == "max":
            acc = max(acc, val)
        elif reduce == "max_clamp":
            acc = _clamp(max(acc, val))
        else:
            raise ValueError(f"unknown reduce: {reduce}")
        if row.get("id"):
            fired.add(str(row["id"]))
    if spec.get("clamp_final", True):
        acc = _clamp(acc)
    return round(acc, 4)


def evaluate_signed_8d(matrix: Dict[str, Any], obs: Dict[str, Any]) -> Dict[str, float]:
    axes = matrix.get("axes") or {}
    order = matrix.get("axis_order") or list(axes)
    return {name: evaluate_axis(axes[name], obs) for name in order}


def _contra_scale(ctx: Dict[str, Any], floor: float) -> float:
    contra = float(ctx.get("contra_v2") or 0.0)
    g = float(ctx.get("g_contra_v2") if ctx.get("g_contra_v2") is not None else 1.0)
    return g if contra >= floor else 1.0


def _head_mask(kind: str, ctx: Dict[str, Any], primary: float, spec: Dict[str, Any]) -> bool:
    if kind == "cin_present":
        return ctx.get("cin_rna_prob") is not None
    if kind == "chek1_pos":
        z = _as_float(ctx.get("rs_chek1_z"))
        return (
            z is not None
            and z > 0.0
            and float(ctx.get("atr_wee1_w") or 0.0) > 0.0
            and float(ctx.get("p_kill_v2") or 0.0) > 0.0
        )
    if kind == "slfn11_pos":
        z = _as_float(ctx.get("slfn11_resid_z"))
        return (
            z is not None
            and z > 0.0
            and float(ctx.get("dna_fork_w") or 0.0) > 0.0
            and float(ctx.get("p_kill_v2") or 0.0) > 0.0
        )
    if kind == "v14_present":
        return ctx.get("v14_prob") is not None
    if kind == "tier2_fallback":
        return (
            ctx.get("v14_prob") is None
            and ctx.get("h_clean") is not None
            and ctx.get("s_sen") is not None
            and float(ctx.get("p_kill_v2") or 0.0) < float(spec.get("tier2_pkill_ceiling") or 0.35)
        )
    if kind == "io_moa":
        return float(ctx.get("io_w") or 0.0) >= float(spec.get("io_moa_min") or 0.90)
    if kind == "no_direct_coverage":
        return primary <= 0.0 and ctx.get("v14_prob") is None and ctx.get("cin_rna_prob") is None
    raise ValueError(f"unknown head mask: {kind}")


def apply_door1_head_steps(
    ctx: Dict[str, Any],
    spec: Dict[str, Any],
) -> Tuple[float, List[str], List[str]]:
    """Loop Door-1 head updates. `sl_ml_loao` stays out of this composite."""
    primary = float(ctx.get("p_kill_v2") or 0.0)
    sources = ["crispro_multigene_kill_v2"]
    warnings: List[str] = []
    floor = float(spec.get("contra_floor") or 0.35)
    scale = _contra_scale(ctx, floor)
    for step in spec.get("steps") or []:
        kind = str(step.get("when") or "")
        if not _head_mask(kind, ctx, primary, spec):
            continue
        update = str(step.get("update") or "source_only")
        applied = True
        if update == "max_mix":
            mix_w = float(ctx.get(step.get("mix_feature") or "cin_weight") or 0.0)
            adj = float(ctx["cin_rna_prob"]) * scale
            mixed = (1.0 - mix_w) * primary + mix_w * adj
            primary = max(primary, mixed)
        elif update == "noisy_or":
            z = float(ctx["rs_chek1_z"])
            atr_w = float(ctx.get("atr_wee1_w") or 0.0)
            rna_prob = (1.0 / (1.0 + math.exp(-float(step["sigmoid_scale"]) * z))) * scale
            passed = float(step["pass_weight"]) * atr_w * rna_prob
            primary = 1.0 - (1.0 - primary) * (1.0 - passed)
        elif update == "exp_survive":
            z = float(ctx["slfn11_resid_z"])
            fork_w = float(ctx.get("dna_fork_w") or 0.0)
            primary = 1.0 - (1.0 - primary) * math.exp(float(step["exp_coef"]) * fork_w * z)
        elif update == "v14_blend":
            v14_adj = float(ctx["v14_prob"]) * scale
            if primary > 0.0:
                primary = max(primary, float(step["keep"]) * primary + float(step["mix"]) * v14_adj)
            else:
                primary = v14_adj
        elif update == "tier2_cap":
            rna_b = float(ctx.get("b_prob") or 0.0) * scale
            blended = min(
                float(step["cap"]),
                float(step["primary_w"]) * primary + float(step["rna_w"]) * rna_b,
            )
            if blended > primary:
                primary = blended
            else:
                continue
        elif update == "io_max":
            measured = bool(ctx.get("measured_io"))
            if measured:
                primary = max(primary, float(ctx.get("b_prob") or 0.0))
            else:
                applied = False
                if float(ctx.get("p_kill_v2") or 0.0) <= 0.0:
                    warnings.append(str(step.get("unmeasured_warning") or "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB"))
        elif update == "warn":
            warnings.append(str(step.get("warning") or "NO_DIRECT_SL_OR_EMPIRICAL_PAIR_COVERAGE"))
            applied = False
        else:
            raise ValueError(f"unknown head update: {update}")
        if applied and step.get("source"):
            sources.append(str(step["source"]))
    return primary, sources, warnings
