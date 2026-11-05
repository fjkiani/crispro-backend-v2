"""
Metastasis Cascade Risk Assessment Router (RUO).
Exposes:
- GET  /api/metastasis/health
- POST /api/metastasis/assess
Backed by api/config/metastasis_rules_v1.0.1.json (38 genes, 8 cascade steps).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from ..schemas.metastasis import (
    MetastasisAssessRequest,
    MetastasisAssessResponse,
    MetastasisDriverLink,
    MetastasisStepResult,
)

router = APIRouter(prefix="/api/metastasis", tags=["metastasis"])

_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "metastasis_rules_v1.0.1.json"


def _load_rules() -> Dict[str, Any]:
    with open(_RULES_PATH, "r") as f:
        return json.load(f)


@router.get("/health")
async def metastasis_health() -> Dict[str, Any]:
    rules = _load_rules()
    return {
        "status": "healthy",
        "service": "metastasis_assess",
        "ruleset_version": rules.get("version"),
        "steps_configured": len(rules.get("steps", {})),
        "total_genes": rules.get("total_genes", 38),
        "ruo": True,
    }


@router.post("/assess", response_model=MetastasisAssessResponse)
async def assess_metastasis_cascade(request: MetastasisAssessRequest) -> MetastasisAssessResponse:
    if not request.mutations:
        raise HTTPException(status_code=400, detail="mutations list is required")

    rules = _load_rules()
    steps_cfg: Dict[str, Any] = rules.get("steps", {})
    gene_annotations: Dict[str, Any] = rules.get("gene_annotations", {})

    # Normalize input genes -> variants
    gene_to_variants: Dict[str, List[str]] = {}
    for mut in request.mutations:
        g = str(mut.get("gene") or "").strip().upper()
        if not g:
            continue
        var_label = (
            mut.get("hgvs_p")
            or mut.get("variant")
            or mut.get("protein_change")
            or (f"{mut.get('chrom')}:{mut.get('pos')}{mut.get('ref')}>{mut.get('alt')}" if mut.get("pos") else "variant")
        )
        gene_to_variants.setdefault(g, []).append(str(var_label))

    step_results: List[MetastasisStepResult] = []
    driver_map: Dict[str, List[str]] = {g: [] for g in gene_to_variants}

    for step_key, cfg in steps_cfg.items():
        primary = [g.upper() for g in cfg.get("primary_genes", [])]
        secondary = [g.upper() for g in cfg.get("secondary_genes", [])]

        matched_pri = [g for g in gene_to_variants if g in primary]
        matched_sec = [g for g in gene_to_variants if g in secondary]

        for g in matched_pri + matched_sec:
            if step_key not in driver_map[g]:
                driver_map[g].append(step_key)

        # Deterministic bounded step score: primary hit = 0.45 each, secondary hit = 0.25 each (capped at 0.95)
        raw_score = (0.45 * len(matched_pri)) + (0.25 * len(matched_sec))
        score = round(min(0.95, raw_score), 3)

        rationale: List[str] = []
        for g in matched_pri:
            ann = gene_annotations.get(g, {})
            note = ann.get("rationale") or f"Primary cascade driver in {step_key}"
            rationale.append(f"{g} ({', '.join(gene_to_variants[g])}): {note}")
        for g in matched_sec:
            rationale.append(f"{g} ({', '.join(gene_to_variants[g])}): Secondary modifier in {step_key}")
        if not rationale:
            rationale.append(f"No mutated genes in {step_key} gene set.")

        step_results.append(
            MetastasisStepResult(
                step=step_key,
                description=cfg.get("description", ""),
                score=score,
                matched_primary_genes=matched_pri,
                matched_secondary_genes=matched_sec,
                trials=cfg.get("trials", []),
                pmids=cfg.get("pmids", []),
                rationale=rationale,
            )
        )

    active_scores = [s.score for s in step_results if s.score > 0]
    overall_risk = (
        round(min(0.95, (max(active_scores) * 0.6) + ((sum(active_scores) / len(step_results)) * 0.4)), 3)
        if active_scores
        else 0.0
    )

    drivers = [
        MetastasisDriverLink(
            gene=g,
            variant=", ".join(gene_to_variants[g]),
            step_links=steps_linked,
            role="cascade_driver" if steps_linked else "unmapped",
        )
        for g, steps_linked in driver_map.items()
    ]

    return MetastasisAssessResponse(
        overall_risk=overall_risk,
        steps=step_results,
        drivers=drivers,
        provenance={
            "run_id": str(uuid.uuid4()),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruleset_version": rules.get("version", "metastasis_rules_v1.0.1"),
            "disease": request.disease or "PanCancer",
            "patient_id": request.patient_id,
            "method": "deterministic_8step_cascade_v1.0.1",
            "ruo": True,
        },
    )
