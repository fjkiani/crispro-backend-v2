"""
Canine TCC Agent — MOAT Orchestrator

Full agentic pipeline for canine TCC drug recommendation:
  score → compound lookup → dosage → recipe → test recommendations

Plugs into existing orchestrator/orchestrator.py pipeline.
Reuses: StatePhase, AlertSeverity, MessageBus patterns.

RUO: Research Use Only.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


async def run_canine_tcc_agent(
    breed: str,
    weight_kg: float,
    braf_status: str = "unknown",
    msh2_loss: Optional[bool] = None,
    expression_profile: Optional[Dict[str, float]] = None,
    creatinine_mg_dl: Optional[float] = None,
    bun_mg_dl: Optional[float] = None,
    alt_u_l: Optional[float] = None,
    ast_u_l: Optional[float] = None,
    pet_name: str = "Patient",
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run the full canine TCC agentic pipeline.

    Pipeline:
      1. TCC Scorer → ranked drug recommendations
      2. ChEMBL Enrichment → compound data for top 3 drugs
      3. Dosage Calculator → weight-based doses for all recommended drugs
      4. Recipe Generator → vet pharmacist recipe card
      5. Test Recommender → next test recommendations based on profile

    Parameters
    ----------
    breed : str
        Dog breed
    weight_kg : float
        Dog weight in kg
    braf_status : str
        BRAF_V595E_positive | BRAF_WT | unknown
    msh2_loss : bool, optional
        True if MSH2 biallelic loss confirmed
    expression_profile : dict, optional
        Gene symbol → log2FC (uses GSE110661 defaults if None)
    creatinine_mg_dl : float, optional
        For renal adjustment
    bun_mg_dl : float, optional
        For renal assessment
    alt_u_l : float, optional
        For hepatic adjustment
    ast_u_l : float, optional
        For hepatic assessment
    pet_name : str
        Patient name for recipe card
    session_id : str, optional
        Session ID (generated if None)

    Returns
    -------
    dict with keys: session_id, recommendations, compound_data, dosages, recipe, next_tests, provenance
    """
    import uuid
    session_id = session_id or str(uuid.uuid4())
    started_at = datetime.utcnow().isoformat() + "Z"

    logger.info(f"[CanineTCCAgent] Starting pipeline for {pet_name} ({breed}, {weight_kg}kg, BRAF={braf_status})")

    result: Dict[str, Any] = {
        "session_id": session_id,
        "pet_name": pet_name,
        "breed": breed,
        "weight_kg": weight_kg,
        "braf_status": braf_status,
        "msh2_loss": msh2_loss,
        "started_at": started_at,
        "pipeline_steps": [],
        "errors": [],
    }

    # ── Step 1: TCC Scorer ────────────────────────────────────────────────
    try:
        from api.services.canine.tcc_scorer import score_tcc
                # Use provided expression profile or empty dict (scorer handles partial input)
        expr = expression_profile or {}

        tcc_result = score_tcc(
            expr=expr,
            braf_status=braf_status,
            breed=breed,
            msh2_loss=msh2_loss,
        )

        recommendations = [
            {
                "rank": r.rank,
                "drug": r.drug,
                "score": round(r.score, 4),
                "evidence_tier": r.evidence_tier,
                "mechanism": r.mechanism,
                "target_genes": r.target_genes,
                "braf_requirement": r.braf_requirement,
                "subtype_preference": r.subtype_preference,
                "quarantine_flag": r.verdict == "QUARANTINE",
                "quarantine_reason": r.quarantine_reason,
                "gating_flags": r.gating_flags,
            }
            for r in tcc_result.recommendations
        ]

        result["subtype"] = tcc_result.subtype
        result["subtype_confidence"] = tcc_result.subtype_confidence
        result["recommendations"] = recommendations
        result["quarantined_drugs"] = [r.drug for r in tcc_result.quarantined]
        result["pipeline_steps"].append({"step": "tcc_scorer", "status": "ok", "n_drugs": len(recommendations)})
        logger.info(f"[CanineTCCAgent] Step 1 OK: {len(recommendations)} drugs ranked, subtype={tcc_result.subtype}")

    except Exception as e:
        logger.error(f"[CanineTCCAgent] Step 1 FAILED: {e}", exc_info=True)
        result["errors"].append({"step": "tcc_scorer", "error": str(e)})
        result["recommendations"] = []
        result["pipeline_steps"].append({"step": "tcc_scorer", "status": "error", "error": str(e)})

    # ── Step 2: ChEMBL Enrichment (top 3 non-quarantined drugs) ──────────
    try:
        from api.services.canine.chembl_client import get_chembl_client

        top_drugs = [
            r["drug"] for r in result.get("recommendations", [])
            if not r.get("quarantine_flag") and r["rank"] <= 3
        ]

        if top_drugs:
            client = get_chembl_client()
            compound_data = client.enrich_drug_panel(top_drugs)
            result["compound_data"] = compound_data
            result["pipeline_steps"].append({"step": "chembl_enrichment", "status": "ok", "drugs": top_drugs})
            logger.info(f"[CanineTCCAgent] Step 2 OK: enriched {len(compound_data)} compounds")
        else:
            result["compound_data"] = {}
            result["pipeline_steps"].append({"step": "chembl_enrichment", "status": "skipped", "reason": "no top drugs"})

    except Exception as e:
        logger.error(f"[CanineTCCAgent] Step 2 FAILED: {e}", exc_info=True)
        result["errors"].append({"step": "chembl_enrichment", "error": str(e)})
        result["compound_data"] = {}
        result["pipeline_steps"].append({"step": "chembl_enrichment", "status": "error", "error": str(e)})

    # ── Step 3: Dosage Calculator ─────────────────────────────────────────
    try:
        from api.services.canine.tcc_dosing import compute_full_panel_dosage
        import dataclasses

        active_drugs = [
            r["drug"] for r in result.get("recommendations", [])
            if not r.get("quarantine_flag")
        ]

        if active_drugs:
            dosage_results = compute_full_panel_dosage(
                weight_kg=weight_kg,
                braf_status=braf_status,
                msh2_loss=msh2_loss,
                creatinine_mg_dl=creatinine_mg_dl,
                bun_mg_dl=bun_mg_dl,
                alt_u_l=alt_u_l,
                ast_u_l=ast_u_l,
                drugs=active_drugs,
            )
            result["dosages"] = {drug: dataclasses.asdict(dr) for drug, dr in dosage_results.items()}
            result["pipeline_steps"].append({"step": "dosage_calculator", "status": "ok", "n_drugs": len(dosage_results)})
            logger.info(f"[CanineTCCAgent] Step 3 OK: computed dosages for {len(dosage_results)} drugs")
        else:
            result["dosages"] = {}
            result["pipeline_steps"].append({"step": "dosage_calculator", "status": "skipped"})

    except Exception as e:
        logger.error(f"[CanineTCCAgent] Step 3 FAILED: {e}", exc_info=True)
        result["errors"].append({"step": "dosage_calculator", "error": str(e)})
        result["dosages"] = {}
        result["pipeline_steps"].append({"step": "dosage_calculator", "status": "error", "error": str(e)})

    # ── Step 4: Recipe Generator ──────────────────────────────────────────
    try:
        from api.services.canine.tcc_dosing import compute_full_panel_dosage
        from api.services.canine.recipe_generator import generate_recipe_card

        active_recs = [r for r in result.get("recommendations", []) if not r.get("quarantine_flag")]

        if active_recs and result.get("dosages"):
            # Reconstruct DosageResult objects from dict
            from api.services.canine.tcc_dosing import DosageResult
            dosage_objs = {}
            for drug, d in result["dosages"].items():
                try:
                    dosage_objs[drug] = DosageResult(**{k: v for k, v in d.items() if k != "provenance"})
                except Exception:
                    pass

            if dosage_objs:
                card = generate_recipe_card(
                    pet_name=pet_name,
                    breed=breed,
                    weight_kg=weight_kg,
                    braf_status=braf_status,
                    msh2_loss_confirmed=msh2_loss is True,
                    subtype=result.get("subtype", "unknown"),
                    session_id=session_id,
                    recommendations=active_recs,
                    dosage_results=dosage_objs,
                )
                result["recipe"] = {
                    "printable_text": card.to_printable(),
                    "card": card.to_dict(),
                }
                result["pipeline_steps"].append({"step": "recipe_generator", "status": "ok"})
                logger.info(f"[CanineTCCAgent] Step 4 OK: recipe card generated")
            else:
                result["recipe"] = None
                result["pipeline_steps"].append({"step": "recipe_generator", "status": "skipped", "reason": "no dosage objects"})
        else:
            result["recipe"] = None
            result["pipeline_steps"].append({"step": "recipe_generator", "status": "skipped"})

    except Exception as e:
        logger.error(f"[CanineTCCAgent] Step 4 FAILED: {e}", exc_info=True)
        result["errors"].append({"step": "recipe_generator", "error": str(e)})
        result["recipe"] = None
        result["pipeline_steps"].append({"step": "recipe_generator", "status": "error", "error": str(e)})

    # ── Step 5: Next Test Recommendations ─────────────────────────────────
    try:
        next_tests = _generate_next_test_recommendations(
            braf_status=braf_status,
            msh2_loss=msh2_loss,
            weight_kg=weight_kg,
            creatinine_mg_dl=creatinine_mg_dl,
            alt_u_l=alt_u_l,
            top_drug=result.get("recommendations", [{}])[0].get("drug") if result.get("recommendations") else None,
        )
        result["next_tests"] = next_tests
        result["pipeline_steps"].append({"step": "test_recommender", "status": "ok", "n_tests": len(next_tests)})
        logger.info(f"[CanineTCCAgent] Step 5 OK: {len(next_tests)} test recommendations")

    except Exception as e:
        logger.error(f"[CanineTCCAgent] Step 5 FAILED: {e}", exc_info=True)
        result["errors"].append({"step": "test_recommender", "error": str(e)})
        result["next_tests"] = []
        result["pipeline_steps"].append({"step": "test_recommender", "status": "error", "error": str(e)})

    # ── Finalize ──────────────────────────────────────────────────────────
    result["completed_at"] = datetime.utcnow().isoformat() + "Z"
    result["pipeline_status"] = "COMPLETE" if not result["errors"] else "PARTIAL"
    result["provenance"] = {
        "scoring_source": "GSE110661 (Dhawan 2018 PLOS Genetics, n=33)",
        "dosing_source": "Published canine TCC literature",
        "grading_system": "VCOG-CTCAE v1.1",
        "status": "RUO — Research Use Only",
        "version": "1.0.0",
    }

    logger.info(
        f"[CanineTCCAgent] Pipeline {result['pipeline_status']} for {pet_name}: "
        f"{len(result.get('recommendations', []))} drugs, "
        f"{len(result.get('dosages', {}))} dosages, "
        f"{len(result['errors'])} errors"
    )

    return result


