"""
Expression ingestion with gene-level axis scoring (RUO).

What this endpoint does:
1. Stores the submitted gene expression dict as JSON (unchanged from Sprint 2).
2. Runs gene-level threshold scoring via compute_expected_mechanism() and returns
   axis scores for IO, VEGF, Efflux, and HER2 — the axes that respond to expression.

What this endpoint does NOT do:
- It does NOT run the GSE91061 classifier. That model was trained on N=105 samples
  with permutation p=0.191 (not statistically significant) and EPV=2.9 (overfit).
  It is not deployed and should not be used clinically.
- It does NOT predict treatment response. Scores are gene-level threshold analysis only.

Thresholds (from expected_mechanism.py):
  _EXPR_HIGH     = 9.0  (log2 TPM scale)
  _EXPR_MODERATE = 7.0

Gene sets scored:
  IO:     CD274 (PD-L1), PDCD1LG2 (PD-L2)
  VEGF:   VEGFA, KDR, FLT1
  Efflux: ABCB1 (MDR1), ABCC1, ABCG2
  HER2:   ERBB2

RUO: Research Use Only. Requires clinician review.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/expression", tags=["expression"])

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "expression"

# Gene sets that respond to expression scoring (mirrors expected_mechanism.py constants)
_EXPRESSION_SCORED_AXES = {
    "IO":     {"CD274", "PDCD1LG2"},
    "VEGF":   {"VEGFA", "KDR", "FLT1"},
    "Efflux": {"ABCB1", "ABCC1", "ABCG2"},
    "HER2":   {"ERBB2"},
}

_CAVEAT = (
    "Gene-level threshold scoring only (IO/VEGF/Efflux/HER2). "
    "GSE91061 classifier not deployed — permutation p=0.191 means it is not statistically "
    "significant and should not be used clinically. "
    "Scores reflect whether submitted genes exceed log2-TPM thresholds (HIGH≥9.0, MODERATE≥7.0). "
    "RUO: Research Use Only."
)


class ExpressionIngestRequest(BaseModel):
    patient_id: str = Field(..., description="Patient ID (opaque; do not include PHI)")
    disease: Optional[str] = Field(None, description="Canonical disease key (optional)")
    assay: str = Field("rna_seq", description="Assay type, e.g., rna_seq, microarray")
    sample_id: Optional[str] = Field(None, description="Sample ID (optional)")
    expression: Dict[str, float] = Field(
        ...,
        description=(
            "Gene → expression value. Use log2(TPM+1) for best threshold alignment. "
            "Scored genes: CD274, PDCD1LG2, VEGFA, KDR, FLT1, ABCB1, ABCC1, ABCG2, ERBB2."
        ),
    )
    units: str = Field("log2_TPM", description="Units: log2_TPM (recommended), TPM, FPKM")
    notes: Optional[str] = Field(None, description="RUO notes (free text)")


class ExpressionIngestResponse(BaseModel):
    status: str
    stored_path: str
    stored_at: str
    # ── New fields: real axis scores ──────────────────────────────────────────
    axis_scores: Dict[str, Optional[float]] = Field(
        description=(
            "Gene-level axis scores for expression-responsive axes. "
            "None = no scored genes submitted for that axis."
        )
    )
    scored_genes: List[str] = Field(
        description="Genes from the submission that contributed to axis scores."
    )
    top_axes: List[Dict[str, Any]] = Field(
        description="Axes with non-zero scores, sorted descending."
    )
    caveat: str = Field(description="Honest statement of what this scoring does and does not do.")


@router.post("/ingest", response_model=ExpressionIngestResponse)
def ingest_expression(req: ExpressionIngestRequest) -> ExpressionIngestResponse:
    try:
        # ── 1. Store payload (unchanged from Sprint 2) ────────────────────────
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        safe_patient = "".join([c for c in req.patient_id if c.isalnum() or c in ("-", "_")])[:80]
        safe_sample = "".join([c for c in (req.sample_id or "sample") if c.isalnum() or c in ("-", "_")])[:80]
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        out_path = DATA_DIR / f"{safe_patient}__{safe_sample}__{ts}.json"
        payload: Dict[str, Any] = req.model_dump()
        payload["stored_at"] = datetime.utcnow().isoformat()
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

        # ── 2. Gene-level axis scoring via compute_expected_mechanism ─────────
        # Normalise gene names to uppercase for threshold lookup
        expr_upper = {k.strip().upper(): float(v) for k, v in req.expression.items()}

        tumor_context_for_scoring = {"expression": expr_upper}

        try:
            from api.services.ayesha_fit.expected_mechanism import compute_expected_mechanism
            result = compute_expected_mechanism(tumor_context=tumor_context_for_scoring)
            alignment = result.get("mechanism_alignment", {})
            inputs_used = result.get("inputs_used", {})

            # Extract only expression-responsive axes
            axis_scores: Dict[str, Optional[float]] = {}
            scored_genes: List[str] = []

            for axis in ["IO", "VEGF", "Efflux", "HER2"]:
                score = alignment.get(axis)
                axis_scores[axis] = score if score and score > 0.0 else None
                # Collect which genes contributed
                axis_inputs = inputs_used.get(axis, {})
                for k, v in axis_inputs.items():
                    if k.startswith("expression_"):
                        gene = k.replace("expression_", "")
                        if gene not in scored_genes:
                            scored_genes.append(gene)

            top_axes = sorted(
                [{"axis": a, "score": s} for a, s in axis_scores.items() if s is not None],
                key=lambda x: x["score"],
                reverse=True,
            )

            logger.info(
                f"Expression scored for {req.patient_id}: "
                f"genes={scored_genes}, top_axes={top_axes[:2]}"
            )

        except Exception as scoring_err:
            logger.warning(f"Expression axis scoring failed (non-fatal): {scoring_err}")
            axis_scores = {"IO": None, "VEGF": None, "Efflux": None, "HER2": None}
            scored_genes = []
            top_axes = []

        return ExpressionIngestResponse(
            status="ok",
            stored_path=str(out_path),
            stored_at=payload["stored_at"],
            axis_scores=axis_scores,
            scored_genes=scored_genes,
            top_axes=top_axes,
            caveat=_CAVEAT,
        )

    except Exception as e:
        logger.error(f"Expression ingest failed: {e}")
        raise HTTPException(status_code=500, detail="Expression ingest failed")
