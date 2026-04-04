"""
Regression: localhost capture `evidence/sl_local_fire_20260404_122132.json`.

Before wire finalize: all matrix rows negative but 10 recommended_drugs, no provenance.evo2.
After `build_synthetic_lethality_api_dict`: empty drugs, bridge engine, evo2 block present.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..api_response import build_synthetic_lethality_api_dict
from ..models import DrugRecommendation, SyntheticLethalityResult
from ..v3_contract.constants import BRIDGE_ENGINE_ID

_ARTIFACT = (
    Path(__file__).resolve().parents[4] / "evidence" / "sl_local_fire_20260404_122132.json"
)


def _result_from_artifact_blob(raw: dict) -> SyntheticLethalityResult:
    drugs: list[DrugRecommendation] = []
    for rd in raw.get("recommended_drugs") or []:
        drugs.append(
            DrugRecommendation(
                drug_name=rd["drug_name"],
                drug_class=rd["drug_class"],
                target_pathway=rd["target_pathway"],
                confidence=float(rd["confidence"]),
                mechanism=rd["mechanism"],
                fda_approved=bool(rd.get("fda_approved", False)),
                approval_status=str(rd.get("approval_status") or "UNKNOWN"),
                clinical_context=rd.get("clinical_context"),
                evidence_tier=str(rd.get("evidence_tier") or "Research"),
                rationale=list(rd.get("rationale") or []),
                matrix_axis=rd.get("matrix_axis"),
                override_reason=rd.get("override_reason"),
            )
        )
    prov = dict(raw.get("provenance") or {})
    return SyntheticLethalityResult(
        patient_id=raw.get("patient_id"),
        disease=str(raw.get("disease") or ""),
        synthetic_lethality_detected=bool(raw.get("synthetic_lethality_detected")),
        double_hit_description=raw.get("double_hit_description"),
        essentiality_scores=[],
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=drugs,
        suggested_therapy=raw.get("suggested_therapy"),
        explanation=None,
        calculation_time_ms=int(raw.get("calculation_time_ms") or 0),
        evo2_used=bool(raw.get("evo2_used", False)),
        provenance=prov,
        gating=dict(raw.get("gating") or {}),
    )


def test_local_fire_artifact_wire_contract():
    assert _ARTIFACT.is_file(), f"missing artifact: {_ARTIFACT}"
    raw = json.loads(_ARTIFACT.read_text(encoding="utf-8"))
    rows = (raw.get("provenance") or {}).get("evidence_matrix", {}).get("rows") or []
    assert rows, "artifact must include evidence_matrix.rows"
    for r in rows:
        assert (r.get("recommendation_tier") or "").strip().startswith("Not supported / negative")
    assert len(raw.get("recommended_drugs") or []) >= 1
    assert raw.get("provenance", {}).get("engine", "").startswith("sl_agent")
    assert "evo2" not in (raw.get("provenance") or {})

    result = _result_from_artifact_blob(raw)
    d = build_synthetic_lethality_api_dict(result)

    assert d["provenance"]["engine"] == BRIDGE_ENGINE_ID
    assert d["provenance"].get("upstream_engine", "").startswith("sl_agent")
    assert "evo2" in d["provenance"]
    assert d["provenance"]["evo2"]["evo2_used"] is False
    assert d["evo2_used"] is False
    assert d["recommended_drugs"] == []
    assert d["synthetic_lethality_detected"] is False
    assert d["suggested_therapy"] is None