def _generate_next_test_recommendations(
    braf_status: str,
    msh2_loss: Optional[bool],
    weight_kg: float,
    creatinine_mg_dl: Optional[float],
    alt_u_l: Optional[float],
    top_drug: Optional[str],
) -> List[Dict[str, str]]:
    """Generate baseline test recommendations based on patient profile."""
    tests = []

    # Always recommend baseline CBC + chemistry
    tests.append({
        "test_type": "CBC",
        "priority": "HIGH",
        "timing": "Before starting therapy",
        "reason": "Baseline CBC required before initiating toceranib or doxorubicin",
    })
    tests.append({
        "test_type": "chemistry",
        "priority": "HIGH",
        "timing": "Before starting therapy",
        "reason": "Baseline renal/hepatic function required before NSAID (piroxicam) or kinase inhibitor",
    })
    tests.append({
        "test_type": "urinalysis",
        "priority": "HIGH",
        "timing": "Before starting therapy",
        "reason": "Baseline urinalysis for TCC monitoring and NSAID nephrotoxicity baseline",
    })

    # BRAF urine assay if status unknown
    if braf_status == "unknown":
        tests.append({
            "test_type": "BRAF_urine",
            "priority": "URGENT",
            "timing": "Before starting therapy",
            "reason": "BRAF V595E status determines toceranib vs sorafenib selection; vemurafenib contraindication",
        })

    # MSH2 testing if unknown
    if msh2_loss is None:
        tests.append({
            "test_type": "MSH2_IHC",
            "priority": "MODERATE",
            "timing": "Within 2 weeks",
            "reason": "MSH2 biallelic loss required for pembrolizumab eligibility",
        })

    # Imaging for staging
    tests.append({
        "test_type": "imaging",
        "priority": "HIGH",
        "timing": "Before starting therapy",
        "reason": "Baseline tumor measurement for response monitoring (RECIST-equivalent)",
    })

    # Renal monitoring if piroxicam is top drug
    if top_drug == "piroxicam":
        tests.append({
            "test_type": "chemistry",
            "priority": "HIGH",
            "timing": "2 weeks after starting piroxicam",
            "reason": "Monitor renal function — NSAID nephrotoxicity risk",
        })

    # Cardiac echo if doxorubicin planned
    if top_drug == "doxorubicin":
        tests.append({
            "test_type": "cardiac_echo",
            "priority": "HIGH",
            "timing": "Before first doxorubicin cycle",
            "reason": "Baseline cardiac function required — anthracycline cardiotoxicity risk",
        })

    return tests
