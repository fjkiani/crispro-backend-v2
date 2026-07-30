import pytest


@pytest.mark.asyncio
async def test_ivermectin_evidence_artifact_injected_and_quarantined():
    """
    Ensures deterministic evidence artifacts + feasibility gate are applied without external services.
    """

    from api.services.efficacy_orchestrator.helpers.drug_scoring_loop import score_drugs_in_panel
    from api.services.efficacy_orchestrator.models import DrugScoreResult, EfficacyRequest

    class StubDrugScorer:
        async def score_drug(  # type: ignore[override]
            self,
            drug,
            *_args,
            **_kwargs,
        ):
            # Minimal result; artifacts should be injected at loop level.
            return DrugScoreResult(
                name=drug["name"],
                moa=drug.get("moa", ""),
                efficacy_score=0.5,
                confidence=0.5,
                evidence_tier="insufficient",
                badges=[],
                evidence_strength=0.0,
                citations=[],
                citations_count=0,
                clinvar={"classification": None, "review_status": None, "prior": 0.0},
                evidence_manifest={"pubmed_query": None, "citations": [], "clinvar": {}},
                insights={"functionality": 0.0, "chromatin": 0.0, "essentiality": 0.0, "regulatory": 0.0},
                rationale=[],
                meets_evidence_gate=False,
                insufficient_signal=True,
            )

    panel = [
        {"name": "ivermectin", "moa": "antiparasitic", "pathway_weights": {}},
    ]

    # Construct a minimal request (most fields unused by the stub scorer).
    req = EfficacyRequest(model_id="evo2_1b", mutations=[], disease="ovarian_cancer_hgs", options={})

    out = await score_drugs_in_panel(
        drug_scorer=StubDrugScorer(),
        panel=panel,
        seq_scores=[],
        pathway_scores={},
        evidence_results=[None],
        clinvar_result=None,
        insights=None,
        confidence_config={},
        panel_disease="ovarian_cancer_hgs",
        request=req,
        sl_result=None,
        cohort_signals=None,
        fast_mode=True,
    )

    assert isinstance(out, list) and len(out) == 1
    drug = out[0]

    # Evidence manifest artifact
    em = drug.get("evidence_manifest") or {}
    ext = (em.get("external_artifacts") or {}).get("artifacts") or {}

    assert "NCT05318469" in (ext.get("nct_ids") or [])
    pmids = set(ext.get("pmids") or [])
    assert "40851910" in pmids  # gyn review
    assert "30566757" in pmids  # PK

    # Feasibility gate → deterministic RUO reasons
    feasibility = ext.get("feasibility") or {}
    reasons = set(feasibility.get("ruo_reasons") or [])
    assert "preclinical-only" in reasons
    assert "exposure-mismatch" in reasons

    # Quarantine: capped confidence + suppressed efficacy
    assert float(drug.get("confidence") or 0.0) <= 0.15
    assert float(drug.get("efficacy_score", 1.0)) == 0.0

